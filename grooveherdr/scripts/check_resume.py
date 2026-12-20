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
  reloaded    stale by its context, but sent `/reload-plugins` since the upgrade (--reload): its hooks and skills
              are the installed groove's; groove's session context arrives with /clear or a restart
Stale agents are listed with the version they have and the one installed.

--reload sends `/reload-plugins` to every stale agent that's idle and ready, with no text typed in its input. It
costs no turn: Claude Code reloads the plugins, hooks and skills included (from the installed version's folder), and
the session stays idle. It doesn't re-run SessionStart, so groove's context in the conversation stays the old one
until /clear or a restart. A working agent, one asking something, or one with a draft is left alone and listed.

Usage: check_resume.py [--since UNIX_TIME] [--agents FILE] [--json] [--reload]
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
import reloadturns  # noqa: E402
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


def reloaded_path():
    return os.path.join(dirs.state_dir(), "reloaded.json")


def collect(since, claude_dir, data):
    """{groovespace root: {fresh, no_turn_yet, stale, reloaded, installed, stale_agents}} for `herdr agent list` data.
    `stale_agents`: [{name, pane_id, session, have, status, ready}], for --reload and the daily brief."""
    plugins = os.path.join(claude_dir, "plugins")
    reloaded = load_json(read(reloaded_path())) or {}
    by_space = {}
    for ag in [x for x in herdr_list(data, "agents") if x.get("agent") == "claude"]:
        root = groovespace_of(ag.get("foreground_cwd") or ag.get("cwd")) or "(no groovespace)"
        sid = (ag.get("agent_session") or {}).get("value")
        path = transcript(claude_dir, sid) if sid else None
        installed = plugin_versions(plugins, root)[0] if root != "(no groovespace)" else ""
        # outside a groovespace there's no groove to be on: never stale, so --reload leaves it alone (#163)
        state = "fresh" if root == "(no groovespace)" else classify(path, since, installed) if path else "no turn yet"
        entry = by_space.setdefault(root, {"fresh": 0, "no_turn_yet": [], "stale": [], "reloaded": [],
                                           "installed": installed, "stale_agents": []})
        name = ag.get("name") or ag.get("pane_id")
        have = last_version(path) if path else ""
        if state == "stale" and sid and reloaded.get(sid) == (installed or "?"):
            entry["reloaded"].append(name)  # its hooks and skills are the installed groove's already
        elif state == "fresh":
            entry["fresh"] += 1
        elif state == "stale":
            entry["stale"].append("{} (groove {})".format(name, have) if have and installed else name)
            entry["stale_agents"].append({"name": name, "pane_id": ag.get("pane_id"), "session": sid, "have": have,
                                          "status": ag.get("agent_status"), "seq": reloadturns.seq_of(ag),
                                          # herdr reports readiness only for agents it has a name for (null otherwise)
                                          "ready": ag.get("interactive_ready") is not False})
        else:
            entry["no_turn_yet"].append(name)
    return by_space


def reload_stale(by_space):
    """Send /reload-plugins to each stale agent that's idle, ready and has nothing typed. Lines saying what was done."""
    import relay
    reloaded = load_json(read(reloaded_path())) or {}
    lines, read_before = [], {}
    for root, e in sorted(by_space.items()):
        for ag in e["stale_agents"]:
            why = ("it's " + str(ag["status"])) if ag["status"] not in ("idle", "done") else \
                "not ready" if not ag["ready"] else \
                "it has text typed and not sent yet" if relay.unsent(relay.screen_of(ag["pane_id"])) else ""
            if why:
                lines.append("left {}: {}".format(ag["name"], why))
                continue
            if not relay.herdr_call("agent", "prompt", ag["pane_id"], "/reload-plugins")[0]:
                lines.append("couldn't reach {}".format(ag["name"]))
                continue
            if ag["status"] == "idle":
                read_before[ag["pane_id"]] = ag.get("seq") or 0
            if ag["session"]:
                reloaded[ag["session"]] = e["installed"] or "?"  # unknown still counts: once, not every run (#163)
            lines.append("reloaded {} (groove {} → {})".format(ag["name"], ag["have"] or "?", e["installed"] or "?"))
    try:
        with open(reloaded_path(), "w", encoding="utf-8") as f:
            json.dump(reloaded, f, indent=2)
    except OSError:
        pass
    reloadturns.settle(read_before)  # sessions that were read stay read (#189)
    return lines


def main():
    ap = argparse.ArgumentParser(description="Check resumed agents got groove's context again.")
    ap.add_argument("--since", type=float)
    ap.add_argument("--agents")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--reload", action="store_true",
                    help="send /reload-plugins to stale agents that are idle, ready and have nothing typed")
    ap.add_argument("--claude-dir", default=os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"))
    a = ap.parse_args()
    since = a.since
    if since is None:
        state = dirs.state_dir()
        since = (load_json(read(os.path.join(state, "last-restart.json"))) or {}).get("restarted_unix")
    if since is None:
        since = server_started()  # a restart done by hand, not by restart_herdr.py (#85)
    if a.agents:
        data = load_json(read(a.agents))
    else:
        p = subprocess.run(["herdr", "agent", "list"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        data = load_json(p.stdout) if p.returncode == 0 else None
    by_space = collect(since, a.claude_dir, data)
    if a.reload:
        print("\n".join(reload_stale(by_space)) or "no stale agents")
        return
    if a.json:
        print(json.dumps({"since": since, "groovespaces": by_space}, indent=2))
        return
    print("Claude agents{}:".format(" since the restart at " + datetime.fromtimestamp(since).strftime("%Y-%m-%d %H:%M:%S")
                                     if since else " (no restart known: by groove version only)"))
    for root, e in sorted(by_space.items()):
        name = os.path.basename(root) if root.startswith("/") else root
        line = "  {}: {} fresh, {} no turn yet".format(name, e["fresh"], len(e["no_turn_yet"]))
        if e["reloaded"]:
            line += ", {} reloaded ({})".format(len(e["reloaded"]), ", ".join(e["reloaded"][:8]))
        if e["stale"]:
            line += ", {} STALE ({}){}".format(len(e["stale"]), ", ".join(e["stale"][:8]),
                                               "; installed: groove " + e["installed"] if e["installed"] else "")
        print(line)


if __name__ == "__main__":
    main()
