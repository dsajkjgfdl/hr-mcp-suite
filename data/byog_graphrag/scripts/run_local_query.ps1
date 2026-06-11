param(
  [Parameter(Mandatory = $true)]
  [string]$Query
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
& 'D:\study\my-mcp\graphrag-mcp\.venv\Scripts\graphrag.exe' query --root $root --method local --response-type 'Multiple Paragraphs' $Query
