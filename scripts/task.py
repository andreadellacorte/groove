#!/usr/bin/env python3
"""groove's task commands: the one place that knows which task tool groove uses (#44).

Skills, rules and docs change tasks through this script, never through the tool directly. Today the tool is
Backlog.md: tasks are its markdown files in .groove/tasks/ (format: adapter.md beside this script). Reads go
through lib/groove.py's readers. Writes use the `backlog` CLI when it's on PATH and edit the files otherwise,
so a repo without the CLI still works. groove's own fields (kind, repo, worktree, link, session), which the CLI
has no flags for, are always edited in the file.

  list     [--status S]... [--open] [--parent ID] [--type T] [--title EXACT] [--label L] [--done-since DATE]
           [--archived] [--json]       highest priority first; each with is_ready (every dependency Done)
  show     ID [--json]
  create   TITLE [--type T] [--status S] [--parent ID] [--priority P] [--desc TEXT | --desc-file PATH] [--ac TEXT]... [--label L]...
           [--set KEY=VALUE]...        prints the new ID
  update   ID [--status S] [--priority P] [--add-label L]... [--remove-label L]... [--dep ID]... [--ac TEXT]...
           [--check-ac N]... [--note TEXT] [--set KEY=VALUE]...     a note is appended as "YYYY-MM-DD: TEXT"
  done     ID --summary TEXT           Done with a Final Summary (only once the user confirms)
  scrap    ID --reason TEXT            Done, labelled scrapped, the reasons as its Final Summary
  archive  ID                          only when the user asks
  container promises|mistakes          the ID of the Groove Memory epic, created with its milestone if missing

Exit 0 done; 1 not found or the tool refused; 2 bad arguments. Python 3.9, standard library only.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
from typing import Any, Callable, Dict, Iterable, List, Optional, Set, Tuple

PLUGIN_ROOT = os.environ.get("CLAUDE_PLUGIN_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PLUGIN_ROOT, "lib"))
from groove import Task, is_done, project_root, read, task as read_task, tasks  # noqa: E402

PRIORITY = {"critical": 0, "high": 1, "normal": 2, "": 2, "low": 3, "deferred": 4}
GROOVE_FIELDS = ("kind", "repo", "worktree", "link", "session", "decisions")
LIST_FIELDS = ("decisions",)  # written as [D-0001, D-0003]: the decisions a task carries out, quoted in its brief
MEMORY = {"promises": "Promises", "mistakes": "Mistakes"}


def now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def cli() -> bool:
    return os.environ.get("GROOVE_TASK_NO_CLI") != "1" and shutil.which("backlog") is not None


def run_cli(root: str, args: List[str]) -> str:
    p = subprocess.run(["backlog"] + args + ["--plain"], cwd=root, capture_output=True, text=True,
                       encoding="utf-8", errors="replace",
                       stdin=subprocess.DEVNULL, timeout=60)
    if p.returncode != 0:
        sys.exit("task: backlog {} failed: {}".format(args[1] if len(args) > 1 else "", (p.stderr or p.stdout).strip()))
    return p.stdout


def config(root: str) -> Tuple[str, int]:
    text = read(os.path.join(root, "backlog.config.yml"))
    prefix = re.search(r"^task_prefix:[ \t]*['\"]?([A-Za-z]+)", text, re.M)
    pad = re.search(r"^zero_padded_ids:[ \t]*(\d+)", text, re.M)
    return (prefix.group(1).upper() if prefix else "TASK"), (int(pad.group(1)) if pad else 0)


def new_id(root: str, out: str) -> str:
    """The ID `backlog task create --plain` printed: its "Task <ID> - <title>" line, else the first <PREFIX>-<n>."""
    prefix, _ = config(root)
    m = re.search(r"^Task ({}-\d+(?:\.\d+)?) ".format(re.escape(prefix)), out, re.M | re.I) or \
        re.search(r"\b({}-\d+(?:\.\d+)?)\b".format(re.escape(prefix)), out, re.I)
    if not m:
        sys.exit("task: created, but couldn't read the new ID from: " + out[:200])
    return m.group(1).upper()


def find(root: str, tid: str, archived: bool = True) -> Task:
    for t in tasks(root, archived=archived):
        if str(t["id"]).lower() == tid.lower():
            return t
    sys.exit("task: no task {}".format(tid))


def done_ids(root: str) -> Set[str]:
    return {str(t["id"]).lower() for t in tasks(root, archived=True) if is_done(t)}


def as_list(v: Any) -> List[str]:
    return [str(x) for x in v] if isinstance(v, list) else [x.strip() for x in str(v or "").split(",") if x.strip()]


def row(t: Task, done: Set[str]) -> Dict[str, Any]:
    deps = [str(d) for d in t.get("dependencies", [])]
    return {"id": t["id"], "title": t.get("title", ""), "status": t.get("status", ""),
            "priority": t.get("priority", ""), "type": t.get("type", ""), "labels": t.get("labels", []),
            "parent": t.get("parent_task_id", "") or t.get("parent", ""), "dependencies": deps,
            "is_ready": all(d.lower() in done for d in deps), "updated": t.get("updated_date", "") or t.get("created_date", ""),
            "kind": t.get("kind", ""), "repo": t.get("repo", ""), "worktree": t.get("worktree", ""),
            "session": t.get("session", ""), "link": t.get("link", ""), "archived": t.get("archived", False),
            "decisions": as_list(t.get("decisions")),
            "acceptance": [{"checked": c, "text": x} for c, x in t.get("acceptance", [])],
            "final_summary": t.get("final_summary", ""), "path": t.get("path", "")}


# ---------------------------------------------------------------- file edits (no CLI, and groove's fields)

def fm_value(v: Any) -> str:
    if isinstance(v, list):
        return "[" + ", ".join(fm_value(x) for x in v) + "]"
    s = str(v)
    return "'" + s.replace("'", "''") + "'" if (s == "" or re.search(r"[:#\[\]{},&*!|>'\"%@`]|^\s|\s$", s)) else s


def set_fields(path: str, fields: Dict[str, Any]) -> None:
    """Set top-level frontmatter keys in place, and updated_date. Other lines stay as they are."""
    text = read(path)
    m = re.match(r"(---\n)(.*?\n)(---\n)", text, re.S)
    if not m:
        sys.exit("task: {} has no frontmatter".format(path))
    lines = m.group(2).splitlines()
    fields = dict(fields, updated_date=now_iso())
    for key, value in fields.items():
        new = "{}: {}".format(key, fm_value(value))
        idx = next((i for i, l in enumerate(lines) if re.match(r"^{}:".format(re.escape(key)), l)), None)
        if idx is None:
            lines.append(new)
        else:
            end = idx + 1
            # what belongs to the key goes with it: a block list, a block scalar's or a long value's indented lines
            while end < len(lines):
                if re.match(r"^[ \t]+\S|^-([ \t]|$)", lines[end]):
                    end += 1
                elif not lines[end].strip() and re.match(r"^[ \t]+\S", next(
                        (l for l in lines[end + 1:] if l.strip()), "")):
                    end += 1  # an empty line inside a block scalar
                else:
                    break
            lines[idx:end] = [new]
    with open(path, "w", encoding="utf-8") as f:
        f.write(m.group(1) + "\n".join(lines) + "\n" + m.group(3) + text[m.end():])


def set_section(path: str, name: str, heading: str, body: str, append: bool = False) -> None:
    text = read(path)
    rx = re.compile(r"(<!-- SECTION:{0}:BEGIN -->\n?)(.*?)(\n?<!-- SECTION:{0}:END -->)".format(name), re.S)
    m = rx.search(text)
    if m:
        old = m.group(2).strip()
        new = (old + "\n" + body) if append and old else body
        text = text[:m.start()] + m.group(1) + new + m.group(3) + text[m.end():]
    else:
        text = text.rstrip("\n") + "\n\n## {}\n\n<!-- SECTION:{}:BEGIN -->\n{}\n<!-- SECTION:{}:END -->\n".format(
            heading, name, body, name)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def ac_lines(path: str) -> List[str]:
    m = re.search(r"<!-- AC:BEGIN -->\n?(.*?)\n?<!-- AC:END -->", read(path), re.S)
    return [l for l in (m.group(1).splitlines() if m else []) if l.strip()]


def write_ac(path: str, items: List[str]) -> None:
    text = read(path)
    block = "<!-- AC:BEGIN -->\n" + "\n".join(items) + "\n<!-- AC:END -->"
    if "<!-- AC:BEGIN -->" in text:
        text = re.sub(r"<!-- AC:BEGIN -->.*?<!-- AC:END -->", lambda _: block, text, flags=re.S)
    else:
        text = text.rstrip("\n") + "\n\n## Acceptance Criteria\n" + block + "\n"
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def add_ac(path: str, texts: Iterable[str]) -> None:
    items = ac_lines(path)
    for x in texts:
        items.append("- [ ] #{} {}".format(len(items) + 1, x))
    write_ac(path, items)


def check_ac(path: str, numbers: Iterable[int]) -> None:
    items = ac_lines(path)
    for n in numbers:
        if not 1 <= n <= len(items):
            sys.exit("task: no acceptance criterion #{}".format(n))
        items[n - 1] = re.sub(r"^- \[ \]", "- [x]", items[n - 1])
    write_ac(path, items)


def file_create(root: str, a: argparse.Namespace) -> str:
    prefix, pad = config(root)
    nums = [int(m.group(1)) for t in tasks(root, archived=True)
            for m in [re.match(r"^{}-(\d+)$".format(re.escape(prefix)), str(t["id"]), re.I)] if m]
    tid = "{}-{}".format(prefix, str(max(nums or [0]) + 1).zfill(pad))
    slug = "-".join(re.findall(r"[A-Za-z0-9]+", a.title))[:60] or "task"
    folder = os.path.join(root, ".groove", "tasks", "tasks")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "{} - {}.md".format(tid.lower(), slug))
    fm = {"id": tid, "title": a.title, "status": a.status, "assignee": [], "created_date": now_iso(),
          "labels": a.label, "dependencies": []}
    if a.type:
        fm["type"] = a.type
    if a.priority:
        fm["priority"] = a.priority
    if a.parent:
        fm["parent_task_id"] = a.parent
    with open(path, "w", encoding="utf-8") as f:
        f.write("---\n" + "".join("{}: {}\n".format(k, fm_value(v)) for k, v in fm.items()) + "---\n")
    if a.desc:
        set_section(path, "DESCRIPTION", "Description", a.desc)
    if a.ac:
        add_ac(path, a.ac)
    return tid


# ---------------------------------------------------------------- commands

def cmd_list(root: str, a: argparse.Namespace) -> None:
    done = done_ids(root)
    out: List[Dict[str, Any]] = []
    for t in tasks(root, archived=a.archived):
        if a.status and str(t.get("status", "")).lower() not in {s.lower() for s in a.status}:
            continue
        if a.open and is_done(t):
            continue
        if a.parent and str(t.get("parent_task_id", "")).lower() != a.parent.lower():
            continue
        if a.type and t.get("type") != a.type:
            continue
        if a.title is not None and t.get("title") != a.title:
            continue
        if a.label and a.label not in t.get("labels", []):
            continue
        r = row(t, done)
        if a.done_since and not (is_done(t) and r["updated"][:10] >= a.done_since):
            continue
        out.append(r)
    out.sort(key=lambda r: (PRIORITY.get(str(r["priority"]).lower(), 2), str(r["id"])))
    if a.json:
        print(json.dumps(out, indent=2))
    else:
        for r in out:
            print("{}  [{}]{}  {}".format(r["id"], r["status"], " " + r["priority"] if r["priority"] else "", r["title"]))


def cmd_show(root: str, a: argparse.Namespace) -> None:
    t = find(root, a.id)
    r = row(t, done_ids(root))
    if a.json:
        print(json.dumps(dict(r, description=t.get("description", ""), notes=t.get("notes", "")), indent=2))
        return
    print("{} {}\nstatus: {}  priority: {}  type: {}  parent: {}".format(
        r["id"], r["title"], r["status"], r["priority"] or "-", r["type"] or "-", r["parent"] or "-"))
    for k in GROOVE_FIELDS:
        if r[k]:
            print("{}: {}".format(k, ", ".join(r[k]) if isinstance(r[k], list) else r[k]))
    for label, body in (("Description", t.get("description")), ("Notes", t.get("notes")),
                        ("Final Summary", t.get("final_summary"))):
        if body:
            print("\n## {}\n{}".format(label, body))
    if r["acceptance"]:
        print("\n## Acceptance Criteria")
        for i, c in enumerate(r["acceptance"], 1):
            print("- [{}] #{} {}".format("x" if c["checked"] else " ", i, c["text"]))
    print("\nfile: {}".format(r["path"]))


def parse_sets(pairs: Iterable[str]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for p in pairs:
        if "=" not in p:
            sys.exit("task: --set takes KEY=VALUE, got {}".format(p))
        k, v = p.split("=", 1)
        if k not in GROOVE_FIELDS:
            sys.exit("task: --set is for groove's fields ({}), not {}".format(", ".join(GROOVE_FIELDS), k))
        out[k] = [x.strip().upper() for x in v.split(",") if x.strip()] if k in LIST_FIELDS else v
    return out


def cmd_create(root: str, a: argparse.Namespace) -> None:
    sets = parse_sets(a.set)
    if a.status.lower() == "done":
        sys.exit("task: never create a task as Done")
    if cli():
        args = ["task", "create", a.title, "-s", a.status]
        for flag, v in (("--type", a.type), ("-p", a.parent), ("--priority", a.priority), ("-d", a.desc)):
            if v:
                args += [flag, v]
        for x in a.ac:
            args += ["--ac", x]
        if a.label:
            args += ["-l", ",".join(a.label)]
        tid = new_id(root, run_cli(root, args))
    else:
        tid = file_create(root, a)
    if sets:
        set_fields(find(root, tid)["path"], sets)
    print(tid)


def cmd_update(root: str, a: argparse.Namespace) -> None:
    t = find(root, a.id)
    sets = parse_sets(a.set)
    if a.status and a.status.lower() == "done":
        sys.exit("task: use `task.py done ID --summary …` (a Done task needs a Final Summary)")
    note = "{}: {}".format(datetime.date.today().isoformat(), a.note) if a.note else ""
    if cli():
        args = ["task", "edit", t["id"]]
        for flag, v in (("-s", a.status), ("--priority", a.priority), ("--append-notes", note)):
            if v:
                args += [flag, v]
        for l in a.add_label:
            args += ["--add-label", l]
        for l in a.remove_label:
            args += ["--remove-label", l]
        if a.dep:
            args += ["--dep", ",".join(a.dep)]
        for x in a.ac:
            args += ["--ac", x]
        for n in a.check_ac:
            args += ["--check-ac", str(n)]
        if len(args) > 3:
            run_cli(root, args)
    else:
        fields: Dict[str, Any] = {}
        if a.status:
            fields["status"] = a.status
        if a.priority:
            fields["priority"] = a.priority
        if a.add_label or a.remove_label:
            labels = [l for l in t.get("labels", []) if l not in a.remove_label]
            fields["labels"] = labels + [l for l in a.add_label if l not in labels]
        if a.dep:
            fields["dependencies"] = list(dict.fromkeys([str(d) for d in t.get("dependencies", [])] + a.dep))
        if fields:
            set_fields(t["path"], fields)
        if a.ac:
            add_ac(t["path"], a.ac)
        if a.check_ac:
            check_ac(t["path"], a.check_ac)
        if note:
            set_section(t["path"], "NOTES", "Implementation Notes", note, append=True)
    if sets:
        set_fields(find(root, a.id)["path"], sets)
    print(t["id"])


def finish(root: str, tid: str, summary: str, scrapped: bool = False) -> None:
    t = find(root, tid)
    if scrapped:
        summary = summary if summary.lower().startswith("scrapped") else "Scrapped: " + summary
    if cli():
        args = ["task", "edit", t["id"], "--final-summary", summary, "-s", "Done"]
        if scrapped:
            args += ["--add-label", "scrapped"]
        run_cli(root, args)
    else:
        fields: Dict[str, Any] = {"status": "Done"}
        if scrapped and "scrapped" not in t.get("labels", []):
            fields["labels"] = t.get("labels", []) + ["scrapped"]
        set_section(t["path"], "FINAL_SUMMARY", "Final Summary", summary)
        set_fields(t["path"], fields)
    print(t["id"])


def cmd_archive(root: str, a: argparse.Namespace) -> None:
    t = find(root, a.id, archived=False)
    if cli():
        run_cli(root, ["task", "archive", t["id"]])
    else:
        dest = os.path.join(root, ".groove", "tasks", "archive", "tasks")
        os.makedirs(dest, exist_ok=True)
        os.rename(t["path"], os.path.join(dest, os.path.basename(t["path"])))
    print(t["id"])


def cmd_container(root: str, a: argparse.Namespace) -> None:
    """Find or create the Groove Memory milestone and its Promises or Mistakes epic; print the epic's ID."""
    def one(title: str, type_: str, parent: Optional[str] = None) -> str:
        for t in tasks(root, archived=False):
            if t.get("title") == title and t.get("type") == type_ and \
                    (parent is None or str(t.get("parent_task_id", "")).lower() == parent.lower()):
                return str(t["id"])
        ns = argparse.Namespace(title=title, type=type_, status="To Do", parent=parent, priority=None, desc=None,
                                ac=[], label=[], set=[])
        if cli():
            args = ["task", "create", title, "--type", type_, "-s", "To Do"] + (["-p", parent] if parent else [])
            return new_id(root, run_cli(root, args))
        return file_create(root, ns)
    milestone = one("Groove Memory", "milestone")
    print(one(MEMORY[a.which], "epic", milestone))


def main() -> None:
    ap = argparse.ArgumentParser(description="groove's task commands")
    sub = ap.add_subparsers(dest="cmd", required=True)
    l = sub.add_parser("list")
    l.add_argument("--status", action="append", default=[])
    l.add_argument("--open", action="store_true", help="every task that isn't Done")
    l.add_argument("--parent")
    l.add_argument("--type")
    l.add_argument("--title")
    l.add_argument("--label")
    l.add_argument("--done-since", help="YYYY-MM-DD: only tasks Done on or after it")
    l.add_argument("--archived", action="store_true")
    l.add_argument("--json", action="store_true")
    s = sub.add_parser("show")
    s.add_argument("id")
    s.add_argument("--json", action="store_true")
    c = sub.add_parser("create")
    c.add_argument("title")
    c.add_argument("--type")
    c.add_argument("--status", default="In Progress")
    c.add_argument("--parent")
    c.add_argument("--priority")
    c.add_argument("--desc")
    c.add_argument("--desc-file", help="read the description from this file (multi-line text, ## headings)")
    c.add_argument("--ac", action="append", default=[])
    c.add_argument("--label", action="append", default=[])
    c.add_argument("--set", action="append", default=[])
    u = sub.add_parser("update")
    u.add_argument("id")
    u.add_argument("--status")
    u.add_argument("--priority")
    u.add_argument("--add-label", action="append", default=[])
    u.add_argument("--remove-label", action="append", default=[])
    u.add_argument("--dep", action="append", default=[])
    u.add_argument("--ac", action="append", default=[])
    u.add_argument("--check-ac", action="append", type=int, default=[])
    u.add_argument("--note")
    u.add_argument("--set", action="append", default=[])
    d = sub.add_parser("done")
    d.add_argument("id")
    d.add_argument("--summary", required=True)
    x = sub.add_parser("scrap")
    x.add_argument("id")
    x.add_argument("--reason", required=True)
    r = sub.add_parser("archive")
    r.add_argument("id")
    k = sub.add_parser("container")
    k.add_argument("which", choices=sorted(MEMORY))
    a = ap.parse_args()
    if getattr(a, "desc_file", None):
        a.desc = read(a.desc_file).strip()
    root = project_root()
    if not os.path.exists(os.path.join(root, "backlog.config.yml")):
        sys.exit("task: no backlog.config.yml here — run /groove:admin-install")
    commands: Dict[str, Callable[[str, argparse.Namespace], None]] = {
        "list": cmd_list, "show": cmd_show, "create": cmd_create, "update": cmd_update, "archive": cmd_archive,
        "container": cmd_container,
        "done": lambda root, a: finish(root, a.id, a.summary),
        "scrap": lambda root, a: finish(root, a.id, a.reason, scrapped=True)}
    commands[a.cmd](root, a)


if __name__ == "__main__":
    main()
