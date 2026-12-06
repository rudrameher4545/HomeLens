#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
[[ -f .env ]] && set -a && source .env && set +a
DATA_DIR="${RG_DATA_DIR:-$HOME/Library/Application Support/RudraGalleryAI}"
PIDFILE="$DATA_DIR/server.pid"
if [[ -f "$PIDFILE" ]] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
  PID=$(cat "$PIDFILE"); kill "$PID"
  for _ in $(seq 1 40); do kill -0 "$PID" 2>/dev/null || break; sleep 0.25; done
  kill -0 "$PID" 2>/dev/null && kill -9 "$PID"
  echo "Stopped (pid $PID)."
else
  echo "Not running."
fi
rm -f "$PIDFILE"
