#!/usr/bin/env bash
# List open tasks (not Done), highest priority first: critical, high, normal, low, deferred.
# Usage: list-tasks-by-priority.sh [LIMIT]   (default 15)
# Output: Backlog.md's versioned JSON ({"schemaVersion":1,"kind":"task-list","tasks":[…]}) on stdout.
# Requires the backlog CLI. Run from the repo root.
set -euo pipefail
LIMIT="${1:-15}"
command -v backlog >/dev/null || { echo "backlog CLI not found" >&2; exit 127; }
exec backlog task list --exclude-status Done --sort priority --max-count "$LIMIT" --json
