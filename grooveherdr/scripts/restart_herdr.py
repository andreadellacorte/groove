#!/usr/bin/env python3
"""Restart the herdr server this pane runs in, from inside it. herdr's session restore then reopens every
space, tab and pane, and resumes the agents in them (`[session] resume_agents_on_restore`, on by default).

The caller is a process of that server, so this script first detaches into its own session (double fork; on
Windows, which has no fork, it starts a detached copy of itself with --detached, #66),
waits a few seconds so the caller can finish its turn, stops the server, waits until it is gone, and
starts it again as a headless server. Attached herdr windows close when the server stops: run `herdr`
again to attach to the restored session.

Before anything changes it looks at the sessions, and refuses (exit 1), naming them:
  - when one is working: a restart stops it mid-turn and drops what lives only in the session (/loop, scheduled
    wake-ups, background waits). --wait-idle SECONDS waits up to that long for them to finish first;
  - when one has text typed into its input and not sent yet (`relay.py drafts`): send or clear it, then run this again.
--force restarts anyway: the turns are cut short and that text is lost. The session that runs this isn't counted.
After the restart, keep-alive resumes the sessions it keeps going on its next check (keepalive.py).

herdr's restore re-runs agents but no other pane commands, so the grooveherdr board would come back as a bare
shell. Once the server runs again, this starts the board again (`space.py board`, which leaves the chat alone),
on the restarted session's socket. --no-board skips that. Then it makes sure the watch, which the board runs, is
back (`watch.py ensure-loop`, which waits up to 30 minutes for the resumed grooveherdr session to be ready and
idle). --no-watch skips that.

It records the restart time in <state dir>/last-restart.json, for check_resume.py.

Usage: restart_herdr.py [--delay SECONDS] [--no-board] [--no-watch] [--wait-idle SECONDS] [--force] [--dry-run]
Python 3.9, standard library only.
"""
import argparse
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dirs  # noqa: E402
import procs  # noqa: E402


def clean_env():
    """The environment for the new server: none of this pane's herdr or Claude Code variables."""
    return {k: v for k, v in os.environ.items()
            if not (k.startswith("HERDR_") or k.startswith("CLAUDE_CODE") or k == "CLAUDECODE")}


def session_name(env):
    """The herdr session whose socket this pane uses: None for the default session."""
    socket = os.environ.get("HERDR_SOCKET_PATH", "")
    try:
        out = subprocess.run(["herdr", "session", "list", "--json"], capture_output=True, text=True,
                             encoding="utf-8", errors="replace",
                             env=env, timeout=10, creationflags=procs.NO_WINDOW).stdout
        for s in json.loads(out).get("sessions", []):
            if socket and os.path.realpath(s.get("socket_path", "")) == os.path.realpath(socket):
                return None if s.get("default") else s.get("name")
    except Exception:
        pass
    return None


def session_info(name, env):
    """herdr's `session list` entry for the session (None: the default one), or {}."""
    try:
        out = subprocess.run(["herdr", "session", "list", "--json"], capture_output=True, text=True,
                             encoding="utf-8", errors="replace",
                             env=env, timeout=10, creationflags=procs.NO_WINDOW).stdout
        for s in json.loads(out).get("sessions", []):
            if (s.get("default") if name is None else s.get("name") == name):
                return s
    except Exception:
        pass
    return {}


def running(name, env):
    return bool(session_info(name, env).get("running"))


def board_env(name, env):
    """The environment for space.py after the restart: the restarted session's socket, so a named session's
    board isn't looked for in the default one, and grooveherdr's config folder, which clean_env() drops."""
    out = dict(env)
    socket = session_info(name, env).get("socket_path")
    if socket:
        out["HERDR_SOCKET_PATH"] = socket
    if os.environ.get("HERDR_PLUGIN_CONFIG_DIR"):
        out["HERDR_PLUGIN_CONFIG_DIR"] = os.environ["HERDR_PLUGIN_CONFIG_DIR"]
    return out


def restart_board(name, env, say, wait=60):
    """Start the grooveherdr board again once herdr has restored its pane (space.py board retries until then)."""
    space = os.path.join(os.path.dirname(os.path.abspath(__file__)), "space.py")
    try:
        p = subprocess.run([sys.executable, space, "board", "--wait", str(wait)], capture_output=True, text=True,
                           encoding="utf-8", errors="replace",
                           env=board_env(name, env), timeout=wait + 30, creationflags=procs.NO_WINDOW)
        say("board: " + ((p.stdout or "").strip() or (p.stderr or "").strip() or "no answer from space.py"))
    except Exception as e:
        say("board: couldn't run space.py board ({})".format(e))


def restart_watch(name, env, say, since, wait=1800):
    """Make sure the board, which runs the watch, is back after the restart (watch.py
    decides; it does nothing for a watch that was never used, or one that's turned off)."""
    watch = os.path.join(os.path.dirname(os.path.abspath(__file__)), "watch.py")
    try:
        p = subprocess.run([sys.executable, watch, "ensure-loop", "--since", str(since), "--wait", str(wait)],
                           capture_output=True, text=True,
                           encoding="utf-8", errors="replace", env=board_env(name, env), timeout=wait + 60,
                           creationflags=procs.NO_WINDOW)
        say("watch: " + ((p.stdout or "").strip() or (p.stderr or "").strip() or "no answer from watch.py"))
    except Exception as e:
        say("watch: couldn't run watch.py ensure-loop ({})".format(e))


def unsent_drafts():
    """Sessions in this herdr with text typed and not sent yet (relay.py drafts), asked before anything changes."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import relay
    return relay.drafts()


def working(wait=0.0, poll=10.0):
    """The sessions in this herdr taking a turn now, other than the one running this; with `wait`, what's still
    working after waiting up to that many seconds for them to finish."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import relay
    me = os.environ.get("HERDR_PANE_ID")
    end = time.time() + max(0.0, wait)
    while True:
        busy = [x for x in relay.herdr_json("agent", "list").get("agents", [])
                if x.get("agent_status") == "working" and x.get("pane_id") != me]
        if not busy or time.time() >= end:
            return busy
        time.sleep(min(poll, max(0.5, end - time.time())))


def relay_names(agents):
    """Each agent as `<tab> in <space>` (its name when the tab only has a number)."""
    import relay
    tabs = {t.get("tab_id"): t.get("label") or "" for t in relay.herdr_json("tab", "list").get("tabs", [])}
    spaces = relay.space_labels()
    return ", ".join(relay.place({"tab": "" if tabs.get(x.get("tab_id"), "").isdigit() else tabs.get(x.get("tab_id"), ""),
                                  "name": x.get("name") or "", "pane_id": x.get("pane_id"),
                                  "space": spaces.get(x.get("workspace_id"), "")}) for x in agents)


def relay_describe(found):
    import relay
    return relay.describe(found)


def main():
    ap = argparse.ArgumentParser(description="Restart the herdr server this pane runs in.")
    ap.add_argument("--delay", type=float, default=5.0)
    ap.add_argument("--no-board", action="store_true", help="don't start the grooveherdr board again afterwards")
    ap.add_argument("--no-watch", action="store_true", help="don't check on the watch afterwards")
    ap.add_argument("--wait-idle", type=float, default=0.0, metavar="SECONDS",
                    help="wait up to this long for working sessions to finish their turn")
    ap.add_argument("--force", action="store_true",
                    help="restart even when sessions are working or have text not sent yet (both are lost)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--detached", action="store_true", help=argparse.SUPPRESS)  # Windows: the copy that restarts
    a = ap.parse_args()
    busy = [] if a.force or a.detached else working(a.wait_idle)
    if busy:
        print("not restarting: {} working: {}. A restart stops them mid-turn and drops what lives only in a session "
              "(/loop, scheduled wake-ups, background waits). Wait for them (--wait-idle 900), or --force".format(
                  "1 session is" if len(busy) == 1 else "{} sessions are".format(len(busy)), relay_names(busy)))
        sys.exit(1)
    found = [] if a.force or a.detached else unsent_drafts()
    if found:
        print("not restarting: text not sent yet in {}. A restart loses it: send or clear it, then run this again "
              "(--force restarts anyway, and loses it)".format(relay_describe(found)))
        sys.exit(1)
    env = clean_env()
    name = session_name(env)
    prefix = ["herdr"] + (["--session", name] if name else [])
    log_path = os.path.join(dirs.state_dir(create=True), "restart.log")
    plan = "stop {0} and start it again with `{1} server`{3}; log: {2}".format(
        "session " + name if name else "the default session", " ".join(prefix), log_path,
        "".join(x for x, skip in ((", then start the grooveherdr board again", a.no_board),
                                   (", then make sure the watch runs", a.no_watch)) if not skip))
    if a.dry_run:
        print("would " + plan)
        return
    if a.detached:  # Windows: the detached copy, its output already in the log
        log, devnull = sys.stdout, subprocess.DEVNULL
    else:
        print("restarting herdr in {:.0f}s: {}".format(a.delay, plan))
        sys.stdout.flush()
    if procs.WINDOWS and not a.detached:
        args = [sys.executable, os.path.abspath(__file__), "--detached", "--delay", str(a.delay)]
        args += ["--no-board"] * a.no_board + ["--no-watch"] * a.no_watch
        log = open(log_path, "a", encoding="utf-8")
        subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=log, stderr=log, close_fds=True, **procs.detached())
        return
    if not a.detached:
        if os.fork() > 0:
            return
        os.setsid()
        if os.fork() > 0:
            os._exit(0)
        log = open(log_path, "a", encoding="utf-8")
        os.dup2(log.fileno(), 1)
        os.dup2(log.fileno(), 2)
        devnull = os.open(os.devnull, os.O_RDONLY)
        os.dup2(devnull, 0)

    def say(msg):
        print("{} {}".format(time.strftime("%Y-%m-%d %H:%M:%S"), msg), flush=True)

    time.sleep(a.delay)
    say("stopping: " + " ".join(prefix + ["server", "stop"]))
    subprocess.run(prefix + ["server", "stop"], env=env, creationflags=procs.NO_WINDOW)
    for _ in range(120):
        if not running(name, env):
            break
        time.sleep(0.5)
    else:
        say("the server didn't stop within 60s; not starting a second one")
        os._exit(1)
    started = time.time()
    with open(os.path.join(dirs.state_dir(create=True), "last-restart.json"), "w", encoding="utf-8") as f:
        json.dump({"restarted_unix": started, "session": name or "default"}, f)
    say("starting: " + " ".join(prefix + ["server"]))
    subprocess.Popen(prefix + ["server"], env=env, stdout=log, stderr=log, stdin=devnull, **procs.detached())
    for _ in range(60):
        if running(name, env):
            say("server running again")
            break
        time.sleep(0.5)
    else:
        say("the server didn't come back within 30s: start herdr by hand")
        os._exit(1)
    if not a.no_board:
        restart_board(name, env, say)
    if not a.no_watch:
        restart_watch(name, env, say, started)
    os._exit(0)


if __name__ == "__main__":
    main()
