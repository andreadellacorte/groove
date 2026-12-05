#!/usr/bin/env bash
# Run groove's tests: shell syntax for every script, then the Python suites.
# Needs bash, git and python3 (standard library only). Runs the same locally and in CI.
set -euo pipefail
cd "$(dirname "$0")/.."
status=0
while IFS= read -r f; do
  bash -n "$f" || { echo "syntax error: $f"; status=1; }
done < <(find skills scripts hooks grooveherdr -name '*.sh' -type f)
if command -v shellcheck >/dev/null 2>&1; then
  find skills scripts hooks grooveherdr -name '*.sh' -type f -print0 | xargs -0 shellcheck -S error || status=1
fi
python3 -m unittest discover -s tests -t tests -v || status=1
exit $status
