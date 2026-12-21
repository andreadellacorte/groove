#!/usr/bin/env python3
"""grooveherdr's reach into groove 4.0's dreams and groovehub, for the watch, the brief and the board
(both its views).

grooveherdr can't import groove's code (each plugin installs on its own). Where a file is enough it reads groove's
files itself: dream entries (.groove/memory/dreams/YYYY-MM-DD.md), groovehub's drafts and caches
(.groove/.cache/groovehub/), the `groovehub:` block of .groove/index.md. Anything that changes a groovespace or goes
on the network runs groove's own script for that groovespace (dream.py, groovehub.py), found through Claude Code's
installed_plugins.json (the install for that folder, else the user's), else the newest cached copy of groove. A
groovespace whose groove has no dream.py (before 4.0) shows none of this.

  root PATH                      the groove plugin folder that serves this groovespace, or nothing (exit 1)
  dream PATH ARGS...             run groove's dream.py for that groovespace (`--root PATH` is added)
  groovehub PATH ARGS...         run groove's groovehub.py for that groovespace
  task PATH ARGS...              run groove's task.py in that groovespace (`task PATH create "<title>" ...`)
  fetch                          groovehub.py fetch in every groovespace that reads groovehub (network)
  hub PATH [--json]              groovehub's counts for a groovespace, from its files
  dreams PATH [--since DATE] [--json]   its open dream entries
  off [--json]                   groovespaces with groove 4.0 where groovehub is off and nobody said no to it
  decline PATH                   remember a no: the board stops asking for that groovespace
  ask-again [PATH]               forget a no (every one, without PATH)

The declines live in <state dir>/groovehub-declined.json. Python 3.9, standard library only.
"""
from __future__ import annotations

import argparse
import datetime
import glob
import json
import os
import re
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional, Set, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import dirs  # noqa: E402
from common import load_dict, load_json, read, version_tuple  # noqa: E402
from procs import NO_WINDOW  # noqa: E402

GROOVE = "groove@groove"
ENTRY = re.compile(r"^## (\d+)\. (.+)$", re.M)
FIELD = re.compile(r"^- (kind|seen|evidence|next|status): ?(.*)$")
DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ROOTS: Dict[str, Tuple[float, str]] = {}  # groovespace -> (when looked up, groove's folder): the board asks often
ROOT_TTL = 60.0


# ---------------------------------------------------------------- groove's scripts for a groovespace

def plugins_dir() -> str:
    return os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"), "plugins")


def _has_scripts(folder: str) -> bool:
    return bool(folder) and os.path.isfile(os.path.join(folder, "skills", "dream", "scripts", "dream.py")) and \
        os.path.isfile(os.path.join(folder, "skills", "groovehub", "scripts", "groovehub.py"))


def groove_root(root: str, plugins: Optional[str] = None) -> str:
    """The folder of the groove plugin that serves this groovespace, when it has groove 4.0's scripts, else "".
    $GROOVEHERDR_GROOVE_ROOT names one for every groovespace (a checkout, tests); one without the scripts, like `-`,
    means none."""
    forced = os.environ.get("GROOVEHERDR_GROOVE_ROOT")
    if forced is not None:
        return forced if _has_scripts(forced) else ""
    real = os.path.realpath(root or "")
    hit = _ROOTS.get(real)
    if hit and time.time() - hit[0] < ROOT_TTL:
        return hit[1]
    pd = plugins or plugins_dir()
    data = load_json(read(os.path.join(pd, "installed_plugins.json"))) or {}
    entries = (data.get("plugins") or data).get(GROOVE, []) if isinstance(data, dict) else []
    entries = [e for e in entries if isinstance(e, dict)] if isinstance(entries, list) else []
    found = ""
    mine = [e for e in entries if e.get("scope") in ("project", "local") and
            os.path.realpath(e.get("projectPath") or "") == real]
    users = [e for e in entries if e.get("scope") == "user"]
    install = (mine + users)[0] if mine + users else None
    if install is not None:  # the install that serves this folder, whatever its version: before 4.0, nothing
        found = install.get("installPath") or ""
        if not _has_scripts(found):
            copy = os.path.join(pd, "cache", "groove", "groove", install.get("version") or "-")
            found = copy if _has_scripts(copy) else ""
    else:
        copies = [d for d in glob.glob(os.path.join(pd, "cache", "groove", "groove", "*")) if _has_scripts(d)]
        if copies:
            found = max(copies, key=lambda d: version_tuple(os.path.basename(d)))
    _ROOTS[real] = (time.time(), found)
    return found


def run_groove(root: str, script: str, *args: str, timeout: float = 120) -> Tuple[int, str]:
    """Run groove's dream.py, groovehub.py or task.py for a groovespace: (exit code, stdout and stderr). 127 when
    this groovespace's groove has no dream.py (before 4.0)."""
    plugin = groove_root(root)
    if not plugin:
        return 127, "{}: groove 4.0 isn't installed for this groovespace".format(os.path.basename(root or "?"))
    if script == "task":  # groove's own task script works in $CLAUDE_PROJECT_DIR
        argv = [sys.executable, os.path.join(plugin, "scripts", "task.py")] + list(args)
    else:
        argv = [sys.executable, os.path.join(plugin, "skills", script, "scripts", script + ".py"), "--root", root] + \
            list(args)
    env = dict(os.environ, CLAUDE_PLUGIN_ROOT=plugin, CLAUDE_PROJECT_DIR=root, PYTHONIOENCODING="utf-8")
    try:
        p = subprocess.run(argv, capture_output=True, text=True, cwd=root,
                           encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, env=env,
                           creationflags=NO_WINDOW, timeout=timeout)
        return p.returncode, ((p.stdout or "") + (p.stderr or "")).strip()
    except Exception as e:
        return 1, str(e)


# ---------------------------------------------------------------- groovehub, from the files

def hub_config(root: str) -> Dict[str, Any]:
    """The `groovehub:` block of .groove/index.md: {"configured", "read", "post", "reply", "vote", "repo", "account"}.
    A missing key is off, except groove 4.2's: a missing vote is auto unless post is off, and a missing reply follows
    post (groove 4.6 and later: auto unless post is off, as vote). With no account, posts go through groovehub's relay (groove 4.0), never as the user's own login."""
    out: Dict[str, Any] = {"configured": False, "read": False, "post": "off", "reply": "off", "vote": "off", "repo": "",
                           "account": ""}
    text = read(os.path.join(root or "", ".groove", "index.md"))
    front = re.match(r"\ufeff?---[ \t]*\n(.*?)\n---", text, re.S)
    if not front:
        return out
    head = front.group(1)
    m = re.search(r"^groovehub:[ \t]*([^\n#]*)(?:#.*)?\n((?:[ \t]+.*\n?)*)", head + "\n", re.M)
    if not m or not (m.group(1).strip() or m.group(2).strip()):
        return out
    out["configured"] = True
    given: Dict[str, str] = {}
    for line in m.group(2).splitlines():
        kv = re.match(r"^[ \t]+([\w-]+):[ \t]*(.*?)[ \t]*$", line)
        if not kv:
            continue
        v = kv.group(2).split(" #")[0].strip().strip("'\"").lower()
        if kv.group(1) == "read":
            out["read"] = v in ("on", "true", "yes")
        elif kv.group(1) in ("post", "reply", "vote"):
            given[kv.group(1)] = v if v in ("off", "ask", "auto") else "off"
        elif kv.group(1) in ("repo", "account"):
            out[kv.group(1)] = kv.group(2).split(" #")[0].strip().strip("'\"")
    out["post"] = given.get("post", "off")
    since = re.search(r"^groove-version:[ \t]*['\"]?(\d+)\.(\d+)", head, re.M)
    newer = since is not None and (int(since.group(1)), int(since.group(2))) >= (4, 6)
    out["reply"] = given.get("reply", ("off" if out["post"] == "off" else "auto") if newer else out["post"])
    out["vote"] = given.get("vote", "off" if out["post"] == "off" else "auto")
    return out


def hub_dir(root: str) -> str:
    return os.path.join(root, ".groove", ".cache", "groovehub")


def drafts(root: str) -> List[Dict[str, Any]]:
    """The groovespace's drafts: their frontmatter, `body` and `path`. Nothing in them has left the machine."""
    out = []
    for f in sorted(glob.glob(os.path.join(hub_dir(root), "drafts", "*.md"))):
        text = read(f)
        m = re.match(r"---\n(.*?)\n---\n?(.*)", text, re.S)
        if not m:
            continue
        fm: Dict[str, Any] = {}
        for line in m.group(1).splitlines():
            kv = re.match(r"^([\w-]+):[ \t]*(.*)$", line)
            if kv:
                v = kv.group(2).strip()
                if len(v) >= 2 and v[0] == v[-1] == '"':
                    v = load_json(v) if load_json(v) is not None else v[1:-1]
                fm[kv.group(1)] = v
        if fm.get("id"):
            out.append(dict(fm, body=m.group(2).strip("\n"), path=f))
    return out


def hub_cache(root: str) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """(threads.json, seen.json) of a groovespace."""
    return load_dict(os.path.join(hub_dir(root), "threads.json")), load_dict(os.path.join(hub_dir(root), "seen.json"))


def _seen(mark: Any, t: Dict[str, Any]) -> bool:
    """groove 4.8 marks a thread by what it says (`changed`), so a vote doesn't make it new again; before, by its
    updated time. Either matches."""
    return mark is not None and mark in {t.get("changed"), t.get("updated")} - {None}


def unseen(root: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """(new threads that aren't ours, replies to ours), not seen yet."""
    cache, seen = hub_cache(root)
    st, sr = seen.get("threads"), seen.get("replies")
    seen_threads: Dict[str, Any] = st if isinstance(st, dict) else {}
    seen_replies = set(sr if isinstance(sr, list) else [])
    threads = [t for t in cache.get("threads") or [] if isinstance(t, dict)]
    new = [t for t in threads if not t.get("ours") and not _seen(seen_threads.get(str(t.get("id"))), t)]
    replies = [r for r in cache.get("replies") or [] if isinstance(r, dict) and r.get("id") not in seen_replies]
    return new, replies


def hub_counts(root: str) -> Dict[str, Any]:
    """groovehub's counts for a groovespace, from its files only (the board reads this every few seconds)."""
    cfg = hub_config(root)
    ds = drafts(root)
    new, replies = unseen(root)
    return {"configured": cfg["configured"], "read": cfg["read"], "post": cfg["post"],
            "drafts": sum(1 for d in ds if str(d.get("scrub", "")) == "ok"),
            "blocked": sum(1 for d in ds if str(d.get("scrub", "")) != "ok"),
            "threads_new": len(new), "replies": len(replies),
            "fetched": hub_cache(root)[0].get("fetched", "")}


def hub_line(counts: Dict[str, Any]) -> str:
    """"3 drafts · 2 replies" for the board's header, "" when there's nothing to say."""
    parts = []
    if counts.get("drafts"):
        parts.append("{} draft{}".format(counts["drafts"], "" if counts["drafts"] == 1 else "s"))
    if counts.get("blocked"):
        parts.append("{} blocked".format(counts["blocked"]))
    if counts.get("replies"):
        parts.append("{} repl{}".format(counts["replies"], "y" if counts["replies"] == 1 else "ies"))
    if counts.get("threads_new"):
        parts.append("{} new".format(counts["threads_new"]))
    return " · ".join(parts)


def total(roots: List[str]) -> Dict[str, int]:
    """groovehub's counts summed over groovespaces that have it."""
    out = {"drafts": 0, "blocked": 0, "replies": 0, "threads_new": 0}
    seen_threads: Set[Any] = set()
    for r in roots:
        c = hub_counts(r)
        if not c["configured"]:
            continue
        for k in ("drafts", "blocked", "replies"):
            out[k] += int(c[k])
        new, _ = unseen(r)
        seen_threads.update(t.get("id") for t in new)
    out["threads_new"] = len(seen_threads - {None})
    return out


# ---------------------------------------------------------------- declines: ask once

def declined_path() -> str:
    return os.path.join(dirs.state_dir(), "groovehub-declined.json")


def declined() -> Dict[str, str]:
    data = load_dict(declined_path())
    return {str(k): str(v) for k, v in (data.get("declined") or {}).items()} if isinstance(data.get("declined"), dict) else {}


def _save_declined(data: Dict[str, str]) -> None:
    path = declined_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"declined": data}, f, indent=2)
        f.write("\n")


def decline(root: str) -> str:
    data = declined()
    data[os.path.realpath(root)] = datetime.date.today().isoformat()
    _save_declined(data)
    return "won't ask again about groovehub in {} (groovetools.py ask-again {} asks again)".format(
        os.path.basename(root), root)


def ask_again(root: str = "") -> str:
    data = declined()
    if root:
        gone = data.pop(os.path.realpath(root), None)
        _save_declined(data)
        return "will ask about groovehub in {} again".format(os.path.basename(root)) if gone else \
            "{} wasn't declined".format(os.path.basename(root))
    _save_declined({})
    return "will ask about groovehub again in every groovespace ({} declined before)".format(len(data))


def off_spaces(spaces: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The groovespaces (report rows with name and path) that have groove 4.0, where groovehub is off (no key, or
    read off) and the user hasn't said no to it."""
    no = declined()
    out = []
    for g in spaces:
        root = g.get("path") or ""
        if not root or os.path.realpath(root) in no or not groove_root(root):
            continue
        cfg = hub_config(root)
        if not cfg["configured"] or not cfg["read"]:
            out.append({"name": g.get("name") or os.path.basename(root), "path": root})
    return out


# ---------------------------------------------------------------- dreams, from the files

def dream_entries(root: str, since: str = "", open_only: bool = True) -> List[Dict[str, Any]]:
    """Entries of the dreams dated `since` or later (YYYY-MM-DD), newest first: id, day, n, title, kind, seen,
    evidence, next, status."""
    out = []
    files = sorted(glob.glob(os.path.join(root, ".groove", "memory", "dreams", "*.md")), reverse=True)
    for f in files:
        day = os.path.basename(f)[:-3]
        if not DAY.match(day) or (since and day < since):
            continue
        text = read(f)
        heads = list(ENTRY.finditer(text))
        for i, m in enumerate(heads):
            block = text[m.end():heads[i + 1].start() if i + 1 < len(heads) else len(text)]
            e: Dict[str, Any] = {"id": "{}#{}".format(day, m.group(1)), "day": day, "n": int(m.group(1)),
                                 "title": m.group(2).strip(), "kind": "", "seen": "", "evidence": "", "next": "",
                                 "status": ""}
            for line in block.strip("\n").splitlines():
                fm = FIELD.match(line)
                if fm:
                    e[fm.group(1)] = fm.group(2).strip()
                elif line.strip():
                    break
            if open_only and e["status"] not in ("", "open"):
                continue
            out.append(e)
    return out


def dreamt_on(root: str) -> str:
    """The date of the groovespace's last dream, or ""."""
    days = [os.path.basename(f)[:-3] for f in glob.glob(os.path.join(root, ".groove", "memory", "dreams", "*.md"))]
    days = [d for d in days if DAY.match(d)]
    return max(days) if days else ""


# ---------------------------------------------------------------- recent: the board's DREAMS and GROOVEHUB

def recent_dreams(spaces: List[Dict[str, Any]], days: int = 7) -> List[Dict[str, Any]]:
    """Every dream entry of the last `days` days across the groovespaces (report rows with name and path), open or
    not: newest dream first, each in its dream's order, with `space`."""
    since = (datetime.date.today() - datetime.timedelta(days=days - 1)).isoformat()
    out = []
    for g in spaces:
        root = g.get("path") or ""
        if root and os.path.isdir(os.path.join(root, ".groove", "memory", "dreams")):
            out += [dict(e, space=g.get("name") or os.path.basename(root))
                    for e in dream_entries(root, since, open_only=False)]
    return sorted(out, key=lambda e: (e["day"], -int(e["n"])), reverse=True)


def hub_events(spaces: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """groovehub's latest across the groovespaces, from their files: drafts waiting (first), then replies to ours,
    what we sent and threads from the last fetch (each thread once), newest first. Each has kind (draft, reply,
    sent or thread), title, space, when (an ISO time or a date) and new (not seen yet). A thread by another of these
    groovespaces' voices is "yours": the forum doesn't say so (groove 4.8), but this machine knows its own voices."""
    waiting: List[Dict[str, Any]] = []
    events: List[Dict[str, Any]] = []
    threads_seen: Set[Any] = set()
    voices = set()
    for g in spaces:
        v = load_json(read(os.path.join(hub_dir(g.get("path") or ""), "voice.json"))) if g.get("path") else None
        if isinstance(v, dict) and v.get("pseudonym"):
            voices.add(str(v["pseudonym"]))
    for g in spaces:
        root = g.get("path") or ""
        if not root or not hub_config(root)["configured"]:
            continue
        name = g.get("name") or os.path.basename(root)
        for d in drafts(root):
            waiting.append({"kind": "draft", "what": "reply" if d.get("kind") == "reply" else "post", "space": name,
                            "title": str(d.get("title") or d.get("thread_title") or d.get("thread") or d.get("id")),
                            "blocked": str(d.get("scrub", "")) != "ok", "when": str(d.get("created") or ""), "new": True})
        cache, _ = hub_cache(root)
        new, unseen_replies = unseen(root)
        fresh = {t.get("id") for t in new} | {r.get("id") for r in unseen_replies}
        for r in cache.get("replies") or []:
            if isinstance(r, dict) and r.get("id"):
                events.append({"kind": "reply", "title": str(r.get("title") or ""), "author": str(r.get("author") or "?"),
                               "space": name, "when": str(r.get("created") or ""), "new": r.get("id") in fresh})
        posted = load_json(read(os.path.join(hub_dir(root), "posted.json")))
        for p in posted if isinstance(posted, list) else []:
            if isinstance(p, dict) and not p.get("retracted"):
                events.append({"kind": "sent", "what": "reply" if p.get("kind") == "reply" else "post",
                               "title": str(p.get("title") or ""), "space": name, "when": str(p.get("date") or ""),
                               "new": False})
        for t in cache.get("threads") or []:
            if isinstance(t, dict) and t.get("id") and not t.get("ours") and t.get("id") not in threads_seen:
                threads_seen.add(t.get("id"))
                events.append({"kind": "thread", "title": str(t.get("title") or ""), "author": str(t.get("author") or "?"),
                               "category": str(t.get("category") or ""), "votes": int(t.get("votes") or 0),
                               "yours": bool(t.get("yours")) or str(t.get("author") or "") in voices, "space": name, "when": str(t.get("created") or ""),
                               "new": t.get("id") in fresh})
    return waiting + sorted(events, key=lambda e: e["when"], reverse=True)


# ---------------------------------------------------------------- commands

def report_spaces() -> List[Dict[str, Any]]:
    import groovespaces
    rows = groovespaces.collect(history=False).get("groovespaces", [])  # type: ignore[no-untyped-call]
    return [g for g in rows if isinstance(g, dict)]


def main() -> None:
    ap = argparse.ArgumentParser(description="grooveherdr's reach into groove's dreams and groovehub")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("root").add_argument("path")
    for name in ("dream", "groovehub", "task"):
        s = sub.add_parser(name)
        s.add_argument("path")
        s.add_argument("args", nargs=argparse.REMAINDER)
    sub.add_parser("fetch")
    h = sub.add_parser("hub")
    h.add_argument("path")
    h.add_argument("--json", action="store_true")
    d = sub.add_parser("dreams")
    d.add_argument("path")
    d.add_argument("--since", default="")
    d.add_argument("--json", action="store_true")
    o = sub.add_parser("off")
    o.add_argument("--json", action="store_true")
    sub.add_parser("decline").add_argument("path")
    sub.add_parser("ask-again").add_argument("path", nargs="?", default="")
    a = ap.parse_args()
    path = os.path.realpath(os.path.expanduser(a.path)) if getattr(a, "path", "") else ""
    if a.cmd == "root":
        found = groove_root(path)
        print(found or "no groove 4.0 for {}".format(path))
        sys.exit(0 if found else 1)
    if a.cmd in ("dream", "groovehub", "task"):
        code, out = run_groove(path, a.cmd, *a.args)
        print(out)
        sys.exit(code)
    if a.cmd == "fetch":
        for g in report_spaces():
            if groove_root(g["path"]) and hub_config(g["path"])["read"]:
                code, out = run_groove(g["path"], "groovehub", "fetch", timeout=60)
                print("{}: {}".format(g["name"], (out.splitlines() or ["?"])[-1]))
        return
    if a.cmd == "hub":
        c = hub_counts(path)
        print(json.dumps(c, indent=2) if a.json else (hub_line(c) or "nothing new") if c["configured"] else "groovehub off")
        return
    if a.cmd == "dreams":
        es = dream_entries(path, a.since)
        if a.json:
            print(json.dumps(es, indent=2))
        else:
            print("\n".join("{} [{}] {} → {}".format(e["id"], e["kind"], e["title"], e["next"]) for e in es)
                  or "no open dream entries")
        return
    if a.cmd == "off":
        off = off_spaces(report_spaces())
        print(json.dumps(off, indent=2) if a.json else "\n".join("{}  {}".format(g["name"], g["path"]) for g in off)
              or "groovehub is on, or declined, everywhere it can be")
        return
    if a.cmd == "decline":
        print(decline(path))
        return
    print(ask_again(path))


if __name__ == "__main__":
    main()
