#!/usr/bin/env bash
# Installs a power from this repo into Kiro CLI, plus its optional custom agent.
# Usage (from a clone of the repo):   ./install.sh [power-name] [--no-agent]
set -euo pipefail

POWER="video-editor"
NO_AGENT=0
for arg in "$@"; do
  case "$arg" in
    --no-agent) NO_AGENT=1 ;;
    *) POWER="$arg" ;;
  esac
done

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC="$REPO/$POWER"

[ -f "$SRC/plugin.json" ] || { echo "No power named '$POWER' in $REPO" >&2; exit 1; }
command -v kiro-cli >/dev/null || { echo "kiro-cli not found. Install Kiro CLI first: https://kiro.dev/docs/cli/" >&2; exit 1; }

echo "Installing power '$POWER'..."
kiro-cli powers install "$SRC"

if [ "$NO_AGENT" -eq 0 ] && [ -f "$REPO/agents/$POWER.json" ]; then
  mkdir -p "$HOME/.kiro/agents"
  DEST="$HOME/.kiro/agents/$POWER.json"
  if [ -e "$DEST" ]; then
    echo "Agent file already exists, leaving it alone: $DEST"
  else
    cp "$REPO/agents/$POWER.json" "$DEST"
    echo "Installed agent: $DEST"
  fi
fi

SCRIPT="$(find "$SRC/skills" -path "*/scripts/*.py" | head -n 1)"
if [ -n "$SCRIPT" ]; then
  PY="$(command -v python3 || command -v python)"
  "$PY" "$SCRIPT" config init >/dev/null
  "$PY" "$SCRIPT" doctor
fi

echo
echo "Done. Start it with:  kiro-cli chat --agent $POWER"
echo "Or mention one of the power's keywords (see $POWER/plugin.json) in any Kiro chat."
