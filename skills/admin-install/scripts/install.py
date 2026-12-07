#!/usr/bin/env python3
"""Set a repo up for groove, with groove's defaults decided rather than asked. Safe to re-run: every step checks
before it writes, and nothing the user owns is overwritten.

  git                         `git init` when the folder isn't a repo yet
  .groove/index.md            written when missing: groove-version, the worklog gate on, the relationship graph on
                              (graph.path), herdr sessions on when herdr is on PATH (admin-config changes any of it)
  backlog.config.yml          written from the template when missing (prefix from the repo name); an existing one
                              is only checked
  backlog CLI                 installed with `npm install -g backlog.md` when it's missing and npm is there
  .groove/tasks/, memory/     the folders
  .groove/hooks/, .cache/     the folders
  the graph folder            people/, teams/, products/, resources/ and graph-install's README, when graph.path is set
  .groove/.gitignore          written once, when missing; after that it's the user's file
  .groove/IDENTITY.md         a short stub, when missing; after that it's the user's file
  .claude/settings.json       groove's marketplace and enabledPlugins entries merged in; every other key kept
  a local commit              of what it wrote, and only that (settings.json only when it had no other uncommitted
                              change), so the worklog gate it turns on doesn't send the install's own turn back
Then it runs admin-doctor's checks and prints them.

With --grooveherdr it also sets up grooveherdr, groove's optional herdr coordinator, with this repo as its home:
the Claude Code plugin (project scope), the herdr plugin (`herdr plugin install … --yes`), then the herdr plugin's
own `setup.py install --home <repo>` (keys, tab bar, reload). groove reaches grooveherdr only through those
installs, never through files in its own repo. Without the flag, when herdr is on PATH and grooveherdr isn't
installed in it, one ℹ line says so.

Usage: install.py [--prefix GRV] [--project NAME] [--grooveherdr] [--no-backlog-install] [--no-doctor] [--dry-run]
  --prefix   Backlog.md task prefix, letters only (default: from the repo name)
Exit 0 done; 2 bad arguments; 3 the repo needs /groove:admin-update first (nothing written).
"""
import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys

PLUGIN_ROOT = os.environ.get("CLAUDE_PLUGIN_ROOT") or os.path.abspath(os.path.join(os.path.dirname(__file__), *[".."] * 3))
sys.path.insert(0, os.path.join(PLUGIN_ROOT, "lib"))
from groove import config, get, plugin_version, project_root, read  # noqa: E402

TEMPLATE = os.path.join(PLUGIN_ROOT, "skills", "admin-install", "templates", "backlog.config.yml")
MEMORY = ["daily", "weekly", "monthly", "specs", "learned", "docs"]
GRAPH = ".groove/memory/graph"
GRAPH_FOLDERS = ["people", "teams", "products", "resources"]
GRAPH_README = os.path.join(PLUGIN_ROOT, "skills", "graph-install", "templates", "README.md")
GITIGNORE = """# groove commits everything below .groove/ except its scratch cache.
# Uncomment a line to keep that part on this machine only.
.cache/
# memory/
# memory/graph/
# tasks/
# handoffs/
"""
IDENTITY = """# Identity

<!-- Who you are, your role, your goals and active projects, how you like to work. groove adds this file to every
     session. Fill it in as you go; delete it to stop. -->

## Who
{who}
## Role and goals

## Active projects
"""
INDEX = """---
groove-version: {version}
worklog:
  gate: on                 # off | on | strict
graph:
  path: {graph}
{herdr}---
"""
HERDR = """herdr:
  enabled: on              # on | off
  max_active: 3            # open task tabs allowed
"""
MARKETPLACE = {"source": {"source": "github", "repo": "andreadellacorte/groove"}, "autoUpdate": True}


def repo_name(root):
    r = subprocess.run(["git", "-C", root, "remote", "get-url", "origin"], capture_output=True, text=True)
    url = r.stdout.strip() if r.returncode == 0 else ""
    name = re.sub(r"\.git$", "", url.rstrip("/").split("/")[-1].split(":")[-1]) if url else ""
    return name or os.path.basename(os.path.abspath(root))


def default_prefix(name):
    """groove → GRV, my-api → MA, billing → BLL: initials of the words, else the consonants of one word."""
    words = [w for w in re.split(r"[^A-Za-z]+", name) if w]
    if len(words) > 1:
        return "".join(w[0] for w in words[:4]).upper()
    word = words[0] if words else "task"
    consonants = word[0] + re.sub(r"[aeiouAEIOU]", "", word[1:])
    return (consonants if len(consonants) >= 3 else word)[:3].upper()


def quiet(cmd, root, timeout=300):
    try:
        r = subprocess.run(cmd, cwd=root, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=timeout)
        return r.returncode, (r.stdout + r.stderr).strip()
    except Exception as e:
        return 127, str(e)


def backlog_version(root):
    if not shutil.which("backlog"):
        return ""
    code, out = quiet(["backlog", "--version"], root, 30)
    return out.splitlines()[0] if code == 0 and out else ""


GROOVEHERDR_SOURCE = "andreadellacorte/groove/grooveherdr"


def herdr_plugin_root(root):
    """Where herdr installed grooveherdr, or "" when it isn't installed (or herdr can't say)."""
    code, out = quiet(["herdr", "plugin", "list", "--json"], root, 30)
    try:
        plugins = json.loads(out).get("result", {}).get("plugins", []) if code == 0 else []
    except ValueError:
        plugins = []
    return next((p.get("plugin_root", "") for p in plugins if p.get("plugin_id") == "grooveherdr"), "")


def grooveherdr(root):
    """Set up grooveherdr on both sides with this repo as its home. Lines to print."""
    if not shutil.which("herdr"):
        return ["✗ grooveherdr needs herdr, which isn't on PATH — install herdr (herdr.dev), then run this again"]
    lines = []
    if shutil.which("claude"):
        code, out = quiet(["claude", "plugin", "install", "grooveherdr@groove", "--scope", "project"], root)
        lines.append("✓ grooveherdr: Claude Code plugin installed for this repo" if code == 0 else
                     "✗ grooveherdr: claude plugin install failed ({})".format((out.splitlines() or ["?"])[-1]))
    else:
        lines.append("ℹ grooveherdr: claude isn't on PATH — run: claude plugin install grooveherdr@groove --scope project")
    plugin = herdr_plugin_root(root)
    if not plugin:
        code, out = quiet(["herdr", "plugin", "install", GROOVEHERDR_SOURCE, "--yes"], root)
        plugin = herdr_plugin_root(root) if code == 0 else ""
        if not plugin:
            return lines + ["✗ grooveherdr: herdr plugin install failed ({})".format((out.splitlines() or ["?"])[-1])]
        lines.append("✓ grooveherdr: herdr plugin installed")
    else:
        lines.append("✓ grooveherdr: herdr plugin already installed")
    setup = os.path.join(plugin, "scripts", "setup.py")
    code, out = quiet([sys.executable, setup, "install", "--home", root], root, 60)
    detail = "; ".join(l for l in out.splitlines() if l.strip())
    lines.append(("✓ grooveherdr: herdr set up ({}) — prefix+alt+g opens its space" if code == 0 else
                  "✗ grooveherdr: setup failed ({})").format(detail))
    return lines


def commit_setup(root, with_settings):
    """Commit what install wrote, and nothing else: .groove/ (as its .gitignore allows), backlog.config.yml, and
    .claude/settings.json when it had no other uncommitted change."""
    paths = [p for p in [".groove", "backlog.config.yml"] + ([".claude/settings.json"] if with_settings else [])
             if os.path.exists(os.path.join(root, p))]
    if quiet(["git", "-C", root, "add", "--", *paths], root, 30)[0] != 0:
        return "ℹ couldn't stage groove's files — commit them yourself: git add .groove backlog.config.yml"
    if quiet(["git", "-C", root, "diff", "--cached", "--quiet", "--", *paths], root, 30)[0] == 0:
        return "✓ git: nothing new to commit"
    code, out = quiet(["git", "-C", root, "commit", "-q", "-m", "groove: set up this repo (admin-install)", "--", *paths],
                      root, 30)
    return ("✓ git: committed groove's files locally (not pushed)" if code == 0 else
            ("ℹ git: no git identity here, so groove's files aren't committed — set one (git config --global user.name "
             "\"Your Name\" and user.email you@example.com), then commit .groove/ and backlog.config.yml"
             if re.search(r"identity|user\.(name|email)|tell me who you are", out, re.I) else
             "ℹ git: couldn't commit groove's files ({}) — commit them yourself".format((out.splitlines() or ["?"])[-1])))


def needs_update(root, cfg):
    if os.path.isdir(os.path.join(root, ".groove", "hooks", "claude")) or glob.glob(os.path.join(root, ".agents", "skills", "groove*")):
        return "a groove 0.x setup is still here"
    if get(cfg, "tasks.storage", None) is not None or get(cfg, "tasks.backend", None) is not None:
        return "the config still has the 1.x tasks.storage key"
    return ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--prefix")
    ap.add_argument("--project")
    ap.add_argument("--grooveherdr", action="store_true", help="also set up grooveherdr, with this repo as its home")
    ap.add_argument("--no-backlog-install", action="store_true", help="don't install the backlog CLI when it's missing")
    ap.add_argument("--no-doctor", action="store_true", help="don't run the health checks at the end")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    if a.prefix and not re.fullmatch(r"[A-Za-z]+", a.prefix):
        print("install: the prefix must be letters only (Backlog.md refuses digits and dashes): " + a.prefix, file=sys.stderr)
        sys.exit(2)
    root = project_root()
    groove = os.path.join(root, ".groove")
    cfg = config(root)
    why = needs_update(root, cfg)
    if why:
        print("✗ {} — run /groove:admin-update first; nothing was written".format(why))
        sys.exit(3)

    done = []
    lines = []
    if quiet(["git", "-C", root, "rev-parse", "--is-inside-work-tree"], root, 30)[0] != 0:
        done.append("git init")
        if not a.dry_run:
            code, out = quiet(["git", "init", "-q", root], root, 30)
            lines.append("✓ git: initialised this folder as a repository" if code == 0 else
                         "✗ git init failed ({}) — groove needs a git repository".format(out))
        else:
            lines.append("✓ git: would initialise this folder as a repository")

    def write(path, text, what):
        done.append(what)
        if not a.dry_run:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                f.write(text)

    def mkdirs(paths, what):
        missing = [p for p in paths if not os.path.isdir(p)]
        if missing:
            done.append(what)
            if not a.dry_run:
                for p in missing:
                    os.makedirs(p, exist_ok=True)

    index = os.path.join(groove, "index.md")
    if not os.path.exists(index):
        herdr = bool(shutil.which("herdr"))
        write(index, INDEX.format(version=plugin_version(), graph=GRAPH, herdr=HERDR if herdr else ""), "index")
        lines.append("✓ config: .groove/index.md written: worklog gate on, graph on{} (/groove:admin-config changes them)".format(
            ", herdr sessions on (herdr found)" if herdr else ""))
    else:
        lines.append("✓ config: .groove/index.md (yours, left as it is)")

    backlog_cfg = os.path.join(root, "backlog.config.yml")
    if os.path.exists(backlog_cfg):
        text = read(backlog_cfg)
        directory = re.search(r"^backlog_directory:[ \t]*['\"]?([^'\"\n]*)", text, re.M)
        prefix = re.search(r"^task_prefix:[ \t]*['\"]?([A-Za-z]*)", text, re.M)
        if not directory or directory.group(1).strip().rstrip("/") != ".groove/tasks":
            lines.append("✗ backlog.config.yml points at {}, not .groove/tasks — left as it is; ask before changing it, "
                         "the tasks may live there".format(directory.group(1) if directory else "nothing"))
        else:
            lines.append("✓ task store: backlog.config.yml (prefix {})".format(prefix.group(1) if prefix else "?"))
    else:
        name = a.project or repo_name(root)
        prefix = (a.prefix or default_prefix(name)).upper()
        template = "\n".join(l for l in read(TEMPLATE).splitlines() if not l.startswith("#")) + "\n"
        write(backlog_cfg, template.replace("[PROJECT_NAME]", name.replace('"', "")).replace("[PREFIX]", prefix), "backlog")
        lines.append("✓ task store: backlog.config.yml written (project {}, prefix {})".format(name, prefix))
    mkdirs([os.path.join(groove, "tasks", "tasks"), os.path.join(groove, "tasks", "archive", "tasks")], "task folders")

    version = backlog_version(root)
    if version:
        lines.append("✓ backlog {}".format(version))
    elif shutil.which("npm") and not a.no_backlog_install:
        done.append("backlog CLI")
        if a.dry_run:
            lines.append("✓ backlog: would install it with npm install -g backlog.md")
        else:
            code, out = quiet(["npm", "install", "-g", "backlog.md"], root)
            version = backlog_version(root)
            lines.append("✓ backlog {} installed (npm install -g backlog.md)".format(version) if version else
                         "ℹ backlog CLI: npm install -g backlog.md didn't work ({}) — install it yourself; until then "
                         "skills read and write the task files directly".format((out.splitlines() or ["?"])[-1]))
    else:
        lines.append("ℹ backlog CLI not found on Claude Code's PATH — install it from github.com/MrLesk/Backlog.md "
                     "(npm backlog.md or Homebrew); until then skills read and write the task files directly")

    mkdirs([os.path.join(groove, "memory", m) for m in MEMORY], "memory folders")
    lines.append("✓ memory folders")
    mkdirs([os.path.join(groove, "hooks"), os.path.join(groove, ".cache")], "hooks and cache folders")

    graph = GRAPH if "index" in done else get(cfg, "graph.path")
    if graph:
        gdir = os.path.join(root, graph)
        mkdirs([os.path.join(gdir, f) for f in GRAPH_FOLDERS], "graph folders")
        if not os.path.exists(os.path.join(gdir, "README.md")):
            write(os.path.join(gdir, "README.md"), read(GRAPH_README), "graph README")
        lines.append("✓ relationship graph at {} (/groove:graph-node adds people, teams, products, resources)".format(graph))

    gitignore = os.path.join(groove, ".gitignore")
    if os.path.exists(gitignore):
        lines.append("✓ .groove/.gitignore (yours, left as it is)")
    else:
        write(gitignore, GITIGNORE, "gitignore")
        lines.append("✓ .groove/.gitignore written: commits everything but .cache/")

    identity = os.path.join(groove, "IDENTITY.md")
    if not os.path.exists(identity):
        code, name = quiet(["git", "config", "user.name"], root, 10)
        write(identity, IDENTITY.format(who="- {}\n".format(name) if code == 0 and name else ""), "identity")
        lines.append("✓ .groove/IDENTITY.md started: fill it in as you go, groove adds it to every session")

    settings_path = os.path.join(root, ".claude", "settings.json")
    settings_was_clean = quiet(["git", "-C", root, "status", "--porcelain", "--", settings_path], root, 30) == (0, "")
    raw = read(settings_path, "{}") or "{}"
    try:
        settings = json.loads(raw)
        if not isinstance(settings, dict):
            raise ValueError("not an object")
    except ValueError:
        lines.append("✗ .claude/settings.json isn't valid JSON — left as it is; fix it and run this again")
    else:
        changed = False
        markets = settings.setdefault("extraKnownMarketplaces", {})
        if "groove" not in markets:
            markets["groove"], changed = MARKETPLACE, True
        plugins = settings.setdefault("enabledPlugins", {})
        if plugins.get("groove@groove") is not True:
            plugins["groove@groove"], changed = True, True
        if changed:
            write(settings_path, json.dumps(settings, indent=2) + "\n", "settings")
        lines.append("✓ project settings: groove plugin on for this repo")

    if a.grooveherdr and not a.dry_run:
        lines += grooveherdr(root)
    elif shutil.which("herdr") and not herdr_plugin_root(root):
        lines.append("ℹ herdr found: grooveherdr (a coordinator chat and a live board of every groovespace) isn't set "
                     "up — /groove:admin-install can do it in one step")

    if a.dry_run:
        print("Dry run — would write: " + (", ".join(done) if done else "nothing"))
    print("\n".join(lines))
    if not a.dry_run and not a.no_doctor:
        doctor = os.path.join(PLUGIN_ROOT, "skills", "admin-doctor", "scripts", "doctor.py")
        sys.stdout.flush()
        print()
        sys.stdout.flush()
        subprocess.run([sys.executable, doctor], cwd=root, env=dict(os.environ, CLAUDE_PROJECT_DIR=root),
                       stdin=subprocess.DEVNULL)
        print()
    # last, after the doctor: `backlog doctor` fills in defaults in backlog.config.yml, which belong in the commit
    if done and not a.dry_run:
        print(commit_setup(root, settings_was_clean and "settings" in done))


if __name__ == "__main__":
    main()
