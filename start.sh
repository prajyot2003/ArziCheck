#!/bin/sh
# Starts the Python agent and the web server together. run.sh uses it on this computer, and the Dockerfile uses it online.
# If one of the two stops, this stops the other as well, so the host can start the app afresh.
cd "$(dirname "$0")" || exit 1

# Only these two servers share this secret, and it is new at each start.
SERVICE_TOKEN=$(python -c 'import secrets; print(secrets.token_hex(16))')
export SERVICE_TOKEN

python -m uvicorn agent.service:app --host 127.0.0.1 --port 8000 --no-access-log &
agent=$!
node web/server.js &
web=$!
trap 'kill $agent $web 2>/dev/null' EXIT
trap 'exit 130' INT TERM
while kill -0 $agent 2>/dev/null && kill -0 $web 2>/dev/null; do sleep 1; done
exit 1
