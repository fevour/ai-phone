# Launch the assistant using .venv when it exists.
#   .\run.ps1
#   .\run.ps1 --check
#   .\run.ps1 --once
param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$Passthrough
)

$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

$venvPython = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
$python = if (Test-Path $venvPython) { $venvPython } else { "python" }

& $python "main.py" @Passthrough
exit $LASTEXITCODE
