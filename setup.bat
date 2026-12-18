@echo off
title Jarvis setup
cd /d "%~dp0"
echo === Jarvis setup ===
echo.

set "PY="
py -3.12 -c "import sys" >nul 2>&1
if %errorlevel%==0 (set "PY=py -3.12" & goto found)
py -3.11 -c "import sys" >nul 2>&1
if %errorlevel%==0 (set "PY=py -3.11" & goto found)
py -3.13 -c "import sys" >nul 2>&1
if %errorlevel%==0 (set "PY=py -3.13" & goto found)
python -c "import sys; sys.exit(0 if (3,10) <= sys.version_info[:2] <= (3,13) else 1)" >nul 2>&1
if %errorlevel%==0 (set "PY=python" & goto found)
echo Python 3.10 - 3.13 was not found.
echo Install Python 3.12 from https://www.python.org/downloads/
echo and tick "Add python.exe to PATH" during install, then run setup.bat again.
pause
exit /b 1

:found
echo Using %PY%
if not exist .venv\Scripts\python.exe (
    %PY% -m venv .venv
    if errorlevel 1 ( echo Could not create the virtual environment. & pause & exit /b 1 )
)
set "VPY=.venv\Scripts\python.exe"
"%VPY%" -m pip install --upgrade pip
"%VPY%" -m pip install -r requirements.txt
if errorlevel 1 ( echo Installing packages failed - see the messages above. & pause & exit /b 1 )

echo.
echo Downloading speech models...
"%VPY%" main.py --setup
if errorlevel 1 ( echo Model download failed - see the messages above. & pause & exit /b 1 )

if not exist .env (
    copy .env.example .env >nul
    echo.
    echo Opening .env - paste your Anthropic API key there, then save and close Notepad.
    notepad .env
)

echo.
echo === Setup complete ===
echo Start Jarvis with run_jarvis.bat  (or chat_jarvis.bat to type instead of talk)
pause
