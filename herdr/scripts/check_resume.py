#!/usr/bin/env python3
"""After a herdr restart: did the Claude agents herdr resumed get groove's context again?

For every Claude agent herdr lists (`herdr agent list`), it finds the agent's transcript from its session id
and looks for a SessionStart hook entry written after the restart that carries groove's context. Results are
grouped by groovespace. An agent that hasn't been resumed yet, or whose groove doesn't add its context on
resume (groove before the #30 fix), shows as "no fresh context".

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


def fresh_context(path, since):
    """True when the transcript has a SessionStart entry with groove's context written after `since`."""
    for line in read(path).splitlines():
        if "SessionStart" not in line or MARKER not in line:
            continue
        try:
            d = json.loads(line)
            ts = datetime.fromisoformat(d.get("timestamp", "").replace("Z", "+00:00")).timestamp()
        except Exception:
            continue
        if ts >= since:
            return True
    return False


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
        ok = bool(path and fresh_context(path, since))
        entry = by_space.setdefault(root, {"fresh": 0, "stale": []})
        if ok:
            entry["fresh"] += 1
        else:
            entry["stale"].append(ag.get("name") or ag.get("pane_id"))
    if a.json:
        print(json.dumps({"since": since, "groovespaces": by_space}, indent=2))
        return
    print("Claude agents since the restart at {}:".format(datetime.fromtimestamp(since).strftime("%H:%M:%S")))
    for root, e in sorted(by_space.items()):
        stale = e["stale"]
        print("  {}: {} with fresh groove context, {} without{}".format(
            os.path.basename(root) if root.startswith("/") else root, e["fresh"], len(stale),
            " ({})".format(", ".join(stale[:8])) if stale else ""))


if __name__ == "__main__":
    main()
