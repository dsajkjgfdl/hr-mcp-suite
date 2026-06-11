param(
    [string]$MySqlHost,
    [Nullable[int]]$MySqlPort,
    [string]$MySqlUser,
    [string]$MySqlDatabase,
    [string]$MySqlPassword,
    [string]$MySqlPasswordEnv,
    [string]$Neo4jUri,
    [string]$Neo4jUser,
    [string]$Neo4jPassword,
    [string]$Neo4jPasswordEnv,
    [string]$Neo4jDatabase,
    [string]$RunId,
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$python = "D:\study\my-mcp\graphrag-mcp\.venv\Scripts\python.exe"

$arguments = @(
    "-m", "byog_graphrag.cli",
    "strict-sync-all",
    "--root", $root
)

if ($MySqlHost) {
    $arguments += @("--mysql-host", $MySqlHost)
}
if ($null -ne $MySqlPort) {
    $arguments += @("--mysql-port", $MySqlPort)
}
if ($MySqlUser) {
    $arguments += @("--mysql-user", $MySqlUser)
}
if ($MySqlDatabase) {
    $arguments += @("--mysql-database", $MySqlDatabase)
}
if ($MySqlPassword) {
    $arguments += @("--mysql-password", $MySqlPassword)
}
if ($MySqlPasswordEnv) {
    $arguments += @("--mysql-password-env", $MySqlPasswordEnv)
}
if ($Neo4jUri) {
    $arguments += @("--neo4j-uri", $Neo4jUri)
}
if ($Neo4jUser) {
    $arguments += @("--neo4j-user", $Neo4jUser)
}
if ($Neo4jPassword) {
    $arguments += @("--neo4j-password", $Neo4jPassword)
}
if ($Neo4jPasswordEnv) {
    $arguments += @("--neo4j-password-env", $Neo4jPasswordEnv)
}
if ($Neo4jDatabase) {
    $arguments += @("--neo4j-database", $Neo4jDatabase)
}
if ($RunId) {
    $arguments += @("--run-id", $RunId)
}
if ($DryRun) {
    $arguments += "--dry-run"
}

Write-Host "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] strict-sync-all start"
Write-Host "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] root=$root"

& $python @arguments

Write-Host "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] strict-sync-all complete"
