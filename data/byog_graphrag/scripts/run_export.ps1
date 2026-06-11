$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
& 'D:\study\my-mcp\graphrag-mcp\.venv\Scripts\python.exe' -m byog_graphrag.cli export --root $root
