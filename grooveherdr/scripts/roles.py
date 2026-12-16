#!/usr/bin/env python3
"""Who does what in each groovespace (#119): the session that leads it (its coordinator), sessions that run all the
time (loops) and sessions with standing jobs (desks). Kept in the groovespace's own .groove/index.md, so the roles
travel with the repo, and read by the watch (a session with a role is never taken for a task's worker), the board
(a role after the session's name) and the brief (each groovespace's coordinator):

    roles:
      coordinator: notes
      loops: [outreach]
      desks: [week-prep]

A session is named by its agent name or tab label (or <space>/<tab label>), compared without case. Workers need no
entry: /groove:session-start names them after their task. A groovespace with no `roles:` behaves as before.

  show [--json]                                  every groovespace's roles; a name no live session has is flagged,
                                                 and so is a loop no keep-alive entry keeps going
  <groovespace> is its name, or its folder (no herdr needed, for a groovespace just made)
  set <groovespace> coordinator <session>        the coordinator (one; replaces any)
  add <groovespace> loop|desk <session>          one more loop or desk
  remove <groovespace> <session>                 that session's role, whatever it is
  suggest [--json]                               for each groovespace with live sessions and no coordinator, roles
                                                 to propose from what's there (#155): the grooveherdr chat, or a
                                                 `coordinator` tab, or its only session, as coordinator; keep-alive
                                                 targets as loops. The commands that set them, for the user's yes

set, add and remove rewrite the `roles:` block of .groove/index.md and commit that file alone, in the groovespace's
commit convention (commits.template). Without a git identity, or when the file already had uncommitted changes,
it's written and left uncommitted, and they say so. Python 3.9, standard library only.
"""
import argparse
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from common import ROLE_KEYS, commit_message, read, role_of, roles_of  # noqa: E402

KIND = {"coordinator": "coordinator", "loop": "loops", "desk": "desks"}


def git(root, *args):
    p = subprocess.run(["git", "-C", root] + list(args), capture_output=True, text=True, encoding="utf-8",
                       errors="replace", stdin=subprocess.DEVNULL)
    return p.returncode, (p.stdout or p.stderr).strip()


def has_identity(root):
    """common.has_identity: newspace, roles and admin-install decide the same way whether to commit (#127)."""
    import common
    return common.has_identity(root)


def quoted(name):
    return json.dumps(name) if re.search(r"[,\[\]:#'\"]|^\s|\s$", name) else name


def block(roles):
    """The `roles:` block for these roles, or "" when there are none."""
    lines = []
    for key, _ in ROLE_KEYS:
        names = roles.get(key) or []
        if not names:
            continue
        if key == "coordinator" and len(names) == 1:
            lines.append("  coordinator: {}".format(quoted(names[0])))
        else:
            lines.append("  {}: [{}]".format(key, ", ".join(quoted(n) for n in names)))
    return "roles:\n" + "\n".join(lines) if lines else ""


def rewrite(text, roles):
    """index.md's text with its `roles:` block replaced (or added, or removed when empty); everything else as it was."""
    m = re.match(r"(﻿?---[ \t]*\n)(.*?)(\n---[ \t]*(?:\n|$))", text, re.S)
    if not m:
        raise ValueError("no front matter (--- … ---) in .groove/index.md")
    kept, skipping = [], False
    for line in m.group(2).split("\n"):
        if re.match(r"^roles:[ \t]*(#.*)?$", line):
            skipping = True
            continue
        if skipping and line[:1] in (" ", "\t"):
            continue
        skipping = False
        kept.append(line)
    new = block(roles)
    body = "\n".join(kept).rstrip("\n") + ("\n" + new if new else "")
    return text[:m.start()] + m.group(1) + body + m.group(3) + text[m.end():]


def save(root, roles, subject):
    path = os.path.join(root, ".groove", "index.md")
    dirty = git(root, "status", "--porcelain", "--", ".groove/index.md")[1]
    text = rewrite(read(path), roles)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    if git(root, "rev-parse", "--git-dir")[0] != 0:
        return "written (not a git repository)"
    if git(root, "check-ignore", "-q", ".groove/index.md")[0] == 0:
        return "written (kept out of git by .gitignore)"
    if not has_identity(root):  # first: without one nothing can be committed, whatever else is the case
        return "written, not committed (no git identity)"
    if dirty:
        return "written, not committed (.groove/index.md already had uncommitted changes)"
    git(root, "add", "--", ".groove/index.md")
    code, out = git(root, "commit", "-q", "-m", commit_message(root, subject), "--", ".groove/index.md")
    return "written and committed" if code == 0 else "written, not committed ({})".format(out[:120])


def groovespace(name, report):
    gs = report.get("groovespaces", [])
    match = [g for g in gs if g["name"].lower() == name.lower()]
    if not match:
        sys.exit("roles: no groovespace called {} (there are: {})".format(name, ", ".join(g["name"] for g in gs)))
    return match[0]


def live_names(g):
    """Each live session in a groovespace by the names a role can use for it."""
    return [[a.get("name") or "", a.get("tab") or "", "{}/{}".format(a.get("workspace"), a.get("tab") or "")]
            for a in g.get("agents_detail", [])]


def kept_alive():
    try:
        import watch
        return {str(e.get("target") or "").lower() for e in watch.settings().get("keep_alive", [])}
    except Exception:
        return set()


def show(report):
    """[{groovespace, roles, notes}] with what to look at: names no live session has, loops not kept going."""
    keep = kept_alive()
    out = []
    for g in report.get("groovespaces", []):
        roles = g.get("roles") or roles_of(g["path"])
        live = live_names(g)
        notes = []
        for key, role in ROLE_KEYS:
            for n in roles.get(key) or []:
                if not any(role_of({key: [n]}, names) for names in live):
                    notes.append("{} {}: no session by that name now".format(role, n))
                if role == "loop" and n.lower() not in keep:
                    notes.append("loop {}: not kept going (tell the grooveherdr to keep it going)".format(n))
        out.append({"groovespace": g["name"], "roles": roles, "notes": notes})
    return out


def suggest(report):
    """[{groovespace, commands, note}] for groovespaces with live sessions and no coordinator."""
    keep = kept_alive()
    out = []
    for g in report.get("groovespaces", []):
        roles = g.get("roles") or roles_of(g["path"])
        agents = g.get("agents_detail", [])
        if roles.get("coordinator") or not agents:
            continue
        name = lambda a: a.get("tab") or a.get("name") or ""  # noqa: E731
        # a role names a session by its agent name, else <space>/<tab>: never a bare `coordinator` (roles skill)
        ident = lambda a: a["name"] if (a.get("name") or "coordinator").lower() != "coordinator" else \
            "{}/{}".format(a.get("workspace") or "", a.get("tab") or "")  # noqa: E731
        chat = [a for a in agents if (a.get("name") or "") == "grooveherdr"]
        tabbed = [a for a in agents if name(a).lower() == "coordinator"]
        pick = chat[0] if chat else tabbed[0] if len(tabbed) == 1 else agents[0] if len(agents) == 1 else None
        commands, note = [], ""
        if pick:
            commands.append("roles.py set {} coordinator {}".format(g["name"], quoted_arg(ident(pick))))
        else:
            note = "no clear coordinator: ask which of {} leads it".format(", ".join(sorted(name(a) for a in agents)))
        loops = {n.lower() for n in roles.get("loops") or []}
        for a in agents:
            n = name(a)
            if n and n.lower() in keep and n.lower() not in loops and a is not pick:
                commands.append("roles.py add {} loop {}".format(g["name"], quoted_arg(ident(a) if a.get("name") else n)))
        out.append({"groovespace": g["name"], "commands": commands, "note": note})
    return out


def quoted_arg(text):
    return text if re.match(r"^[A-Za-z0-9._/-]+$", text) else "'{}'".format(text.replace("'", "'\\''"))


def main():
    ap = argparse.ArgumentParser(description="who does what in each groovespace (#119)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("show")
    s.add_argument("--json", action="store_true")
    s.add_argument("--report", help="a saved `groovespaces.py --json` report (for tests)")
    g_ = sub.add_parser("suggest")
    g_.add_argument("--json", action="store_true")
    g_.add_argument("--report", help=argparse.SUPPRESS)
    for name in ("set", "add", "remove"):
        p = sub.add_parser(name)
        p.add_argument("groovespace")
        if name == "set":
            p.add_argument("kind", choices=("coordinator",))
        elif name == "add":
            p.add_argument("kind", choices=("loop", "desk"))
        p.add_argument("session")
        p.add_argument("--report", help=argparse.SUPPRESS)
    a = ap.parse_args()
    folder = os.path.realpath(os.path.expanduser(getattr(a, "groovespace", "") or ""))
    if a.cmd not in ("show", "suggest") and os.path.isfile(os.path.join(folder, ".groove", "index.md")):
        report = {"groovespaces": [{"name": folder, "path": folder, "agents_detail": []}]}  # a folder: no herdr
        a.groovespace = folder
    elif a.report:
        with open(a.report, encoding="utf-8") as f:
            report = json.load(f)
    else:
        import groovespaces
        report = groovespaces.collect(history=False)
    if a.cmd == "suggest":
        rows = suggest(report)
        if a.json:
            print(json.dumps(rows, indent=2))
            return
        for r in rows:
            print("{}: {}".format(r["groovespace"], r["note"] or "propose:"))
            for c in r["commands"]:
                print("  " + c)
        if not rows:
            print("every groovespace with sessions has a coordinator")
        return
    if a.cmd == "show":
        rows = show(report)
        if a.json:
            print(json.dumps(rows, indent=2))
            return
        for r in rows:
            parts = ["{} {}".format(role, ", ".join(r["roles"][key])) for key, role in ROLE_KEYS if r["roles"][key]]
            print("{}: {}".format(r["groovespace"], "; ".join(parts) or "no roles set"))
            for n in r["notes"]:
                print("  ⚠ " + n)
        return
    g = groovespace(a.groovespace, report)
    roles = roles_of(g["path"])
    who = a.session.strip()
    for key, _ in ROLE_KEYS:  # one role per session: drop it from wherever it was
        roles[key] = [n for n in roles[key] if n.lower() != who.lower()]
    if a.cmd == "set":
        roles["coordinator"] = [who]
        subject = "groove: {} is the coordinator".format(who)
    elif a.cmd == "add":
        roles[KIND[a.kind]].append(who)
        subject = "groove: {} is a {}".format(who, a.kind)
    else:
        subject = "groove: {} has no role".format(who)
    if a.cmd != "remove" and not any(role_of({"coordinator": [who]}, names) for names in live_names(g)):
        print("note: no session called {} in {} right now; recorded anyway".format(who, g["name"]))
    try:
        print("{}: {}".format(g["name"], save(g["path"], roles, subject)))
    except ValueError as e:
        sys.exit("roles: {}".format(e))
    print(block(roles) or "(no roles)")


if __name__ == "__main__":
    main()
