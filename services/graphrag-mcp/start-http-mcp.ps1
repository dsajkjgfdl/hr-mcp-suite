param(
    [string]$DeerFlowRepo = "D:\python_project\deer-flow",
    [string]$DataRoot = "D:\study\my-mcp\graphrag-data\byog_graphrag",
    [string]$HostAddress = "127.0.0.1",
    [int]$Port = 8102
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Import-DotEnv {
    param([string]$Path)

    if (-not (Test-Path -LiteralPath $Path)) {
        return
    }

    foreach ($line in Get-Content -LiteralPath $Path) {
        if ($line -notmatch '^\s*([A-Za-z_][A-Za-z0-9_]*)=(.*)$') {
            continue
        }

        $name = $matches[1]
        if ([Environment]::GetEnvironmentVariable($name, "Process")) {
            continue
        }

        $value = $matches[2].Trim()
        if (($value.StartsWith('"') -and $value.EndsWith('"')) -or
            ($value.StartsWith("'") -and $value.EndsWith("'"))) {
            $value = $value.Substring(1, $value.Length - 2)
        }
        [Environment]::SetEnvironmentVariable($name, $value, "Process")
    }
}

$repoRoot = $PSScriptRoot
$python = Join-Path $repoRoot ".venv\Scripts\python.exe"
$launcher = Join-Path $DeerFlowRepo "scripts\run_graphrag_mcp.py"

Import-DotEnv (Join-Path $DeerFlowRepo ".env")

if (-not (Test-Path -LiteralPath $python)) {
    throw "GraphRAG MCP virtualenv Python not found: $python"
}
if (-not (Test-Path -LiteralPath $launcher)) {
    throw "DeerFlow GraphRAG launcher not found: $launcher"
}
if (-not (Test-Path -LiteralPath $DataRoot)) {
    throw "GraphRAG data root not found: $DataRoot"
}

if (-not $env:ALIBABA_API_KEY -and $env:DASHSCOPE_API_KEY) {
    $env:ALIBABA_API_KEY = $env:DASHSCOPE_API_KEY
}
if (-not $env:ALIBABA_API_KEY) {
    throw "Required environment variable is missing: ALIBABA_API_KEY or DASHSCOPE_API_KEY"
}

$env:MCP_TRANSPORT = "streamable-http"
$env:MCP_HOST = $HostAddress
$env:MCP_PORT = [string]$Port
$env:MCP_LOG_LEVEL = "info"
$env:GRAPHRAG_MCP_REPO = $repoRoot
$env:GRAPHRAG_DATA_ROOT = $DataRoot

Write-Host "Starting GraphRAG MCP at http://${HostAddress}:${Port}/mcp"
& $python $launcher
exit $LASTEXITCODE
