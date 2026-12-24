@echo off
rem Starts the blacklister UI (python -m blacklister). Extra arguments are passed on, e.g. --port 9000 --no-browser
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m blacklister %*
) else (
    python -m blacklister %*
)
rem When started by double-click, keep the window open so an error can be read.
if errorlevel 1 pause
