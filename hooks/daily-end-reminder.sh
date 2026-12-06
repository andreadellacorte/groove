#!/usr/bin/env bash
# groove: Stop hook — remind about /groove:daily-end during work hours
hour=$(date +%H)
if [ -f "${CLAUDE_PROJECT_DIR:-$PWD}/.groove/index.md" ] && [ "$hour" -ge 16 ] && [ "$hour" -le 21 ] \
  && ! python3 "${CLAUDE_PLUGIN_ROOT:-$(dirname "$0")/..}/lib/groove.py" worker "${CLAUDE_PROJECT_DIR:-$PWD}" >/dev/null 2>&1; then
  echo "groove: end of work hours — consider running /groove:daily-end"
fi
