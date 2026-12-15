"""Shared readers for groove's hooks and skill scripts: the repo config and the Backlog.md task files.

Standard library only, Python 3.9 compatible, no network. Readers never raise on a missing or malformed file:
they return empty values, so a hook can't break a session.

Import it from a hook or script with:
    sys.path.insert(0, os.path.join(<plugin root>, "lib")); import groove
"""
from __future__ import annotations

import glob
import io
import json
import os
import re
import shutil
import subprocess
import sys
from typing import Any, Dict, List, Optional, Tuple

# A frontmatter block, a task, a decision: dicts of strings, lists and nested dicts, as the files have them.
Frontmatter = Dict[str, Any]
Task = Dict[str, Any]
Decision = Dict[str, Any]

# Windows consoles default to a legacy code page, where printing ✓ or ✗ crashes a script (#66).
for _stream in (sys.stdout, sys.stderr):
    try:
        if isinstance(_stream, io.TextIOWrapper) and (_stream.encoding or "").lower().replace("-", "") != "utf8":
            _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

PLUGIN_ROOT = os.environ.get("CLAUDE_PLUGIN_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Keys groove 1.x had and 2.0 dropped; admin-doctor flags them, the 1.x → 2.0 migration removes them.
DROPPED_KEYS = ["tasks.storage", "tasks.backend", "tasks.list_limit", "tasks.analyse_limit", "memory.review_days",
                "git.memory", "git.tasks", "git.hooks", "herdr.worktree_root"]


# creationflags for every command: on Windows no console window of its own (CREATE_NO_WINDOW), which a process with no
# visible console would otherwise flash on screen for each git call; 0 (no flags) on Linux and macOS. grooveherdr's
# twin is procs.NO_WINDOW.
NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
# What cmd.exe, which runs a .cmd or .bat file, reads in its arguments however they're quoted
CMD_SPECIAL = re.compile(r'["&|<>^%!()\r\n]')


def resolve(argv: List[str]) -> List[str]:
    """argv, with its program as the full path of a .cmd or .bat file when that's what it is on Windows (npm's
    backlog.cmd, claude.cmd): subprocess finds only .exe files on PATH (#91). Only when no argument has a character
    cmd.exe would read: otherwise argv as it is. grooveherdr's twin is procs.resolve."""
    cmd = list(argv)
    if sys.platform != "win32" or not cmd:
        return cmd
    found = shutil.which(cmd[0])
    if found and found.lower().endswith((".cmd", ".bat")) and not any(CMD_SPECIAL.search(a) for a in cmd[1:]):
        cmd[0] = found
    return cmd


def read(path: str, default: str = "") -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except Exception:
        return default


def project_root(start: Optional[str] = None) -> str:
    """The repo groove works in: $CLAUDE_PROJECT_DIR, else the git top level, else the current folder."""
    if os.environ.get("CLAUDE_PROJECT_DIR"):
        return os.environ["CLAUDE_PROJECT_DIR"]
    start = start or os.getcwd()
    try:
        r = subprocess.run(["git", "-C", start, "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace",
                           stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    except Exception:
        pass
    return start


def capture(cmd: List[str], cwd: Optional[str] = None, timeout: float = 60) -> Tuple[int, str]:
    """(exit code, stdout and stderr, stripped) of a command with no stdin; (127, the error) when it can't run."""
    try:
        r = subprocess.run(resolve(cmd), cwd=cwd, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL,
                           creationflags=NO_WINDOW, timeout=timeout)
        return r.returncode, (r.stdout + r.stderr).strip()
    except Exception as e:
        return 127, str(e)


def plugin_version() -> str:
    try:
        return str(json.loads(read(os.path.join(PLUGIN_ROOT, ".claude-plugin", "plugin.json"))).get("version", ""))
    except Exception:
        return ""


def version_tuple(v: object) -> Tuple[int, ...]:
    try:
        return tuple(int(x) for x in str(v).split(".")[:3])
    except Exception:
        return (0, 0, 0)


# ---- a small YAML subset: what groove's index.md and Backlog.md's frontmatter use -------------------

BLOCK = re.compile(r"^([|>])([+-]?)[1-9]?([+-]?)$")


def _unquote_double(v: str) -> str:
    return re.sub(r'\\(["\\/])', r"\1", v)


def _scalar(v: str) -> Any:
    v = v.split(" #")[0].strip() if not v.strip().startswith(("'", '"')) else v.strip()
    if len(v) >= 2 and v[0] == v[-1] == "'":
        return v[1:-1].replace("''", "'")
    if len(v) >= 2 and v[0] == v[-1] == '"':
        return _unquote_double(v[1:-1])
    if v.startswith("[") and v.endswith("]"):
        return [_scalar(x) for x in v[1:-1].split(",") if x.strip()]
    return v


def _closed(v: str) -> bool:
    """A quoted scalar that ends on this line."""
    rest = v[1:]  # after the opening quote
    if v[:1] == "'":  # '' inside is a quote, so it closes on an odd run of quotes: '' and 'it''s' are closed
        return rest.endswith("'") and (len(rest) - len(rest.rstrip("'"))) % 2 == 1
    if v[:1] == '"':  # \" inside is a quote
        return rest.endswith('"') and (len(rest) - 1 - len(rest[:-1].rstrip("\\"))) % 2 == 0
    return True


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def _block(lines: List[str], i: int, parent: int, style: str, chomp: str) -> Tuple[str, int]:
    """A block scalar's value: the lines after `key: >` (or |) indented deeper than the key. (value, next index)."""
    body = []
    while i < len(lines) and (not lines[i].strip() or _indent(lines[i]) > parent):
        body.append(lines[i])
        i += 1
    trailing = 0
    while body and not body[-1].strip():
        body.pop()
        trailing += 1
    cut = min((_indent(l) for l in body if l.strip()), default=0)
    rows = [l[cut:].rstrip() if l.strip() else "" for l in body]
    if style == "|":
        text = "\n".join(rows)
    else:  # folded: a single line break becomes a space, an empty line a line break
        parts: List[str] = []
        for r in rows:
            parts.append("\n" if not r else (" " + r if parts and parts[-1] != "\n" else r))
        text = "".join(parts)
    if not text:
        return "", i
    return text + ("" if chomp == "-" else "\n" * (1 + trailing if chomp == "+" else 1)), i


def frontmatter(text: str) -> Frontmatter:
    """Top-level keys of a `---` block, one level of nesting (`section:` then indented `key: value`), and
    block lists (`- item`). Values are strings or lists of strings. A value can also span lines: a block scalar
    (`key: >`, `>-`, `|`, `|-`, … then indented lines, as Backlog.md writes a long title), a plain value that
    goes on in indented lines, or a quoted one that closes on a later line."""
    m = re.match(r"﻿?---[ \t]*\n(.*?)\n---[ \t]*(\n|$)", text, re.S)
    if not m:
        return {}
    out: Frontmatter = {}
    section: Optional[str] = None
    last: Optional[Tuple[Frontmatter, str]] = None  # (dict, key) the next "- item" belongs to
    plain = None                          # (dict, key, indent) of a plain value an indented line continues
    lines = m.group(1).splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        item = re.match(r"^[ \t]*-[ \t]+(.*)$", line)
        if item and last and not plain:
            d, k = last
            if not isinstance(d.get(k), list):
                d[k] = []
            d[k].append(_scalar(item.group(1)))
            continue
        if plain and _indent(line) > plain[2]:
            d, k, _ = plain
            d[k] = "{} {}".format(d[k], line.strip()) if d[k] else line.strip()
            continue
        plain = None
        kv = re.match(r"^([ \t]*)([\w-]+):[ \t]*(.*)$", line)
        if not kv:
            continue
        indent, key, value = kv.groups()
        parent: Optional[Frontmatter] = out[section] if indent and section is not None else None  # an indented key's section
        nested = parent is not None
        target = parent if parent is not None else out
        v = value.strip()
        block = BLOCK.match(v.split(" #")[0].strip()) if v[:1] in "|>" else None
        if block:
            target[key], i = _block(lines, i, len(indent), block.group(1), block.group(2) or block.group(3))
            last = (target, key)
            if not nested:
                section = None
            continue
        if v[:1] in "'\"" and not _closed(v):
            while i < len(lines) and not _closed(v):
                v = "{} {}".format(v, lines[i].strip())
                i += 1
        if parent is not None:
            parent[key] = _scalar(v) if v else ""
            last = (parent, key)
            plain = (parent, key, len(indent)) if v and v[:1] not in "'\"[" else None
        elif not v:
            out[key], section, last = {}, key, (out, key)
        else:
            out[key], section, last = _scalar(v), None, (out, key)
            plain = (out, key, 0) if v[:1] not in "'\"[" else None
    return out


# ---- config -----------------------------------------------------------------------------------------

def config(root: Optional[str] = None) -> Frontmatter:
    """.groove/index.md frontmatter as a dict; {} when the repo has no groove."""
    return frontmatter(read(os.path.join(root or project_root(), ".groove", "index.md")))


def get(cfg: Frontmatter, dotted: str, default: Any = "") -> Any:
    """get(cfg, "worklog.gate", "off")"""
    node = cfg
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return default
        node = node[part]
    return node if node not in ("", None, {}) else default


def worklog_gate(cfg: Frontmatter) -> str:
    """The worklog gate for this session: $GROOVE_WORKLOG_GATE (off | on | strict) when set, so a session can opt
    out (grooveherdr's coordinator starts its chat with it off), else worklog.gate in the config, else off."""
    env = os.environ.get("GROOVE_WORKLOG_GATE", "").strip().lower()
    return env if env in ("off", "on", "strict") else get(cfg, "worklog.gate", "off")


def commit_message(subject: str, cfg: Frontmatter) -> str:
    """A commit message in the repo's convention: `commits.template` in the config, with {subject} standing for the
    message groove would write (a template without it is added as a suffix). No template: the subject."""
    template = str(get(cfg, "commits.template") or "").strip()
    if not template:
        return subject
    return template.replace("{subject}", subject) if "{subject}" in template else "{} {}".format(subject, template)


def git_identity(root: Optional[str] = None) -> Tuple[str, str]:
    """(name, email) this repo commits as, when one is set: git's environment variables or its config (includeIf
    rules too). email is "" when none is set. Not `git var`: on macOS git makes one up from the host name, and a
    commit goes out under it."""
    def conf(key: str) -> str:
        try:
            r = subprocess.run(["git", "-C", root or project_root(), "config", "--get", key], capture_output=True,
                               text=True, encoding="utf-8",
                               errors="replace", stdin=subprocess.DEVNULL, creationflags=NO_WINDOW, timeout=10)
            return r.stdout.strip() if r.returncode == 0 else ""
        except Exception:
            return ""
    env = os.environ.get
    email = env("GIT_COMMITTER_EMAIL") or env("GIT_AUTHOR_EMAIL") or conf("user.email") or env("EMAIL") or ""
    name = env("GIT_COMMITTER_NAME") or env("GIT_AUTHOR_NAME") or conf("user.name") or ""
    return name.strip(), email.strip()


def legacy_setup(root: str) -> List[str]:
    """What's left of a groove 0.x install (copied skills, hook scripts and their settings): admin-doctor lists it, and
    session start says to run /groove:admin-update while there's any."""
    found = [pattern for pattern in (".agents/skills/groove*", ".claude/skills/groove*")
             if glob.glob(os.path.join(root, pattern))]
    settings = read(os.path.join(root, ".claude", "settings.json"))
    if ".groove/hooks/claude/" in settings or ".agents/skills/groove" in settings:
        found.append("hook commands in .claude/settings.json")
    if glob.glob(os.path.join(root, ".groove", "hooks", "claude", "*")):
        found.append(".groove/hooks/claude/")
    return found


def dropped_keys(cfg: Frontmatter) -> List[str]:
    return [k for k in DROPPED_KEYS if get(cfg, k, None) is not None]


# ---- tasks ------------------------------------------------------------------------------------------

SECTION = re.compile(r"<!-- SECTION:(\w+):BEGIN -->\n?(.*?)\n?<!-- SECTION:\1:END -->", re.S)
AC = re.compile(r"<!-- AC:BEGIN -->\n?(.*?)\n?<!-- AC:END -->", re.S)


def task(path: str, archived: bool = False) -> Optional[Task]:
    """One Backlog.md task file as a dict: its frontmatter, plus `path`, `archived`, `description`,
    `notes`, `final_summary` and `acceptance` ([(checked, text)])."""
    text = read(path)
    t = frontmatter(text)
    if not t:
        return None
    for key in ("labels", "dependencies", "assignee"):
        v = t.get(key, [])
        t[key] = v if isinstance(v, list) else ([v] if v else [])
    if isinstance(t.get("title"), str):
        t["title"] = " ".join(t["title"].split())  # a block-scalar title keeps a final line break; a title is one line
    sections = {k.lower(): v.strip() for k, v in SECTION.findall(text)}
    t["description"] = sections.get("description", "")
    t["notes"] = sections.get("notes", "")
    t["final_summary"] = sections.get("final_summary", "")
    ac = AC.search(text)
    t["acceptance"] = [(m.group(1) != " ", m.group(2).strip())
                       for m in re.finditer(r"^- \[( |x|X)\] (?:#\d+ )?(.*)$", ac.group(1) if ac else "", re.M)]
    t["path"], t["archived"] = path, archived
    return t


def tasks(root: Optional[str] = None, archived: bool = False) -> List[Task]:
    """Every task on the board (and in the archive with archived=True), in file-name order."""
    base = os.path.join(root or project_root(), ".groove", "tasks")
    folders = [(os.path.join(base, "tasks"), False)] + ([(os.path.join(base, "archive", "tasks"), True)] if archived else [])
    out = []
    for folder, is_archived in folders:
        for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
            if name.endswith(".md"):
                t = task(os.path.join(folder, name), is_archived)
                if t and t.get("id"):
                    out.append(t)
    return out


def is_done(t: Task) -> bool:
    return str(t.get("status", "")).lower() == "done"


def memory_tree(all_tasks: List[Task]) -> Dict[str, set[str]]:
    """IDs (lowercase) of the Groove Memory containers and of the tasks under its Promises and Mistakes epics:
    {"containers": set, "promises": set, "mistakes": set}."""
    by_id = {str(t["id"]).lower(): t for t in all_tasks}
    containers: set[str] = set()
    groups: Dict[str, set[str]] = {"promises": set(), "mistakes": set()}
    epics = {}
    for tid, t in by_id.items():
        if t.get("type") == "milestone" and t.get("title") == "Groove Memory":
            containers.add(tid)
        if t.get("type") == "epic" and t.get("title") in ("Promises", "Mistakes"):
            containers.add(tid)
            epics[tid] = t["title"].lower()
    for tid, t in by_id.items():
        parent = str(t.get("parent_task_id", "")).lower()
        if parent in epics:
            groups[epics[parent]].add(tid)
    return {"containers": containers, **groups}


# ---- decisions ------------------------------------------------------------------------------------
# .groove/memory/decisions.md keeps the user's decisions in their own words, one block per decision:
#
#   ## D-0003 — <short title>
#   - date: 2026-12-08 12:00 · by: the user · status: active            (or: superseded by D-0005)
#   - supersedes: D-0001                                                 (optional)
#   - source: <where it was said>                                        (optional)
#
#   > the user's words, verbatim, line by line
#
#   ### Deviations
#   - 2026-12-08: <what's done differently, and why> · review 2026-12-22 · open   (or: closed 2026-12-20: <note>)
#
# scripts/decisions.py writes it; skills quote decisions by ID instead of restating them.

DECISION = re.compile(r"^## (D-\d+) — (.*)$", re.M)
DEVIATION = re.compile(r"^- (\d{4}-\d{2}-\d{2}): (.*) · review (\d{4}-\d{2}-\d{2}) · (open|closed(?: (\d{4}-\d{2}-\d{2}))?)"
                       r"(?:: (.*))?$")


def decisions_path(root: Optional[str] = None) -> str:
    return os.path.join(root or project_root(), ".groove", "memory", "decisions.md")


def parse_decisions(text: str) -> List[Decision]:
    """The decisions in a decisions.md text, in file order: dicts with id, title, date, by, status, supersedes,
    source, said (the user's words, verbatim) and deviations [{n, date, what, review, state, closed, note}]."""
    out = []
    heads = list(DECISION.finditer(text or ""))
    for i, m in enumerate(heads):
        block = text[m.end():heads[i + 1].start() if i + 1 < len(heads) else len(text)]
        body, _, devs = block.partition("\n### Deviations")
        d: Decision = {"id": m.group(1), "title": m.group(2).strip(), "date": "", "by": "", "status": "active", "supersedes": "",
             "source": "", "said": "", "deviations": []}
        said = []
        for line in body.splitlines():
            if line.startswith("- "):
                for part in line[2:].split(" · "):
                    key, sep, value = part.partition(": ")
                    if sep and key.strip() in ("date", "by", "status", "supersedes", "source"):
                        d[key.strip()] = value.strip()
            elif line.startswith(">"):
                said.append(line[2:] if line.startswith("> ") else line[1:])
        d["said"] = "\n".join(said).strip("\n")
        for line in devs.splitlines():
            dm = DEVIATION.match(line.strip())
            if dm:
                d["deviations"].append({"n": len(d["deviations"]) + 1, "date": dm.group(1), "what": dm.group(2),
                                        "review": dm.group(3), "state": dm.group(4).split()[0],
                                        "closed": dm.group(5) or "", "note": dm.group(6) or ""})
        out.append(d)
    return out


def decisions(root: Optional[str] = None) -> List[Decision]:
    """The repo's decisions record (parse_decisions of .groove/memory/decisions.md); [] when there is none."""
    return parse_decisions(read(decisions_path(root)))


def deviations_due(all_decisions: List[Decision], today: str) -> List[Tuple[Decision, Dict[str, Any]]]:
    """Open deviations whose review date has come: [(decision, deviation)]. `today` is YYYY-MM-DD."""
    return [(d, v) for d in all_decisions for v in d["deviations"] if v["state"] == "open" and v["review"] <= today]


def worker(root: Optional[str] = None) -> Optional[Tuple[str, str]]:
    """(task id, hub) when this session is a herdr worker in a task's worktree, else None. groove's hooks stand down
    there (#22): the worktree has the hub's committed .groove/, but the worker's record belongs in the hub.

    $GROOVE_WORKER (and $GROOVE_HUB), set by /groove:session-start on a worktree's tab, say so directly. Without
    them: a linked git worktree whose path is the `worktree:` of an open task in the main checkout."""
    if os.environ.get("GROOVE_WORKER"):
        return os.environ["GROOVE_WORKER"], os.environ.get("GROOVE_HUB", "")
    root = os.path.realpath(root or project_root())
    try:
        def rev(flag: str) -> str:
            r = subprocess.run(["git", "-C", root, "rev-parse", "--path-format=absolute", flag],
                               capture_output=True, text=True,
                               encoding="utf-8", errors="replace", creationflags=NO_WINDOW, timeout=10)
            return os.path.realpath(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip() else ""
        git_dir, common = rev("--git-dir"), rev("--git-common-dir")
    except Exception:
        return None
    if not git_dir or not common or git_dir == common:
        return None  # not a linked worktree
    hub = os.path.dirname(common)
    for t in tasks(hub):
        path = str(t.get("worktree") or "").strip()
        if path and path.lower() != "true" and not is_done(t):
            if os.path.realpath(os.path.join(hub, os.path.expanduser(path))) == root:
                return str(t["id"]), hub
    return None


if __name__ == "__main__":
    # `groove.py worker [ROOT]`: exit 0 and print the task id when ROOT is a worker's worktree (for a shell)
    if len(sys.argv) > 1 and sys.argv[1] == "worker":
        w = worker(sys.argv[2] if len(sys.argv) > 2 else None)
        if w:
            print(w[0])
        sys.exit(0 if w else 1)
