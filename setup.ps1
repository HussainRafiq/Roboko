# One-click setup for Windows:  powershell -ExecutionPolicy Bypass -File setup.ps1
# Creates a virtualenv, installs TestPilot, creates .env, then starts the dashboard.
param([switch]$NoStart)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$py = Get-Command py -ErrorAction SilentlyContinue
if (-not $py) { $py = Get-Command python -ErrorAction SilentlyContinue }
if (-not $py) { throw "Python 3.10+ not found. Install it from https://python.org and re-run." }

if (-not (Test-Path .venv)) { & $py.Source -m venv .venv }
& .\.venv\Scripts\python.exe -m pip install --quiet --upgrade pip
& .\.venv\Scripts\python.exe -m pip install --quiet -e ".[dev]"
if (-not (Test-Path .env)) { Copy-Item .env.example .env; Write-Host "Created .env - add your LLM API key there." }

Write-Host "`nSetup complete. Chrome must be installed (Selenium downloads the driver automatically)."
if (-not $NoStart) { & .\.venv\Scripts\testpilot.exe serve }
