#!/usr/bin/env python3
"""Do the Claude agents in herdr run with the groove installed for their groovespace?

For every Claude agent herdr lists (`herdr agent list`), it finds the agent's transcript from its session id
and sorts the agent into one of three groups, per groovespace:
  fresh       the last groove context it got (`<!-- groove X -->`) is the installed version, or a SessionStart
              entry written since the restart carries groove's context
  no turn yet nothing in the transcript since the restart: Claude Code writes a resumed session's hook
              entries with its next turn, so this can't be known until the session is used
  stale       the last groove context it got is older than the groove installed for its groovespace (after an
              upgrade without a restart, #91), or it had a turn since the restart without groove's context:
              /clear it, or restart herdr
Stale agents are listed with the version they have and the one installed.

Usage: check_resume.py [--since UNIX_TIME] [--agents FILE] [--json]
--since defaults to the time restart_herdr.py recorded, else when the herdr server started (its socket's time), else
the comparison is by version alone (#85). --agents reads saved `herdr agent list` output.
Python 3.9, standard library only.
"""
import argparse
import glob
import json
import os
import subprocess
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import re  # noqa: E402

import dirs  # noqa: E402
from groovespaces import groovespace_of, herdr_list, load_json, plugin_versions, read, version_tuple  # noqa: E402
from common import run  # noqa: E402

MARKER = "This repo uses groove"
VERSION = re.compile(r"<!-- groove (\d+\.\d+\.\d+) -->")


def transcript(claude_dir, session_id):
    hits = glob.glob(os.path.join(claude_dir, "projects", "*", session_id + ".jsonl"))
    return hits[0] if hits else None


def last_version(path):
    """The groove version of the last groove context in a transcript (its `<!-- groove X -->` line), or ""."""
    found = VERSION.findall(read(path))
    return found[-1] if found else ""


def server_started():
    """When the herdr server started, as its socket's time (the server makes it at start), or None (Windows has a named
    pipe, not a file)."""
    code, out = run(["herdr", "status", "server", "--json"])
    sock = (load_json(out) or {}).get("socket") if code == 0 else None
    try:
        return os.path.getmtime(sock) if sock else None
    except OSError:
        return None


def classify(path, since, installed=""):
    """'fresh', 'no turn yet' or 'stale' for one transcript (see the module docstring). Nothing written since the
    restart is 'no turn yet' whatever the version: a resumed session writes the new context with its next turn. Once
    there is something, or when no restart is known (`since` None), the last groove context's version decides: older
    than `installed` is stale (an upgrade without a restart, #91)."""
    have = last_version(path)
    if since is not None:
        context, turn = False, False
        for line in read(path).splitlines():
            try:
                d = json.loads(line)
                ts = datetime.fromisoformat(d.get("timestamp", "").replace("Z", "+00:00")).timestamp()
            except Exception:
                continue
            if ts < since:
                continue
            if "SessionStart" in line and MARKER in line:
                context = True
            if d.get("type") in ("user", "assistant", "attachment"):
                turn = True
        if not context and not turn:
            return "no turn yet"
        if not context:
            return "stale"  # a turn since the restart without groove's context
    if installed and have and version_tuple(have) < version_tuple(installed):
        return "stale"
    if since is None and not have:
        return "no turn yet"
    return "fresh"


def main():
    ap = argparse.ArgumentParser(description="Check resumed agents got groove's context again.")
    ap.add_argument("--since", type=float)
    ap.add_argument("--agents")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--claude-dir", default=os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"))
    a = ap.parse_args()
    since = a.since
    if since is None:
        state = dirs.state_dir()
        since = (load_json(read(os.path.join(state, "last-restart.json"))) or {}).get("restarted_unix")
    if since is None:
        since = server_started()  # a restart done by hand, not by restart_herdr.py (#85)
    plugins = os.path.join(a.claude_dir, "plugins")
    if a.agents:
        data = load_json(read(a.agents))
    else:
        p = subprocess.run(["herdr", "agent", "list"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        data = load_json(p.stdout) if p.returncode == 0 else None
    agents = [x for x in herdr_list(data, "agents") if x.get("agent") == "claude"]
    by_space = {}
    for ag in agents:
        root = groovespace_of(ag.get("foreground_cwd") or ag.get("cwd")) or "(no groovespace)"
        sid = (ag.get("agent_session") or {}).get("value")
        path = transcript(a.claude_dir, sid) if sid else None
        installed = plugin_versions(plugins, root)[0] if root != "(no groovespace)" else ""
        state = classify(path, since, installed) if path else "no turn yet"
        entry = by_space.setdefault(root, {"fresh": 0, "no_turn_yet": [], "stale": [], "installed": installed})
        name = ag.get("name") or ag.get("pane_id")
        if state == "fresh":
            entry["fresh"] += 1
        elif state == "stale":
            have = last_version(path) if path else ""
            entry["stale"].append("{} (groove {})".format(name, have) if have and installed else name)
        else:
            entry["no_turn_yet"].append(name)
    if a.json:
        print(json.dumps({"since": since, "groovespaces": by_space}, indent=2))
        return
    print("Claude agents{}:".format(" since the restart at " + datetime.fromtimestamp(since).strftime("%Y-%m-%d %H:%M:%S")
                                     if since else " (no restart known: by groove version only)"))
    for root, e in sorted(by_space.items()):
        name = os.path.basename(root) if root.startswith("/") else root
        line = "  {}: {} fresh, {} no turn yet".format(name, e["fresh"], len(e["no_turn_yet"]))
        if e["stale"]:
            line += ", {} STALE ({}){}".format(len(e["stale"]), ", ".join(e["stale"][:8]),
                                               "; installed: groove " + e["installed"] if e["installed"] else "")
        print(line)


if __name__ == "__main__":
    main()
