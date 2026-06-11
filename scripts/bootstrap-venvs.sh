#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SUITE_DIR="${HR_MCP_SUITE_DIR:-$(cd "$SCRIPT_DIR/.." && pwd)}"
PYTHON_IMAGE="${PYTHON_IMAGE:-python:3.12-slim-bookworm}"

build_venv() {
  local service_dir="$1"
  local service_name
  service_name="$(basename "$service_dir")"

  if [ ! -f "$service_dir/pyproject.toml" ]; then
    echo "Missing pyproject.toml for $service_name: $service_dir" >&2
    exit 1
  fi

  echo "Building .venv for $service_name with $PYTHON_IMAGE"
  docker run --rm \
    -v "$service_dir:/work" \
    -w /work \
    "$PYTHON_IMAGE" \
    sh -lc 'rm -rf .venv && python -m venv --copies .venv && . .venv/bin/activate && python -m pip install -U pip && python -m pip install -e .'
}

build_venv "$SUITE_DIR/services/text2cypher"
build_venv "$SUITE_DIR/services/graphrag-mcp"

echo "MCP service virtual environments are ready."
