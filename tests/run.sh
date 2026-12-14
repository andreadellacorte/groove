#!/usr/bin/env bash
# Run groove's tests: shell syntax for every script, then the Python suites.
# Needs bash, sh, git and Python 3.9+ (standard library only). Runs the same locally and in CI.
set -euo pipefail
cd "$(dirname "$0")/.."
status=0
while IFS= read -r f; do
  bash -n "$f" || { echo "syntax error: $f"; status=1; }
done < <(find skills scripts hooks grooveherdr -name '*.sh' -type f)
# the hooks' Python launcher is POSIX sh (Git Bash runs it on Windows)
for f in hooks/py grooveherdr/hooks/py; do
  sh -n "$f" || { echo "syntax error: $f"; status=1; }
done
if command -v shellcheck >/dev/null 2>&1; then
  find skills scripts hooks grooveherdr -name '*.sh' -type f -print0 | xargs -0 shellcheck -S error || status=1
fi
# $PYTHON picks the interpreter (CI on Windows has python, not python3); the tests run hooks with the same one.
"${PYTHON:-python3}" -m unittest discover -s tests -t tests -v || status=1
exit $status
