#!/bin/sh
# Starts the whole app on this computer at http://localhost:3000. Ctrl+C stops it.
set -e
cd "$(dirname "$0")"
[ -f .env ] || { echo "No .env file. Copy .env.example to .env and add your API key."; exit 1; }
[ -d .venv ] || python3 -m venv .venv
. .venv/bin/activate
pip install -q -r requirements.txt
python -c "from agent import official; official.meaning_model()" # downloads 123 MB the first time
(cd web && npm install --no-fund --no-audit && npm run build)

# Adds a "Use on this computer" sign-in. With it set, the web server accepts connections from this computer only.
LOCAL_LOGIN=1
SESSION_SECRET=$(openssl rand -hex 32)
export LOCAL_LOGIN SESSION_SECRET
exec ./start.sh
