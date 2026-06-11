# GraphRAG REST + SSE 接口设计

状态：Draft  
日期：2026-04-26  
范围：`graphrag_mcp` 后端，面向前端页面调用

## 1. 背景

当前 `graphrag_mcp` 已有 MCP 入口和查询服务层，但前端页面需要的是 HTTP 接口，而不是 stdio/MCP 工具调用。第一版需要把 `local`、`global` 查询统一成一个后端接口，并支持流式输出、取消、最近一次查询历史和健康检查。

## 2. 目标

- 用 REST 创建查询任务。
- 用 SSE 返回流式答案。
- 显式支持 `local` 和 `global` 两种模式。
- 提供取消流式能力。
- 仅保留最近一次查询记录。
- 提供健康检查接口。

## 3. 非目标

- 不做多用户持久化历史。
- 不做鉴权、权限和配额。
- 不把 `drift`、`basic` 暴露给前端第一版。
- 不改 GraphRAG 数据导出链路。

## 4. 总体架构

新增一个 HTTP 服务入口，和现有 MCP 入口并行存在。

```text
HTTP REST/SSE -> Query API -> Query Manager -> runtime_query / GraphRAG API
MCP stdio     -> GraphRAGQAService
```

查询执行层复用现有 `graphrag_mcp` 里的数据加载和查询逻辑，但 HTTP 层不走自动路由，前端显式传 `mode=local|global`。

## 5. 接口设计

### 5.1 健康检查

`GET /health`

返回：

```json
{
  "status": "ok",
  "dataset_ready": true,
  "active_queries": 0,
  "latest_query_id": "..."
}
```

`dataset_ready=false` 时，说明索引文件或配置不可用，但服务进程仍在。

### 5.2 创建查询

`POST /api/v1/queries`

请求体：

```json
{
  "query": "老王1366当前所在部门、岗位和教育背景是什么？",
  "mode": "local",
  "response_type": "Multiple Paragraphs",
  "community_level": 2,
  "dynamic_community_selection": false
}
```

规则：

- `mode` 只允许 `local` 或 `global`。
- `community_level` 只对 `global` 生效。
- `dynamic_community_selection` 只对 `global` 生效。
- `local` 请求携带 `community_level` 或 `dynamic_community_selection` 时，后端忽略它们，不报错。
- 该接口只创建任务，不直接返回完整答案。

返回：

```json
{
  "query_id": "3f7e3f6f-9c0b-4d7f-9e98-0c9b5d0f5d2d",
  "status": "queued",
  "mode": "local",
  "events_url": "/api/v1/queries/3f7e3f6f-9c0b-4d7f-9e98-0c9b5d0f5d2d/events",
  "cancel_url": "/api/v1/queries/3f7e3f6f-9c0b-4d7f-9e98-0c9b5d0f5d2d/cancel"
}
```

### 5.3 SSE 流

`GET /api/v1/queries/{query_id}/events`

SSE 事件类型：

- `started`
- `context`
- `delta`
- `completed`
- `cancelled`
- `error`
- `heartbeat`

事件语义：

- `started`：查询开始执行。
- `context`：上下文已组装完成，返回上下文摘要。
- `delta`：模型输出增量。
- `completed`：最终答案和元数据。
- `cancelled`：查询被取消。
- `error`：查询失败。
- `heartbeat`：保活。

`delta` 事件只传增量文本，不回放历史片段。
SSE 的 `data` 载荷统一为 JSON 字符串，方便前端直接解析。

### 5.4 取消查询

`POST /api/v1/queries/{query_id}/cancel`

行为：

- 如果任务仍在运行，标记取消并尽快停止。
- 如果任务已结束，返回当前状态，不报错。

返回：

```json
{
  "query_id": "3f7e3f6f-9c0b-4d7f-9e98-0c9b5d0f5d2d",
  "status": "cancelled"
}
```

### 5.5 最近一次查询

`GET /api/v1/queries/latest`

返回最近一次查询的当前状态或终态。只保留一条记录，服务重启后清空。
如果还没有任何查询记录，返回 `404`。

返回内容建议包含：

```json
{
  "query_id": "...",
  "mode": "local",
  "status": "completed",
  "question": "...",
  "answer_payload": {
    "question": "...",
    "answer": "...",
    "evidence_summary": [],
    "evidence_status": "sufficient",
    "confidence": "high",
    "strategy": "local",
    "notes": []
  },
  "context_counts": {
    "entities": 4,
    "relationships": 3,
    "sources": 7,
    "reports": 0,
    "claims": 0
  }
}
```

## 6. 数据模型

### 6.1 查询请求

- `query: string`
- `mode: "local" | "global"`
- `response_type?: string`
- `community_level?: number`
- `dynamic_community_selection?: boolean`

`response_type` 省略时默认值为 `Multiple Paragraphs`。

### 6.2 终态响应

终态响应复用现有 `AnswerPayload` 的语义：

- `question`
- `answer`
- `evidence_summary`
- `evidence_status`
- `confidence`
- `strategy`
- `notes`

额外补充：

- `query_id`
- `status`
- `mode`
- `started_at`
- `finished_at`
- `latency_ms`
- `context_counts`

## 7. 状态管理

采用纯内存状态：

- `active_queries`: `query_id -> task/cancel_flag/event_queue`
- `latest_query`: 最近一次查询的快照

约束：

- 只保留最近一次查询记录。
- 不做磁盘持久化。
- 服务重启后历史清空。

## 8. 流式执行语义

- `local/global` 查询都走流式执行路径。
- 后端边生成边发 `delta`。
- 查询结束后再发 `completed`，其中包含最终答案和上下文摘要。
- 如果客户端断开连接，查询不会自动回放已发片段。
- 取消是协作式的：在下一次可中断点停止。

## 9. 错误处理

统一使用 JSON 错误体：

```json
{
  "error": {
    "code": "QUERY_NOT_FOUND",
    "message": "Query not found",
    "details": {}
  }
}
```

建议错误码：

- `400 INVALID_QUERY_MODE`
- `400 INVALID_REQUEST`
- `404 QUERY_NOT_FOUND`
- `409 QUERY_ALREADY_FINISHED`
- `422 DATASET_NOT_READY`
- `500 INTERNAL_ERROR`

SSE 场景下失败时发送 `error` 事件，并关闭流。

## 10. 与现有代码的关系

- 复用 `graphrag_mcp.config.resolve_settings`
- 复用 `graphrag_mcp.runtime_query.load_data`
- 复用 `graphrag_mcp.runtime_query.run_query`
- 增加一个流式执行入口，供 SSE 输出 `delta`
- 保留现有 MCP 入口，不影响 stdio 调用

## 11. 前端接入方式

1. `POST /api/v1/queries` 创建任务。
2. 使用返回的 `events_url` 建立 `EventSource`。
3. 监听 `delta` 拼接流式答案。
4. `completed` 后刷新 `GET /api/v1/queries/latest`。
5. 用户点取消时调用 `cancel_url`。

## 12. 验收标准

- 能通过一个 REST 接口发起 `local` 或 `global` 查询。
- 能通过 SSE 持续收到答案增量。
- 能取消正在运行的流式查询。
- 能返回最近一次查询记录。
- `GET /health` 能判断服务和索引是否可用。
