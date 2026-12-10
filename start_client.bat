@echo off
setlocal
cd /d "%~dp0"

set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"

echo Starting Sci Agent research console at http://127.0.0.1:8765
start "" "%PY%" -m sci_agent web --runs-dir runs --port 8765

timeout /t 2 /nobreak >nul
start "" http://127.0.0.1:8765
endlocal