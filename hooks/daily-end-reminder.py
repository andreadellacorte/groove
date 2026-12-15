#!/usr/bin/env python3
"""groove Stop hook: remind about /groove:daily-end at the end of work hours (16:00 to 21:59, local time).

Silent outside groove repos and in a herdr worker's worktree (#22). Never fails the turn. Python 3.9 compatible.
"""
from __future__ import annotations

import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.join(os.environ.get("CLAUDE_PLUGIN_ROOT")
                                or os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib"))
from groove import worker  # noqa: E402


def main() -> None:
    root = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    if os.path.isfile(os.path.join(root, ".groove", "index.md")) and 16 <= datetime.now().hour <= 21 \
            and not worker(root):
        print("groove: end of work hours — consider running /groove:daily-end")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
