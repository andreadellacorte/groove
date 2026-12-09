#!/usr/bin/env python3
"""The upgrade of a groovespace that needs no migration, as one script: the groove plugin updated for the repo, the
`groove-version:` line moved to the new version, and that one file committed. Running sessions keep the groove they
started with until they restart or resume, so it doesn't wait for them to be idle. A migration is different: it
changes repo state, so it stays with /grooveherdr:upgrade, its idle gate and the user's say-so.

  check <groovespace> [--json]   what an upgrade would do: the versions, whether the tree is clean, and the
                                 migrations between the repo's groove-version and the newest groove
  apply <groovespace> [--dry-run]
                                 the no-migration upgrade. Refuses (exit 3) when a migration is pending, and
                                 (exit 2) when the tree isn't clean, so the commit holds nothing but the upgrade

<groovespace> is a path, or the name of a groovespace in the registry. Exit 0 done or up to date; 1 a step failed;
2 not a clean tree, or no such groovespace; 3 a migration is pending (use /grooveherdr:upgrade).
Python 3.9, standard library only.
"""
import argparse
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import groovespaces  # noqa: E402

VERSION_LINE = re.compile(r"^(groove-version:[ \t]*)(['\"]?)([0-9][0-9A-Za-z.+-]*)\2[ \t]*$", re.M)


def run(cmd, cwd=None, timeout=60):
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=timeout)
        return p.returncode, ((p.stdout or "") + (p.stderr or "")).strip()
    except Exception as e:
        return 127, str(e)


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


def migrations(plugin_path, have, newest):
    """The rows of the newest groove's migrations/index.md that admin-update would run: To above `have`, up to
    `newest`. [(to, file)]."""
    rows = []
    text = groovespaces.read(os.path.join(plugin_path, "migrations", "index.md")) if plugin_path else ""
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
    installed, available, path = groovespaces.plugin_versions(plugins_dir(), root)
    have = repo_version(root)
    code, out = run(["git", "-C", root, "status", "--porcelain"], timeout=30)
    newest = max([v for v in (installed, available) if v] or [""], key=groovespaces.version_tuple)
    pending = migrations(path, have, newest) if newest else []
    behind = bool(newest) and (groovespaces.version_tuple(have or "0.0.0") < groovespaces.version_tuple(newest)
                               or groovespaces.version_tuple(installed or "0.0.0") < groovespaces.version_tuple(newest))
    return {"root": root, "groove_version": have, "plugin_installed": installed, "plugin_available": available,
            "target": newest, "behind": behind, "clean": code == 0 and not out, "dirty": out.splitlines()[:8],
            "migrations": [{"to": to, "file": f} for to, f in pending], "scope": scope_of(root)}


def describe(c):
    if not c["behind"]:
        return "{}: up to date (groove {})".format(c["root"], c["groove_version"] or "?")
    lines = ["{}: groove {} → {} (plugin installed {})".format(c["root"], c["groove_version"] or "?", c["target"],
                                                             c["plugin_installed"] or "none")]
    if c["migrations"]:
        lines.append("migration pending: " + ", ".join("{} ({})".format(m["to"], m["file"]) for m in c["migrations"])
                     + " — that's /grooveherdr:upgrade, with its idle gate and the user's say-so")
    if not c["clean"]:
        lines.append("tree not clean: " + ", ".join(c["dirty"]))
    if not c["migrations"] and c["clean"]:
        lines.append("ready: no migration, so `upgrade.py apply` can do it while sessions work")
    return "\n".join(lines)


def apply(root, dry_run=False):
    c = check(root)
    if not c["behind"]:
        print(describe(c))
        return 0
    if c["migrations"]:
        print(describe(c))
        return 3
    if not c["clean"]:
        print(describe(c))
        return 2
    old, new = c["groove_version"], c["target"]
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
        code, out = run(["git", "-C", root, "commit", "-q", "-m", "chore: groove {} → {} (no migration)".format(old, new),
                         "--", ".groove/index.md"], timeout=30)
        if code != 0:
            print("\n".join(lines + ["✗ groove-version is {} but the commit failed: {}".format(
                new, (out.splitlines() or ["?"])[-1])]))
            return 1
        lines.append("✓ groove-version {} → {}, committed".format(old or "?", new))
    lines.append("Running sessions keep groove {} until they restart or resume.".format(old or "?"))
    print("\n".join(lines))
    return 0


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
    a = ap.parse_args()
    root = resolve(a.groovespace, a.registry)
    if not root:
        print("✗ no groovespace {} (a path with .groove/index.md, or a name in the registry)".format(a.groovespace))
        sys.exit(2)
    if a.cmd == "check":
        c = check(root)
        print(json.dumps(c, indent=2) if a.json else describe(c))
        return
    sys.exit(apply(root, a.dry_run))


if __name__ == "__main__":
    main()
