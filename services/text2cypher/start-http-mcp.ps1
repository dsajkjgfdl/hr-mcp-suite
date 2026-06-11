param(
    [string]$DeerFlowRepo = "D:\python_project\deer-flow",
    [string]$HostAddress = "127.0.0.1",
    [int]$Port = 8101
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

function Require-EnvironmentVariable {
    param([string]$Name)

    if (-not [Environment]::GetEnvironmentVariable($Name, "Process")) {
        throw "Required environment variable is missing: $Name"
    }
}

$repoRoot = $PSScriptRoot
$python = Join-Path $repoRoot ".venv\Scripts\python.exe"
$launcher = Join-Path $DeerFlowRepo "scripts\run_text2cypher_mcp.py"
$profile = Join-Path $DeerFlowRepo "backend\.deer-flow\agents\hr-boss-agent\text2cypher-profile.md"

Import-DotEnv (Join-Path $DeerFlowRepo ".env")

if (-not (Test-Path -LiteralPath $python)) {
    throw "Text2Cypher virtualenv Python not found: $python"
}
if (-not (Test-Path -LiteralPath $launcher)) {
    throw "DeerFlow Text2Cypher launcher not found: $launcher"
}
if (-not (Test-Path -LiteralPath $profile)) {
    throw "Text2Cypher profile not found: $profile"
}

$env:MCP_TRANSPORT = "streamable-http"
$env:MCP_HOST = $HostAddress
$env:MCP_PORT = [string]$Port
$env:MCP_LOG_LEVEL = "info"
$env:TEXT2CYPHER_REPO = $repoRoot
$env:TEXT2CYPHER_PROFILE_PATH = $profile
$env:TEXT2CYPHER_EMPLOYEE_QUERY_ENABLED = "true"

if (-not $env:TEXT2CYPHER_NEO4J_URI) { $env:TEXT2CYPHER_NEO4J_URI = "bolt://127.0.0.1:7687" }
if (-not $env:TEXT2CYPHER_NEO4J_USERNAME) { $env:TEXT2CYPHER_NEO4J_USERNAME = "neo4j" }
if (-not $env:TEXT2CYPHER_NEO4J_DATABASE) { $env:TEXT2CYPHER_NEO4J_DATABASE = "neo4j" }
if (-not $env:TEXT2CYPHER_OPENAI_API_KEY -and $env:DASHSCOPE_API_KEY) {
    $env:TEXT2CYPHER_OPENAI_API_KEY = $env:DASHSCOPE_API_KEY
}
if (-not $env:TEXT2CYPHER_OPENAI_BASE_URL) { $env:TEXT2CYPHER_OPENAI_BASE_URL = "https://api.deepseek.com" }
if (-not $env:TEXT2CYPHER_OPENAI_MODEL) { $env:TEXT2CYPHER_OPENAI_MODEL = "deepseek-v4-pro" }

Require-EnvironmentVariable "TEXT2CYPHER_NEO4J_PASSWORD"
Require-EnvironmentVariable "TEXT2CYPHER_OPENAI_API_KEY"

Write-Host "Starting Text2Cypher MCP at http://${HostAddress}:${Port}/mcp"
& $python $launcher
exit $LASTEXITCODE
