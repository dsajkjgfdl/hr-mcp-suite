param(
    [string]$SuiteDir = $PSScriptRoot + "\..",
    [string]$DeerFlowDir = "D:\python_project\deer-flow",
    [string]$ComposeProjectName = "hr-boss"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$SuiteDir = (Resolve-Path -LiteralPath $SuiteDir).Path
$DeerFlowDir = (Resolve-Path -LiteralPath $DeerFlowDir).Path

Push-Location $SuiteDir
try {
    git pull --ff-only
    & (Join-Path $SuiteDir "scripts\bootstrap-venvs.ps1") -SuiteDir $SuiteDir
}
finally {
    Pop-Location
}

Push-Location $DeerFlowDir
try {
    docker compose --env-file deployment/hr-boss/.env -p $ComposeProjectName `
        -f docker/docker-compose.yaml `
        -f docker/docker-compose.hr-boss.yaml `
        up -d --build text2cypher-mcp hr-graphrag-mcp

    docker compose --env-file deployment/hr-boss/.env -p $ComposeProjectName `
        -f docker/docker-compose.yaml `
        -f docker/docker-compose.hr-boss.yaml `
        restart gateway

    docker compose --env-file deployment/hr-boss/.env -p $ComposeProjectName `
        -f docker/docker-compose.yaml `
        -f docker/docker-compose.hr-boss.yaml `
        ps text2cypher-mcp hr-graphrag-mcp gateway
}
finally {
    Pop-Location
}
