@echo off
rem Voice Clone - first-time setup on Windows 10/11.
rem Installs Python 3.11 and ffmpeg (winget) if missing, creates .venv, installs the
rem packages, downloads the voice model and puts a "Voice Clone" icon on the Desktop.
rem run_app.bat calls this by itself when something is missing.
setlocal
cd /d "%~dp0"
set "PATH=%PATH%;%LOCALAPPDATA%\Microsoft\WinGet\Links"
echo.
echo === Voice Clone setup (Windows) ===
echo.

rem --- ffmpeg ------------------------------------------------------------------
where ffmpeg >nul 2>nul
if errorlevel 1 (
    echo Installing ffmpeg...
    winget install -e --id Gyan.FFmpeg --accept-source-agreements --accept-package-agreements
)

rem --- Python 3.11 + .venv ----------------------------------------------------
if exist ".venv\Scripts\python.exe" goto :packages
set "PY="
py -3.11 --version >nul 2>nul && set "PY=py -3.11"
if not defined PY if exist "%LOCALAPPDATA%\Programs\Python\Python311\python.exe" set "PY="%LOCALAPPDATA%\Programs\Python\Python311\python.exe""
if not defined PY (
    echo Installing Python 3.11...
    winget install -e --id Python.Python.3.11 --accept-source-agreements --accept-package-agreements
    if exist "%LOCALAPPDATA%\Programs\Python\Python311\python.exe" set "PY="%LOCALAPPDATA%\Programs\Python\Python311\python.exe""
)
if not defined PY (
    echo Python 3.11 was not found. Install it from python.org, then run this again.
    goto :fail
)
echo Creating the Python environment ^(.venv^)...
%PY% -m venv .venv || goto :fail

:packages
fc /b requirements.txt ".venv\requirements.installed" >nul 2>nul
if not errorlevel 1 goto :models
echo Installing Python packages. First time: about 10-20 minutes...
".venv\Scripts\python.exe" -m pip install --upgrade pip || goto :fail
where nvidia-smi >nul 2>nul
if errorlevel 1 (
    set "TORCH_INDEX=https://download.pytorch.org/whl/cpu"
) else (
    set "TORCH_INDEX=https://download.pytorch.org/whl/cu124"
)
".venv\Scripts\python.exe" -m pip install torch==2.6.0 torchaudio==2.6.0 --index-url %TORCH_INDEX% || goto :fail
".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto :fail
copy /y requirements.txt ".venv\requirements.installed" >nul

:models
if not exist "data" mkdir data
if not exist "models\huggingface\hub\models--ResembleAI--chatterbox" (
    echo Downloading the voice model ^(about 3 GB, first run only^)...
    ".venv\Scripts\python.exe" scripts\download_models.py || goto :fail
)
if exist "models\banglabox\checkpoint\NEW_VOCAB_SIZE.txt" goto :shortcut
if exist "data\.bangla-asked" goto :shortcut
type nul > "data\.bangla-asked"
choice /c YN /m "Download the Bangla voice model too (about 3.3 GB)"
if errorlevel 2 goto :shortcut
".venv\Scripts\python.exe" scripts\download_models.py --bangla-only

:shortcut
powershell -NoProfile -ExecutionPolicy Bypass -File "scripts\windows\create_shortcut.ps1"
echo.
echo Setup finished.
endlocal
exit /b 0

:fail
echo.
echo Setup did not finish. Scroll up for the reason, then run this file again.
pause
endlocal
exit /b 1
