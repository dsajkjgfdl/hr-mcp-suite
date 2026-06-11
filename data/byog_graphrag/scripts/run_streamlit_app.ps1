$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $PSScriptRoot
$canonicalDataRoot = 'D:\study\my-mcp\graphrag-data\byog_graphrag'
$localEntities = Join-Path $projectRoot 'output\entities.parquet'

if (Test-Path $localEntities) {
  $env:BYOG_GRAPHRAG_ROOT = $projectRoot
} else {
  $env:BYOG_GRAPHRAG_ROOT = $canonicalDataRoot
}

& 'D:\study\my-mcp\graphrag-mcp\.venv\Scripts\streamlit.exe' run (Join-Path $projectRoot 'streamlit_app.py')
