@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo Creating Python virtual environment...
  py -3 -m venv .venv
  if errorlevel 1 python -m venv .venv
)

call ".venv\Scripts\activate.bat"
python -m pip install -q -r requirements.txt flask
set DATAHUNTER_HTTP_PROFILE=local
set DATAHUNTER_LLM_PROVIDER=lmstudio
if "%DATAHUNTER_LLM_BASE_URL%"=="" set DATAHUNTER_LLM_BASE_URL=http://localhost:1234/v1
if "%DATAHUNTER_LLM_MODEL%"=="" set DATAHUNTER_LLM_MODEL=gemma-4-12b-it-uncensored-heretic
if "%DATAHUNTER_HARNESS_PORT%"=="" set DATAHUNTER_HARNESS_PORT=8787

echo.
echo Data Hunter Harness
echo This PC:   http://127.0.0.1:%DATAHUNTER_HARNESS_PORT%
echo Phone:     use this PC's Wi-Fi IP, port %DATAHUNTER_HARNESS_PORT%
echo LM Studio: start the local server on port 1234 and load %DATAHUNTER_LLM_MODEL%
echo Groq fallback is optional: set GROQ_API_KEY
echo.
python -m harness --host 0.0.0.0 --port %DATAHUNTER_HARNESS_PORT%
