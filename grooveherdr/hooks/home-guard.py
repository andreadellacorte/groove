#!/usr/bin/env python3
"""grooveherdr SessionStart hook: the grooveherdr's home is the coordinator's alone.

The grooveherdr chat runs in its home folder (space.json's `home`, ideally a groovespace) and keeps its log there.
Another session in that folder would write the same daily log and commit in the same checkout. So a session that
opens there and isn't the grooveherdr (which starts with GROOVEHERDR_COORDINATOR=1, and after a herdr restore is
known by its pane, the grooveherdr space's chat) is told so, once, in its context. Silent everywhere else; never blocks a session. Python 3.9, standard library only.
"""
import json
import os
import sys


def main():
    if os.environ.get("GROOVEHERDR_COORDINATOR") == "1":
        return
    root = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
    import groovespaces
    home = groovespaces.coordinator_home()
    if not home or os.path.realpath(root) != home:
        return
    # herdr's restore resumes the grooveherdr chat without the env it was started with: know it by its pane too
    pane = os.environ.get("HERDR_PANE_ID")
    if pane:
        import watch
        if watch.coordinator_pane() == pane:
            return
    text = ("## grooveherdr's home\n\n"
            "This folder ({}) is the grooveherdr's home: only the grooveherdr session writes here (its daily log, "
            "tasks and commits). This session isn't the grooveherdr. Don't write files or commit here: do the work in "
            "its own repo (start Claude there, or ask the grooveherdr to open a session for it). If the user asks for "
            "work here anyway, say this first.").format(home)
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass  # a broken hook must never block a session
