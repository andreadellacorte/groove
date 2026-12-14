"""Where grooveherdr and herdr keep their files, per platform (#66).

The XDG variables win when they're set. Otherwise Linux and macOS use ~/.config, ~/.local/state and ~/.cache, as
grooveherdr always has, and Windows uses %APPDATA% for config and %LOCALAPPDATA% for state and cache. The temp folder
is Python's (tempfile.gettempdir(): $TMPDIR, %TEMP%, /tmp...). herdr's own variables ($HERDR_PLUGIN_CONFIG_DIR,
$HERDR_PLUGIN_STATE_DIR, $HERDR_CONFIG_PATH) still come first where the callers read them: these are the fallbacks.
Python 3.9, standard library only.
"""
from __future__ import annotations

import os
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
    """grooveherdr's config folder as herdr lays it out, for when herdr hasn't told us ($HERDR_PLUGIN_CONFIG_DIR)."""
    return os.environ.get("HERDR_PLUGIN_CONFIG_DIR") or herdr("plugins", "config", "grooveherdr")


def state_dir(create: bool = False) -> str:
    """grooveherdr's state folder: $HERDR_PLUGIN_STATE_DIR when herdr runs us, else <state home>/grooveherdr. With
    create, it's made if it doesn't exist."""
    d = os.environ.get("HERDR_PLUGIN_STATE_DIR") or os.path.join(state_home(), "grooveherdr")
    if create:
        os.makedirs(d, exist_ok=True)
    return d
