#!/usr/bin/env bash
# Start Rudra Gallery AI in the background. Keeps the Mac from idle-sleeping (display may still sleep)
# only while the server runs.  Usage: ./start.sh [--foreground]
set -euo pipefail
cd "$(dirname "$0")"
[[ -f .env ]] && set -a && source .env && set +a
DATA_DIR="${RG_DATA_DIR:-$HOME/Library/Application Support/RudraGalleryAI}"
mkdir -p "$DATA_DIR/logs"; chmod 700 "$DATA_DIR"
PIDFILE="$DATA_DIR/server.pid"
if [[ -f "$PIDFILE" ]] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
  echo "Already running (pid $(cat "$PIDFILE")). Use ./restart.sh"; exit 0
fi
[[ -d frontend/dist ]] || { echo "Frontend not built - run ./install.sh"; exit 1; }
export PYTHONPATH=backend
if [[ "${1:-}" == "--foreground" ]]; then
  exec caffeinate -i .venv/bin/python -m rudra_gallery.main
fi
LOG="$DATA_DIR/logs/stdout.log"; touch "$LOG"; OFFSET=$(wc -c < "$LOG" | tr -d " ")
nohup .venv/bin/python -m rudra_gallery.main >> "$LOG" 2>&1 &
PID=$!
echo $PID > "$PIDFILE"
# -i: prevent idle system sleep, -w: only while the server process lives. Display can still sleep.
if [[ "${RG_KEEP_AWAKE:-1}" == "1" ]]; then nohup caffeinate -i -w $PID >/dev/null 2>&1 & fi
for _ in $(seq 1 40); do
  sleep 0.25
  if tail -c +$((OFFSET+1)) "$LOG" | grep -q "^====.*" && tail -c +$((OFFSET+1)) "$LOG" | grep -q "Folders:"; then break; fi
done
sleep 0.5
kill -0 $PID 2>/dev/null || { echo "Server failed to start:"; tail -c +$((OFFSET+1)) "$LOG" | tail -20; rm -f "$PIDFILE"; exit 1; }
# print the banner (URLs, QR code, folders, model status) from this start
tail -c +$((OFFSET+1)) "$LOG" | head -80
echo "pid $PID - logs: $DATA_DIR/logs/"
