@echo off
rem Voice Clone (Windows) - set up on the first run, build the UI if needed,
rem start the app and open the browser. Keep the window open while you use the app.
setlocal
cd /d "%~dp0"
title Voice Clone
set "PATH=%PATH%;%LOCALAPPDATA%\Microsoft\WinGet\Links"
if not exist ".venv\Scripts\python.exe" goto :setup
fc /b requirements.txt ".venv\requirements.installed" >nul 2>nul
if errorlevel 1 goto :setup
goto :ui

:setup
call setup_windows.bat
if errorlevel 1 exit /b 1

:ui
if not exist "frontend\dist\index.html" (
    echo Building the user interface ^(first run only^)...
    pushd frontend
    if not exist "node_modules" call npm install
    call npm run build
    popd
    if not exist "frontend\dist\index.html" (
        echo The UI build failed. Check that Node.js is installed.
        pause
        exit /b 1
    )
)
call ".venv\Scripts\activate.bat"
rem open the browser a few seconds after the server starts
start "" /b cmd /c "timeout /t 4 /nobreak >nul & start "" http://127.0.0.1:8070"
python -m app.main
if errorlevel 1 pause
endlocal
