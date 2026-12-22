@echo off
rem Voice Clone - start the API only (http://127.0.0.1:8070, docs at /docs)
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\activate.bat" (
    echo .venv not found. Create it first - see README.md ^(Setup^).
    pause
    exit /b 1
)
call ".venv\Scripts\activate.bat"
python -m app.main
if errorlevel 1 pause
endlocal
