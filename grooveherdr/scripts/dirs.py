"""Where grooveherdr and herdr keep their files, per platform (#66).

The XDG variables win when they're set. Otherwise Linux and macOS use ~/.config, ~/.local/state and ~/.cache, as
grooveherdr always has, and Windows uses %APPDATA% for config and %LOCALAPPDATA% for state and cache. The temp folder
is Python's (tempfile.gettempdir(): $TMPDIR, %TEMP%, /tmp...). herdr's own variables ($HERDR_PLUGIN_CONFIG_DIR,
$HERDR_PLUGIN_STATE_DIR, $HERDR_CONFIG_PATH) still come first where the callers read them: these are the fallbacks.
Python 3.9, standard library only.
"""
from __future__ import annotations

import os
import shutil
import tempfile

WINDOWS = os.name == "nt"


def _home(*parts: str) -> str:
    return os.path.join(os.path.expanduser("~"), *parts)


def config_home() -> str:
    """$XDG_CONFIG_HOME, else %APPDATA% on Windows, else ~/.config."""
    if os.environ.get("XDG_CONFIG_HOME"):
        return os.environ["XDG_CONFIG_HOME"]
    if WINDOWS:
        return os.environ.get("APPDATA") or _home("AppData", "Roaming")
    return _home(".config")


def state_home() -> str:
    """$XDG_STATE_HOME, else %LOCALAPPDATA% on Windows, else ~/.local/state."""
    if os.environ.get("XDG_STATE_HOME"):
        return os.environ["XDG_STATE_HOME"]
    if WINDOWS:
        return os.environ.get("LOCALAPPDATA") or _home("AppData", "Local")
    return _home(".local", "state")


def cache_home() -> str:
    """$XDG_CACHE_HOME, else %LOCALAPPDATA% on Windows, else ~/.cache."""
    if os.environ.get("XDG_CACHE_HOME"):
        return os.environ["XDG_CACHE_HOME"]
    if WINDOWS:
        return os.environ.get("LOCALAPPDATA") or _home("AppData", "Local")
    return _home(".cache")


def temp_dir() -> str:
    """The variables tempfile checks, in its order, read each time (gettempdir() caches its first answer), then
    gettempdir() itself: /tmp on Linux and macOS, %LOCALAPPDATA%\\Temp on Windows."""
    for var in ("TMPDIR", "TEMP", "TMP"):
        if os.environ.get(var):
            return os.environ[var]
    return tempfile.gettempdir()


def herdr(*parts: str) -> str:
    """A path in herdr's config folder: <config home>/herdr/..."""
    return os.path.join(config_home(), "herdr", *parts)


def plugin_config_dir() -> str:
    """grooveherdr's config folder as herdr lays it out, for when herdr hasn't told us ($HERDR_PLUGIN_CONFIG_DIR).
    On Windows, settings kept in ~/.config/herdr/plugins/config/grooveherdr before 0.15.1 are brought in (#95)."""
    if os.environ.get("HERDR_PLUGIN_CONFIG_DIR"):
        return os.environ["HERDR_PLUGIN_CONFIG_DIR"]
    d = herdr("plugins", "config", "grooveherdr")
    if not os.environ.get("XDG_CONFIG_HOME"):
        _merge_old(_home(".config", "herdr", "plugins", "config", "grooveherdr"), d)
    return d


def _merge_json(old_path: str, new_path: str) -> None:
    """Fill gaps in a JSON object at `new_path` from the one at `old_path`, never overwriting: top-level keys the new
    one lacks; for a key both have, entries the new one lacks (a dict's keys, or list items by their "id" or
    "target"). That's how snoozes, pending items, timed prompts and keep-alive entries carry over."""
    import json
    try:
        with open(old_path, encoding="utf-8") as f:
            old = json.load(f)
        with open(new_path, encoding="utf-8") as f:
            new = json.load(f)
    except (OSError, ValueError):
        return
    if not isinstance(old, dict) or not isinstance(new, dict):
        return
    for key, value in old.items():
        if key not in new:
            new[key] = value
        elif isinstance(value, dict) and isinstance(new[key], dict):
            for k, v in value.items():
                new[key].setdefault(k, v)
        elif isinstance(value, list) and isinstance(new[key], list):
            def ident(x: object) -> object:
                return (x.get("id") or x.get("target")) if isinstance(x, dict) else None
            have = {ident(x) for x in new[key]} - {None}
            new[key] += [x for x in value if ident(x) is not None and ident(x) not in have]
    with open(new_path, "w", encoding="utf-8") as f:
        json.dump(new, f, indent=2)
        f.write("\n")


def _merge_old(old: str, new: str) -> None:
    """Windows: bring an old grooveherdr folder (from before 0.15.1) into the new one, once.
    - The new one doesn't exist: the old one is moved there.
    - Both exist (a newer board ticked first and made the new one): files the new one lacks are copied over, JSON files
      both have are merged (new entries win, old ones fill gaps), and the old folder is renamed `<old>.moved`, so it
      happens once and nothing is lost (#95).
    A failure leaves both as they are, to try again next time."""
    if not WINDOWS or not os.path.isdir(old) or os.path.normcase(os.path.abspath(old)) == os.path.normcase(
            os.path.abspath(new)):
        return
    try:
        if not os.path.exists(new):
            os.makedirs(os.path.dirname(new), exist_ok=True)
            shutil.move(old, new)
            return
        for here, _, files in os.walk(old):
            rel = os.path.relpath(here, old)
            there = new if rel == "." else os.path.join(new, rel)
            os.makedirs(there, exist_ok=True)
            for name in files:
                src, dst = os.path.join(here, name), os.path.join(there, name)
                if not os.path.exists(dst):
                    shutil.copy2(src, dst)
                elif name.endswith(".json"):
                    _merge_json(src, dst)
        moved = old + ".moved"
        n = 1
        while os.path.exists(moved):
            n += 1
            moved = "{}.moved{}".format(old, n)
        os.rename(old, moved)
    except OSError:
        pass


def _move_old_state(new: str) -> None:
    """Windows: ~/.local/state/grooveherdr, where 0.15.0 and earlier kept the watch, the registry and the heartbeat,
    into `new` (see _merge_old)."""
    _merge_old(_home(".local", "state", "grooveherdr"), new)


def state_dir(create: bool = False) -> str:
    """grooveherdr's state folder: $HERDR_PLUGIN_STATE_DIR when herdr runs us, else <state home>/grooveherdr. With
    create, it's made if it doesn't exist. On Windows, state kept in ~/.local/state/grooveherdr before 0.15.1 moves
    to the new folder the first time it's asked for (#91)."""
    d = os.environ.get("HERDR_PLUGIN_STATE_DIR") or os.path.join(state_home(), "grooveherdr")
    if not os.environ.get("HERDR_PLUGIN_STATE_DIR") and not os.environ.get("XDG_STATE_HOME"):
        _move_old_state(d)
    if create:
        os.makedirs(d, exist_ok=True)
    return d
