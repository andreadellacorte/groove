#!/usr/bin/env python3
"""Set a repo up for groove. Safe to re-run: every step checks before it writes, and nothing the user owns
is overwritten.

  .groove/index.md            written with groove-version only when missing (admin-config fills in the rest)
  backlog.config.yml          written from the template when missing; an existing one is only checked
  .groove/tasks/, memory/     the folders
  .groove/hooks/, .cache/     the folders
  .groove/.gitignore          written once, when missing; after that it's the user's file
  .claude/settings.json       groove's marketplace and enabledPlugins entries merged in; every other key kept

Usage: install.py [--prefix GRV] [--project NAME] [--dry-run]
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
GITIGNORE = """# groove commits everything below .groove/ except its scratch cache.
# Uncomment a line to keep that part on this machine only.
.cache/
# memory/
# tasks/
# handoffs/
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

    lines = []
    index = os.path.join(groove, "index.md")
    if not os.path.exists(index):
        write(index, "---\ngroove-version: {}\n---\n".format(plugin_version()), "index")
    lines.append("✓ config: .groove/index.md" + (" (new: defaults; /groove:admin-config to change them)" if "index" in done else ""))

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

    version = ""
    if shutil.which("backlog"):
        r = subprocess.run(["backlog", "--version"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        version = r.stdout.strip().splitlines()[0] if r.returncode == 0 and r.stdout.strip() else ""
    lines.append("✓ backlog {}".format(version) if version else
                 "ℹ backlog CLI not found on Claude Code's PATH — install it from github.com/MrLesk/Backlog.md "
                 "(npm backlog.md or Homebrew); until then skills read and write the task files directly")

    mkdirs([os.path.join(groove, "memory", m) for m in MEMORY], "memory folders")
    lines.append("✓ memory folders")
    mkdirs([os.path.join(groove, "hooks"), os.path.join(groove, ".cache")], "hooks and cache folders")

    gitignore = os.path.join(groove, ".gitignore")
    if os.path.exists(gitignore):
        lines.append("✓ .groove/.gitignore (yours, left as it is)")
    else:
        write(gitignore, GITIGNORE, "gitignore")
        lines.append("✓ .groove/.gitignore written: commits everything but .cache/")

    settings_path = os.path.join(root, ".claude", "settings.json")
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

    if a.dry_run:
        print("Dry run — would write: " + (", ".join(done) if done else "nothing"))
    print("\n".join(lines))


if __name__ == "__main__":
    main()
