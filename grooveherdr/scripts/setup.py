#!/usr/bin/env python3
"""Add grooveherdr's settings to herdr's config.toml, or take them out again. Everything goes in one block
between marker lines, and nothing outside it is touched:

  - keys: prefix+alt+g opens the grooveherdr space, prefix+alt+b the board popup
  - the tab bar's right edge: a short status line (`groovespaces.py --line`), refreshed every minute, run through
    the runner in grooveherdr's config folder (runner.py) so it keeps working after `herdr plugin update`
  - the Agents panel sorted by priority, so agents that need you come first (left out if config.toml
    already has a [ui] table, which can only be defined once)

Before writing, the new file is checked with `herdr config check` (on a copy, via HERDR_CONFIG_PATH).
Reload a running herdr afterwards with `herdr server reload-config`.

Usage: setup.py show | install [--config FILE] [--dry-run] | remove [--config FILE]
Python 3.9, standard library only.
"""
import argparse
import os
import re
import shlex
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import runner  # noqa: E402
BEGIN = "# >>> grooveherdr (added by grooveherdr's setup.py; `setup.py remove` takes it out)"
END = "# <<< grooveherdr"


def default_config():
    return os.environ.get("HERDR_CONFIG_PATH") or os.path.join(
        os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "herdr", "config.toml")


def block(with_ui_table=True, run=None):
    # through the runner in grooveherdr's config folder, not the install path, which changes on plugin update
    line_cmd = "{} groovespaces.py --line".format(shlex.quote(run or runner.runner_path()))
    parts = [BEGIN]
    if with_ui_table:
        parts += ["[ui]", 'agent_panel_sort = "priority"', ""]
    parts += [
        "[[ui.tab_bar_right]]",
        'type = "command"',
        "command = {}".format(toml_string(line_cmd)),
        "interval_seconds = 60",
        "timeout_seconds = 10",
        "",
        "[[keys.command]]",
        'key = "prefix+alt+g"',
        'type = "plugin_action"',
        'command = "grooveherdr.open"',
        'description = "grooveherdr: open"',
        "",
        "[[keys.command]]",
        'key = "prefix+alt+b"',
        'type = "plugin_action"',
        'command = "grooveherdr.board"',
        'description = "grooveherdr: board"',
        END,
    ]
    return "\n".join(parts) + "\n"


def toml_string(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def without_block(text):
    return re.sub(r"\n?" + re.escape(BEGIN) + r".*?" + re.escape(END) + r"\n?", "\n", text, flags=re.S).rstrip("\n") + "\n"


def has_ui_table(text):
    return re.search(r"(?m)^\[ui\]\s*$", text) is not None


def check(text):
    """(ok, diagnostics) for a candidate config.toml, using herdr's own checker."""
    with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False) as f:
        f.write(text)
        path = f.name
    try:
        p = subprocess.run(["herdr", "config", "check"], capture_output=True, text=True, timeout=20,
                           env=dict(os.environ, HERDR_CONFIG_PATH=path))
        out = (p.stdout + p.stderr).strip()
        return p.returncode == 0 and "error" not in out.lower(), out
    except FileNotFoundError:
        return True, "herdr not found: not checked"
    finally:
        os.unlink(path)


def main():
    ap = argparse.ArgumentParser(description="Add or remove grooveherdr's herdr settings.")
    ap.add_argument("cmd", choices=["show", "install", "remove"])
    ap.add_argument("--config", default=default_config())
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    if a.cmd == "show":
        print(block(), end="")
        return
    try:
        current = open(a.config).read()
    except FileNotFoundError:
        current = ""
    base = without_block(current) if current.strip() else ""
    if a.cmd == "remove":
        new = base
    else:
        run = runner.ensure_runner()
        new = (base.rstrip("\n") + "\n\n" if base.strip() else "") + block(with_ui_table=not has_ui_table(base), run=run)
    ok, diag = check(new)
    if not ok:
        sys.exit("herdr config check rejected the result; nothing written:\n" + diag)
    if a.dry_run:
        print(new, end="")
        return
    if new == current:
        print("{}: already {}".format(a.config, "set up" if a.cmd == "install" else "without grooveherdr"))
        return
    os.makedirs(os.path.dirname(a.config), exist_ok=True)
    with open(a.config, "w") as f:
        f.write(new)
    print("{} {}; reload herdr with `herdr server reload-config`".format(
        "added grooveherdr to" if a.cmd == "install" else "removed grooveherdr from", a.config))


if __name__ == "__main__":
    main()
