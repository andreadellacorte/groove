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
import time

STARTED = time.time()  # herdr runs this as its server starts: anything written before is an earlier server's
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import dirs  # noqa: E402
import procs  # noqa: E402


def drop_old_records(started=None):
    """board.pid and board-modal from before this server started: their boards ended with it, and the pids may
    now be other processes' (Windows reuses them soon). On Windows the record decides whether a board runs (#160),
    so an old one would keep the board from starting again. A record a board of this server wrote is kept."""
    started = STARTED if started is None else started
    for name in ("board.pid", "board-modal"):
        path = os.path.join(dirs.state_dir(), name)
        try:
            if os.path.getmtime(path) < started:
                os.remove(path)
        except OSError:
            pass


def own_environment():
    """herdr gives its startup command a state folder of its own; grooveherdr's state (the registry, board.pid, the
    watch's) is the one the board in its pane uses, so the board started here keeps it. A server started at login
    may have a bare PATH: the scripts run `herdr`, and herdr says where it is."""
    os.environ.pop("HERDR_PLUGIN_STATE_DIR", None)
    if os.environ.get("HERDR_BIN_PATH"):
        os.environ["PATH"] = os.pathsep.join([os.path.dirname(os.environ["HERDR_BIN_PATH"]),
                                              os.environ.get("PATH", "")])


def main():
    own_environment()
    drop_old_records()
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
