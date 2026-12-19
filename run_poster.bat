@echo off
rem Starts the poster UI (python -m poster). Extra arguments are passed on, e.g. --no-browser
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m poster %*
) else (
    python -m poster %*
)
rem When started by double-click, keep the window open so an error can be read.
if errorlevel 1 pause
