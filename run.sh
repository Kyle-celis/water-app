#!/usr/bin/env bash
# Start the app locally on Linux or macOS without Docker.
# It serves the frontend and the API on http://localhost:5000
set -e
cd "$(dirname "$0")"

if command -v python3 >/dev/null 2>&1; then
    PY=python3
elif command -v python >/dev/null 2>&1; then
    PY=python
else
    echo "Python 3 was not found. Install Python 3.10 or newer."
    exit 1
fi

if [ ! -d .venv ]; then
    echo "Creating virtual environment..."
    "$PY" -m venv .venv
fi

# shellcheck disable=SC1091
source .venv/bin/activate
python -m pip install --quiet -r backend/requirements.txt

# Local run uses plain http, so Secure cookies must be off.
export ENVIRONMENT=development
python backend/app.py
