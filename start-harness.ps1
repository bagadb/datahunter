$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path ".\.venv\Scripts\python.exe")) {
  Write-Host "Creating Python virtual environment..."
  py -3 -m venv .venv
}

& .\.venv\Scripts\python.exe -m pip install -q -r requirements.txt flask
$env:DATAHUNTER_HTTP_PROFILE = "local"
$env:DATAHUNTER_LLM_PROVIDER = "lmstudio"
if (-not $env:DATAHUNTER_LLM_BASE_URL) { $env:DATAHUNTER_LLM_BASE_URL = "http://localhost:1234/v1" }
if (-not $env:DATAHUNTER_LLM_MODEL) { $env:DATAHUNTER_LLM_MODEL = "gemma-4-12b-it-uncensored-heretic" }
if (-not $env:DATAHUNTER_HARNESS_PORT) { $env:DATAHUNTER_HARNESS_PORT = "8787" }

Write-Host ""
Write-Host "Data Hunter Harness"
Write-Host "This PC:   http://127.0.0.1:$($env:DATAHUNTER_HARNESS_PORT)"
Write-Host "Phone:     open http://<this-pc-wifi-ip>:$($env:DATAHUNTER_HARNESS_PORT) on the same Wi-Fi"
Write-Host "LM Studio: start the local server on port 1234 and load $($env:DATAHUNTER_LLM_MODEL)"
Write-Host "Groq fallback is optional: set GROQ_API_KEY"
Write-Host ""
& .\.venv\Scripts\python.exe -m harness --host 0.0.0.0 --port $env:DATAHUNTER_HARNESS_PORT
