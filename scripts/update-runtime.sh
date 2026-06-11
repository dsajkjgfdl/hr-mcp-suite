#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SUITE_DIR="${HR_MCP_SUITE_DIR:-$(cd "$SCRIPT_DIR/.." && pwd)}"
DEER_FLOW_DIR="${DEER_FLOW_DIR:-/opt/deer-flow}"
COMPOSE_PROJECT_NAME="${COMPOSE_PROJECT_NAME:-hr-boss}"

cd "$SUITE_DIR"
git pull --ff-only
"$SUITE_DIR/scripts/bootstrap-venvs.sh"

cd "$DEER_FLOW_DIR"
docker compose --env-file deployment/hr-boss/.env -p "$COMPOSE_PROJECT_NAME" \
  -f docker/docker-compose.yaml \
  -f docker/docker-compose.hr-boss.yaml \
  up -d --build text2cypher-mcp hr-graphrag-mcp

docker compose --env-file deployment/hr-boss/.env -p "$COMPOSE_PROJECT_NAME" \
  -f docker/docker-compose.yaml \
  -f docker/docker-compose.hr-boss.yaml \
  restart gateway

docker compose --env-file deployment/hr-boss/.env -p "$COMPOSE_PROJECT_NAME" \
  -f docker/docker-compose.yaml \
  -f docker/docker-compose.hr-boss.yaml \
  ps text2cypher-mcp hr-graphrag-mcp gateway
