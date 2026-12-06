#!/usr/bin/env bash
# Optional: start Rudra Gallery AI automatically at login (per-user LaunchAgent, no root needed).
#   scripts/install_launchagent.sh          install + load
#   scripts/install_launchagent.sh remove   unload + delete
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
LABEL="ai.rudragallery.server"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
DATA_DIR="${RG_DATA_DIR:-$HOME/Library/Application Support/RudraGalleryAI}"
if [[ "${1:-}" == "remove" ]]; then
  launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null || true
  rm -f "$PLIST"; echo "LaunchAgent removed."; exit 0
fi
mkdir -p "$HOME/Library/LaunchAgents" "$DATA_DIR/logs"
cat > "$PLIST" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array>
    <string>/usr/bin/caffeinate</string><string>-i</string>
    <string>$ROOT/.venv/bin/python</string><string>-m</string><string>rudra_gallery.main</string>
  </array>
  <key>WorkingDirectory</key><string>$ROOT</string>
  <key>EnvironmentVariables</key><dict><key>PYTHONPATH</key><string>$ROOT/backend</string></dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>
  <key>ThrottleInterval</key><integer>15</integer>
  <key>StandardOutPath</key><string>$DATA_DIR/logs/launchd.out.log</string>
  <key>StandardErrorPath</key><string>$DATA_DIR/logs/launchd.err.log</string>
</dict></plist>
PL
launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "LaunchAgent installed: $PLIST (do not also use ./start.sh)"
