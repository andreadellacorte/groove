#!/usr/bin/env python3
"""Restart the herdr server this pane runs in, from inside it. herdr's session restore then reopens every
space, tab and pane, and resumes the agents in them (`[session] resume_agents_on_restore`, on by default).

The caller is a process of that server, so this script first detaches into its own session (double fork),
waits a few seconds so the caller can finish its turn, stops the server, waits until it is gone, and
starts it again as a headless server. Attached herdr windows close when the server stops: run `herdr`
again to attach to the restored session.

It records the restart time in <state dir>/last-restart.json, for check_resume.py.

Usage: restart_herdr.py [--delay SECONDS] [--dry-run]
Python 3.9, standard library only.
"""
import argparse
import json
import os
import subprocess
import sys
import time


def state_dir():
    d = os.environ.get("HERDR_PLUGIN_STATE_DIR") or os.path.join(
        os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "groove-herdr")
    os.makedirs(d, exist_ok=True)
    return d


def clean_env():
    """The environment for the new server: none of this pane's herdr or Claude Code variables."""
    return {k: v for k, v in os.environ.items()
            if not (k.startswith("HERDR_") or k.startswith("CLAUDE_CODE") or k == "CLAUDECODE")}


def session_name(env):
    """The herdr session whose socket this pane uses: None for the default session."""
    socket = os.environ.get("HERDR_SOCKET_PATH", "")
    try:
        out = subprocess.run(["herdr", "session", "list", "--json"], capture_output=True, text=True,
                             env=env, timeout=10).stdout
        for s in json.loads(out).get("sessions", []):
            if socket and os.path.realpath(s.get("socket_path", "")) == os.path.realpath(socket):
                return None if s.get("default") else s.get("name")
    except Exception:
        pass
    return None


def running(name, env):
    try:
        out = subprocess.run(["herdr", "session", "list", "--json"], capture_output=True, text=True,
                             env=env, timeout=10).stdout
        for s in json.loads(out).get("sessions", []):
            if (s.get("default") if name is None else s.get("name") == name):
                return bool(s.get("running"))
    except Exception:
        pass
    return False


def main():
    ap = argparse.ArgumentParser(description="Restart the herdr server this pane runs in.")
    ap.add_argument("--delay", type=float, default=5.0)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    env = clean_env()
    name = session_name(env)
    prefix = ["herdr"] + (["--session", name] if name else [])
    log_path = os.path.join(state_dir(), "restart.log")
    plan = "stop {0} and start it again with `{1} server`; log: {2}".format(
        "session " + name if name else "the default session", " ".join(prefix), log_path)
    if a.dry_run:
        print("would " + plan)
        return
    print("restarting herdr in {:.0f}s: {}".format(a.delay, plan))
    sys.stdout.flush()

    if os.fork() > 0:
        return
    os.setsid()
    if os.fork() > 0:
        os._exit(0)
    log = open(log_path, "a")
    os.dup2(log.fileno(), 1)
    os.dup2(log.fileno(), 2)
    devnull = os.open(os.devnull, os.O_RDONLY)
    os.dup2(devnull, 0)

    def say(msg):
        print("{} {}".format(time.strftime("%Y-%m-%d %H:%M:%S"), msg), flush=True)

    time.sleep(a.delay)
    say("stopping: " + " ".join(prefix + ["server", "stop"]))
    subprocess.run(prefix + ["server", "stop"], env=env)
    for _ in range(120):
        if not running(name, env):
            break
        time.sleep(0.5)
    else:
        say("the server didn't stop within 60s; not starting a second one")
        os._exit(1)
    started = time.time()
    with open(os.path.join(state_dir(), "last-restart.json"), "w") as f:
        json.dump({"restarted_unix": started, "session": name or "default"}, f)
    say("starting: " + " ".join(prefix + ["server"]))
    subprocess.Popen(prefix + ["server"], env=env, stdout=log, stderr=log, stdin=devnull, start_new_session=True)
    for _ in range(60):
        if running(name, env):
            say("server running again")
            break
        time.sleep(0.5)
    else:
        say("the server didn't come back within 30s: start herdr by hand")
    os._exit(0)


if __name__ == "__main__":
    main()
