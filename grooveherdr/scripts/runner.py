#!/usr/bin/env python3
"""A stable way to run grooveherdr's scripts from outside the plugin.

herdr installs the plugin in a folder whose path changes on `herdr plugin update`. So anything recorded
outside the plugin, such as the tab-bar entry in config.toml or the board pane's command in the grooveherdr
space, calls `run` in the plugin's config folder (stable: `herdr plugin config-dir grooveherdr`). Each time it
runs, it asks herdr where the plugin lives now, falls back to the folder it was written from, and runs the
script from there:

    <config folder>/run <script.py> [args...]

On Windows, where herdr's panes run PowerShell and its commands have no sh, the runner is `run.py`, a Python script
started with the Python that wrote it: runner_argv() gives the command either way, command_line() in procs.py
quotes it for a shell (#66).

Python 3.9, standard library only.
"""
from __future__ import annotations

import os
import shlex
import subprocess
import sys
from typing import List, Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dirs  # noqa: E402
import procs  # noqa: E402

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


RUNNER_PY = """# grooveherdr's runner (Windows), written by grooveherdr's setup.py and space.py. herdr installs the plugin in a
# folder that changes on `herdr plugin update`: this finds the current one and runs a script from it.
#   <python> run.py <script.py> [args...]
import json
import os
import subprocess
import sys

FALLBACK = {fallback!r}


def root():
    try:
        out = subprocess.run(["herdr", "plugin", "list", "--json"], capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=15,
                             creationflags=0x08000000 if os.name == "nt" else 0).stdout  # no console window (#91)
        for p in json.loads(out).get("result", {{}}).get("plugins", []):
            if p.get("plugin_id") == "grooveherdr" and os.path.isdir(os.path.join(p.get("plugin_root") or "", "scripts")):
                return p["plugin_root"]
    except Exception:
        pass
    return FALLBACK


if len(sys.argv) < 2:
    sys.exit("usage: run.py <script.py> [args...]")
# A script that exits with RELOAD (the board, on R) runs again, from the plugin's folder as herdr reports it then: the
# new code after an update, in this same process. Windows has no exec, and a board running the next as its child
# nested one more pair of Pythons on every reload.
env = dict(os.environ, GROOVEHERDR_RELOAD="{reload}")
while True:
    code = subprocess.call([sys.executable, os.path.join(root(), "scripts", sys.argv[1])] + sys.argv[2:], env=env)
    if code != {reload}:
        sys.exit(code)
"""

# What board.py exits with, under a run.py that sets $GROOVEHERDR_RELOAD, to be started again (#91). EX_TEMPFAIL.
RELOAD = 75


_reported: Optional[str] = None  # what `herdr plugin config-dir` answered, asked once per process (#91)


def config_dir(create: bool = False) -> str:
    """grooveherdr's config folder: $HERDR_PLUGIN_CONFIG_DIR when herdr runs us, else what herdr reports (asked once
    per process: a board tick called this about ten times, each a herdr process)."""
    global _reported
    d = os.environ.get("HERDR_PLUGIN_CONFIG_DIR")
    if not d:
        if _reported is None:
            try:
                _reported = subprocess.run(["herdr", "plugin", "config-dir", "grooveherdr"], capture_output=True,
                                           text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL,
                                           creationflags=procs.NO_WINDOW, timeout=10).stdout.strip()
            except Exception:
                _reported = ""
        d = _reported
    d = d or dirs.plugin_config_dir()
    if create:
        os.makedirs(d, exist_ok=True)
    return d


def runner_name() -> str:
    return "run.py" if procs.WINDOWS else "run"


def runner_path() -> str:
    return os.path.join(config_dir(), runner_name())


def runner_argv(path: Optional[str] = None) -> List[str]:
    """The command that runs the runner: the script itself, or on Windows this Python with run.py."""
    path = path or runner_path()
    return [sys.executable, path] if procs.WINDOWS else [path]


def runner_text() -> str:
    if procs.WINDOWS:
        return RUNNER_PY.format(fallback=os.path.dirname(HERE), reload=RELOAD)
    return RUNNER.format(py=shlex.quote(sys.executable), fallback=shlex.quote(os.path.dirname(HERE)))


def ensure_runner() -> str:
    """Write (or refresh) the runner and return its path."""
    path = os.path.join(config_dir(create=True), runner_name())
    text = runner_text()
    try:
        with open(path, encoding="utf-8", errors="replace") as f:  # one written in the locale's encoding differs
            current = f.read()
    except FileNotFoundError:
        current = None
    if current != text:
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    os.chmod(path, 0o755)
    return path


if __name__ == "__main__":
    print(ensure_runner())
