#!/usr/bin/env python3
"""groove Stop hook: keep track of work as it happens (opt-in).

Off unless `.groove/index.md` sets `worklog.gate` to `on` or `strict`. When on, it sends
the turn back once if the work isn't tracked, with the close-out steps:
  - a session of MIN_TOOL_CALLS or more tool calls that hasn't touched today's Work log
  - uncommitted .groove/memory or .groove/tasks files that the git.* strategy commits
    (with `strict`, any uncommitted file in the repo counts)
It does not check tasks. Silent outside groove repos. Python 3.9 compatible.
"""
import json
import os
import re
import subprocess
import sys
from datetime import date, datetime

MIN_TOOL_CALLS = 5


def section_key(cfg, section, key, default):
    m = re.search(r"^" + section + r":[ \t]*\n((?:[ \t]+.*\n?)*)", cfg, re.M)
    v = re.search(r"^[ \t]+" + key + r":[ \t]*([\w./-]+)", m.group(1), re.M) if m else None
    return v.group(1) if v else default


def main():
    root = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    index = os.path.join(root, ".groove", "index.md")
    if not os.path.exists(index):
        return
    try:
        payload = json.load(sys.stdin)
    except Exception:
        payload = {}
    if payload.get("stop_hook_active"):
        return  # loop guard: already sent back once this turn
    cfg = open(index).read()
    gate = section_key(cfg, "worklog", "gate", "off")
    if gate not in ("on", "strict"):
        return
    inside = subprocess.run(["git", "-C", root, "rev-parse", "--git-dir"], capture_output=True, text=True)
    if inside.returncode != 0:
        return
    strict = gate == "strict"
    mem = section_key(cfg, "git", "memory", "ignore-all")
    tasks = section_key(cfg, "git", "tasks", "ignore-all")
    graph = section_key(cfg, "graph", "path", "").strip("/")

    reasons = []
    # -uall lists files inside untracked folders, so a new .groove/ isn't missed
    status = subprocess.run(["git", "-C", root, "status", "--porcelain", "-uall"],
                            capture_output=True, text=True).stdout.splitlines()
    paths = [line[3:] for line in status if not line.endswith(".DS_Store")]
    if not strict:
        keep = []
        for p in paths:
            if p.startswith(".groove/memory/") and mem == "commit-all":
                keep.append(p)
            elif p.startswith(".groove/memory/") and mem == "hybrid" and not p.startswith(".groove/memory/sessions/"):
                keep.append(p)
            elif p.startswith(".groove/tasks/") and tasks == "commit-all":
                keep.append(p)
            elif graph and not graph.startswith(".groove/") and p.startswith(graph + "/") and mem != "ignore-all":
                keep.append(p)
        paths = keep
    if paths:
        reasons.append("{} uncommitted path(s): {}".format(len(paths), " ".join(paths[:8])))

    today = date.today().isoformat()
    log = os.path.join(root, ".groove", "memory", "daily", today + ".md")
    transcript = payload.get("transcript_path") or ""
    if transcript and os.path.exists(transcript):
        calls, started = 0, None
        with open(transcript) as f:
            for line in f:
                calls += line.count('"type":"tool_use"')
                if started is None and '"timestamp"' in line:
                    try:
                        ts = json.loads(line)["timestamp"].replace("Z", "+00:00")
                        started = datetime.fromisoformat(ts).timestamp()
                    except Exception:
                        pass
        if calls >= MIN_TOOL_CALLS:
            if not os.path.exists(log):
                reasons.append("no daily log for {} yet".format(today))
            elif started and os.path.getmtime(log) < started:
                reasons.append("today's Work log has no entry from this session")
    if not reasons:
        return

    commit = mem != "ignore-all" or tasks == "commit-all" or strict
    step2 = "(2) update or create the matching task"
    if graph:
        step2 += ", and add or update a node in {}/ for any new person, team, product or resource (/groove:graph-node)".format(graph)
    steps = [
        "(1) add or update this thread's entry under ## Work log in .groove/memory/daily/{}.md "
        "(create the file and section if missing): what was done and for whom, artefacts (paths, links), "
        "decisions, and what is still open. One entry per thread of work; update it when the thread continues".format(today),
        step2,
    ]
    if commit:
        steps.append("(3) commit locally in logical chunks; never push")
    print(json.dumps({"decision": "block", "reason":
        "groove worklog-gate: work is not tracked yet ({}). Close out: {}. This gate does not check tasks. "
        "If the session did nothing worth recording, say so in one line and stop.".format("; ".join(reasons), "; ".join(steps))}))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass  # a broken gate must never block a session
