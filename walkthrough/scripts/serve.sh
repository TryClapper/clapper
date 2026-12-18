#!/bin/sh
# Starts the walkthrough tool server for Claude Code (the plugin's .mcp.json). Installs what it needs on first
# use, into its own environment: uv (if missing, it says how), Python packages and Playwright's Chromium
# (~300 MB). The voice is the computer's own; CLAPPER_WALKTHROUGH_VOICE=kokoro adds the optional Kokoro voice
# (~1 GB; its packages bring a GPL espeak-ng helper that is never called).
# Messages go to stderr (stdout is the tool server's).
set -e
# the walkthrough app (its pyproject) is this script's folder's parent, wherever the plugin is installed
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
if ! command -v uv >/dev/null 2>&1; then
  echo "clapper-walkthrough needs uv: https://docs.astral.sh/uv/getting-started/installation/" >&2
  exit 1
fi
HOME_DIR="${CLAPPER_WALKTHROUGH_HOME:-$HOME/.clapper-walkthrough}"
VOICE="${CLAPPER_WALKTHROUGH_VOICE:-}"
EXTRA=""
# Kokoro, when chosen here or on this machine (settings.json), stays installed
if [ "$VOICE" = "kokoro" ] || grep -q '"voice": "kokoro"' "$HOME_DIR/settings.json" 2>/dev/null; then
  EXTRA="--extra kokoro"
fi
uv sync --quiet --project "$ROOT" $EXTRA >&2
uv run --quiet --project "$ROOT" python -m playwright install chromium >&2
if [ -n "$VOICE" ]; then
  exec uv run --quiet --project "$ROOT" $EXTRA clapper-walkthrough mcp --voice "$VOICE"
fi
exec uv run --quiet --project "$ROOT" $EXTRA clapper-walkthrough mcp
