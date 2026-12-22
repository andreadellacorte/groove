"""Shared readers for groove's hooks and skill scripts: the repo config and the Backlog.md task files.

Standard library only, Python 3.9 compatible, no network. Readers never raise on a missing or malformed file:
they return empty values, so a hook can't break a session.

Import it from a hook or script with:
    sys.path.insert(0, os.path.join(<plugin root>, "lib")); import groove
"""
from __future__ import annotations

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

# creationflags for every command: on Windows no console window of its own (CREATE_NO_WINDOW), which a process with no
# visible console would otherwise flash on screen for each git call; 0 (no flags) on Linux and macOS. grooveherdr's
# twin is procs.NO_WINDOW.
NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
# What cmd.exe, which runs a .cmd or .bat file, reads in its arguments however they're quoted
CMD_SPECIAL = re.compile(r'["&|<>^%!()\r\n]')
# The program an npm or pnpm .cmd shim runs: the quoted path before its %*, "%dp0%\\node_modules\\pkg\\cli.js" %* (npm),
# "%~dp0\\..\\pkg\\cli.js" %* (pnpm, older npm)
SHIM_TARGET = re.compile(r'"%(?:dp0%|~dp0)\\([^"\r\n]+)"[ \t]+%\*')


def resolve(argv: List[str]) -> List[str]:
    """argv, runnable on Windows when its program is a .cmd or .bat file (npm's backlog.cmd, claude.cmd): subprocess
    finds only .exe files on PATH (#91). Its program becomes the file's full path; when an argument has a character
    cmd.exe would read, which it does however it's quoted, what the shim runs takes its place, so no cmd.exe reads the
    text (#244). FileNotFoundError, saying why, when that can't be done. grooveherdr's twin is procs.resolve."""
    cmd = list(argv)
    if sys.platform != "win32" or not cmd:
        return cmd
    found = shutil.which(cmd[0])
    if not found or not found.lower().endswith((".cmd", ".bat")):
        return cmd
    if not any(CMD_SPECIAL.search(a) for a in cmd[1:]):
        return [found] + cmd[1:]
    target = shim_target(found)
    if not target:
        raise FileNotFoundError("{} can't be given this text: cmd.exe, which runs it, would read its ( ) % & \" ! "
                                "characters, and it isn't an npm shim that runs without cmd.exe".format(found))
    return target + cmd[1:]


def shim_target(shim: str) -> List[str]:
    """What an npm or pnpm .cmd shim runs, as argv with no cmd.exe in between: [node, script] for a JavaScript file
    (the node.exe next to the shim, else node on PATH), [program] for an .exe; [] for anything else, or when it isn't
    there."""
    try:
        with open(shim, encoding="utf-8", errors="replace") as f:
            m = SHIM_TARGET.search(f.read())
    except OSError:
        return []
    if not m:
        return []
    folder = os.path.dirname(shim)
    target = os.path.normpath(os.path.join(folder, m.group(1).replace("\\", os.sep)))
    if not os.path.isfile(target):
        return []
    if target.lower().endswith(".exe"):
        return [target]
    if not target.lower().endswith((".js", ".cjs", ".mjs")):
        return []
    node = os.path.join(folder, "node.exe")
    prog = node if os.path.isfile(node) else shutil.which("node")
    return [prog, target] if prog else []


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


def stage_capture(root: str) -> None:
    """Stage .groove/.cache/pending-capture.md from the day's git activity: today's commits (since midnight) and the
    working changes (`git status --short`, which unlike `diff --stat HEAD` lists new files), for next-session review.
    No activity clears a stale draft. The Stop hook and the PreCompact hook run it; nothing is committed."""
    def git(*args: str) -> str:
        r = subprocess.run(["git", "-C", root, *args], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", stdin=subprocess.DEVNULL, creationflags=NO_WINDOW, timeout=10)
        return r.stdout.rstrip("\n")
    from datetime import datetime
    cache = os.path.join(root, ".groove", ".cache")
    pending = os.path.join(cache, "pending-capture.md")
    commits, changes = git("log", "--since=midnight", "--oneline"), git("status", "--short")
    if not commits and not changes:
        if os.path.exists(pending):
            os.remove(pending)
        return
    os.makedirs(cache, exist_ok=True)
    with open(pending, "w", encoding="utf-8", newline="\n") as f:
        f.write("# Pending capture — {}\n\n## Commits since midnight\n{}\n\n## Working changes\n{}\n".format(
            datetime.now().strftime("%Y-%m-%d %H:%M"), commits or "(none)", changes or "(none)"))


KEEP_COMPACTED_DAYS = 7  # saved prompts older than this are removed (#166)
OFF_RECORD_ENV = "GROOVE_OFF_RECORD"


def compacted_dir(root: str) -> str:
    return os.path.join(root, ".groove", ".cache", "compacted")


def _session_file(root: str, session_id: str, suffix: str) -> str:
    name = re.sub(r"[^A-Za-z0-9._-]", "_", session_id or "") or "session"
    return os.path.join(compacted_dir(root), name + suffix)


def compacted_path(root: str, session_id: str) -> str:
    """Where groove's PreCompact hook saves a session's prompts, verbatim, before a compaction (#164): in
    .groove/.cache/compacted/ (git-ignored), one file per Claude session."""
    return _session_file(root, session_id, ".md")


def off_record_path(root: str, session_id: str) -> str:
    """A session's off-the-record marker: .groove/.cache/compacted/<session id>.off-record. While it's there, groove
    keeps none of that session's words verbatim, and anything that reads compacted/ skips the session (#166)."""
    return _session_file(root, session_id, ".off-record")


def env_off_record() -> bool:
    return os.environ.get(OFF_RECORD_ENV, "").strip().lower() in ("1", "on", "true", "yes")


def off_record(root: str, session_id: str) -> bool:
    """Whether a session is off the record: $GROOVE_OFF_RECORD in its environment, or its marker."""
    return env_off_record() or bool(session_id) and os.path.isfile(off_record_path(root, session_id))


def mark_off_record(root: str, session_id: str, on: bool = True) -> None:
    """Put a session off the record (its marker written, any prompts saved for it removed), or back on it."""
    marker = off_record_path(root, session_id)
    if on:
        os.makedirs(os.path.dirname(marker), exist_ok=True)
        with open(marker, "w", encoding="utf-8", newline="\n") as f:
            f.write("groove keeps none of this session's words verbatim (groove.py off-record)\n")
        if os.path.exists(compacted_path(root, session_id)):
            os.remove(compacted_path(root, session_id))
    elif os.path.exists(marker):
        os.remove(marker)


def prune_compacted(root: str, days: float = KEEP_COMPACTED_DAYS, now: Optional[float] = None) -> List[str]:
    """Remove saved prompts not rewritten for `days` (a live session's file is rewritten at each compaction). The
    off-the-record markers stay: a long-running session can stay off the record for weeks. The paths removed."""
    import time
    folder = compacted_dir(root)
    removed: List[str] = []
    cutoff = (now if now is not None else time.time()) - days * 86400
    try:
        names = os.listdir(folder)
    except OSError:
        return removed
    for name in names:
        path = os.path.join(folder, name)
        try:
            if name.endswith(".md") and os.path.getmtime(path) < cutoff:
                os.remove(path)
                removed.append(path)
        except OSError:
            pass
    return removed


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


# groove 3 moves only repos on 2.x: the migrations from 0.x and 1.x went with 3.0. A repo below 2.0 is brought to
# 2.x with the last 2.x release first (README: upgrading from before 2.0).
OLDEST_REPO = "2.0.0"
BELOW_2 = ("this repo is on groove {}, and groove 3 moves only repos on 2.x: bring it to 2.x with the last 2.x "
           "release's /groove:admin-update first (groove's README: upgrading from before 2.0)")


def below_2(cfg: "Frontmatter") -> str:
    """The repo's groove-version when it's below 2.0, or "0.x" when it has none: a repo groove 3 can't move. Else ""."""
    v = str(get(cfg, "groove-version", "") or "")
    if not v:
        return "0.x"
    return v if version_tuple(v) < version_tuple(OLDEST_REPO) else ""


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
        if v.startswith("#"):
            v = ""  # `section:   # a comment` starts a section, as in YAML: the comment isn't its value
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
    """IDs (lowercase) of promises and mistakes: tasks labelled `promise` or `mistake` (groove 4.0), and tasks under
    the Promises and Mistakes epics of the Groove Memory milestone, which groove before 4.0 kept them in. Also the
    containers themselves: {"containers": set, "promises": set, "mistakes": set}."""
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
        labels = [str(l).lower() for l in t.get("labels", [])]
        for label, group in (("promise", "promises"), ("mistake", "mistakes")):
            if label in labels:
                groups[group].add(tid)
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


# ---- groovespaces: hubs, workers, coordinators ------------------------------------------------------

def state_dir() -> str:
    """groove's own state folder, outside any repo: $GROOVE_STATE_DIR, else <XDG state home>/groove (~/.local/state
    on Linux and macOS, %LOCALAPPDATA% on Windows)."""
    if os.environ.get("GROOVE_STATE_DIR"):
        return os.environ["GROOVE_STATE_DIR"]
    if os.environ.get("XDG_STATE_HOME"):
        home = os.environ["XDG_STATE_HOME"]
    elif sys.platform == "win32":
        home = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
    else:
        home = os.path.join(os.path.expanduser("~"), ".local", "state")
    return os.path.join(home, "groove")


def hubs_file() -> str:
    return os.path.join(state_dir(), "hubs.json")


def _paths_in(path: str, key: str) -> List[str]:
    try:
        data = json.loads(read(path) or "{}")
        items = data.get(key) if isinstance(data, dict) else None
        return [str(p) for p in items or [] if isinstance(p, str)]
    except Exception:
        return []


def known_hubs() -> List[str]:
    """The groovespaces (hubs) this machine knows: the ones groove's session start has seen (hubs.json in
    state_dir()), and, when grooveherdr is installed, its registry (grooveherdr/groovespaces.json beside groove's
    state folder). Read as a file, never as code: groove works the same without grooveherdr. Only folders that still
    have .groove/index.md, each once."""
    other = os.path.join(os.path.dirname(state_dir()), "grooveherdr", "groovespaces.json")
    out: List[str] = []
    for p in _paths_in(hubs_file(), "hubs") + _paths_in(other, "groovespaces"):
        real = os.path.realpath(os.path.expanduser(p))
        if real not in out and os.path.isfile(os.path.join(real, ".groove", "index.md")):
            out.append(real)
    return out


def remember_hub(root: str) -> None:
    """List a groovespace in hubs.json, so sessions elsewhere (a task's code repo) can find their hub. Never raises."""
    try:
        real = os.path.realpath(root)
        hubs = _paths_in(hubs_file(), "hubs")
        if real in hubs:
            return
        os.makedirs(state_dir(), exist_ok=True)
        tmp = hubs_file() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"hubs": sorted(set(hubs) | {real})}, f, indent=1)
        os.replace(tmp, hubs_file())
    except Exception:
        pass


def _task_folder(hub: str, t: Task) -> str:
    """Where a task's worker runs: its worktree path, else its repo, else the hub; "" for a worktree not made yet."""
    for key in ("worktree", "repo"):
        path = str(t.get(key) or "").strip()
        if path.lower() == "true":
            return ""
        if path:
            return os.path.realpath(os.path.join(hub, os.path.expanduser(path)))
    return os.path.realpath(hub)


def worker(root: Optional[str] = None, session_id: str = "") -> Optional[Tuple[str, str]]:
    """(task id, hub) when this session is a task's worker outside the hub, else None. groove's hooks stand down in a
    worker (#22): its record belongs in the hub.

    $GROOVE_WORKER (and $GROOVE_HUB), set by /groove:session-start on the tab of every task that runs outside the hub,
    say so directly. Without them: a linked git worktree whose path is the `worktree:` of an open task in the main
    checkout; else, given the Claude session id, an open task in a known groovespace whose `session:` is this session
    and whose folder isn't that hub (a session adopted as a task's worker after it started)."""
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
        git_dir = common = ""
    if git_dir and common and git_dir != common:  # a linked worktree
        hub = os.path.dirname(common)
        for t in tasks(hub):
            path = str(t.get("worktree") or "").strip()
            if path and path.lower() != "true" and not is_done(t):
                if os.path.realpath(os.path.join(hub, os.path.expanduser(path))) == root:
                    return str(t["id"]), hub
    if session_id:
        for hub in known_hubs():
            if hub == root:
                continue  # a session in the hub itself is an ordinary groove session there
            for t in tasks(hub):
                if str(t.get("session") or "").strip() == session_id and not is_done(t) and _task_folder(hub, t) != hub:
                    return str(t["id"]), hub
    return None


def hub_of(path: Optional[str] = None) -> str:
    """The groovespace PATH belongs to: as a task worker ($GROOVE_HUB, or a task's worktree), as the hub itself, or as
    the repo or worktree an open task of a known groovespace runs in (or a folder inside it); "" when none."""
    root = os.path.realpath(path or project_root())
    w = worker(root)
    if w and w[1]:
        return os.path.realpath(w[1])
    if os.path.isfile(os.path.join(root, ".groove", "index.md")):
        return root
    best, depth = "", -1
    for hub in known_hubs():
        for t in tasks(hub):
            folder = _task_folder(hub, t)
            if folder and not is_done(t) and (root == folder or root.startswith(folder.rstrip(os.sep) + os.sep)):
                if len(folder) > depth:
                    best, depth = hub, len(folder)
    return best


FALLBACK_COORDINATOR = "grooveherdr"


def coordinator(hub: str) -> Tuple[str, bool]:
    """(session name, named): the coordinator a groovespace's `roles:` names in its .groove/index.md (the first, if a
    list), or the grooveherdr (named False) when it names none."""
    roles = config(hub).get("roles") if hub else None
    value = roles.get("coordinator") if isinstance(roles, dict) else None
    names = [str(n).strip() for n in (value if isinstance(value, list) else [value]) if n and str(n).strip()]
    return (names[0], True) if names else (FALLBACK_COORDINATOR, False)


def coordinator_line(hub: str) -> str:
    """One sentence naming a groovespace's coordinator and how to reach it, for a session's context or a brief."""
    name, named = coordinator(hub)
    how = "message it by Claude Code session messaging (SendMessage to that name)"
    if named:
        return "Your coordinator is the session `{}`: {}.".format(name, how)
    return ("This groovespace names no coordinator (no `roles:` coordinator in {}/.groove/index.md): report to the "
            "hub's lead, or to the session `{}`: {}.").format(hub or "the hub", name, how)


if __name__ == "__main__":
    # `groove.py worker [ROOT]`: exit 0 and print the task id when ROOT is a worker's worktree (for a shell)
    # `groove.py coordinator [PATH]`: print the coordinator's session name for PATH's groovespace (hub, worktree or
    # task repo); the grooveherdr when it names none (a note says so on stderr); exit 1 when PATH is in no groovespace
    # `groove.py off-record [--undo] [--session ID]`: put this session off the record in this repo (#166), from
    # $CLAUDE_CODE_SESSION_ID, which Claude Code gives a session's Bash commands
    if len(sys.argv) > 1 and sys.argv[1] == "worker":
        w = worker(sys.argv[2] if len(sys.argv) > 2 else None)
        if w:
            print(w[0])
        sys.exit(0 if w else 1)
    if len(sys.argv) > 1 and sys.argv[1] == "coordinator":
        target = sys.argv[2] if len(sys.argv) > 2 else None
        hub = hub_of(target)
        if not hub:
            sys.stderr.write("groove: {} is in no groovespace this machine knows\n".format(
                os.path.realpath(target or project_root())))
            sys.exit(1)
        name, named = coordinator(hub)
        print(name)
        if not named:
            sys.stderr.write("groove: {} names no coordinator in roles:, so this is the grooveherdr\n".format(hub))
        sys.exit(0)
    if len(sys.argv) > 1 and sys.argv[1] == "off-record":
        args = sys.argv[2:]
        sid = args[args.index("--session") + 1] if "--session" in args[:-1] else os.environ.get("CLAUDE_CODE_SESSION_ID", "")
        if not sid:
            sys.exit("groove: no session id: run it from the session's own Bash tool, or give --session ID")
        root = project_root()
        if not os.path.isfile(os.path.join(root, ".groove", "index.md")):
            sys.exit("groove: {} isn't a groove repo".format(root))
        mark_off_record(root, sid, "--undo" not in args)
        if "--undo" in args:
            print("on the record again: session {}'s prompts are saved before each compaction".format(sid))
        else:
            print("off the record: groove keeps none of session {}'s words verbatim ({})".format(
                sid, os.path.relpath(off_record_path(root, sid), root).replace(os.sep, "/")))
        sys.exit(0)
