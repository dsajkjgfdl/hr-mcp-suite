# BYOG GraphRAG 项目说明

## 操作总览

本项目有两条需要区分的链路：

- 首次初始化链路：从已有 Neo4j 业务图导出 BYOG 基础表，再构建 GraphRAG 索引。
- 后续增量链路：从 MySQL 生成员工 delta，严格同步 Neo4j，再按 delta 更新 BYOG 基础表、社区报告和向量库。

上游 HR KG pipeline 已嵌入本项目，运行时产物统一写在项目根目录下：

```text
hr_agent/input/metadata.jsonl
hr_agent/cache/profile_snapshot.json
hr_agent/cache/profile_delta.json
hr_agent/cache/incremental_input/
```

`.env` 需要配置这些运行变量：

```dotenv
HR_MYSQL_HOST=127.0.0.1
HR_MYSQL_PORT=3306
HR_MYSQL_USER=root
HR_MYSQL_PASSWORD=change-me
HR_MYSQL_DATABASE=test
BYOG_NEO4J_URI=bolt://127.0.0.1:7687
BYOG_NEO4J_USERNAME=neo4j
BYOG_NEO4J_PASSWORD=change-me
BYOG_NEO4J_DATABASE=neo4j
GRAPHRAG_API_BASE=https://dashscope.aliyuncs.com/compatible-mode/v1
ALIBABA_API_KEY=change-me
GRAPHRAG_COMPLETION_MODEL=qwen3-max
```

### 首次初始化

首次初始化用于生成完整 `output/` 和 `output/lancedb/`。如果当前目录下还没有 `output/entities.parquet`、`output/relationships.parquet`、`output/text_units.parquet`，请执行这一组命令：

```powershell
cd D:\study\my-mcp\graphrag-data\byog_graphrag

.\scripts\run_export.ps1
.\scripts\run_verify.ps1
.\scripts\run_index.ps1
```

这三个脚本分别完成：

- `run_export.ps1`：从 Neo4j 读取 HR 业务图，生成 `entities.parquet`、`relationships.parquet`、`text_units.parquet` 和同名 `csv`。
- `run_verify.ps1`：校验导出的实体、关系、证据块引用是否一致。
- `run_index.ps1`：运行 GraphRAG index，生成 `communities.parquet`、`community_reports.parquet` 和 `output/lancedb/` 向量库。

初始化完成后，重点检查：

```text
output/entities.parquet
output/relationships.parquet
output/text_units.parquet
output/communities.parquet
output/community_reports.parquet
output/lancedb/
logs/indexing-engine.log
```

如果 Neo4j 还没有同步 MySQL 中的 HR 业务图，先执行一次完整同步：

```powershell
.\scripts\run_strict_sync_all.ps1
```

然后再执行上面的 `run_export.ps1`、`run_verify.ps1`、`run_index.ps1` 初始化 BYOG output。注意：`strict-sync-all` 是增量入口；当 delta 为 `changed=0 deleted=0` 时，它会跳过 BYOG strict update，不会自动创建缺失的 `output/` 基础表。

### 后续增量更新

首次初始化完成后，日常同步只需要执行：

```powershell
.\scripts\run_strict_sync_all.ps1
```

完整增量链路为：

```text
MySQL HR tables
  -> profile_snapshot.json / profile_delta.json
  -> Neo4j strict business sync
  -> BYOG strict-update
  -> create_communities / create_community_reports
  -> sync text/entity/community_full_content embeddings
```

运行日志会输出阶段和 Neo4j Cypher 进度，例如：

```text
stage=prepare_profiles done profiles=4217 changed=3 deleted=0
stage=build_strict_business_cypher done statements=128
stage=execute_neo4j_cypher start statements=128 progress_interval=1000
neo4j_cypher_progress=1/128
neo4j_cypher_progress=128/128
stage=strict_update done
```

如果日志显示：

```text
stage=prepare_profiles done profiles=4217 changed=0 deleted=0
DONE strict-update | no changes, skipped
```

这表示 MySQL 快照与上次快照一致，没有需要增量更新的员工。若此时 `output/` 不存在，说明还没有完成首次初始化，应执行 `run_export.ps1`、`run_verify.ps1`、`run_index.ps1`。

### 只重放最新 delta

如果 `hr_agent/cache/profile_delta.json` 已经生成，只想重放 BYOG strict update，不重新读取 MySQL、不重新同步 Neo4j，执行：

```powershell
.\scripts\run_strict_update.ps1
```

### CLI 覆盖参数

脚本默认读取 `.env`。需要临时覆盖密码或连接参数时，可以直接使用 CLI：

```powershell
& 'D:\study\my-mcp\graphrag-mcp\.venv\Scripts\python.exe' -m byog_graphrag.cli strict-sync-all --root 'D:\study\my-mcp\graphrag-data\byog_graphrag' --mysql-password '<mysql-password>' --neo4j-password '<neo4j-password>'
```

本项目是一个独立的 Microsoft GraphRAG BYOG 工程，用于把 Neo4j 中的 HR 业务知识图谱导出为 GraphRAG 可消费的 parquet 数据，并支持 `global` 和 `local` 两类查询。
导出阶段还会额外生成一套同名 `csv` 副本，便于人工查看；运行时 `index` 和 `query` 仍然使用 `parquet` 主文件。

当前数据流：

```text
Neo4j HR business graph
  -> BYOG exporter
  -> entities.parquet / relationships.parquet / text_units.parquet
  -> graphrag index
  -> global query / local query
```

## 项目结构

```text
byog_graphrag/
  settings.yaml                      # GraphRAG BYOG 配置
  .env.example                       # 环境变量示例
  README.md                          # 项目说明文档
  src/byog_graphrag/                 # Neo4j 读取、映射、导出、校验代码
  scripts/                           # 常用运行脚本
  prompts/                           # GraphRAG 查询和社区摘要 prompt
  output/                            # GraphRAG 输入和索引输出
  cache/                             # GraphRAG 缓存
  logs/                              # 导出、校验、索引日志
  docs/                              # 设计文档和实施计划
  tests/                             # 自动化测试
```

## 环境准备

本项目默认使用以下 Python 环境：

```powershell
D:\study\my-mcp\graphrag-mcp\.venv
```

首次运行前，在项目根目录复制 `.env.example` 为 `.env`，并填写 Neo4j 和模型服务配置：

```powershell
Copy-Item .env.example .env
```

`.env` 至少需要包含：

```dotenv
BYOG_NEO4J_URI=bolt://localhost:7687
BYOG_NEO4J_USERNAME=neo4j
BYOG_NEO4J_PASSWORD=change-me
BYOG_NEO4J_DATABASE=neo4j
GRAPHRAG_API_BASE=https://dashscope.aliyuncs.com/compatible-mode/v1
ALIBABA_API_KEY=change-me
GRAPHRAG_COMPLETION_MODEL=qwen3-max
```

运行前请确认 Neo4j 已启动，并且 `BYOG_NEO4J_URI` 可以连接。

## 快速运行

首次初始化 `output/` 和索引，在项目根目录执行：

```powershell
cd D:\study\my-mcp\graphrag-data\byog_graphrag

.\scripts\run_export.ps1
.\scripts\run_verify.ps1
.\scripts\run_index.ps1
```

后续 MySQL/Neo4j/BYOG 增量更新，执行：

```powershell
.\scripts\run_strict_sync_all.ps1
```

如果只想基于现有 `output/` 重新构建 GraphRAG 索引，执行：

```powershell
.\scripts\run_index.ps1
```

## 导出数据

导出命令会从 Neo4j 读取业务图，生成 GraphRAG BYOG 所需的 parquet 文件：

```powershell
.\scripts\run_export.ps1
```

等价完整命令：

```powershell
& 'D:\study\my-mcp\graphrag-mcp\.venv\Scripts\python.exe' -m byog_graphrag.cli export --root 'D:\study\my-mcp\graphrag-data\byog_graphrag'
```

主要输出：

```text
output/entities.parquet
output/relationships.parquet
output/text_units.parquet
output/entities.csv
output/relationships.csv
output/text_units.csv
```

其中：

- `entities.parquet` 保存员工、组织、部门、岗位、学校、项目等实体。
- `relationships.parquet` 保存员工与组织、部门、岗位、学校、项目等关系。
- `text_units.parquet` 保存员工总览、教育经历、工作经历、项目经历、证书、职称、荣誉、合同、绩效等证据块。
- 对应的 `*.csv` 是导出时自动生成的镜像副本，主要用于人工查看和临时分析，不参与 GraphRAG 运行链路。

## 校验数据

构建索引前建议先执行校验：

```powershell
.\scripts\run_verify.ps1
```

等价完整命令：

```powershell
& 'D:\study\my-mcp\graphrag-mcp\.venv\Scripts\python.exe' -m byog_graphrag.cli verify --root 'D:\study\my-mcp\graphrag-data\byog_graphrag'
```

校验内容包括：

- `entities.title` 是否唯一。
- `relationships.source` 和 `relationships.target` 是否都能命中实体。
- `entity.text_unit_ids` 和 `relationship.text_unit_ids` 是否存在悬空引用。
- `text_units.parquet` 是否为空。
- 是否存在明显脏值或空描述。

校验报告输出到：

```text
logs/export-summary.json
logs/export-summary.md
```

## 构建索引

索引用于生成社区、社区报告和向量库。当前 `settings.yaml` 启用的工作流为：

```yaml
workflows: [create_communities, create_community_reports, generate_text_embeddings]
```

执行索引：

```powershell
.\scripts\run_index.ps1
```

这个脚本在 `graphrag index` 成功后，还会自动把 `communities.parquet` 和 `community_reports.parquet` 镜像成 `csv`。

等价完整命令：

```powershell
& 'D:\study\my-mcp\graphrag-mcp\.venv\Scripts\graphrag.exe' index --root 'D:\study\my-mcp\graphrag-data\byog_graphrag' --skip-validation
```

如果你直接执行上面的 `graphrag index` 原生命令，而不是 `.\scripts\run_index.ps1`，需要再手动执行一次：

```powershell
& 'D:\study\my-mcp\graphrag-mcp\.venv\Scripts\python.exe' -m byog_graphrag.cli mirror-csv --root 'D:\study\my-mcp\graphrag-data\byog_graphrag' --tables communities community_reports
```

索引完成后，重点检查这些文件或目录是否生成或更新：

```text
output/communities.parquet
output/community_reports.parquet
output/communities.csv
output/community_reports.csv
output/lancedb/
output/stats.json
logs/indexing-engine.log
```

索引耗时主要来自 `generate_text_embeddings`，因为它会为 `text_units.parquet` 中的证据块生成向量。当前配置中 embedding 批大小为 `10`，用于兼容模型服务的批量限制。

## 执行 Global Query

`global` 查询适合回答群体、结构、主题和模式类问题，例如公司有哪些核心人才群体、哪些学校来源和部门关联更强。

执行示例：

```powershell
& 'D:\study\my-mcp\graphrag-mcp\.venv\Scripts\graphrag.exe' query `
  --root 'D:\study\my-mcp\graphrag-data\byog_graphrag' `
  --method global `
  --response-type 'List of 3-5 bullet points' `
  '哪些人才群体与福建火炬电子科技股份有限公司关联最紧密？'
```

更多示例：

```powershell
& 'D:\study\my-mcp\graphrag-mcp\.venv\Scripts\graphrag.exe' query `
  --root 'D:\study\my-mcp\graphrag-data\byog_graphrag' `
  --method global `
  --response-type 'Multiple Paragraphs' `
  '福建火炬电子科技股份有限公司的核心人才结构有哪些特点？'
```

```powershell
& 'D:\study\my-mcp\graphrag-mcp\.venv\Scripts\graphrag.exe' query `
  --root 'D:\study\my-mcp\graphrag-data\byog_graphrag' `
  --method global `
  --response-type 'List of 5 bullet points' `
  '哪些学校来源的人才与公司的制造和质量体系关联最强？'
```

## 执行 Local Query

`local` 查询适合回答具体员工、具体项目、具体经历等细节问题。它会使用 `text_units.parquet` 和向量库，因此必须先完成索引。

推荐使用脚本：

```powershell
.\scripts\run_local_query.ps1 -Query "老王1366的教育和项目轨迹是什么？"
```

等价完整命令：

```powershell
& 'D:\study\my-mcp\graphrag-mcp\.venv\Scripts\graphrag.exe' query `
  --root 'D:\study\my-mcp\graphrag-data\byog_graphrag' `
  --method local `
  --response-type 'Multiple Paragraphs' `
  '老王1366的教育和项目轨迹是什么？'
```

更多示例：

```powershell
.\scripts\run_local_query.ps1 -Query "老王1366当前所在部门、岗位和教育背景是什么？"
```

```powershell
.\scripts\run_local_query.ps1 -Query "老王1366有哪些证书、职称或荣誉？"
```

```powershell
.\scripts\run_local_query.ps1 -Query "某个员工参与过哪些项目，分别承担什么角色？"
```

## 查询方式选择

`global` 和 `local` 的使用边界：

- `global` 适合问群体结构、组织画像、人才来源、岗位分布、社区主题。
- `local` 适合问具体员工、具体经历、具体证书、具体项目、具体事实证据。

如果查询“某个员工的完整履历细节”，优先使用 `local`。如果查询“公司有哪些典型人才群体”，优先使用 `global`。

## Streamlit Query Lab

使用 Streamlit Query Lab 可以在浏览器里验证 `local` 和 `global` 查询效果，查看流式答案，以及直接检查原始结构化上下文。

启动方式：

```powershell
.\scripts\run_streamlit_app.ps1
```

说明：

- 应用通过 `BYOG_GRAPHRAG_ROOT` 决定读取哪个数据目录。
- 正常 checkout 下，默认读取当前 `byog_graphrag` 目录。
- 在 git worktree 中开发时，启动脚本会自动回退到 `D:\study\my-mcp\graphrag-data\byog_graphrag`，复用真实的 `output/` 和 `lancedb/` 数据。

页面分成两栏：

- 左侧：模式切换、问题输入、示例问题、`Run`、`Stop`、`Clear`，以及流式答案输出。
- 右侧：最近一次查询摘要，以及 `Entities`、`Relationships`、`Sources`、`Reports`、`Claims` 原始上下文标签页。

停止查询不会清空页面，当前已经收到的部分答案会保留，并把最近一次结果标记为 `cancelled`。

## 常用维护命令

运行测试：

```powershell
& 'D:\study\my-mcp\graphrag-mcp\.venv\Scripts\python.exe' -m pytest -v
```

查看 GraphRAG 查询帮助：

```powershell
& 'D:\study\my-mcp\graphrag-mcp\.venv\Scripts\graphrag.exe' query --help
```

查看 GraphRAG 索引帮助：

```powershell
& 'D:\study\my-mcp\graphrag-mcp\.venv\Scripts\graphrag.exe' index --help
```

## 常见问题

如果 `strict-sync-all` 显示 `changed=0 deleted=0`，但 `output/` 下没有 `entities.parquet`、`relationships.parquet`、`text_units.parquet`，这是因为当前没有 delta 可应用，strict-update 会按设计跳过。此时执行首次初始化链路：

```powershell
.\scripts\run_export.ps1
.\scripts\run_verify.ps1
.\scripts\run_index.ps1
```

如果导出连接 Neo4j 失败，先检查：

- Neo4j 是否已经启动。
- `.env` 中 `BYOG_NEO4J_URI`、`BYOG_NEO4J_USERNAME`、`BYOG_NEO4J_PASSWORD` 是否正确。
- Bolt 端口是否为 `7687`。

如果索引阶段很慢，通常是 embeddings 正在生成。可以观察：

```text
logs/indexing-engine.log
output/lancedb/
```

如果 `local` 查询失败，优先检查：

- 是否已经执行 `.\scripts\run_index.ps1`。
- `output/lancedb/` 是否存在。
- `output/text_units.parquet` 是否存在且非空。
- `.env` 中 `ALIBABA_API_KEY` 是否可用。

如果 `global` 可以回答群体问题但查不到具体员工细节，这是预期行为。具体员工问题应使用 `local` 查询。

# 主要脚本

run_strict_sync_all.ps1 = MySQL -> Neo4j -> GraphRAG
run_strict_update.ps1  = Neo4j -> GraphRAG，只重放已有 delta

