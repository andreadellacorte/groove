#!/usr/bin/env python3
"""groove Stop hook: stage a capture draft from the day's git activity, for next-session review.

Writes .groove/.cache/pending-capture.md with today's commits (since midnight) and the working changes
(`git status --short`, which unlike `diff --stat HEAD` lists new files). No activity clears a stale draft.
Silent outside groove repos, outside git repos and in a herdr worker's worktree, whose record belongs in the hub
(#22). Never fails the turn. Python 3.9 compatible.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from datetime import datetime
from typing import Tuple

sys.path.insert(0, os.path.join(os.environ.get("CLAUDE_PLUGIN_ROOT")
                                or os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib"))
from groove import worker  # noqa: E402


def git(root: str, *args: str) -> Tuple[int, str]:
    """(exit code, output without its final newlines)."""
    r = subprocess.run(["git", "-C", root, *args], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=10)
    return r.returncode, r.stdout.rstrip("\n")


def main() -> None:
    root = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    if not os.path.isfile(os.path.join(root, ".groove", "index.md")) or not shutil.which("git"):
        return
    if git(root, "rev-parse", "--git-dir")[0] != 0 or worker(root):
        return
    cache = os.path.join(root, ".groove", ".cache")
    pending = os.path.join(cache, "pending-capture.md")
    commits = git(root, "log", "--since=midnight", "--oneline")[1]
    changes = git(root, "status", "--short")[1]
    if not commits and not changes:
        if os.path.exists(pending):
            os.remove(pending)
        return
    os.makedirs(cache, exist_ok=True)
    with open(pending, "w", encoding="utf-8", newline="\n") as f:
        f.write("# Pending capture — {}\n\n## Commits since midnight\n{}\n\n## Working changes\n{}\n".format(
            datetime.now().strftime("%Y-%m-%d %H:%M"), commits or "(none)", changes or "(none)"))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
