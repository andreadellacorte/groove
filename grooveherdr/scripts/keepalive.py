#!/usr/bin/env python3
"""Keep chosen sessions going. A session meant to run continuously (a loop that does its own scheduling, say)
stops when its Claude session restarts or sleeps: its scheduled jobs live only as long as the session, and a
browser-extension drop just gets logged. The board's tick runs `check`, so the keeping survives restarts too.

For each session set with `watch.py config --keep-alive <target> --heartbeat <file> --stale <minutes>` (the target
is its tab label, its herdr agent name or its Claude session id; the session touches the heartbeat file as it runs):
  - its heartbeat file is older than the limit (or missing) and the session is idle: it gets a resume message, at
    most once per limit while the heartbeat stays old;
  - its last output says the browser extension isn't connected: the user is notified with how to reconnect, once
    per occurrence, and no resume message goes out (it would hit the same wall);
  - it has no session: the user is notified once, until it's back.
A working session, or one asking something, is left alone.

Usage: keepalive.py check [--dry-run] [--json]     (the tick imports run() instead)
Settings: `keep_alive` in watch.json in grooveherdr's config folder. State: `keep_alive` in watch.json in its state
folder. Python 3.9, standard library only.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

STALE_MINUTES = 30
RESUME = ("Carry on with what you were running. Your heartbeat ({file}) hasn't changed for {minutes} minutes, so "
          "your loop seems to have stopped, perhaps with a restart. If its schedule was lost, set it up again.")
EXTENSION = re.compile(r"(browser|chrome)[^\n]{0,60}?(extension|connection)?[^\n]{0,40}?"
                       r"(disconnected|not connected|isn't connected|lost (the )?connection|no longer connected)", re.I)
RECONNECT = ("{name}: the browser extension isn't connected. Reconnect it (open the browser, click the Claude "
             "extension and connect it), then tell {name} to carry on.")


def extension_problem(text):
    """The last line of a session's output that says the browser extension isn't connected, or ""."""
    for line in reversed((text or "").splitlines()):
        if EXTENSION.search(line):
            return line.strip()[:200]
    return ""


HELD = ("{name} has stopped, but its input holds text not sent yet, so the board didn't resume it (it would type "
        "over that). Send or clear it, and the board resumes it on its next check.")


def heartbeat_age(path, now):
    """Seconds since the heartbeat file changed, or None when it doesn't exist."""
    try:
        return now - os.path.getmtime(os.path.expanduser(path))
    except OSError:
        return None


def find(target, agents, tabs, spaces=None):
    """The herdr agent a target names: a tab label, `<space>/<tab label>`, an agent name, a Claude session id or a
    pane id (relay.py's rule). None when nothing matches; relay.Ambiguous when it names several sessions."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import relay
    return relay.lookup(target, agents, tabs, spaces)


def ambiguous_once(name, why, st):
    """Tell the user once that a target now names several sessions, and send nothing until it names one."""
    st = dict(st or {})
    if st.get("ambiguous") == why:
        return [], st
    st["ambiguous"] = why
    return [("notify", "{}: not sent: {}".format(name, why))], st


def decide(entry, agent, age, output, st, now, typed=""):
    """What to do for one keep-alive entry: (actions, state). Actions are ("prompt", text) or ("notify", text).
    `typed`: text in the session's input not sent yet. The resume message would go in on top of it, so it waits,
    and tells the user once."""
    st, name = dict(st or {}), entry["target"]
    stale = float(entry.get("stale") or STALE_MINUTES) * 60
    if agent is None:
        if not st.get("missing"):
            st["missing"] = True
            return [("notify", "{}: no session to keep going (closed, or not started). Start it again and the "
                               "board keeps it going.".format(name))], st
        return [], st
    st["missing"] = False
    problem = extension_problem(output)
    if problem:
        occurrence = "{}:{}".format(agent.get("completion_seq") or 0, problem)
        if st.get("extension") != occurrence:
            st["extension"] = occurrence
            return [("notify", RECONNECT.format(name=name))], st
        return [], st
    if age is not None and age < stale:
        st["prompted"] = 0  # alive: the next stop gets a resume message straight away
        return [], st
    ready = agent.get("interactive_ready") and agent.get("agent_status") in ("idle", "done")
    last = st.get("prompted")  # unset or 0: never resumed since it was last alive
    if not ready or (last and now - float(last) < stale):
        return [], st
    if typed:
        if st.get("held") != typed[:80]:
            st["held"] = typed[:80]
            return [("notify", HELD.format(name=name))], st
        return [], st
    st["held"] = ""
    st["prompted"] = now
    minutes = "over {:.0f}".format(stale / 60) if age is None else "{:.0f}".format(age / 60)
    text = (entry.get("message") or RESUME).format(file=entry.get("heartbeat", ""), minutes=minutes)
    return [("prompt", text)], st


def herdr_json(*args, timeout=15):
    try:
        p = subprocess.run(["herdr"] + list(args), capture_output=True, text=True, timeout=timeout,
                           stdin=subprocess.DEVNULL)
        data = json.loads(p.stdout) if (p.stdout or "").strip().startswith("{") else {}
        return (data.get("result") or {}) if p.returncode == 0 and "error" not in data else {}
    except Exception:
        return {}


def read_output(pane, lines=30):
    try:
        return subprocess.run(["herdr", "agent", "read", pane, "--source", "recent-unwrapped", "--lines", str(lines)],
                              capture_output=True, text=True, timeout=15, stdin=subprocess.DEVNULL).stdout
    except Exception:
        return ""


def unsent(pane):
    """Text in a session's input not sent yet (relay.py's reading of the input line)."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import relay
    return relay.unsent(relay.screen_of(pane))


def run(entries, state, now=None, dry_run=False):
    """Check every keep-alive entry, act, and return (lines to log, new state {target: ...})."""
    now = now or time.time()
    if not entries:
        return [], {}
    agents = herdr_json("agent", "list").get("agents", [])
    tabs = herdr_json("tab", "list").get("tabs", [])
    spaces = {w.get("workspace_id"): w.get("label") or "" for w in herdr_json("workspace", "list").get("workspaces", [])}
    out, new_state = [], {}
    for entry in entries:
        try:
            agent = find(entry["target"], agents, tabs, spaces)
        except Exception as e:  # relay.Ambiguous: never resume the wrong one
            actions, new_state[entry["target"]] = ambiguous_once(entry["target"], str(e),
                                                                 (state or {}).get(entry["target"]))
            for _, text in actions:
                if not dry_run:
                    herdr_json("notification", "show", "grooveherdr", "--body", text, "--sound", "request")
                out.append("keep-alive {}: notified {}".format(entry["target"], text[:100]))
            continue
        age = heartbeat_age(entry.get("heartbeat", ""), now)
        output = read_output(agent["pane_id"]) if agent else ""
        typed = unsent(agent["pane_id"]) if agent else ""
        actions, new_state[entry["target"]] = decide(entry, agent, age, output, (state or {}).get(entry["target"]), now,
                                                     typed)
        for kind, text in actions:
            if not dry_run and kind == "prompt":
                herdr_json("agent", "prompt", agent["pane_id"], text)
            elif not dry_run:
                herdr_json("notification", "show", "grooveherdr", "--body", text, "--sound", "request")
            out.append("keep-alive {}: {} {}".format(entry["target"], "resumed" if kind == "prompt" else "notified",
                                                     text[:100]))
    return out, new_state


def main():
    ap = argparse.ArgumentParser(description="Keep chosen sessions going.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("--dry-run", action="store_true")
    c.add_argument("--json", action="store_true")
    a = ap.parse_args()
    import watch
    state = watch.load(watch.snapshot_path(), {})
    lines, ka = run(watch.load(watch.settings_path(), {}).get("keep_alive", []), state.get("keep_alive"),
                    dry_run=a.dry_run)
    if not a.dry_run:
        state = watch.load(watch.snapshot_path(), {})
        state["keep_alive"] = ka
        watch.save(watch.snapshot_path(), state)
    print(json.dumps({"lines": lines, "state": ka}, indent=2) if a.json else ("\n".join(lines) or "nothing to do"))


if __name__ == "__main__":
    main()
