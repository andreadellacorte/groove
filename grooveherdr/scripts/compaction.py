#!/usr/bin/env python3
"""When Claude Code compacts each session (#161): the auto-compact window and idle compaction its folder's settings
give it, what to propose for each role, and setting them per folder.

A session re-sends its whole context on every turn, so a loop that ticks every 20 minutes with 800k tokens in it
spends 800k a tick. Claude Code compacts a conversation once it reaches its auto-compact window, and, with idle
compaction on, once it's been left idle with more than 200k tokens (CLAUDE_CODE_IDLE_COMPACT_MIN_TOKENS).

Where Claude Code reads them (checked on 2.1.351):
  - settings files, the first that sets one winning: <folder>/.claude/settings.local.json, then .claude/settings.json,
    then the user's settings.json. Managed settings, `--autocompact` and CLAUDE_CODE_AUTO_COMPACT_WINDOW come first,
    and this can't see those. Within one file, `modelSettings.<model>.autoCompactWindow` beats the file's top-level
    `autoCompactWindow`, and a file that sets neither for the model leaves it to the next. "auto" is 400k on models
    with a 1M context, which this counts it as.
  - a session reads them when it starts: an edit reaches running sessions at their next start or resume (a herdr
    restart resumes them all). /autocompact applies at once, but saves its value in the user's settings, for every
    session on that model.
  So a window is set per folder, not per session: sessions that share a folder share it.

What shape.py suggest proposes, from each session's role (#119): a loop compacts at 200k, a coordinator or a desk at
400k, a worker is left alone (it's short-lived). Sessions that share a folder get the smallest, and the proposal says
who shares it. Idle compaction is proposed on where it's off and a coordinator or a desk sits idle between uses.

  check <groovespace or folder> [--model M] [--json]
                      the window and idle compaction a session there gets, and which file each comes from
  set <groovespace or folder> [--window <tokens>|auto|default] [--idle on|off|default] [--dry-run]
                      write them to the folder's .claude/settings.local.json (default removes the folder's own value),
                      kept out of git: .git/info/exclude gets it when nothing ignores it (Claude Code adds
                      **/.claude/settings.local.json to the user's global git ignore). The user says yes first:
                      shape.py suggest proposes, this applies
<tokens> is 200000, 200k or 1m, at least 100k. For tests: --claude-dir DIR. Python 3.9, standard library only.
"""
import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from common import load_dict, load_json, read, run  # noqa: E402

AUTO = 400000  # Claude Code's "auto" window on models with a 1M context
MINIMUM = 100000  # the smallest window Claude Code takes
IDLE_MIN = 200000  # CLAUDE_CODE_IDLE_COMPACT_MIN_TOKENS' default: idle compaction leaves smaller conversations alone
TARGETS = {"loop": 200000, "coordinator": 400000, "desk": 400000}  # a worker's session is short-lived: left alone
TAIL = 4 * 1024 * 1024  # bytes of a transcript read for its last reply's usage
LOCAL = os.path.join(".claude", "settings.local.json")


def claude_dir():
    return os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")


def parse_tokens(value):
    """200000, "200k", "1m", "auto" (and /autocompact's bare 100 to 1000, in thousands) -> int or "auto".
    ValueError for anything else, or under 100k."""
    t = str(value).strip().lower().replace(",", "").replace("_", "")
    if t == "auto":
        return "auto"
    m = re.match(r"^(\d+(?:\.\d+)?)([km]?)$", t)
    if not m:
        raise ValueError("not a size: {}".format(value))
    n = float(m.group(1)) * {"": 1, "k": 1000, "m": 1000000}[m.group(2)]
    if not m.group(2) and 100 <= n <= 1000:
        n *= 1000
    if n < MINIMUM:
        raise ValueError("under 100k: {}".format(value))
    return int(n)


def size(window):
    return AUTO if window == "auto" else int(window)


def tokens(n):
    """812k, 1M, 1.2M."""
    if n is None:
        return "?"
    if n >= 1000000:
        return "{:.1f}".format(n / 1e6).rstrip("0").rstrip(".") + "M"
    return "{}k".format(int(round(n / 1000.0)))


def window_text(window):
    return "auto (400k)" if window == "auto" else tokens(window)


def files(folder, cdir=None):
    """[(label, path)] in the order Claude Code reads them, the first that sets a value winning."""
    out = [("local", os.path.join(folder, LOCAL)), ("project", os.path.join(folder, ".claude", "settings.json"))] \
        if folder else []
    return out + [("user", os.path.join(cdir or claude_dir(), "settings.json"))]


def model_keys(model):
    """A model's name as modelSettings may key it: as given, and without [1m] or a date."""
    m = (model or "").strip()
    base = re.sub(r"-\d{8}$", "", re.sub(r"\[1m\]$", "", m, flags=re.I))
    return [k for k in dict.fromkeys([m, base]) if k]


def window_in(data, model):
    """The window one settings file sets for a model: its modelSettings entry, else its top level; None for neither."""
    per_model = data.get("modelSettings")
    if isinstance(per_model, dict):
        for key in model_keys(model):
            entry = per_model.get(key)
            if isinstance(entry, dict) and entry.get("autoCompactWindow") is not None:
                return entry["autoCompactWindow"]
    return data.get("autoCompactWindow")


def resolved(folder, model, cdir=None):
    """{window, window_from, idle, idle_from}: what a session on `model` started in `folder` gets from the settings
    files (labels local, project, user, or default)."""
    out = {"window": "auto", "window_from": "default", "idle": True, "idle_from": "default"}
    window_found = idle_found = False
    for label, path in files(folder, cdir):
        data = load_dict(path)
        value = None if window_found else window_in(data, model)
        if value is not None:
            try:
                out["window"], out["window_from"], window_found = parse_tokens(value), label, True
            except ValueError:
                pass  # a value Claude Code wouldn't take: the next file decides
        if not idle_found and isinstance(data.get("idleCompaction"), bool):
            out["idle"], out["idle_from"], idle_found = data["idleCompaction"], label, True
    return out


def context_of(path):
    """(model, tokens in context at the last reply) from a transcript's tail; ("", None) when it has none."""
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            end = f.tell()
            f.seek(max(0, end - TAIL))
            text = f.read().decode("utf-8", "replace")
    except OSError:
        return "", None
    for line in reversed(text.splitlines()):
        if '"usage"' not in line or '"assistant"' not in line:
            continue
        entry = load_json(line)
        if not isinstance(entry, dict) or entry.get("type") != "assistant" or entry.get("isSidechain"):
            continue
        msg = entry.get("message")
        usage = msg.get("usage") if isinstance(msg, dict) else None
        model = str(msg.get("model") or "") if isinstance(msg, dict) else ""
        if not isinstance(usage, dict) or model.startswith("<"):  # <synthetic>: an error Claude Code wrote itself
            continue
        n = sum(int(usage.get(k) or 0) for k in ("input_tokens", "cache_read_input_tokens",
                                                 "cache_creation_input_tokens", "output_tokens"))
        if n:
            return model, n
    return "", None


def home(path):
    h = os.path.expanduser("~")
    return "~" + path[len(h):] if path and (path == h or path.startswith(h + os.sep)) else path


def ago(seconds):
    if seconds < 3600:
        return "{:.0f} min".format(max(1, seconds // 60))
    if seconds < 2 * 86400:
        return "{:.0f} h".format(seconds // 3600)
    return "{:.0f} days".format(seconds // 86400)


def suggestions(p):
    """Proposals for shape.py suggest, from its picture: [{kind, change, reason, sessions}]. Nothing is applied."""
    folders = {}
    for g in p["groovespaces"]:
        for s in g["sessions"]:
            if s.get("role") in TARGETS:
                folder = os.path.realpath(s.get("cwd") or g["path"])
                folders.setdefault(folder, (g, []))[1].append(s)
    out = []
    for folder, (g, sessions) in sorted(folders.items()):
        name = g["name"] if folder == os.path.realpath(g["path"]) else home(folder)
        where = ["{}/{}".format(s["space"], s["name"]) for s in sessions]
        target = min(TARGETS[s["role"]] for s in sessions)
        over = [s for s in sessions if size(s.get("window", "auto")) > target]
        if over:
            said = []
            for s in over:
                now = "has {} in context, of".format(tokens(s["context"])) if s.get("context") else "has"
                said.append("{} ({}) {} a {} window ({} settings)".format(
                    s["name"], s["role"], now, window_text(s.get("window", "auto")), s.get("window_from", "default")))
            why = "; ".join(said)
            if any(s["role"] == "loop" for s in sessions):
                why = "a loop re-sends its whole context on every tick: " + why
            shared = [s for s in sessions if TARGETS[s["role"]] > target]
            if shared:
                why += ". {} share{} the folder, so {} compact{} at {} too".format(
                    ", ".join("{} ({})".format(s["name"], s["role"]) for s in shared), "s" if len(shared) == 1 else "",
                    "it" if len(shared) == 1 else "they", "s" if len(shared) == 1 else "", tokens(target))
            out.append({"kind": "compact", "sessions": where, "folder": folder, "window": target,
                        "change": "compact the sessions in {} at {} (compaction.py set {} --window {})".format(
                            name, tokens(target), name, tokens(target)),
                        "reason": why + ". They read it at their next start: a herdr restart resumes them all"})
        idle = [s for s in sessions if s["role"] in ("coordinator", "desk")]
        off = [s for s in idle if s.get("idle") is False]
        if off:
            big = [s for s in off if s.get("state") == "idle" and (s.get("context") or 0) > IDLE_MIN]
            why = "it's off ({} settings), and {} sit{} idle between uses".format(
                off[0].get("idle_from", "user"), ", ".join("{} ({})".format(s["name"], s["role"]) for s in off),
                "s" if len(off) == 1 else "")
            if big:
                why += ": " + "; ".join("{} has {} in context{}".format(
                    s["name"], tokens(s["context"]), ", idle " + ago(s["idle_for"]) if s.get("idle_for") else "")
                    for s in big)
            why += (". Once a session's prompt cache has expired, its next prompt re-reads all of it. With idle "
                    "compaction on, Claude Code compacts a conversation left idle once it's over {}").format(
                tokens(IDLE_MIN))
            out.append({"kind": "idle-compact", "sessions": where, "folder": folder,
                        "change": "turn idle compaction on in {} (compaction.py set {} --idle on)".format(name, name),
                        "reason": why})
    return out


def folder_of(target, registry=None):
    """A folder from a groovespace's name (grooveherdr's registry) or a path."""
    t = target.strip()
    looks_like_path = os.sep in t or "/" in t or t.startswith((".", "~"))
    if not looks_like_path:
        import groovespaces
        known, _ = groovespaces.load_registry(registry or groovespaces.default_registry())
        named = [r for r in known if os.path.basename(r).lower() == t.lower()]
        if len(named) == 1:
            return os.path.realpath(named[0])
    path = os.path.realpath(os.path.expanduser(t))
    if os.path.isdir(path):
        return path
    sys.exit("compaction: no groovespace or folder called {}".format(target))


def keep_out_of_git(folder, dry_run=False):
    """Lines about keeping .claude/settings.local.json out of git: nothing to do when git ignores it already."""
    rel = LOCAL.replace(os.sep, "/")
    if run(["git", "-C", folder, "rev-parse", "--git-dir"])[0] != 0:
        return []
    if run(["git", "-C", folder, "ls-files", "--error-unmatch", rel])[0] == 0:
        return ["⚠ {} is tracked by git, so it's shared with the repo: commit the change, or untrack it".format(rel)]
    if run(["git", "-C", folder, "check-ignore", "-q", rel])[0] == 0:
        return []
    code, out = run(["git", "-C", folder, "rev-parse", "--git-path", "info/exclude"])
    if code != 0 or not out.strip():
        return ["⚠ couldn't find this repo's info/exclude: add {} to .gitignore".format(rel)]
    exclude = out.strip()
    exclude = exclude if os.path.isabs(exclude) else os.path.join(folder, exclude)
    if not dry_run:
        os.makedirs(os.path.dirname(exclude), exist_ok=True)
        text = read(exclude)
        with open(exclude, "a", encoding="utf-8", newline="\n") as f:
            f.write(("" if not text or text.endswith("\n") else "\n") + rel + "\n")
    return ["✓ kept out of git: {} added to {}".format(rel, home(os.path.realpath(exclude)))]


def apply(folder, window=None, idle=None, dry_run=False):
    """Write window ("auto", tokens or "default") and idle (True, False or "default") to the folder's
    .claude/settings.local.json. Lines saying what changed."""
    path = os.path.join(folder, LOCAL)
    text = read(path)
    data = load_json(text) if text.strip() else {}
    if not isinstance(data, dict):
        sys.exit("compaction: {} isn't a JSON object: fix it by hand first".format(path))
    lines = []
    if window is not None:
        before = data.get("autoCompactWindow")
        if window == "default":
            data.pop("autoCompactWindow", None)
        else:
            data["autoCompactWindow"] = window
        dropped = []
        per_model = data.get("modelSettings")
        for key, entry in sorted((per_model or {}).items() if isinstance(per_model, dict) else []):
            if isinstance(entry, dict) and "autoCompactWindow" in entry:
                del entry["autoCompactWindow"]
                dropped.append(key)
                if not entry:
                    del per_model[key]
        if isinstance(per_model, dict) and not per_model:
            del data["modelSettings"]
        lines.append("{} autoCompactWindow: {} (was {}){}".format(
            "✓" if not dry_run else "would set", "the next file's" if window == "default" else window,
            before if before is not None else "unset",
            "; its own per-model windows removed ({}), which would beat it".format(", ".join(dropped)) if dropped else ""))
    if idle is not None:
        before = data.get("idleCompaction")
        if idle == "default":
            data.pop("idleCompaction", None)
        else:
            data["idleCompaction"] = idle
        lines.append("{} idleCompaction: {} (was {})".format(
            "✓" if not dry_run else "would set", "the next file's" if idle == "default" else str(idle).lower(),
            "unset" if before is None else str(before).lower()))
    if not dry_run:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(data, indent=2) + "\n")
    lines.insert(0, "{}:".format(home(path)))
    lines += keep_out_of_git(folder, dry_run)
    lines.append("Sessions started there read it at their next start: a herdr restart resumes them all with it.")
    return lines


def main():
    ap = argparse.ArgumentParser(description="When Claude Code compacts each session, and setting it per folder.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("target")
    c.add_argument("--model", default="")
    c.add_argument("--json", action="store_true")
    s = sub.add_parser("set")
    s.add_argument("target")
    s.add_argument("--window")
    s.add_argument("--idle", choices=("on", "off", "default"))
    s.add_argument("--dry-run", action="store_true")
    for p in (c, s):
        p.add_argument("--claude-dir", default=None, help=argparse.SUPPRESS)
        p.add_argument("--registry", default=None, help=argparse.SUPPRESS)
    a = ap.parse_args()
    folder = folder_of(a.target, a.registry)
    if a.cmd == "check":
        r = resolved(folder, a.model, a.claude_dir)
        if a.json:
            print(json.dumps(dict(r, folder=folder), indent=2))
        else:
            print("{}: auto-compact window {} ({} settings{}), idle compaction {} ({} settings)".format(
                home(folder), window_text(r["window"]), r["window_from"], ", " + a.model if a.model else "",
                "on" if r["idle"] else "off", r["idle_from"]))
        return
    if a.window is None and a.idle is None:
        sys.exit("compaction: set needs --window, --idle or both")
    window = None
    if a.window is not None:
        try:
            window = "default" if a.window.strip().lower() == "default" else parse_tokens(a.window)
        except ValueError as e:
            sys.exit("compaction: --window {}: {} (a size of at least 100k, auto or default)".format(a.window, e))
    idle = {"on": True, "off": False, "default": "default", None: None}[a.idle]
    print("\n".join(apply(folder, window, idle, a.dry_run)))


if __name__ == "__main__":
    main()
