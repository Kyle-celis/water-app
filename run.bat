@echo off
rem Start the app locally on Windows without Docker.
rem It serves the frontend and the API on http://localhost:5000
setlocal
cd /d "%~dp0"

set "PY=python"
where py >nul 2>nul
if %errorlevel%==0 set "PY=py"

%PY% --version >nul 2>nul
if errorlevel 1 (
    echo Python 3 was not found. Install it from https://www.python.org/downloads/
    exit /b 1
)

if not exist ".venv" (
    echo Creating virtual environment...
    %PY% -m venv .venv
)

call ".venv\Scripts\activate.bat"
python -m pip install --quiet -r backend\requirements.txt

rem Local run uses plain http, so Secure cookies must be off.
set "ENVIRONMENT=development"
python backend\app.py
