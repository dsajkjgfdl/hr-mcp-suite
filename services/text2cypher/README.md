# text2cypher

Local MCP-powered Text2Cypher service for Neo4j and Deer Flow.

## Setup

```powershell
python -m pip install -e .[dev]
```

## Environment

Copy `.env.example` and set:

- `TEXT2CYPHER_NEO4J_URI`
- `TEXT2CYPHER_NEO4J_USERNAME`
- `TEXT2CYPHER_NEO4J_PASSWORD`
- `TEXT2CYPHER_NEO4J_DATABASE`
- `TEXT2CYPHER_NEO4J_TIMEOUT_SECONDS`
- `TEXT2CYPHER_OPENAI_API_KEY`
- `TEXT2CYPHER_OPENAI_BASE_URL`
- `TEXT2CYPHER_OPENAI_MODEL`
- `TEXT2CYPHER_OPENAI_TEMPERATURE`
- `TEXT2CYPHER_OPENAI_MAX_TOKENS`
- `TEXT2CYPHER_OPENAI_THINKING_ENABLED` (default: `false`; disables DeepSeek thinking mode)
- `TEXT2CYPHER_OPENAI_TIMEOUT_SECONDS` (default: `18`)
- `TEXT2CYPHER_OPENAI_MAX_RETRIES` (default: `0`)
- `TEXT2CYPHER_ANSWER_TIMEOUT_SECONDS` (default: `30`)

## Live Smoke Tests

Set `TEXT2CYPHER_RUN_LIVE_SMOKE_TESTS=1` to opt in to the live integration smoke tests.

## Run MCP Server

```powershell
python scripts/run_text2cypher_mcp.py
```

## Run Tests

```powershell
python -m pytest tests/unit -v
python -m pytest tests/integration -v
```
