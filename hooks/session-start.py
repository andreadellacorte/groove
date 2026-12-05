#!/usr/bin/env python3
"""groove SessionStart hook (also run by /groove:prime with --text).

Adds groove's context at session start, after /clear and after compaction:
  1. groove's rules (instructions/*.md in the plugin), budget-tested in tests/
  2. a few status lines computed from the repo (each one fails on its own, silently)
  3. .groove/IDENTITY.md, unless the repo's CLAUDE.md already imports it

No network calls. Silent outside groove repos (no .groove/index.md).
Python 3.9 compatible.
"""
import json
import os
import re
import sys
from datetime import date

PLUGIN_ROOT = os.environ.get("CLAUDE_PLUGIN_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()


def read(path, default=""):
    try:
        with open(path) as f:
            return f.read()
    except Exception:
        return default


def section_key(cfg, section, key, default=""):
    m = re.search(r"^" + section + r":[ \t]*\n((?:[ \t]+.*\n?)*)", cfg, re.M)
    v = re.search(r"^[ \t]+" + key + r":[ \t]*(\S+)", m.group(1), re.M) if m else None
    return v.group(1) if v else default


def top_key(cfg, key, default=""):
    v = re.search(r"^" + key + r":[ \t]*(\S+)", cfg, re.M)
    return v.group(1).strip("\"'") if v else default


def version_tuple(v):
    try:
        return tuple(int(x) for x in v.split(".")[:3])
    except Exception:
        return (0, 0, 0)


def plugin_version():
    try:
        return json.loads(read(os.path.join(PLUGIN_ROOT, ".claude-plugin", "plugin.json"))).get("version", "")
    except Exception:
        return ""


def rules(cfg):
    out = []
    for name in sorted(os.listdir(os.path.join(PLUGIN_ROOT, "instructions"))):
        if not name.endswith(".md"):
            continue
        text = read(os.path.join(PLUGIN_ROOT, "instructions", name)).strip()
        if name.endswith("keep-track.md"):
            gate = section_key(cfg, "worklog", "gate", "off")
            if gate not in ("on", "strict"):
                continue
            mode = "strict: any uncommitted file in the repo counts" if gate == "strict" else "only uncommitted groove files count"
            graph = section_key(cfg, "graph", "path")
            graph_line = ("\n- When a new person, team, product or resource comes up, add or update its node in {} with `/groove:graph-node`.".format(graph)
                          if graph else "")
            text = text.replace("{mode}", mode).replace("{graph}", graph_line)
        out.append(text)
    return "\n\n".join(out)


def legacy_setup():
    """True when the repo still carries the 0.x install (copied skills or hook scripts)."""
    skills = os.path.join(ROOT, ".agents", "skills")
    if os.path.isdir(skills) and any(n.startswith("groove") for n in os.listdir(skills)):
        return True
    return ".groove/hooks/claude/" in read(os.path.join(ROOT, ".claude", "settings.json"))


def status_lines(cfg):
    lines = []

    def add(fn):
        try:
            line = fn()
            if line:
                lines.append("- " + line)
        except Exception:
            pass

    def version():
        installed, repo = plugin_version(), top_key(cfg, "groove-version", "0.0.0")
        if legacy_setup() or version_tuple(repo) < (1, 0, 0):
            return "This repo still has the groove 0.x setup. Run `/groove:admin-update` to move it to the plugin."
        if installed and version_tuple(repo) < version_tuple(installed):
            return "groove {} is installed but this repo is at {}. Run `/groove:admin-update` to apply its migrations.".format(installed, repo)
        return ""

    def today_log():
        path = os.path.join(ROOT, ".groove", "memory", "daily", date.today().isoformat() + ".md")
        if not os.path.exists(path):
            return "Today's log: not started (`/groove:daily-start` creates it)."
        text = read(path)
        work = text.split("## Work log", 1)[1] if "## Work log" in text else ""
        entries = len(re.findall(r"^### ", work, re.M))
        return "Today's log: {} Work log {}.".format(entries, "entry" if entries == 1 else "entries")

    def pending_capture():
        text = read(os.path.join(ROOT, ".groove", ".cache", "pending-capture.md"))
        if not text.strip():
            return ""
        m = re.search(r"^# Pending capture — (.*)$", text, re.M)
        return "Unsaved session capture from {}: review it with `/groove:memory-log-daily` or `/groove:work-compound`.".format(
            m.group(1) if m else "a previous session")

    def tasks():
        storage = section_key(cfg, "tasks", "storage") or "none"
        if storage == "none":
            return ""
        if storage != "backlog":
            return "Tasks: {} isn't supported since groove 2.0. Run `/groove:admin-update` to move to Backlog.md.".format(storage)
        # Read Backlog.md's task files directly: fast, and no CLI needed.
        folder = os.path.join(ROOT, ".groove", "tasks", "tasks")
        counts = {}
        for name in os.listdir(folder) if os.path.isdir(folder) else []:
            if name.endswith(".md"):
                m = re.search(r"^status:[ \t]*['\"]?([^'\"\n]+)", read(os.path.join(folder, name))[:2000], re.M)
                status = m.group(1).strip() if m else "?"
                counts[status] = counts.get(status, 0) + 1
        parts = ["{} {}".format(counts[s], s) for s in ("In Progress", "To Do") if counts.get(s)]
        return "Tasks: " + (", ".join(parts) if parts else "none open") + " (`/groove:task-list` for details)."

    def graph():
        path = section_key(cfg, "graph", "path")
        if not path:
            return ""
        full = os.path.join(ROOT, path)
        nodes = sum(1 for d, _, fs in os.walk(full) for f in fs if f.endswith(".md") and f != "README.md")
        return "Graph: {} ({} nodes).".format(path, nodes)

    for fn in (version, today_log, pending_capture, tasks, graph):
        add(fn)
    return "## Status\n" + "\n".join(lines) if lines else ""


def identity():
    path = os.path.join(ROOT, ".groove", "IDENTITY.md")
    text = read(path).strip()
    if not text:
        return ""
    for claude_md in (os.path.join(ROOT, "CLAUDE.md"), os.path.join(ROOT, ".claude", "CLAUDE.md")):
        if re.search(r"^@\.groove/IDENTITY\.md\s*$", read(claude_md), re.M):
            return ""  # Claude Code loads it through the import
    return "## Identity (.groove/IDENTITY.md)\n\n" + text


def build():
    cfg = read(os.path.join(ROOT, ".groove", "index.md"))
    if not cfg:
        return ""
    parts = ["<!-- groove {} -->".format(plugin_version())]
    for fn in (lambda: rules(cfg), lambda: status_lines(cfg), identity):
        try:
            part = fn()
            if part:
                parts.append(part)
        except Exception:
            pass
    return "\n\n".join(parts)


def main():
    text = build()
    if not text:
        if "--text" in sys.argv:
            print("groove: no .groove/index.md here. Run /groove:admin-install to set this repo up.")
        return
    if "--text" in sys.argv:
        print(text)
    else:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass  # never block or break a session
