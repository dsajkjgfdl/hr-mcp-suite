param(
    [string]$SuiteDir = $PSScriptRoot + "\..",
    [string]$PythonImage = "python:3.12-slim-bookworm"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$SuiteDir = (Resolve-Path -LiteralPath $SuiteDir).Path

function Build-Venv {
    param([string]$ServiceDir)

    $serviceName = Split-Path -Leaf $ServiceDir
    $pyproject = Join-Path $ServiceDir "pyproject.toml"
    if (-not (Test-Path -LiteralPath $pyproject)) {
        throw "Missing pyproject.toml for ${serviceName}: ${ServiceDir}"
    }

    Write-Host "Building .venv for ${serviceName} with ${PythonImage}"
    docker run --rm `
        -v "${ServiceDir}:/work" `
        -w /work `
        $PythonImage `
        sh -lc "rm -rf .venv && python -m venv --copies .venv && . .venv/bin/activate && python -m pip install -U pip && python -m pip install -e ."
}

Build-Venv (Join-Path $SuiteDir "services\text2cypher")
Build-Venv (Join-Path $SuiteDir "services\graphrag-mcp")

Write-Host "MCP service virtual environments are ready."
