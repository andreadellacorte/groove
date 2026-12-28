#!/usr/bin/env python3
"""grooveherdr's sentinel: something other than the board that notices when the watch's ticks stop.

The board ticks the watch (`watch.py tick`), and the watch is what notices things, so a board that hung or went away
noticed nothing: one waited for days in a terminal read with no tick. The sentinel is a small process of its own,
started and kept running by the board (each tick runs `ensure`), so each one keeps the other going. Every
WATCH_EVERY seconds it reads the watch's heartbeat. When no tick has come for WATCH_STALE seconds, it tells the user
once per outage (a herdr notification) and gets the board going again if that's safe:
  - the board is down: start it (`space.py board`);
  - the board runs with no prompt open: reload it (`space.py board --restart` sends R, which also frees a read stuck
    in a cut-off key or mouse sequence);
  - the board has a prompt open: leave it, and say so, since R would land in what the user is typing.
One restart per outage: if the ticks don't come back, the notification has said where to look.
It does nothing while the watch is turned off, and skips a round after the computer slept (its own wait overran):
the board's first tick after a gap only records, and lists what went undone (#99, #162).

Why a process and not the system's scheduler or Claude Code's hooks: it's the same few lines of standard Python on
Linux, macOS and Windows, with nothing to install or remove (no systemd unit, launchd agent or scheduled task); herdr
has no timer; and hooks run only when a session takes a turn. It costs no Claude turn: a file read every two minutes.
It ends when herdr has had no grooveherdr space for three rounds (the board starts it again), when another sentinel
took over, or when herdr reports grooveherdr in another folder (an update): it starts the new code's sentinel first.

  ensure    start the sentinel unless one runs (what the board's tick calls)
  run       be the sentinel (detached; `ensure` starts it)
  status    whether it runs, and the last alarm, as JSON

State: <state dir>/sentinel.json ({"pid", "started", "root", "alarm"}). Python 3.9, standard library only.
"""
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import groovespaces  # noqa: E402
import procs  # noqa: E402
from common import herdr, load_file as load  # noqa: E402

EVERY = groovespaces.WATCH_EVERY
GONE_ROUNDS = 3  # rounds with no grooveherdr space (herdr's server stopped, say) before the sentinel ends


def state_path():
    return os.path.join(groovespaces.state_dir(), "sentinel.json")


def save(data):
    path = state_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def running():
    """The pid of the running sentinel, or None."""
    pid = (load(state_path(), {}) or {}).get("pid")
    return pid if pid and procs.pid_alive(pid) and pid != os.getpid() else None


def start(script=None, popen=None):
    """`sentinel.py run`, detached, its lines going to <state dir>/sentinel.log. Returns its pid, or None."""
    try:
        os.makedirs(groovespaces.state_dir(), exist_ok=True)
        with open(os.path.join(groovespaces.state_dir(), "sentinel.log"), "a", encoding="utf-8") as log:
            p = (popen or subprocess.Popen)([sys.executable, script or os.path.abspath(__file__), "run"],
                                            stdin=subprocess.DEVNULL, stdout=log, stderr=log, **procs.detached())
        return p.pid
    except Exception:
        return None


def ensure(popen=None):
    """Start the sentinel unless one runs. Returns its pid, or None when it couldn't start."""
    return running() or start(popen=popen)


def watch_enabled():
    import watch
    return watch.settings()["enabled"]


def board_state():
    import watch
    return watch.board_state()


def board_modal():
    import space
    return space.board_modal()


def space_py(*args):
    p = subprocess.run([sys.executable, os.path.join(HERE, "space.py")] + list(args), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=120, creationflags=procs.NO_WINDOW)
    out = (p.stdout or p.stderr or "").strip()
    try:
        return json.loads(out).get("board") or out
    except Exception:
        return out[:160] or "no answer"


def notify(text):
    herdr("notification", "show", "grooveherdr", "--body", text, "--sound", "request")


def clock(t):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(t))


def round_(now, last_round, alarm, enabled=None, ticks=None, board=None, modal=None, restart=None, tell=None):
    """One look. Returns (the alarm to keep, a line for the log or ""). `alarm`: {"last_tick", "at", "action"} for the
    outage already told about, or None. The rest are seams for tests; by default they read the real thing."""
    enabled = watch_enabled() if enabled is None else enabled
    if not enabled:
        return None, ""
    if last_round and now - last_round > 2.5 * EVERY:
        return alarm, "slept: looking again next round"  # the computer slept; the board's own tick catches up
    ticks = groovespaces.watch_ticks() if ticks is None else ticks
    if not ticks:
        return None, ""  # no watch has run here
    last = ticks[-1]
    if now - last < groovespaces.WATCH_STALE:
        return None, ("ticks back since {}".format(clock(last)) if alarm else "")
    if alarm and alarm.get("last_tick") == last:
        return alarm, ""  # told already, restarted once
    state = board_state() if board is None else board
    if state == "":
        return alarm, "no grooveherdr space"
    restart = restart or space_py
    if state == "down":
        action = "started the board: " + restart("board", "--wait", "30")
    elif (board_modal() if modal is None else modal):
        action = "the board has a prompt open, so it wasn't restarted: answer or close it, or press R there"
    else:
        action = "reloaded the board: " + restart("board", "--restart", "--wait", "30")
    text = "the watch hasn't ticked since {} ({:.0f} min): {}".format(clock(last), (now - last) / 60, action)
    (tell or notify)(text)
    return {"last_tick": last, "at": now, "action": action}, text


def plugin_root():
    """Where herdr has grooveherdr now, or "" when it can't say."""
    code, data = herdr("plugin", "list", "--json", timeout=15)
    for p in ((data.get("result") or {}).get("plugins") or []) if code == 0 else []:
        if p.get("plugin_id") == "grooveherdr":
            return p.get("plugin_root") or ""
    return ""


def moved():
    """The new folder's sentinel.py when herdr has grooveherdr somewhere else than this file (an update), or ""."""
    root = plugin_root()
    new = os.path.join(root, "scripts", "sentinel.py") if root else ""
    if new and os.path.isfile(new) and os.path.realpath(new) != os.path.realpath(os.path.abspath(__file__)):
        return new
    return ""


def watch_over(sleep=time.sleep, rounds=None):
    me = {"pid": os.getpid(), "started": time.time(), "root": os.path.dirname(HERE),
          "alarm": (load(state_path(), {}) or {}).get("alarm")}
    if running():
        return "another sentinel runs"
    save(me)
    last_round, gone, n = 0.0, 0, 0
    while rounds is None or n < rounds:
        n += 1
        sleep(EVERY)
        current = load(state_path(), {}) or {}
        if current.get("pid") != os.getpid():
            return "another sentinel took over"
        now = time.time()
        try:
            me["alarm"], line = round_(now, last_round, me.get("alarm"))
        except Exception as e:
            line = "round failed: {}".format(e)
        last_round = now
        gone = gone + 1 if line == "no grooveherdr space" else 0
        save(me)
        if line:
            print("{} {}".format(clock(now), line), flush=True)
        if gone >= GONE_ROUNDS:
            return "no grooveherdr space: ended (the board starts it again)"
        new = moved()
        if new:
            me["pid"] = None
            save(me)  # let go first, or the new one finds this one running and ends
            start(new)
            return "grooveherdr moved to {}: handed over".format(os.path.dirname(os.path.dirname(new)))
    return "done"


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "ensure":
        print(ensure() or "couldn't start the sentinel")
    elif cmd == "run":
        print(watch_over())
    elif cmd == "status":
        data = load(state_path(), {}) or {}
        print(json.dumps({"running": bool(running()), "pid": data.get("pid"), "alarm": data.get("alarm")}, indent=2))
    else:
        sys.exit("usage: sentinel.py ensure | run | status")


if __name__ == "__main__":
    main()
