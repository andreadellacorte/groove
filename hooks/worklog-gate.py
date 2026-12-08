#!/usr/bin/env python3
"""groove Stop hook: keep track of work as it happens (opt-in).

Off unless `.groove/index.md` sets `worklog.gate` to `on` or `strict` ($GROOVE_WORKLOG_GATE overrides it for one
session: grooveherdr's coordinator chat runs with it off). When on, it sends
the turn back once if the work isn't tracked, with the close-out steps:
  - a session of MIN_TOOL_CALLS or more tool calls that hasn't touched today's Work log
  - uncommitted files in .groove/ or the graph folder; .gitignore decides what git tracks
    (with `strict`, any uncommitted file in the repo counts). Not when the repo has no git identity: the session
    couldn't commit them, so the close-out says once that commits need one instead.
It does not check tasks. Silent outside groove repos. Python 3.9 compatible.
"""
import json
import os
import subprocess
import sys
from datetime import date, datetime

MIN_TOOL_CALLS = 5
sys.path.insert(0, os.path.join(os.environ.get("CLAUDE_PLUGIN_ROOT")
                                or os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib"))
from groove import config, get, git_identity, worker, worklog_gate  # noqa: E402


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
    if worker(root):
        return  # a worker in a task's worktree: its record belongs in the hub (#22)
    cfg = config(root)
    gate = worklog_gate(cfg)
    if gate not in ("on", "strict"):
        return
    inside = subprocess.run(["git", "-C", root, "rev-parse", "--git-dir"], capture_output=True, text=True)
    if inside.returncode != 0:
        return
    strict = gate == "strict"
    graph = get(cfg, "graph.path").strip("/")

    reasons = []
    # -uall lists files inside untracked folders, so a new .groove/ isn't missed. git leaves out
    # what .gitignore ignores, so the repo's own ignore rules decide what counts.
    status = subprocess.run(["git", "-C", root, "status", "--porcelain", "-uall"],
                            capture_output=True, text=True).stdout.splitlines()
    paths = [line[3:] for line in status if not line.endswith(".DS_Store")]
    if not strict:
        paths = [p for p in paths if (p.startswith(".groove/") and not p.startswith(".groove/.cache/"))
                 or (graph and p.startswith(graph + "/"))]
    # no identity: commits can't be made here, so uncommitted files aren't the session's to fix (and on macOS git
    # would make one up from the host name)
    identity = bool(git_identity(root)[1])
    if paths and identity:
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

    # Offer the commit step only when git tracks groove's logs here (or in strict mode).
    ignored = subprocess.run(["git", "-C", root, "check-ignore", "-q", os.path.relpath(log, root)],
                             capture_output=True).returncode == 0
    commit = strict or not ignored
    step2 = "(2) update or create the matching task"
    if graph:
        step2 += ", and add or update a node in {}/ for any new person, team, product or resource (/groove:graph-node)".format(graph)
    steps = [
        "(1) add or update this thread's `### <thread>` entry under ## Work log in .groove/memory/daily/{}.md "
        "(create the file and section if missing): what was done and for whom, artefacts (paths, links), "
        "decisions, and what is still open. One entry per thread of work; update it when the thread continues".format(today),
        step2,
    ]
    if commit and identity:
        steps.append("(3) commit locally in logical chunks; never push")
    elif commit:
        steps.append("(3) don't commit: this repo has no git identity, so tell the user once that commits need one "
                     "(/groove:admin-install suggests one, or git config user.name / user.email)")
    print(json.dumps({"decision": "block", "reason":
        "groove worklog-gate: work is not tracked yet ({}). Close out: {}. This gate does not check tasks. "
        "If the session did nothing worth recording, say so in one line and stop.".format("; ".join(reasons), "; ".join(steps))}))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass  # a broken gate must never block a session
