#!/bin/bash
#
# Install (or uninstall) the Strava Forme LaunchAgent for the current user.
#
# Usage:
#   scripts/install-service.sh             # install / reinstall and start
#   scripts/install-service.sh uninstall   # stop and remove the plist
#
set -euo pipefail

LABEL="com.jonathanguhring.stravaforme"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
PLIST_SRC="$PROJECT_DIR/launchd/$LABEL.plist"
AGENT_DIR="$HOME/Library/LaunchAgents"
PLIST_DEST="$AGENT_DIR/$LABEL.plist"
DOMAIN="gui/$(id -u)"

# macOS marks files created by some tools (including the editable strava_mcp
# install) hidden. The Python interpreter ignores hidden .pth files, which
# silently breaks `import strava_mcp`; clear the flag before anything starts.
chflags -R nohidden "$PROJECT_DIR/.venv" 2>/dev/null || true

if [[ "${1:-}" == "uninstall" ]]; then
  launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
  rm -f "$PLIST_DEST"
  echo "Service $LABEL removed."
  exit 0
fi

if [[ ! -x "$PROJECT_DIR/.venv/bin/python" ]]; then
  echo "error: $PROJECT_DIR/.venv/bin/python is missing." >&2
  echo "Create the venv and install dependencies first (see README.md)." >&2
  exit 1
fi

mkdir -p "$AGENT_DIR" "$HOME/Library/Logs"

# launchd does not expand ~ or environment variables: substitute real paths.
sed \
  -e "s|__PROJECT_DIR__|$PROJECT_DIR|g" \
  -e "s|__HOME__|$HOME|g" \
  "$PLIST_SRC" > "$PLIST_DEST"

# Restart cleanly if an older instance is already loaded.
launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
launchctl bootstrap "$DOMAIN" "$PLIST_DEST"
launchctl enable "$DOMAIN/$LABEL" 2>/dev/null || true

echo "Service $LABEL installed and started."
echo "Dashboard: http://127.0.0.1:8765/"
echo "Logs:      $HOME/Library/Logs/strava-forme.log"
