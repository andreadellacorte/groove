#!/usr/bin/env bash
# groove: Stop hook — stage a session capture draft from git activity for next-session review
ROOT="${CLAUDE_PROJECT_DIR:-$PWD}"
[ -f "$ROOT/.groove/index.md" ] || exit 0
command -v git >/dev/null 2>&1 || exit 0
git -C "$ROOT" rev-parse --git-dir >/dev/null 2>&1 || exit 0
# a herdr worker in a task's worktree: its record belongs in the hub (#22)
python3 "${CLAUDE_PLUGIN_ROOT:-$(dirname "$0")/..}/lib/groove.py" worker "$ROOT" >/dev/null 2>&1 && exit 0

CACHE="$ROOT/.groove/.cache"
PENDING="$CACHE/pending-capture.md"

commits=$(git -C "$ROOT" log --since=midnight --oneline 2>/dev/null)
# status --short, not diff --stat HEAD: the latter misses untracked (new) files
changes=$(git -C "$ROOT" status --short 2>/dev/null)

# No activity → clear any stale draft and stay silent.
if [ -z "$commits" ] && [ -z "$changes" ]; then
  rm -f "$PENDING"
  exit 0
fi

mkdir -p "$CACHE"
{
  echo "# Pending capture — $(date '+%Y-%m-%d %H:%M')"
  echo
  echo "## Commits since midnight"
  echo "${commits:-(none)}"
  echo
  echo "## Working changes"
  echo "${changes:-(none)}"
} > "$PENDING"
