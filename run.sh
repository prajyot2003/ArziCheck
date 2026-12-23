#!/bin/sh
# Starts the whole app at http://localhost:3000. Ctrl+C stops it.
set -e
cd "$(dirname "$0")"
[ -f .env ] || { echo "No .env file. Copy .env.example to .env and add your API key."; exit 1; }
[ -d .venv ] || python3 -m venv .venv
. .venv/bin/activate
pip install -q -r requirements.txt
(cd web && npm install --no-fund --no-audit && npm run build)

# A new secret each run, shared only by the two servers started here.
SERVICE_TOKEN=$(openssl rand -hex 16)
export SERVICE_TOKEN

python -m uvicorn agent.service:app --host 127.0.0.1 --port 8000 &
trap 'kill $! 2>/dev/null' EXIT
trap 'exit 130' INT TERM
node web/server.js
