@echo off
title Jarvis
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
    echo Jarvis is not installed yet. Run setup.bat first.
    pause
    exit /b 1
)
.venv\Scripts\python.exe main.py %*
if errorlevel 1 pause
