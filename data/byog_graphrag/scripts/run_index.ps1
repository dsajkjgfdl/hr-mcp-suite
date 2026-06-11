$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
& 'D:\study\my-mcp\graphrag-mcp\.venv\Scripts\python.exe' -m byog_graphrag.graphrag_cli index --root $root --skip-validation
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& 'D:\study\my-mcp\graphrag-mcp\.venv\Scripts\python.exe' -m byog_graphrag.cli mirror-csv --root $root --tables communities community_reports
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
