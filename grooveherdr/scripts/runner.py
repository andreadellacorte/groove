#!/usr/bin/env python3
"""A stable way to run grooveherdr's scripts from outside the plugin.

herdr installs the plugin in a folder whose path changes on `herdr plugin update`. So anything recorded
outside the plugin, such as the tab-bar entry in config.toml or the board pane's command in the grooveherdr
space, calls `run` in the plugin's config folder (stable: `herdr plugin config-dir grooveherdr`). Each time it
runs, it asks herdr where the plugin lives now, falls back to the folder it was written from, and runs the
script from there:

    <config folder>/run <script.py> [args...]

Python 3.9, standard library only.
"""
import os
import shlex
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

RUNNER = """#!/bin/sh
# grooveherdr's runner, written by grooveherdr's setup.py and space.py. herdr installs the plugin in a folder
# that changes on `herdr plugin update`: this finds the current one and runs a script from it.
#   run <script.py> [args...]
root=$(herdr plugin list --json 2>/dev/null | {py} -c 'import json, sys
for p in json.load(sys.stdin).get("result", {{}}).get("plugins", []):
    if p.get("plugin_id") == "grooveherdr":
        print(p.get("plugin_root", ""))
        break' 2>/dev/null)
[ -d "$root/scripts" ] || root={fallback}
script=$1
shift
exec {py} "$root/scripts/$script" "$@"
"""


def config_dir(create=False):
    """grooveherdr's config folder: $HERDR_PLUGIN_CONFIG_DIR when herdr runs us, else what herdr reports."""
    d = os.environ.get("HERDR_PLUGIN_CONFIG_DIR")
    if not d:
        try:
            d = subprocess.run(["herdr", "plugin", "config-dir", "grooveherdr"], capture_output=True, text=True,
                               timeout=10).stdout.strip()
        except Exception:
            d = ""
    d = d or os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"),
                          "herdr", "plugins", "config", "grooveherdr")
    if create:
        os.makedirs(d, exist_ok=True)
    return d


def runner_path():
    return os.path.join(config_dir(), "run")


def runner_text():
    return RUNNER.format(py=shlex.quote(sys.executable), fallback=shlex.quote(os.path.dirname(HERE)))


def ensure_runner():
    """Write (or refresh) the runner and return its path."""
    path = os.path.join(config_dir(create=True), "run")
    text = runner_text()
    try:
        with open(path) as f:
            current = f.read()
    except FileNotFoundError:
        current = None
    if current != text:
        with open(path, "w") as f:
            f.write(text)
    os.chmod(path, 0o755)
    return path


if __name__ == "__main__":
    print(ensure_runner())
