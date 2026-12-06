#!/usr/bin/env python3
"""Join groove's tasks with herdr's tabs, spaces and agents, and flag the mismatches. Read-only.

The skill runs herdr (the installed binary is the authority on its syntax) and hands its JSON over:
    session_list.py --tabs tabs.json --workspaces ws.json --agents agents.json      (a path, or - for stdin)
A task session is a tab labelled with a task ID, in any space. groove before 2.2 gave each task its own space
(a herdr workspace labelled with the task ID), so a workspace with such a label still counts until it's parked.
herdr's field names aren't pinned, so each record is read through the common spellings
(label/name/title, tab_id/id, workspace_id/id, agent_status/state/status).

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


def worktree_path(t):
    """The task's worktree path, or "" when it runs in the repo itself. `worktree: true` asks session-start for
    a worktree that doesn't exist yet."""
    w = str(t.get("worktree") or "").strip()
    return "" if w.lower() in ("", "true", "false", "yes", "no", "on", "off") else w


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tabs", default="")
    ap.add_argument("--workspaces", default="")
    ap.add_argument("--agents", default="")
    a = ap.parse_args()
    if not (a.tabs or a.workspaces):
        ap.error("give --tabs (herdr tab list), and --workspaces (herdr workspace list) for space names")
    root = project_root()
    cfg = config(root)
    try:
        tabs = records(load(a.tabs), "tabs", "items", "data") if a.tabs else []
        workspaces = records(load(a.workspaces), "workspaces", "items", "data") if a.workspaces else []
        agents = records(load(a.agents), "agents", "items", "data") if a.agents else []
    except ValueError as e:
        print("session-list: herdr's output isn't JSON ({})".format(e), file=sys.stderr)
        sys.exit(2)

    prefix = re.search(r"^task_prefix:[ \t]*['\"]?([A-Za-z]+)", read(os.path.join(root, "backlog.config.yml")), re.M)
    # a task ID: the prefix, a dash and a number, with .NN for subtasks. Tabs carry the user's own names too
    # (e.g. "oi-ops"), so a label must look like an ID, not just like "word-word".
    task_label = re.compile(r"^({}-\d+(?:\.\d+)*)$".format(prefix.group(1) if prefix else "[A-Za-z]+"), re.I)
    open_tasks = {str(t["id"]).lower(): t for t in tasks(root) if not is_done(t)}
    space_names = {field(w, "workspace_id", "id", "workspaceId"): field(w, "label", "name", "title") for w in workspaces}

    def agent_state(task_id, key, value):
        mine = [ag for ag in agents if value and field(ag, *key) == value]
        ag = next((x for x in mine if field(x, "name").lower() == task_id.lower()), mine[0] if mine else {})
        state = field(ag, "agent_status", "state", "status", default="no agent")
        # the same words grooveherdr uses; `done` is for tasks
        return {"blocked": "asking", "done": "unread", "unknown": "idle"}.get(state, state)

    sessions = {}  # task id (lowercase) -> (label, kind of session, space, agent state)
    for tab in tabs:
        m = task_label.match(field(tab, "label", "name", "title"))
        if m and m.group(1).lower() not in sessions:
            ws_id = field(tab, "workspace_id", "workspace", "workspaceId")
            sessions[m.group(1).lower()] = (m.group(1), "tab", space_names.get(ws_id) or ws_id or "?",
                                           agent_state(m.group(1), ("tab_id", "tab", "tabId"), field(tab, "tab_id", "id", "tabId")))
    for ws in workspaces:  # a task's own space, from groove before 2.2
        m = task_label.match(field(ws, "label", "name", "title"))
        if m and m.group(1).lower() not in sessions:
            sessions[m.group(1).lower()] = (m.group(1), "workspace", "own space", agent_state(
                m.group(1), ("workspace_id", "workspace", "workspaceId"), field(ws, "workspace_id", "id", "workspaceId")))

    limit = get(cfg, "herdr.max_active", "3")
    print("Sessions ({} of {} open)".format(len(sessions), limit))
    warnings = []
    for tid, (label, kind, space, state) in sessions.items():
        t = open_tasks.get(tid)
        if not t:
            warnings.append("⚠ {} {} has no open task".format(kind, label))
            continue
        report = os.path.exists(os.path.join(root, ".groove", "handoffs", "{}.md".format(t["id"])))
        where = worktree_path(t) or t.get("repo") or ""
        print("{:<10} {:<6} {:<9} {:<34} {:<16} {}".format(t["id"], t.get("kind") or "-", state, str(t.get("title", ""))[:34],
                                                         space[:16], ("report ✓  " if report else "") + where).rstrip())
    for tid, t in sorted(open_tasks.items()):
        brief = os.path.exists(os.path.join(root, ".groove", "handoffs", "{}.brief.md".format(t["id"])))
        if t.get("status") == "In Progress" and (brief or worktree_path(t) or t.get("session")) and tid not in sessions:
            # session-start resumes only a task that recorded its worker's Claude session; otherwise it starts anew
            how = "resume it" if t.get("session") else "start a new session"
            warnings.append("⚠ {} is In Progress and had a session, but has no tab — /groove:session-start {} to "
                            "{}, or park it".format(t["id"], t["id"], how))
    try:
        if len(sessions) > int(limit):
            warnings.append("⚠ {} open, over herdr.max_active ({}): park one before starting another".format(len(sessions), limit))
    except ValueError:
        pass
    for w in warnings:
        print(w)


if __name__ == "__main__":
    main()
