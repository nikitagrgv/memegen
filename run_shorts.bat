@echo off
rem Starts the shorts UI (python -m shorts). Extra arguments are passed on, e.g. --port 9000
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m shorts %*
) else (
    python -m shorts %*
)
rem When started by double-click, keep the window open so an error can be read.
if errorlevel 1 pause
