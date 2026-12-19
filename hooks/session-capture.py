#!/usr/bin/env python3
"""groove Stop hook: stage a capture draft from the day's git activity, for next-session review.

Writes .groove/.cache/pending-capture.md with today's commits (since midnight) and the working changes
(`git status --short`, which unlike `diff --stat HEAD` lists new files): lib/groove.py stage_capture, which the
PreCompact hook runs too. No activity clears a stale draft.
Silent outside groove repos, outside git repos and in a herdr worker's worktree, whose record belongs in the hub
(#22). Never fails the turn. Python 3.9 compatible.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.join(os.environ.get("CLAUDE_PLUGIN_ROOT")
                                or os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib"))
from groove import NO_WINDOW, stage_capture, worker  # noqa: E402


def main() -> None:
    root = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    if not os.path.isfile(os.path.join(root, ".groove", "index.md")) or not shutil.which("git"):
        return
    inside = subprocess.run(["git", "-C", root, "rev-parse", "--git-dir"], capture_output=True,
                            stdin=subprocess.DEVNULL, creationflags=NO_WINDOW, timeout=10).returncode == 0
    if not inside or worker(root):
        return
    stage_capture(root)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
