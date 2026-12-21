#!/usr/bin/env python3
"""Add grooveherdr's settings to herdr's config.toml, or take them out again. Everything goes in one block
between marker lines, and nothing outside it is touched:

  - keys: prefix+alt+g opens the grooveherdr space, prefix+alt+b the board popup
  - the tab bar's right edge: a short status line (`groovespaces.py --line`), refreshed every minute, run through
    the runner in grooveherdr's config folder (runner.py) so it keeps working after `herdr plugin update`
  - the Agents panel sorted by priority, so agents that need you come first (left out if config.toml
    already has a [ui] table, which can only be defined once)
  - the grooveboard, the board in herdr's sidebar (sidebar.py), on unless `sidebar off` turned it off (0.34.0):
    the agents part as the board, a click on a session going to it, and the spaces part as herdr's own line a
    space, to drag small (`[ui.sidebar.agents]` and `[ui.sidebar.spaces]`), filled in by the board. Left out while
    another plugin's sidebar rows are in config.toml (a table can only be defined once): install says so, `sidebar
    on` is refused, and `sidebar on --replace` takes the other plugin's `[ui.sidebar.agents]` and
    `[ui.sidebar.spaces]` tables out (its comments stay; the old file is kept next to it) and puts the grooveboard's
    in. The grooveherdr recommends that ("Recommended setup", shape.py).
    `sidebar off` takes them out and clears what was published; `sidebar on` puts them back

The tab-bar entry is a `[[ui.tab_bar_right]]` table. When config.toml sets `tab_bar_right` as an inline array
under [ui] (`tab_bar_right = [{ type = "zoom" }, ...]`), TOML can't take both, so install first rewrites that
array as `[[ui.tab_bar_right]]` tables, in the same order, and keeps a copy of the old file next to it
(config.toml.bak-grooveherdr). `remove` leaves the rewritten tables in place: they mean the same thing.

Before writing, the new file is checked with `herdr config check` (on a copy, via HERDR_CONFIG_PATH). A running
herdr is then reloaded (`herdr server reload-config`) unless --no-reload.

install also sets the grooveherdr session's home folder (`space.py config --home`): --home DIR, else the current
folder when it's a groovespace (has .groove/index.md) and no home is set yet.

Usage: setup.py show | install [--home DIR] [--config FILE] [--no-reload] [--dry-run] | remove [--config FILE]
       | sidebar on|off [--replace] [--config FILE] [--no-reload] [--dry-run]
Python 3.9, standard library only.
"""
import argparse
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import dirs  # noqa: E402
import procs  # noqa: E402
import runner  # noqa: E402
import space  # noqa: E402
BEGIN = "# >>> grooveherdr (added by grooveherdr's setup.py; `setup.py remove` takes it out)"
END = "# <<< grooveherdr"


def default_config():
    return os.environ.get("HERDR_CONFIG_PATH") or dirs.herdr("config.toml")


def block(with_ui_table=True, run=None, sidebar=False):
    # through the runner in grooveherdr's config folder, not the install path, which changes on plugin update
    # herdr runs tab-bar commands with `sh -lc`, and on Windows with `cmd.exe /d /c`
    line_cmd = procs.command_line(runner.runner_argv(run) + ["groovespaces.py", "--line"],
                                  "cmd" if procs.WINDOWS else "sh")
    suffix = "-windows" if procs.WINDOWS else ""  # herdr-plugin.toml's Windows actions (no sh, python3 unreliable)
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
        'command = "grooveherdr.open{}"'.format(suffix),
        'description = "grooveherdr: open"',
        "",
        "[[keys.command]]",
        'key = "prefix+alt+b"',
        'type = "plugin_action"',
        'command = "grooveherdr.board{}"'.format(suffix),
        'description = "grooveherdr: board"',
    ]
    if sidebar:
        import sidebar as sb
        parts += ["", sb.rows().rstrip("\n")]
    parts += [END]
    return "\n".join(parts) + "\n"


def toml_string(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def without_block(text):
    return re.sub(r"\n?" + re.escape(BEGIN) + r".*?" + re.escape(END) + r"\n?", "\n", text, flags=re.S).rstrip("\n") + "\n"


def split_top(s, sep):
    """Split s on sep outside quotes, brackets and braces."""
    out, depth, quote, cur = [], 0, "", ""
    for ch in s:
        if quote:
            cur += ch
            if ch == quote and not cur.endswith("\\" + quote):
                quote = ""
            continue
        if ch in "\"'":
            quote = ch
        elif ch in "[{":
            depth += 1
        elif ch in "]}":
            depth -= 1
        elif ch == sep and depth == 0:
            out.append(cur)
            cur = ""
            continue
        cur += ch
    if cur.strip():
        out.append(cur)
    return [x.strip() for x in out if x.strip()]


INLINE_TAB_BAR = re.compile(r"(?m)^[ \t]*tab_bar_right[ \t]*=[ \t]*\[")


def ui_section(text):
    """(start, end) of the [ui] table's body, or None."""
    m = re.search(r"(?m)^\[ui\][ \t]*(#.*)?$", text)
    if not m:
        return None
    nxt = re.search(r"(?m)^[ \t]*\[", text[m.end():])
    return m.end(), (m.end() + nxt.start()) if nxt else len(text)


def convert_inline_tab_bar(text):
    """(text, converted): an inline `tab_bar_right = [...]` under [ui] rewritten as [[ui.tab_bar_right]] tables
    at the end of the file. converted is False when there's nothing to do; ValueError when it can't be parsed."""
    span = ui_section(text)
    if not span:
        return text, False
    m = INLINE_TAB_BAR.search(text, span[0], span[1])
    if not m:
        return text, False
    depth, i, quote = 1, m.end(), ""
    while i < len(text) and depth:
        ch = text[i]
        if quote:
            if ch == quote and text[i - 1] != "\\":
                quote = ""
        elif ch in "\"'":
            quote = ch
        elif ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
        i += 1
    if depth:
        raise ValueError("unclosed tab_bar_right array")
    tables = []
    for item in split_top(text[m.end():i - 1], ","):
        item = item.strip()
        if item.startswith("#"):
            item = "\n".join(l for l in item.splitlines() if not l.strip().startswith("#")).strip()
        if not (item.startswith("{") and item.endswith("}")):
            raise ValueError("tab_bar_right entry isn't an inline table: " + item)
        pairs = split_top(item[1:-1], ",")
        if not all("=" in p for p in pairs):
            raise ValueError("can't read tab_bar_right entry: " + item)
        tables.append("[[ui.tab_bar_right]]\n" + "\n".join(re.sub(r"\s*=\s*", " = ", p, count=1) for p in pairs))
    end = text.find("\n", i)
    end = len(text) if end < 0 else end + 1
    note = "# tab_bar_right: [[ui.tab_bar_right]] tables at the end of the file (rewritten by grooveherdr's setup.py)\n"
    new = text[:m.start()] + note + text[end:]
    return new.rstrip("\n") + "\n\n" + "\n\n".join(tables) + "\n", True


def other_sidebar(text):
    """Whether config.toml, outside grooveherdr's block, already has sidebar rows (another sidebar plugin)."""
    return re.search(r"(?m)^\[ui\.sidebar\.(agents|spaces)\]\s*$", without_block(text)) is not None


SIDEBAR_TABLE = re.compile(r"^\[\[?\s*ui\.sidebar\.(agents|spaces)(\.[^\]]*)?\]\]?\s*(#.*)?$")  # as other_sidebar()
TABLE = re.compile(r"^\[\[?\s*[A-Za-z_]")  # a table header; an array's line starts `["` or `[ "`


def without_other_sidebar(text):
    """text without the `[ui.sidebar.agents]` and `[ui.sidebar.spaces]` tables (and their subtables) outside
    grooveherdr's block: each header and its lines up to the next table. Comment lines stay, so another plugin's
    begin and end markers stay together, around nothing."""
    out, skipping = [], False
    for line in text.splitlines(keepends=True):
        bare = line.strip()
        if TABLE.match(bare):
            skipping = bool(SIDEBAR_TABLE.match(bare))
        if not skipping or bare.startswith("#"):
            out.append(line)
    return "".join(out)


def sidebar_setting(value=None):
    """grooveherdr's `sidebar` setting (watch.json in its config folder), on unless turned off (0.34.0); saved when
    a value is given."""
    import watch
    s = watch.load(watch.settings_path(), {})
    if value is not None:
        s["sidebar"] = bool(value)
        watch.save(watch.settings_path(), s)
    return s.get("sidebar", True) is not False


def has_ui_table(text):
    return re.search(r"(?m)^\[ui\]\s*$", text) is not None


def check(text):
    """(ok, diagnostics) for a candidate config.toml, using herdr's own checker."""
    with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False) as f:
        f.write(text)
        path = f.name
    try:
        p = subprocess.run(["herdr", "config", "check"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=20,
                           env=dict(os.environ, HERDR_CONFIG_PATH=path))
        out = (p.stdout + p.stderr).strip()
        return p.returncode == 0 and "error" not in out.lower(), out
    except FileNotFoundError:
        return True, "herdr not found: not checked"
    finally:
        os.unlink(path)


def set_home(home):
    """The line to print about the grooveherdr session's home folder, saving it when there's one to save."""
    cfg = space.load_config()
    if not home:
        if cfg.get("home"):
            return "home: {} (kept)".format(cfg["home"])
        if os.path.isfile(os.path.join(os.getcwd(), ".groove", "index.md")):
            home = os.getcwd()
        else:
            return ("home: not set — run this again with --home <folder> (ideally a groovespace) before opening "
                    "the grooveherdr space")
    cfg["home"] = os.path.realpath(os.path.expanduser(home))
    space.save_config(cfg)
    note = space.ensure_home_settings(cfg["home"])
    return "home: {}".format(cfg["home"]) + ("; " + note if note else "")


def reload_herdr():
    try:
        p = subprocess.run(["herdr", "server", "reload-config"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=20,
                           stdin=subprocess.DEVNULL)
        return "herdr reloaded" if p.returncode == 0 else "herdr isn't running: it reads the settings when it starts"
    except Exception:
        return "herdr not found: reload it with `herdr server reload-config`"


def main():
    ap = argparse.ArgumentParser(description="Add or remove grooveherdr's herdr settings.")
    ap.add_argument("cmd", choices=["show", "install", "remove", "sidebar"])
    ap.add_argument("state", nargs="?", choices=["on", "off"], help="with sidebar: on or off")
    ap.add_argument("--config", default=default_config())
    ap.add_argument("--home", help="the folder the grooveherdr session runs in (install only)")
    ap.add_argument("--replace", action="store_true",
                    help="with sidebar on: take another plugin's sidebar rows out of config.toml (kept in a copy)")
    ap.add_argument("--no-reload", action="store_true", help="don't reload a running herdr")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    if a.cmd == "sidebar" and not a.state:
        sys.exit("setup.py sidebar on|off")
    if a.cmd == "show":
        print(block(sidebar=sidebar_setting()), end="")
        return
    try:
        current = open(a.config, encoding="utf-8").read()
    except FileNotFoundError:
        current = ""
    base = without_block(current) if current.strip() else ""
    converted = replaced = False
    want_sidebar = (a.state == "on") if a.cmd == "sidebar" else sidebar_setting()
    if a.cmd == "sidebar" and a.state == "on" and other_sidebar(current):
        if not a.replace:
            sys.exit("config.toml already has sidebar rows from elsewhere ([ui.sidebar.agents] or [ui.sidebar.spaces]), "
                     "most likely another sidebar plugin such as herdr-scope. `setup.py sidebar on --replace` takes "
                     "them out (the old file is kept next to it) and puts the grooveboard in; nothing written.")
        base, replaced = without_other_sidebar(base), True
    if a.cmd == "sidebar" and not current.strip():
        sys.exit("grooveherdr isn't set up in herdr's config.toml yet: run `setup.py install` first.")
    if a.cmd == "remove":
        new = base
    else:
        try:
            base, converted = convert_inline_tab_bar(base)
        except ValueError as e:
            sys.exit("config.toml sets tab_bar_right as an inline array that setup.py can't rewrite ({}); nothing "
                     "written. Write its entries as [[ui.tab_bar_right]] tables, then run this again.".format(e))
        run = runner.ensure_runner()
        new = (base.rstrip("\n") + "\n\n" if base.strip() else "") + block(
            with_ui_table=not has_ui_table(base), run=run, sidebar=want_sidebar and not other_sidebar(base))
    ok, diag = check(new)
    if not ok:
        sys.exit("herdr config check rejected the result; nothing written:\n" + diag)
    if a.dry_run:
        print(new, end="")
        return
    if a.cmd == "install":
        print(set_home(a.home))
        if want_sidebar and other_sidebar(base):
            print("the grooveboard left out: config.toml has another plugin's sidebar rows ([ui.sidebar.agents] or "
                  "[ui.sidebar.spaces]). `setup.py sidebar on --replace` puts it in their place; the grooveherdr "
                  "recommends it")
    if a.cmd == "sidebar":
        sidebar_setting(a.state == "on")
        if a.state == "off":
            import sidebar as sb
            print("cleared the sidebar from {} session(s)".format(sb.clear()))
    if new == current:
        print("{}: already {}".format(a.config, {"install": "set up", "remove": "without grooveherdr"}.get(
            a.cmd, "with grooveherdr's sidebar " + str(a.state))))
        return
    os.makedirs(os.path.dirname(a.config), exist_ok=True)
    if replaced:
        backup = a.config + ".bak-grooveherdr-sidebar"
        with open(backup, "w", encoding="utf-8") as f:
            f.write(current)
        print("took the other plugin's sidebar rows out (the old file is in {})".format(backup))
    if converted:
        backup = a.config + ".bak-grooveherdr"
        if not os.path.exists(backup):
            with open(backup, "w", encoding="utf-8") as f:
                f.write(current)
        print("rewrote tab_bar_right as [[ui.tab_bar_right]] tables (the old file is in {})".format(backup))
    with open(a.config, "w", encoding="utf-8") as f:
        f.write(new)
    print("{} {}".format({"install": "added grooveherdr to", "remove": "removed grooveherdr from"}.get(
        a.cmd, "turned grooveherdr's sidebar {} in".format(a.state)), a.config))
    if a.cmd == "sidebar" and a.state == "on":
        print("the board fills it in on its next reload (a few seconds)")
    print("herdr not reloaded (--no-reload)" if a.no_reload else reload_herdr())


if __name__ == "__main__":
    main()
