#!/usr/bin/env python3
"""groove's health checks for the repo it runs in. Read-only: it never changes a file.

Prints one line per check, grouped, with ✓ (fine), ℹ (worth knowing) or ✗ (a problem, with its fix),
then "All checks passed." or "N issues found.". Exit 0 when nothing is ✗, 1 otherwise.
Usage: doctor.py
"""
import glob
import json
import os
import re
import shutil
import subprocess
import sys

PLUGIN_ROOT = os.environ.get("CLAUDE_PLUGIN_ROOT") or os.path.abspath(os.path.join(os.path.dirname(__file__), *[".."] * 3))
sys.path.insert(0, os.path.join(PLUGIN_ROOT, "lib"))
from groove import config, dropped_keys, get, plugin_version, project_root, read, version_tuple  # noqa: E402

MEMORY_FOLDERS = ["daily", "weekly", "monthly", "specs", "learned"]


def run(cmd, root, timeout=20):
    try:
        r = subprocess.run(cmd, cwd=root, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=timeout)
        return r.returncode, r.stdout + r.stderr
    except Exception as e:
        return 127, str(e)


class Report:
    def __init__(self):
        self.groups, self.issues = [], 0

    def group(self, name):
        self.groups.append((name, []))

    def ok(self, text):
        self.groups[-1][1].append("✓ " + text)

    def info(self, text):
        self.groups[-1][1].append("ℹ " + text)

    def bad(self, text, fix):
        self.issues += 1
        self.groups[-1][1].append("✗ {} — {}".format(text, fix))

    def print(self):
        print("groove doctor\n" + "─" * 37)
        for name, lines in self.groups:
            if lines:
                print(name + "\n" + "\n".join("  " + line for line in lines))
        print("─" * 37)
        print("All checks passed." if not self.issues else "{} issue{} found.".format(self.issues, "" if self.issues == 1 else "s"))


def check_versions(rep, cfg):
    rep.group("versions")
    plugin, repo = plugin_version(), get(cfg, "groove-version", "0.1.0")
    if plugin and version_tuple(repo) < version_tuple(plugin):
        rep.bad("repo at {}, plugin at {}".format(repo, plugin), "run: /groove:admin-update")
    else:
        rep.ok("plugin {}, repo {}".format(plugin or "?", repo))


def legacy_setup(root):
    found = []
    for pattern, what in [(".agents/skills/groove*", ".agents/skills/groove*"), (".claude/skills/groove*", ".claude/skills/groove*")]:
        if glob.glob(os.path.join(root, pattern)):
            found.append(what)
    settings = read(os.path.join(root, ".claude", "settings.json"))
    if ".groove/hooks/claude/" in settings or ".agents/skills/groove" in settings:
        found.append("hook commands in .claude/settings.json")
    if glob.glob(os.path.join(root, ".groove", "hooks", "claude", "*")):
        found.append(".groove/hooks/claude/")
    return found


def check_setup(rep, root, cfg):
    rep.group("setup")
    old = legacy_setup(root)
    if old:
        rep.bad("groove 0.x setup still present ({})".format(", ".join(old)), "run: /groove:admin-update")
    else:
        rep.ok("no groove 0.x leftovers")
    rep.group("config")
    keys = dropped_keys(cfg)
    if keys:
        rep.bad("leftover 1.x settings ({})".format(", ".join(keys)), "run: /groove:admin-update")
    else:
        rep.ok(".groove/index.md has groove-version, no 1.x keys" if get(cfg, "groove-version") else ".groove/index.md")


def check_stores(rep, root, cfg):
    rep.group("stores")
    backlog_cfg = os.path.join(root, "backlog.config.yml")
    directory = re.search(r"^backlog_directory:[ \t]*['\"]?([^'\"\n]+)", read(backlog_cfg), re.M)
    if not os.path.exists(backlog_cfg) or not os.path.isdir(os.path.join(root, ".groove", "tasks", "tasks")):
        rep.bad("task store not set up", "run: /groove:admin-install")
    elif not directory or directory.group(1).strip().rstrip("/") != ".groove/tasks":
        rep.bad("backlog.config.yml points at {}, not .groove/tasks".format(directory.group(1) if directory else "nothing"),
                "set backlog_directory: \".groove/tasks\" (or move the tasks there)")
    else:
        rep.ok("task store (backlog.config.yml, .groove/tasks/)")
    if glob.glob(os.path.join(root, ".groove", "tasks", "*--*.md")):
        rep.bad("1.x task files left in .groove/tasks/", "run: /groove:admin-update")
    if shutil.which("backlog"):
        code, out = run(["backlog", "doctor"], root)
        if code == 0:
            rep.ok("backlog on PATH for Claude Code; backlog doctor is clean")
        else:
            rep.bad("backlog doctor found duplicate IDs or dependency cycles",
                    "run: backlog doctor to preview the repair, then backlog doctor --fix")
    else:
        rep.info("backlog isn't on PATH for Claude Code — skills fall back to the task files; "
                 "see github.com/MrLesk/Backlog.md to install it")
    mem = os.path.join(root, ".groove", "memory")
    missing = [f for f in MEMORY_FOLDERS if not os.path.isdir(os.path.join(mem, f))]
    if missing:
        rep.bad("missing memory folders: {}".format(", ".join(missing)), "run: /groove:admin-install")
    else:
        rep.ok("memory folders")
    if get(cfg, "herdr.enabled", "off") != "on":
        rep.info("herdr: off")
    elif not shutil.which("herdr"):
        rep.bad("herdr is on but isn't on PATH", "see the herdr section of the README")
    elif run(["herdr", "workspace", "list"], root)[0] != 0:
        rep.bad("herdr is on but isn't running", "start herdr, then run this again")
    else:
        rep.ok("herdr: on, running")


def plugin_install_records():
    """groove's records in Claude Code's installed_plugins.json, or None when there's nothing to judge by: no file,
    or groove running from somewhere the records don't name (a checkout loaded with --plugin-dir)."""
    home = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    try:
        with open(os.path.join(home, "plugins", "installed_plugins.json")) as f:
            records = json.load(f).get("plugins", {}).get("groove@groove", [])
    except Exception:
        return None
    paths = {os.path.realpath(r.get("installPath", "")) for r in records if isinstance(r, dict)}
    if not records or os.path.realpath(PLUGIN_ROOT) not in paths:
        return None
    return [r for r in records if isinstance(r, dict)]


def check_install_record(rep, root):
    """Settings turn groove on, but Claude Code has no install for this folder: it was moved or cloned, and the
    plugin won't load here until it's installed again (a project-scope install is tied to its folder's path)."""
    records = plugin_install_records()
    if records is None or any(r.get("scope") == "user" for r in records):
        return
    here = os.path.realpath(root)
    if any(r.get("scope") in ("project", "local") and os.path.realpath(r.get("projectPath", "")) == here
           for r in records):
        return
    elsewhere = sorted({r.get("projectPath", "") for r in records if r.get("projectPath")})
    rep.bad("Claude Code has no groove install for this folder{} — groove won't load here".format(
        " (installed for {}: moved?)".format(", ".join(elsewhere)) if elsewhere else ""),
        "run: claude plugin install groove@groove --scope project, then restart Claude Code")


def check_project(rep, root, cfg):
    rep.group("project")
    enabled = False
    for name in ("settings.json", "settings.local.json"):
        try:
            enabled = enabled or json.loads(read(os.path.join(root, ".claude", name), "{}")).get(
                "enabledPlugins", {}).get("groove@groove") is True
        except Exception:
            pass
    if enabled:
        rep.ok(".claude/settings.json turns the groove plugin on")
        check_install_record(rep, root)
    else:
        rep.info("the groove plugin isn't turned on in this repo's settings, so teammates won't be told to install it — "
                 "run: /groove:admin-install")
    rep.info("worklog gate: {}".format(get(cfg, "worklog.gate", "off")))
    graph = get(cfg, "graph.path")
    if graph:
        full = os.path.join(root, graph)
        if os.path.isfile(os.path.join(full, "README.md")):
            nodes = sum(1 for d, _, fs in os.walk(full) for f in fs if f.endswith(".md") and f != "README.md")
            rep.ok("graph at {} ({} nodes)".format(graph, nodes))
        else:
            rep.bad("graph.path is {} but the folder is missing".format(graph), "run: /groove:graph-install " + graph)


def check_loading(rep, root):
    rep.group("loading")
    claude = [read(os.path.join(root, p)) for p in ("CLAUDE.md", os.path.join(".claude", "CLAUDE.md"))
              if os.path.exists(os.path.join(root, p))]
    if os.path.exists(os.path.join(root, "AGENTS.md")) and claude:
        if any(re.search(r"^@AGENTS\.md\s*$", c, re.M) for c in claude):
            rep.ok("CLAUDE.md imports AGENTS.md")
        else:
            rep.bad("CLAUDE.md doesn't import AGENTS.md, so groove's graduated lessons never load",
                    "add a line @AGENTS.md to CLAUDE.md")
    if read(os.path.join(root, ".groove", "IDENTITY.md")).strip():
        through = any(re.search(r"^@\.groove/IDENTITY\.md\s*$", c, re.M) for c in claude)
        rep.ok(".groove/IDENTITY.md loads through {}".format("CLAUDE.md" if through else "groove's session context"))


PROBE = ("import json, sys; print(json.dumps({'version': '.'.join(map(str, sys.version_info[:3])), "
         "'executable': sys.executable, 'encoding': sys.stdout.encoding}))")


def check_python(rep, root):
    """The Python groove's hooks get: they run `sh hooks/py <script>`, which picks python3, python or py -3 (#66)."""
    rep.group("python")
    launcher = os.path.join(PLUGIN_ROOT, "hooks", "py")
    if not shutil.which("sh"):
        rep.bad("no sh on PATH, so groove's hooks can't start",
                "on Windows, install Git for Windows (Claude Code runs hooks in its Git Bash)")
        return
    code, out = run(["sh", launcher, "-c", PROBE], root)
    try:
        found = json.loads(out.strip().splitlines()[-1])
    except Exception:
        found = None
    if code != 0 or not isinstance(found, dict):
        rep.bad("the hooks' launcher found no Python 3.9 or later ({})".format(out.strip() or "exit {}".format(code)),
                "install Python 3.9 or later (on Windows from python.org), or set GROOVE_PYTHON to the command for it")
        return
    rep.ok("hooks run Python {} ({})".format(found.get("version"), found.get("executable")))
    encoding = str(found.get("encoding") or "").lower().replace("-", "").replace("_", "")
    if encoding == "utf8":
        rep.ok("hook output is UTF-8")
    else:
        rep.bad("hook output is {}, not UTF-8: groove's ✓ and — can't print".format(found.get("encoding")),
                "unset PYTHONIOENCODING and PYTHONUTF8, or set them to utf-8 and 1 "
                "(the launcher turns UTF-8 mode on unless PYTHONUTF8 is set)")


def main():
    root = project_root()
    rep = Report()
    rep.group("repo")
    if run(["git", "rev-parse", "--is-inside-work-tree"], root)[0] != 0:
        rep.bad("not a git repository", "groove needs one: git init")
        rep.print()
        sys.exit(1)
    if not os.path.exists(os.path.join(root, ".groove", "index.md")):
        rep.bad("no .groove/index.md", "run: /groove:admin-install")
        rep.print()
        sys.exit(1)
    cfg = config(root)
    for check in (lambda: check_versions(rep, cfg), lambda: check_setup(rep, root, cfg),
                  lambda: check_stores(rep, root, cfg), lambda: check_project(rep, root, cfg),
                  lambda: check_loading(rep, root), lambda: check_python(rep, root)):
        try:
            check()
        except Exception as e:  # one broken check must not hide the others
            rep.bad("a check failed to run ({})".format(e), "report this as a groove bug")
    rep.print()
    sys.exit(1 if rep.issues else 0)


if __name__ == "__main__":
    main()
