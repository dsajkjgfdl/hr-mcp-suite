$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$delta = Join-Path $root "hr_agent\cache\profile_delta.json"
$python = "D:\study\my-mcp\graphrag-mcp\.venv\Scripts\python.exe"

Write-Host "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] strict-update start"
Write-Host "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] root=$root"
Write-Host "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] delta=$delta"

if (-not (Test-Path $delta)) {
    throw "Missing delta file: $delta"
}

& $python -m byog_graphrag.cli strict-update --root $root --delta-path $delta

Write-Host "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] strict-update complete"
