#!/usr/bin/env python3
"""herdr's startup command for grooveherdr (#162): herdr runs it each time its server starts, once the session is
restored, so the board, and the watch it runs, come back however herdr started: after a reboot, from a login item,
by hand or through restart_herdr.py. herdr's restore brings panes back but not their commands, so without this the
board stayed down, and nothing noticed, since the board is what notices.

It starts the board in the grooveherdr space's board pane (`space.py board`, as restart_herdr.py does) and returns:
the board runs in that pane, not under this command. A board already running is left alone, and with no grooveherdr
space it does nothing. The board is wanted with the watch off too: it's the board, and it sends the timed prompts.
What it did goes to herdr's plugin log (`herdr plugin log list --plugin grooveherdr`).

Python 3.9, standard library only.
"""
import os
import subprocess
import sys

# herdr gives its startup command a state folder of its own; grooveherdr's state (the registry, board.pid, the
# watch's) is the one the board in its pane uses, so the board started here keeps it
os.environ.pop("HERDR_PLUGIN_STATE_DIR", None)
# a server started at login may have a bare PATH; the scripts run `herdr`, and herdr says where it is
if os.environ.get("HERDR_BIN_PATH"):
    os.environ["PATH"] = os.pathsep.join([os.path.dirname(os.environ["HERDR_BIN_PATH"]), os.environ.get("PATH", "")])

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import procs  # noqa: E402


def main():
    # the restore is done when herdr runs this; --wait covers a board pane that's slow to come back
    try:
        p = subprocess.run([sys.executable, os.path.join(HERE, "space.py"), "board", "--wait", "30"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
                           creationflags=procs.NO_WINDOW)
        print("startup: board: " + ((p.stdout or "").strip() or (p.stderr or "").strip() or "no answer"))
    except Exception as e:
        print("startup: couldn't start the board ({})".format(e))


if __name__ == "__main__":
    main()
