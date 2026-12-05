#!/usr/bin/env python3
"""Join groove's tasks with herdr's workspaces and agents, and flag the mismatches. Read-only.

The skill runs herdr (the installed binary is the authority on its syntax) and hands its JSON over:
    session_list.py --workspaces ws.json --agents agents.json      (a path, or - for stdin)
herdr's field names aren't pinned, so each record is read through the common spellings
(label/name/title, id/workspace_id, agent_status/state/status, workspace/workspace_id/workspaceId).

Prints the table from skills/session-list/SKILL.md. Exit 0, or 2 when the JSON can't be read.
"""
import argparse
import json
import os
import re
import sys

PLUGIN_ROOT = os.environ.get("CLAUDE_PLUGIN_ROOT") or os.path.abspath(os.path.join(os.path.dirname(__file__), *[".."] * 3))
sys.path.insert(0, os.path.join(PLUGIN_ROOT, "lib"))
from groove import config, get, is_done, project_root, read, tasks  # noqa: E402


def records(raw, *keys):
    """herdr's JSON as a list of dicts: a bare list, or the first list under one of `keys` / any key. herdr 0.9
    wraps its answer: {"id": ..., "result": {"workspaces": [...]}}, so look inside "result" first."""
    data = json.loads(raw) if raw.strip() else []
    if isinstance(data, dict) and isinstance(data.get("result"), dict):
        data = data["result"]
    if isinstance(data, dict):
        for k in keys + tuple(data):
            if isinstance(data.get(k), list):
                return [d for d in data[k] if isinstance(d, dict)]
        return []
    return [d for d in data if isinstance(d, dict)]


def field(d, *names, default=""):
    for n in names:
        if d.get(n) not in (None, ""):
            return str(d[n])
    return default


def load(arg):
    return sys.stdin.read() if arg == "-" else read(arg)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workspaces", required=True)
    ap.add_argument("--agents", default="")
    a = ap.parse_args()
    root = project_root()
    cfg = config(root)
    try:
        workspaces = records(load(a.workspaces), "workspaces", "items", "data")
        agents = records(load(a.agents), "agents", "items", "data") if a.agents else []
    except ValueError as e:
        print("session-list: herdr's output isn't JSON ({})".format(e), file=sys.stderr)
        sys.exit(2)

    prefix = re.search(r"^task_prefix:[ \t]*['\"]?([A-Za-z]+)", read(os.path.join(root, "backlog.config.yml")), re.M)
    task_label = re.compile(r"^({}-[\w.]+)$".format(prefix.group(1) if prefix else "[A-Za-z]+"), re.I)
    open_tasks = {str(t["id"]).lower(): t for t in tasks(root) if not is_done(t)}

    sessions = []
    for ws in workspaces:
        m = task_label.match(field(ws, "label", "name", "title"))
        if not m:
            continue  # not a task workspace
        ws_id = field(ws, "id", "workspace_id", "workspaceId")
        agent = next((ag for ag in agents if ws_id and field(ag, "workspace", "workspace_id", "workspaceId") == ws_id), {})
        sessions.append((m.group(1), field(agent, "agent_status", "state", "status", default="no agent")))

    limit = get(cfg, "herdr.max_active", "3")
    print("Sessions ({} of {} open)".format(len(sessions), limit))
    warnings, seen = [], set()
    for label, state in sessions:
        t = open_tasks.get(label.lower())
        seen.add(label.lower())
        if not t:
            warnings.append("⚠ workspace {} has no open task".format(label))
            continue
        report = os.path.exists(os.path.join(root, ".groove", "handoffs", "{}.md".format(t["id"])))
        where = t.get("worktree") or t.get("repo") or ""
        print("{:<10} {:<6} {:<9} {:<34} {}".format(t["id"], t.get("kind") or "-", state, str(t.get("title", ""))[:34],
                                                  ("report ✓  " if report else "") + where).rstrip())
    for tid, t in sorted(open_tasks.items()):
        if t.get("status") == "In Progress" and t.get("worktree") and tid not in seen:
            warnings.append("⚠ {} is In Progress with a worktree but no workspace — /groove:session-start {} to resume, "
                            "or park it".format(t["id"], t["id"]))
    try:
        if len(sessions) > int(limit):
            warnings.append("⚠ {} open, over herdr.max_active ({}): park one before starting another".format(len(sessions), limit))
    except ValueError:
        pass
    for w in warnings:
        print(w)


if __name__ == "__main__":
    main()
