#!/usr/bin/env sh
# Starts the blacklister UI (python -m blacklister). Extra arguments are passed on, e.g. --port 9000 --no-browser
cd "$(dirname "$0")" || exit 1
if [ -x .venv/bin/python ]; then
    PY=.venv/bin/python
elif [ -x .venv/Scripts/python.exe ]; then  # Git Bash on Windows
    PY=.venv/Scripts/python.exe
else
    PY=$(command -v python3 || command -v python) || { echo "Python not found" >&2; exit 1; }
fi
exec "$PY" -m blacklister "$@"
