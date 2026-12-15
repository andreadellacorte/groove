"""Helpers grooveherdr's scripts share: reading files and JSON, running commands, and calling herdr's CLI.

Each used to be copied into several scripts with small differences. Scripts import them under their old local names
(`from common import herdr_call`), so `relay.herdr_call` and the like still name them. grooveherdr can't import
groove's lib/groove.py (it installs as its own plugin), so read() and version_tuple() have twins there.

  read(path)              a text file, or "" (or `default`) when it can't be read
  load_json(text)         parsed JSON, or None
  load_file(path, dflt)   a JSON file, or `dflt`
  load_dict(path)         a JSON file that holds an object, or {}
  version_tuple(v)        "0.9.4" -> (0, 9, 4); (0, 0, 0) when it isn't a version
  run(cmd)                (exit code, stdout); (1, "") when it can't run
  run_all(cmd)            (exit code, stdout and stderr, stripped); (127, the error) when it can't run
  herdr_text(*args)       (exit code, herdr's stdout, or its stderr)
  herdr(*args)            (exit code, herdr's JSON answer, or {"raw": text} when it isn't JSON)
  herdr_call(*args)       (ok, the answer's `result`): ok when herdr exits 0 and reports no error
  herdr_json(*args)       the answer's `result`, {} when it failed

Every command gets no stdin, so a hook or the board can't hang on one waiting for input, and on Windows no console
window of its own (procs.NO_WINDOW, #91). Python 3.9, standard
library only.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from typing import Any, Dict, Optional, Sequence, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from procs import NO_WINDOW, resolve  # noqa: E402


def read(path: str, default: str = "") -> str:
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except Exception:
        return default


def load_json(text: str) -> Any:
    try:
        return json.loads(text)
    except Exception:
        return None


def load_file(path: str, default: Any = None) -> Any:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def load_dict(path: str) -> Dict[str, Any]:
    data = load_file(path, {})
    return data if isinstance(data, dict) else {}


def version_tuple(v: object) -> Tuple[int, ...]:
    try:
        return tuple(int(x) for x in str(v).split(".")[:3])
    except Exception:
        return (0, 0, 0)


def run(cmd: Sequence[str], cwd: Optional[str] = None, timeout: float = 10) -> Tuple[int, str]:
    try:
        p = subprocess.run(resolve(cmd), cwd=cwd, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL,
                           creationflags=NO_WINDOW, timeout=timeout)
        return p.returncode, p.stdout
    except Exception:
        return 1, ""


def run_all(cmd: Sequence[str], cwd: Optional[str] = None, env: Optional[Dict[str, str]] = None,
            timeout: float = 60) -> Tuple[int, str]:
    try:
        p = subprocess.run(resolve(cmd), cwd=cwd, env=env, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL,
                           creationflags=NO_WINDOW, timeout=timeout)
        return p.returncode, ((p.stdout or "") + (p.stderr or "")).strip()
    except Exception as e:
        return 127, str(e)


def herdr_text(*args: str, timeout: float = 15) -> Tuple[int, str]:
    try:
        p = subprocess.run(["herdr", *args], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL,
                           creationflags=NO_WINDOW, timeout=timeout)
        return p.returncode, p.stdout if (p.stdout or "").strip() else p.stderr
    except Exception as e:
        return 1, str(e)


def herdr(*args: str, timeout: float = 30) -> Tuple[int, Dict[str, Any]]:
    code, text = herdr_text(*args, timeout=timeout)
    out = (text or "").strip()
    if not out:
        return code, {}
    data = load_json(out) if out.startswith("{") else None
    return code, data if isinstance(data, dict) else {"raw": out}


def herdr_call(*args: str, timeout: float = 15) -> Tuple[bool, Dict[str, Any]]:
    code, data = herdr(*args, timeout=timeout)
    ok = code == 0 and "error" not in data
    result = data.get("result") if ok else None
    return ok, result if isinstance(result, dict) else {}


def herdr_json(*args: str, timeout: float = 15) -> Dict[str, Any]:
    return herdr_call(*args, timeout=timeout)[1]


def commit_message(root: str, subject: str) -> str:
    """A commit message in a groovespace's convention: `commits.template` in its .groove/index.md, with {subject}
    standing for the message grooveherdr would write (a template without it is added as a suffix). groove's own reader
    does the same; grooveherdr reads the one key itself, so it doesn't depend on groove's code."""
    import re
    text = read(os.path.join(root, ".groove", "index.md"))
    front = re.match(r"\ufeff?---[ \t]*\n(.*?)\n---", text, re.S)
    section = re.search(r"^commits:[ \t]*\n((?:[ \t]+.*\n?)*)", front.group(1) + "\n", re.M) if front else None
    found = re.search(r"^[ \t]+template:[ \t]*(.*?)[ \t]*$", section.group(1), re.M) if section else None
    template = found.group(1) if found else ""
    if len(template) >= 2 and template[0] == template[-1] and template[0] in "'\"":
        template = template[1:-1].replace("''", "'") if template[0] == "'" else template[1:-1].replace('\\"', '"')
    elif " #" in template:
        template = template.split(" #")[0].strip()
    if not template:
        return subject
    return template.replace("{subject}", subject) if "{subject}" in template else "{} {}".format(subject, template)

