#!/usr/bin/env python3
"""grooveherdr SessionStart hook: the grooveherdr's home is the coordinator's alone.

The grooveherdr chat runs in its home folder (space.json's `home`, ideally a groovespace) and keeps its log there.
Another session in that folder would write the same daily log and commit in the same checkout. So a session that
opens there, or in a folder inside it, and isn't the grooveherdr (which starts with GROOVEHERDR_COORDINATOR=1, and
after a herdr restore is known by its pane, the grooveherdr space's chat) is told so, once, in its context, with the
way out: a groovespace of its own, which the grooveherdr makes (/grooveherdr:new). A folder inside the home that is
a groovespace of its own isn't the home. Silent everywhere else; never blocks a session. Python 3.9, standard library
only.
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
    root = os.path.realpath(root)
    if not home or not within(root, home):
        return
    if root != home and groovespaces.groovespace_of(root) not in (None, home):
        return  # a groovespace of its own inside the home
    # herdr's restore resumes the grooveherdr chat without the env it was started with: know it by its pane too
    pane = os.environ.get("HERDR_PANE_ID")
    if pane:
        import watch
        if watch.coordinator_pane() == pane:
            return
    where = ("This folder ({}) is the grooveherdr's home".format(home) if root == home else
             "This folder ({}) is inside the grooveherdr's home ({})".format(root, home))
    text = ("## grooveherdr's home\n\n"
            "{}: only the grooveherdr session writes here (its daily log, tasks and commits). This session isn't the "
            "grooveherdr. Don't write files or commit here. The work belongs in a repo of its own: if it has one, "
            "start Claude there. If it doesn't, the grooveherdr makes one: tell the user to ask the grooveherdr to "
            "\"set up a new groovespace for\" this work (/grooveherdr:new), and to start this work in the session it "
            "opens there. If the user asks for work here anyway, say this first.").format(where)
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}))


def within(path, folder):
    """True when path is folder or inside it. Case is ignored where the file system ignores it (Windows)."""
    path, folder = os.path.normcase(path), os.path.normcase(folder)
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass  # a broken hook must never block a session
