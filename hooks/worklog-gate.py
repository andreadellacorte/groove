#!/usr/bin/env python3
"""groove Stop hook: keep track of work as it happens (opt-in).

Off unless `.groove/index.md` sets `worklog.gate` to `on` or `strict` ($GROOVE_WORKLOG_GATE overrides it for one
session: grooveherdr's coordinator chat runs with it off). When on, it sends
the turn back once if the work isn't tracked, with the close-out steps:
  - a turn of MIN_TOOL_CALLS or more tool calls, in a session that hasn't touched today's Work log
  - uncommitted files in .groove/ or the graph folder that this session changed; .gitignore decides what git
    tracks (with `strict`, any uncommitted file in the repo this session changed counts). Not when the repo has no
    git identity: the session couldn't commit them, so the close-out says once that commits need one instead.
It does not check tasks. Silent outside groove repos. Python 3.9 compatible.

This session's files come from its transcript, since other sessions share the checkout and their uncommitted work
isn't this one's to commit:
  - files a writing tool named (Edit, Write, MultiEdit, NotebookEdit: file_path, notebook_path);
  - files a Bash command mentions, by path or file name, and task files whose ID one mentions;
  - what groove's own scripts report: the ID `task.py create` prints, and the decisions record for decisions.py.
Files changed only by something that doesn't say which file (another program, a subagent) aren't counted.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Set, Tuple

MIN_TOOL_CALLS = 5
WRITERS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
GROOVE_SCRIPTS = re.compile(r"\b(task|decisions)\.py\b")
TASK_FILE = re.compile(r"^([A-Za-z]+-\d+(?:\.\d+)*) - ")
DECISIONS = ".groove/memory/decisions.md"
sys.path.insert(0, os.path.join(os.environ.get("CLAUDE_PLUGIN_ROOT")
                                or os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib"))
from groove import config, get, git_identity, worker, worklog_gate  # noqa: E402


def uncommitted(root: str) -> List[str]:
    """Uncommitted paths, from `git status --porcelain -z -uall`: NUL-separated, so a name with spaces isn't quoted
    (every task file has spaces). A rename or copy entry carries the old path as one more field. -uall lists the files
    in untracked folders, and git leaves out what .gitignore ignores."""
    out = subprocess.run(["git", "-C", root, "status", "--porcelain", "-z", "-uall"], capture_output=True).stdout
    fields = out.decode("utf-8", "surrogateescape").split("\0")
    paths: List[str] = []
    i = 0
    while i < len(fields):
        entry, i = fields[i], i + 1
        if len(entry) < 4:
            continue
        if "R" in entry[:2] or "C" in entry[:2]:
            i += 1  # the path it was renamed or copied from
        paths.append(entry[3:])
    return paths


def result_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(c.get("text", "") for c in content if isinstance(c, dict))
    return ""


def is_prompt(entry: Dict[str, Any]) -> bool:
    """A prompt the session was given (typed, pasted, or sent by another session), which starts a turn: a user entry
    that isn't a tool's result, a compaction summary or one Claude Code adds itself."""
    if entry.get("type") != "user" or entry.get("isMeta") or entry.get("isCompactSummary"):
        return False
    content = (entry.get("message") or {}).get("content")
    if isinstance(content, str):
        return bool(content.strip())
    items = [c for c in content if isinstance(c, dict)] if isinstance(content, list) else []
    return any(c.get("type") == "text" for c in items) and not any(c.get("type") == "tool_result" for c in items)


def session_record(transcript: str) -> Tuple[int, Optional[float], Set[str], str]:
    """(tool calls in the current turn, the session's start time, files writing tools named, the text of its Bash
    commands and groove scripts' output). The calls are the current turn's, since the last prompt: a session that runs
    for days is always past MIN_TOOL_CALLS over its whole transcript, and its first turn after midnight was sent back
    however little it did."""
    calls = 0
    started: Optional[float] = None
    files: Set[str] = set()
    said: List[str] = []
    commands: Dict[Any, str] = {}
    with open(transcript, encoding="utf-8") as f:
        for line in f:
            calls += line.count('"type":"tool_use"')
            if '"user"' in line:
                try:
                    if is_prompt(json.loads(line)):
                        calls = 0  # a new turn
                except Exception:
                    pass
            if started is None and '"timestamp"' in line:
                try:
                    ts = json.loads(line)["timestamp"].replace("Z", "+00:00")
                    started = datetime.fromisoformat(ts).timestamp()
                except Exception:
                    pass
            if '"tool_use"' not in line and '"tool_result"' not in line:
                continue
            try:
                content = (json.loads(line).get("message") or {}).get("content")
            except Exception:
                continue
            for c in content if isinstance(content, list) else []:
                if not isinstance(c, dict):
                    continue
                if c.get("type") == "tool_use":
                    raw = c.get("input")
                    given: Dict[str, Any] = raw if isinstance(raw, dict) else {}
                    if c.get("name") in WRITERS:
                        files.update(v for k, v in given.items() if k in ("file_path", "notebook_path")
                                     and isinstance(v, str))
                    if isinstance(given.get("command"), str):
                        said.append(given["command"])
                        commands[c.get("id")] = given["command"]
                elif c.get("type") == "tool_result" and GROOVE_SCRIPTS.search(commands.get(c.get("tool_use_id"), "")):
                    said.append(result_text(c.get("content")))
    return calls, started, files, "\n".join(said)


def mine(path: str, root: str, files: Set[str], said: str) -> bool:
    """Whether this session changed `path` (repo-relative), by its transcript."""
    if os.path.realpath(os.path.join(root, path)) in files:
        return True
    name = os.path.basename(path)
    if path in said or name in said:
        return True
    task = TASK_FILE.match(name)
    if task and re.search(r"(?<![\w-])" + re.escape(task.group(1)) + r"(?![\w.-])", said, re.I):
        return True
    return path == DECISIONS and "decisions.py" in said


def main() -> None:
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
    inside = subprocess.run(["git", "-C", root, "rev-parse", "--git-dir"], capture_output=True, text=True,
                            encoding="utf-8", errors="replace")
    if inside.returncode != 0:
        return
    strict = gate == "strict"
    graph = get(cfg, "graph.path").strip("/")

    reasons: List[str] = []
    transcript = payload.get("transcript_path") or ""
    calls = 0
    started: Optional[float] = None
    files: Set[str] = set()
    said = ""
    if transcript and os.path.exists(transcript):
        calls, started, files, said = session_record(transcript)
        files = {os.path.realpath(os.path.join(root, os.path.expanduser(f))) for f in files}
    paths = [p for p in uncommitted(root) if not p.endswith(".DS_Store")]
    if not strict:
        paths = [p for p in paths if (p.startswith(".groove/") and not p.startswith(".groove/.cache/"))
                 or (graph and p.startswith(graph + "/"))]
    # only this session's: another session's uncommitted work in the same checkout isn't this one's to commit
    paths = [p for p in paths if mine(p, root, files, said)]
    # no identity: commits can't be made here, so uncommitted files aren't the session's to fix (and on macOS git
    # would make one up from the host name)
    identity = bool(git_identity(root)[1])
    if paths and identity:
        reasons.append("{} uncommitted path(s) this session changed: {}".format(len(paths), ", ".join(paths[:8])))

    today = date.today().isoformat()
    log = os.path.join(root, ".groove", "memory", "daily", today + ".md")
    if transcript and os.path.exists(transcript):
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
        template = get(cfg, "commits.template")
        steps.append("(3) commit locally in logical chunks{}; never push".format(
            ", each message as `{}` ({{subject}} is yours)".format(template) if template else ""))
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
