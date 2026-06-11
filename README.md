# HR MCP Suite

这个仓库用于集中维护 HR Boss Agent 依赖的 MCP 资产：

- `services/text2cypher`: Text2Cypher HTTP MCP 服务源码。
- `services/graphrag-mcp`: GraphRAG HTTP MCP 服务源码。
- `data/byog_graphrag`: GraphRAG BYOG 项目配置、脚本和可重建输入工程。
- `source`: HR Excel 源数据放置说明。敏感数据不提交到 git。

DeerFlow 主仓库仍然负责 Gateway、Agent、Docker Compose 和数据重建编排。本仓库不直接启动 Gateway，也不保存 GraphRAG `output/` 生成结果。

## What Is Tracked

提交到远程仓库的内容应该是可复现资产：

- MCP 服务源码、测试、`pyproject.toml`、`uv.lock`。
- BYOG GraphRAG 的 `settings.yaml`、`src/`、`scripts/`、`prompts/`、文档。
- 服务器初始化和更新脚本。

不要提交：

- `.venv/`
- `.env`
- `data/byog_graphrag/output/`
- `data/byog_graphrag/cache/`
- `data/byog_graphrag/logs/`
- `data/byog_graphrag/hr_agent/`
- HR Excel、CSV、压缩包、日志和缓存。

## Server Layout

推荐服务器目录：

```text
/opt/deer-flow
/opt/hr-mcp-suite
  services/text2cypher
  services/graphrag-mcp
  data/byog_graphrag
/data/hr/source
/data/hr/logs/text2cypher
```

把 HR Excel 和导入脚本放在：

```text
/data/hr/source/基本信息_filled_new.xlsx
/data/hr/source/import_compressed.py
```

## DeerFlow Environment

在 `/opt/deer-flow/deployment/hr-boss/.env` 中配置：

```dotenv
TEXT2CYPHER_REPO=/opt/hr-mcp-suite/services/text2cypher
GRAPHRAG_MCP_REPO=/opt/hr-mcp-suite/services/graphrag-mcp
BYOG_GRAPHRAG_ROOT=/opt/hr-mcp-suite/data/byog_graphrag
HR_KG_SOURCE_DIR=/data/hr/source
HR_TEXT2CYPHER_LOG_DIR=/data/hr/logs/text2cypher
```

其他密钥、Neo4j、MySQL、DeerFlow 路径继续按 `/opt/deer-flow/deployment/hr-boss/.env.example` 填写。

## First Setup

在服务器上克隆两个仓库：

```bash
cd /opt
git clone <your-deer-flow-repo> deer-flow
git clone <your-hr-mcp-suite-repo> hr-mcp-suite
```

创建 MCP 服务运行用的 Linux `.venv`：

```bash
cd /opt/hr-mcp-suite
scripts/bootstrap-venvs.sh
```

首次部署或 Excel 更新后，重建 MySQL、Neo4j 和 GraphRAG 数据：

```bash
cd /opt/deer-flow
docker compose --env-file deployment/hr-boss/.env -p hr-boss \
  -f docker/docker-compose.yaml \
  -f docker/docker-compose.hr-boss.yaml \
  --profile rebuild run --build --rm hr-data-builder
```

启动运行时服务，包括两个 HTTP MCP 服务：

```bash
docker compose --env-file deployment/hr-boss/.env -p hr-boss \
  -f docker/docker-compose.yaml \
  -f docker/docker-compose.hr-boss.yaml \
  up -d --build nginx frontend gateway text2cypher-mcp hr-graphrag-mcp neo4j mysql
```

Gateway 会通过 Docker 内部地址访问：

```text
http://text2cypher-mcp:8000/mcp
http://hr-graphrag-mcp:8000/mcp
```

## Updating Services

更新本仓库后，只重启 MCP 和 Gateway：

```bash
cd /opt/hr-mcp-suite
scripts/update-runtime.sh
```

如果只想手动执行：

```bash
cd /opt/hr-mcp-suite
git pull --ff-only
scripts/bootstrap-venvs.sh

cd /opt/deer-flow
docker compose --env-file deployment/hr-boss/.env -p hr-boss \
  -f docker/docker-compose.yaml \
  -f docker/docker-compose.hr-boss.yaml \
  up -d --build text2cypher-mcp hr-graphrag-mcp

docker compose --env-file deployment/hr-boss/.env -p hr-boss \
  -f docker/docker-compose.yaml \
  -f docker/docker-compose.hr-boss.yaml \
  restart gateway
```

## Logs

```bash
cd /opt/deer-flow
docker compose --env-file deployment/hr-boss/.env -p hr-boss \
  -f docker/docker-compose.yaml \
  -f docker/docker-compose.hr-boss.yaml \
  logs -f --tail=100 text2cypher-mcp hr-graphrag-mcp gateway
```

## Local Windows Notes

本地调试时，两个服务目录中保留了 PowerShell 启动脚本：

```powershell
D:\study\my-mcp\hr-mcp-suite\services\text2cypher\start-http-mcp.ps1
D:\study\my-mcp\hr-mcp-suite\services\graphrag-mcp\start-http-mcp.ps1
```

生产服务器推荐使用 Docker Compose 启动，不建议手动长期运行这两个脚本。
