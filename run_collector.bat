@echo off
rem Starts the collector UI (python -m collector). Extra arguments are passed on, e.g. --port 9000 --no-browser
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m collector %*
) else (
    python -m collector %*
)
rem When started by double-click, keep the window open so an error can be read.
if errorlevel 1 pause
