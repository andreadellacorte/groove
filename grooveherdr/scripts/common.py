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
  weekdays_of(value)      the weekdays (0 = Monday) a setting names: weekdays, every, or names like mon,thu
  roles_of(root)          the roles a groovespace names in .groove/index.md: coordinator, loops, desks (#119)
  role_of(roles, names)   "coordinator", "loop", "desk" or "" for a session known by these names

Every command gets no stdin, so a hook or the board can't hang on one waiting for input, and on Windows no console
window of its own (procs.NO_WINDOW, #91). Python 3.9, standard
library only.
"""
from __future__ import annotations

import io
import json
import os
import re
import subprocess
import sys
from typing import Any, Dict, FrozenSet, List, Optional, Sequence, Set, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from procs import NO_WINDOW, resolve  # noqa: E402

# A Windows console's legacy code page can't print → or ✓: a script printing them to a pipe crashed (#244). Piped,
# UTF-8; on a terminal, its own encoding with anything it can't show replaced. groove's lib/groove.py does the same (#66).
for _stream in (sys.stdout, sys.stderr):
    try:
        if isinstance(_stream, io.TextIOWrapper) and (_stream.encoding or "").lower().replace("-", "") != "utf8":
            if _stream.isatty():
                _stream.reconfigure(errors="replace")
            else:
                _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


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


def has_identity(root: str) -> bool:
    """Whether commits in this repo have an author the user set: git's environment (GIT_AUTHOR_EMAIL,
    GIT_COMMITTER_EMAIL), the repo's git config (includeIf rules too), or EMAIL, as groove's admin-install decides.
    Not whether git would commit: on macOS git makes an author up from the host name, and the commit goes out under
    it (#127)."""
    if os.environ.get("GIT_AUTHOR_EMAIL") or os.environ.get("GIT_COMMITTER_EMAIL"):
        return True
    code, email = run(["git", "-C", root, "config", "--get", "user.email"])
    return (code == 0 and bool(email.strip())) or bool(os.environ.get("EMAIL", "").strip())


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


DAY_NAMES = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def weekdays_of(value: object, default: str = "weekdays") -> Optional[FrozenSet[int]]:
    """The weekdays (0 = Monday) a setting names: "weekdays" (Monday to Friday), "weekends", "every" (all seven), or
    day names such as "mon,thu" or ["fri"] (three letters or more). An empty value means `default`. None when the
    value names no day, or something that isn't one."""
    if value is None or value == "" or value == []:
        value = default
    names: List[str]
    if isinstance(value, str):
        v = value.strip().lower()
        if v in ("weekdays", "weekday"):
            return frozenset(range(5))
        if v in ("weekends", "weekend"):
            return frozenset((5, 6))
        if v in ("every", "everyday", "every day", "daily", "all"):
            return frozenset(range(7))
        names = [n for n in re.split(r"[\s,]+", v) if n]
    elif isinstance(value, (list, tuple)):
        names = [str(n).strip().lower() for n in value]
    else:
        return None
    days: Set[int] = set()
    for n in names:
        if len(n) < 3 or n[:3] not in DAY_NAMES:
            return None
        days.add(DAY_NAMES.index(n[:3]))
    return frozenset(days) or None


ROLE_KEYS = (("coordinator", "coordinator"), ("loops", "loop"), ("desks", "desk"))


def _unquote(v: str) -> str:
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
        return v[1:-1]
    return v


def roles_of(root: str) -> Dict[str, List[str]]:
    """The roles a groovespace names in its .groove/index.md (#119), always all three keys:
    {"coordinator": [...], "loops": [...], "desks": [...]}, each a list of sessions, named by agent name, tab label
    or <space>/<tab label>. Empty lists when unset. Read here rather than with groove's lib, which grooveherdr can't
    import:

        roles:
          coordinator: lead
          loops: [outreach]          (or a block list, one "- name" per line)
          desks: [week-prep]
    """
    out: Dict[str, List[str]] = {k: [] for k, _ in ROLE_KEYS}
    text = read(os.path.join(root or "", ".groove", "index.md"))
    front = re.match(r"\ufeff?---[ \t]*\n(.*?)\n---", text, re.S)
    section = re.search(r"^roles:[ \t]*\n((?:[ \t]+.*\n?)*)", front.group(1) + "\n", re.M) if front else None
    if not section:
        return out
    key: Optional[str] = None
    for line in section.group(1).splitlines():
        if not line.strip() or line.strip().startswith("#"):
            continue
        item = re.match(r"^[ \t]+-[ \t]+(.*?)[ \t]*$", line)
        if item:
            if key:
                out[key].append(_unquote(item.group(1)))
            continue
        kv = re.match(r"^[ \t]+([\w-]+):[ \t]*(.*?)[ \t]*$", line)
        key = kv.group(1) if kv and kv.group(1) in out else None
        if not kv or key is None:
            continue
        v = kv.group(2).split(" #")[0].strip()
        if v.startswith("[") and v.endswith("]"):
            out[key] += [_unquote(x) for x in v[1:-1].split(",") if x.strip()]
        elif v:
            out[key].append(_unquote(v))
    return out


def role_of(roles: Dict[str, List[str]], names: Sequence[str]) -> str:
    """The role of a session known by any of `names` (agent name, tab label, <space>/<tab label>), compared without
    case: "coordinator", "loop", "desk", or "" when the groovespace gives it none."""
    known = {n.strip().lower() for n in names if n and n.strip()}
    for key, role in ROLE_KEYS:
        if any(n.strip().lower() in known for n in roles.get(key) or []):
            return role
    return ""
