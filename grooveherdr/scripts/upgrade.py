#!/usr/bin/env python3
"""The upgrade of a groovespace that needs no migration, as one script: the groove plugin updated for the repo, the
`groove-version:` line moved to the new version, and that one file committed. Running sessions keep the groove they
started with until they restart or resume, so it doesn't wait for them to be idle. A migration is different: it
changes repo state, so it stays with /grooveherdr:upgrade, its idle gate and the user's say-so.

  check <groovespace> [--json]   what an upgrade would do: the versions, whether the tree is clean, and the
                                 migrations between the repo's groove-version and the newest groove. A repo whose
                                 groove-version is newer than any groove here (upgraded on another machine) is
                                 `ahead`, not behind: an upgrade from here would lower it
  apply <groovespace> [--dry-run]
                                 the no-migration upgrade. Refuses (exit 3) when a migration is pending, and
                                 (exit 2) when the tree isn't clean, so the commit holds nothing but the upgrade
  pane <groovespace> [--near PANE]
                                 a pane below this one (or PANE) that really is in the groovespace: herdr's
                                 `pane split --cwd` opened the home folder on Windows (#85), so it checks the pane's
                                 folder and, if it's wrong, changes to it in the pane's own shell. Prints
                                 {"pane", "cwd_ok"}; exit 0 when it's there, 4 when it isn't (the pane is closed)
  message <groovespace> <subject>
                                 the commit message for that subject in the groovespace's convention: its
                                 `commits.template` in .groove/index.md, or the subject as it is
  migrate <groovespace>          /groove:admin-update without a pane: `claude -p` run in the groovespace, the
                                 fallback when `pane` can't put one there

<groovespace> is a path, or the name of a groovespace in the registry. Exit 0 done or up to date; 1 a step failed;
2 not a clean tree, or no such groovespace; 3 a migration is pending, or which are due can't be told because no copy
of the new version's migrations/index.md is here yet (use /grooveherdr:upgrade).
Python 3.9, standard library only.
"""
import argparse
import json
import os
import re
import shlex
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import groovespaces  # noqa: E402

# The admin-update run, in its pane or with `claude -p`, works with groove's worklog gate off: its record is the
# upgrade commit and the grooveherdr's own log, and the gate would send it back to log and commit in the groovespace.
NO_GATE = {"GROOVE_WORKLOG_GATE": "off"}
import procs  # noqa: E402
from common import commit_message, herdr_call, run_all as run  # noqa: E402

VERSION_LINE = re.compile(r"^(groove-version:[ \t]*)(['\"]?)([0-9][0-9A-Za-z.+-]*)\2[ \t]*$", re.M)


def plugins_dir():
    return os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"), "plugins")


def resolve(target, registry=None):
    """A groovespace's root from a path or a registry name, or None."""
    path = os.path.realpath(os.path.expanduser(target))
    if os.path.isfile(os.path.join(path, ".groove", "index.md")):
        return path
    known, _ = groovespaces.load_registry(registry or groovespaces.default_registry())
    named = [r for r in known if os.path.basename(r).lower() == target.strip().lower()]
    return named[0] if len(named) == 1 else None


def repo_version(root):
    m = VERSION_LINE.search(groovespaces.read(os.path.join(root, ".groove", "index.md")))
    return m.group(3) if m else ""


def migrations_source(plugins, newest):
    """The folder whose migrations/index.md lists the migrations up to `newest`: that version's copy in Claude Code's
    plugin cache, or, before `claude plugin update` has made it (the first repo upgraded after a release), the
    marketplace copy when it's that version. "" when neither has it: which migrations are due can't be told."""
    known = groovespaces.load_json(groovespaces.read(os.path.join(plugins, "known_marketplaces.json"))) or {}
    entry = known.get(groovespaces.MARKETPLACE) if isinstance(known, dict) else None
    market = (entry.get("installLocation") if isinstance(entry, dict) else None) or \
        os.path.join(plugins, "marketplaces", groovespaces.MARKETPLACE)
    market_version = (groovespaces.load_json(groovespaces.read(os.path.join(market, ".claude-plugin", "plugin.json")))
                      or {}).get("version", "")
    folders = [os.path.join(plugins, "cache", "groove", "groove", newest)] + ([market] if market_version == newest else [])
    return next((f for f in folders if os.path.isfile(os.path.join(f, "migrations", "index.md"))), "")


def migrations(plugin_path, have, newest):
    """The rows of the newest groove's migrations/index.md that admin-update would run: To above `have`, up to
    `newest`. [(to, file)], or None when there's no index to read (`plugin_path` empty or without one)."""
    rows = []
    index = os.path.join(plugin_path, "migrations", "index.md") if plugin_path else ""
    if not index or not os.path.isfile(index):
        return None
    text = groovespaces.read(index)
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 3 and re.match(r"^\d+\.\d+\.\d+$", cells[1]):
            to = groovespaces.version_tuple(cells[1])
            if groovespaces.version_tuple(have or "0.0.0") < to <= groovespaces.version_tuple(newest):
                rows.append((cells[1], cells[2]))
    return rows


def scope_of(root):
    """Where groove@groove is installed for this repo: "project" or "user"."""
    data = groovespaces.load_json(groovespaces.read(os.path.join(plugins_dir(), "installed_plugins.json"))) or {}
    entries = (data.get("plugins") or data).get("groove@groove", []) if isinstance(data, dict) else []
    for e in entries if isinstance(entries, list) else []:
        if e.get("scope") == "project" and os.path.realpath(e.get("projectPath", "")) == root:
            return "project"
    return "user"


def check(root):
    installed, available, _ = groovespaces.plugin_versions(plugins_dir(), root)
    have = repo_version(root)
    code, out = run(["git", "-C", root, "status", "--porcelain"], timeout=30)
    newest = max([v for v in (installed, available) if v] or [""], key=groovespaces.version_tuple)
    source = migrations_source(plugins_dir(), newest) if newest else ""
    pending = migrations(source, have, newest) if newest else []
    known = pending is not None  # None: no copy of the new version's migrations here, so "none" can't be said
    pending = pending or []
    # a repo upgraded on another machine can be newer than any groove this machine has: no upgrade from here, which
    # would lower its groove-version, until this machine's marketplace has caught up
    ahead = bool(newest and have) and groovespaces.version_tuple(have) > groovespaces.version_tuple(newest)
    behind = bool(newest) and not ahead and (
        groovespaces.version_tuple(have or "0.0.0") < groovespaces.version_tuple(newest)
        or groovespaces.version_tuple(installed or "0.0.0") < groovespaces.version_tuple(newest))
    return {"root": root, "groove_version": have, "plugin_installed": installed, "plugin_available": available,
            "target": newest, "behind": behind, "ahead": ahead, "clean": code == 0 and not out,
            "status_ok": code == 0, "dirty": out.splitlines()[:8], "dirty_count": len(out.splitlines()),
            "migrations": [{"to": to, "file": f} for to, f in pending], "migrations_known": known,
            "migrations_from": source, "scope": scope_of(root),
            "marketplace_age": groovespaces.marketplace_age(plugins_dir()),
            "marketplace_note": groovespaces.marketplace_note(plugins_dir())}


def describe(c):
    text = describe_versions(c)
    return text + "\n" + c["marketplace_note"] if c.get("marketplace_note") else text


def describe_versions(c):
    if c.get("ahead"):
        return ("{}: groove-version {} is newer than any groove on this machine ({}): nothing to upgrade from here "
                "until `claude plugin marketplace update groove` brings a newer one").format(
                    c["root"], c["groove_version"], c["target"])
    if not c["behind"]:
        return "{}: up to date (groove {})".format(c["root"], c["groove_version"] or "?")
    lines = ["{}: groove {} → {} (plugin installed {})".format(c["root"], c["groove_version"] or "?", c["target"],
                                                             c["plugin_installed"] or "none")]
    if c["migrations"]:
        lines.append("migration pending: " + ", ".join("{} ({})".format(m["to"], m["file"]) for m in c["migrations"])
                     + " — that's /grooveherdr:upgrade, with its idle gate and the user's say-so")
    if not c.get("migrations_known", True):
        lines.append("migrations unknown: no copy of groove {}'s migrations/index.md here (plugin cache or marketplace "
                     "copy), so whether any is due can't be told — `claude plugin marketplace update groove`, then "
                     "check again, or /grooveherdr:upgrade".format(c["target"]))
    if not c["clean"]:
        lines.append("tree not clean: " + ", ".join(c["dirty"]))
    if not c["migrations"] and c.get("migrations_known", True) and c["clean"]:
        lines.append("ready: no migration, so `upgrade.py apply` can do it while sessions work")
    return "\n".join(lines)


def apply(root, dry_run=False):
    c = check(root)
    if not c["behind"]:
        print(describe(c))
        return 0
    if c["migrations"] or not c.get("migrations_known", True):
        print(describe(c))
        return 3
    if not c["clean"]:
        print(describe(c))
        return 2
    old, new = c["groove_version"], c["target"]
    if old and groovespaces.version_tuple(old) > groovespaces.version_tuple(new):
        print("✗ groove-version is {}, newer than groove {}: not lowering it".format(old, new))
        return 1
    if dry_run:
        print("would: claude plugin update groove@groove --scope {} (in {}); groove-version {} → {}; commit "
              ".groove/index.md".format(c["scope"], root, old or "?", new))
        return 0
    lines = []
    if groovespaces.version_tuple(c["plugin_installed"] or "0.0.0") < groovespaces.version_tuple(new):
        code, out = run(["claude", "plugin", "update", "groove@groove", "--scope", c["scope"]], cwd=root, timeout=300)
        installed = groovespaces.plugin_versions(plugins_dir(), root)[0]
        if code != 0 or installed != new:
            print("✗ claude plugin update groove@groove didn't reach {} (installed: {}): {}".format(
                new, installed or "none", (out.splitlines() or ["?"])[-1]))
            return 1
        lines.append("✓ plugin: groove {} for this repo ({} scope)".format(new, c["scope"]))
    index = os.path.join(root, ".groove", "index.md")
    text = groovespaces.read(index)
    if old != new:
        if not VERSION_LINE.search(text):
            print("\n".join(lines + ["✗ no groove-version: line in {}".format(index)]))
            return 1
        with open(index, "w", encoding="utf-8") as f:
            f.write(VERSION_LINE.sub(lambda m: m.group(1) + m.group(2) + new + m.group(2), text, count=1))
        message = commit_message(root, "chore: groove {} → {} (no migration)".format(old, new))
        code, out = run(["git", "-C", root, "commit", "-q", "-m", message,
                         "--", ".groove/index.md"], timeout=30)
        if code != 0:
            print("\n".join(lines + ["✗ groove-version is {} but the commit failed: {}".format(
                new, (out.splitlines() or ["?"])[-1])]))
            return 1
        lines.append("✓ groove-version {} → {}, committed".format(old or "?", new))
    lines.append("Running sessions keep groove {} until they restart or resume.".format(old or "?"))
    try:  # the grooveherdr chat runs this mid-turn: the watch reloads it once it's idle (#154)
        import names
        names.reload_chat_due()
    except Exception:
        pass
    print("\n".join(lines))
    return 0


def pane_cwd(pane):
    ok, result = herdr_call("pane", "get", pane)
    info = result.get("pane") or {}
    return info.get("foreground_cwd") or info.get("cwd") or ""


def same_folder(a, b):
    norm = lambda p: os.path.normcase(os.path.realpath(p)) if p else ""  # noqa: E731
    return bool(a) and norm(a) == norm(b)


def cd_line(path, shell):
    """The command that changes to `path` in a pane's shell."""
    if shell == "powershell":
        return "Set-Location -LiteralPath '{}'".format(path.replace("'", "''"))
    if shell == "cmd":
        return 'cd /d "{}"'.format(path)
    return "cd " + shlex.quote(path)


def pane_in(root, near=None, wait=5.0):
    """(pane id, whether it's in `root`) for a new pane below `near` (this pane by default), changed to `root` in its
    shell when herdr opened it elsewhere."""
    where = [near] if near else ["--current"]
    ok, result = herdr_call("pane", "split", *where, "--direction", "down", "--cwd", root, "--no-focus",
                            *[x for k, v in NO_GATE.items() for x in ("--env", "{}={}".format(k, v))])
    pane = (result.get("pane") or {}).get("pane_id")
    if not pane:
        return None, False
    if same_folder(pane_cwd(pane), root):
        return pane, True
    import space
    herdr_call("pane", "run", pane, cd_line(root, procs.pane_shell(space.foreground_names(pane))))
    end = time.time() + wait
    while time.time() < end:
        if same_folder(pane_cwd(pane), root):
            return pane, True
        time.sleep(0.5)
    return pane, False


def main():
    ap = argparse.ArgumentParser(description="A groovespace's upgrade when no migration is needed.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("groovespace")
    c.add_argument("--json", action="store_true")
    p = sub.add_parser("apply")
    p.add_argument("groovespace")
    p.add_argument("--dry-run", action="store_true")
    for s in (c, p):
        s.add_argument("--registry", help=argparse.SUPPRESS)
    n = sub.add_parser("pane")
    n.add_argument("groovespace")
    n.add_argument("--near")
    m = sub.add_parser("migrate")
    m.add_argument("groovespace")
    g = sub.add_parser("message", help="a commit message in the groovespace's convention (commits.template)")
    g.add_argument("groovespace")
    g.add_argument("subject")
    for s in (n, m, g):
        s.add_argument("--registry", help=argparse.SUPPRESS)
    a = ap.parse_args()
    root = resolve(a.groovespace, a.registry)
    if not root:
        print("✗ no groovespace {} (a path with .groove/index.md, or a name in the registry)".format(a.groovespace))
        sys.exit(2)
    if a.cmd == "pane":
        pane, ok = pane_in(root, a.near)
        if pane and not ok:
            herdr_call("pane", "close", pane)
        print(json.dumps({"pane": pane, "cwd_ok": ok}))
        sys.exit(0 if ok else (4 if pane else 1))
    if a.cmd == "message":
        print(commit_message(root, a.subject))
        return
    if a.cmd == "migrate":
        # with the worklog gate off: `claude -p` prints only the last message, and with the gate on that was Claude's
        # answer to the gate, not admin-update's report (#97). The upgrade's record is its commit and the grooveherdr's log.
        code, out = run(["claude", "-p", "/groove:admin-update"], cwd=root, env=dict(os.environ, **NO_GATE), timeout=900)
        print(out)
        sys.exit(0 if code == 0 else 1)
    if a.cmd == "check":
        c = check(root)
        print(json.dumps(c, indent=2) if a.json else describe(c))
        return
    sys.exit(apply(root, a.dry_run))


if __name__ == "__main__":
    main()
