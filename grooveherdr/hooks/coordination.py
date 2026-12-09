#!/usr/bin/env python3
"""grooveherdr SessionStart hook: the coordination in flight, in front of the grooveherdr again after a compaction,
a resume, a /clear or a herdr restart. What's agreed with other sessions (a window, a signal being waited for) used
to live only in the conversation, and a compaction or a restart lost it.

It reads, without asking herdr anything: the open items of `watch.py pending`, the upgrades snoozed with
`watch.py snooze`, and the timed prompts waiting for a session to be idle (`timed.py add --when-idle`). It prints
nothing when there's none, and never fails a session. Python 3.9, standard library only.
"""
import json
import os
import sys
import time


def load(path):
    try:
        with open(path) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def main():
    scripts = os.path.join(os.environ.get("CLAUDE_PLUGIN_ROOT") or os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "scripts")
    sys.path.insert(0, scripts)
    import groovespaces
    state = load(os.path.join(groovespaces.state_dir(), "watch.json"))
    config_dir = os.environ.get("HERDR_PLUGIN_CONFIG_DIR") or os.path.join(
        os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "herdr", "plugins", "config", "grooveherdr")
    settings = load(os.path.join(config_dir, "watch.json"))
    now, at = time.time(), lambda t: time.strftime("%Y-%m-%d %H:%M", time.localtime(float(t)))
    lines = []
    for p in state.get("pending") or []:
        lines.append("- pending {}: {}{}{}".format(p.get("id"), p.get("what"), " (with {})".format(p["with"])
                                                   if p.get("with") else "", ", by " + at(p["until"]) if p.get("until") else ""))
    for target, s in sorted((state.get("snoozed") or {}).items()):
        if s.get("until") is None or now < float(s["until"]):
            lines.append("- upgrade of {} snoozed {}{}".format(target, "until " + at(s["until"]) if s.get("until") else
                                                               "until unsnoozed", ": " + s["note"] if s.get("note") else ""))
    for e in settings.get("timed") or []:
        if e.get("when") == "idle":
            lines.append("- {} goes to {} once it's idle{}".format(e.get("id"), e.get("to"),
                                                                   ", after " + e["at"] if e.get("at") else ""))
    if not lines:
        return
    text = ("grooveherdr: coordination in flight (kept by the watch; `watch.py pending list`, `watch.py status`, "
            "`timed.py list`):\n" + "\n".join(lines))
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass  # a broken hook must never block a session
