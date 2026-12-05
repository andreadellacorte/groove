#!/usr/bin/env python3
"""After a herdr restart: did the Claude agents herdr resumed get groove's context again?

For every Claude agent herdr lists (`herdr agent list`), it finds the agent's transcript from its session id
and sorts the agent into one of three groups, per groovespace:
  fresh       a SessionStart entry written since the restart carries groove's context
  no turn yet nothing in the transcript since the restart: Claude Code writes a resumed session's hook
              entries with its next turn, so this can't be known until the session is used
  stale       it had a turn since the restart without groove's context (groove before the #30 fix, which
              doesn't add its context on resume): /clear it, or upgrade groove and restart again

Usage: check_resume.py [--since UNIX_TIME] [--agents FILE] [--json]
--since defaults to the time restart_herdr.py recorded. --agents reads saved `herdr agent list` output.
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
from groovespaces import groovespace_of, herdr_list, load_json, read  # noqa: E402

MARKER = "This repo uses groove"


def transcript(claude_dir, session_id):
    hits = glob.glob(os.path.join(claude_dir, "projects", "*", session_id + ".jsonl"))
    return hits[0] if hits else None


def classify(path, since):
    """'fresh', 'no turn yet' or 'stale' for one transcript (see the module docstring)."""
    turn = False
    for line in read(path).splitlines():
        try:
            d = json.loads(line)
            ts = datetime.fromisoformat(d.get("timestamp", "").replace("Z", "+00:00")).timestamp()
        except Exception:
            continue
        if ts < since:
            continue
        if "SessionStart" in line and MARKER in line:
            return "fresh"
        if d.get("type") in ("user", "assistant", "attachment"):
            turn = True
    return "stale" if turn else "no turn yet"


def main():
    ap = argparse.ArgumentParser(description="Check resumed agents got groove's context again.")
    ap.add_argument("--since", type=float)
    ap.add_argument("--agents")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--claude-dir", default=os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"))
    a = ap.parse_args()
    since = a.since
    if since is None:
        state = os.environ.get("HERDR_PLUGIN_STATE_DIR") or os.path.join(
            os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "groove-herdr")
        since = (load_json(read(os.path.join(state, "last-restart.json"))) or {}).get("restarted_unix")
    if since is None:
        sys.exit("no restart recorded: pass --since")
    if a.agents:
        data = load_json(read(a.agents))
    else:
        p = subprocess.run(["herdr", "agent", "list"], capture_output=True, text=True)
        data = load_json(p.stdout) if p.returncode == 0 else None
    agents = [x for x in herdr_list(data, "agents") if x.get("agent") == "claude"]
    by_space = {}
    for ag in agents:
        root = groovespace_of(ag.get("foreground_cwd") or ag.get("cwd")) or "(no groovespace)"
        sid = (ag.get("agent_session") or {}).get("value")
        path = transcript(a.claude_dir, sid) if sid else None
        state = classify(path, since) if path else "no turn yet"
        entry = by_space.setdefault(root, {"fresh": 0, "no_turn_yet": [], "stale": []})
        name = ag.get("name") or ag.get("pane_id")
        if state == "fresh":
            entry["fresh"] += 1
        else:
            entry["stale" if state == "stale" else "no_turn_yet"].append(name)
    if a.json:
        print(json.dumps({"since": since, "groovespaces": by_space}, indent=2))
        return
    print("Claude agents since the restart at {}:".format(datetime.fromtimestamp(since).strftime("%H:%M:%S")))
    for root, e in sorted(by_space.items()):
        name = os.path.basename(root) if root.startswith("/") else root
        line = "  {}: {} fresh, {} no turn yet".format(name, e["fresh"], len(e["no_turn_yet"]))
        if e["stale"]:
            line += ", {} STALE ({})".format(len(e["stale"]), ", ".join(e["stale"][:8]))
        print(line)


if __name__ == "__main__":
    main()
