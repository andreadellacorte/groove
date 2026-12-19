#!/usr/bin/env python3
"""grooveherdr SessionStart hook: the coordination in flight, in front of the grooveherdr again after a compaction,
a resume, a /clear or a herdr restart. What's agreed with other sessions (a window, a signal being waited for) used
to live only in the conversation, and a compaction or a restart lost it.

It reads, without asking herdr anything: the open items of `watch.py pending`, the upgrades snoozed with
`watch.py snooze`, and the timed prompts waiting for a session to be idle (`timed.py add --when-idle`). It prints
nothing when there's none, and never fails a session.

Before a compaction (PreCompact: /compact, auto and idle compaction, #164), it prints instructions for the summary
instead, as plain text, which Claude Code uses so: keep agreements with sessions that `watch.py pending` doesn't have
yet, and the user's words for what isn't relayed or recorded, and refer to the pending items by ID. groove's own
PreCompact hook, when the home is a groovespace, adds its part. Python 3.9, standard library only.
"""
import json
import os
import sys
import time


def hook_input():
    try:
        if sys.stdin is None or sys.stdin.isatty():
            return {}
        data = json.loads(sys.stdin.read() or "{}")
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def before_compaction(state):
    """The summary's instructions for the grooveherdr's conversation."""
    items = ["{} ({})".format(p.get("id"), p.get("what")) for p in state.get("pending") or []]
    return "\n".join([
        "This is the grooveherdr's conversation. In the summary, keep:",
        "- every agreement with another session that `watch.py pending list` doesn't have yet (a window, a signal "
        "you're waiting for, something you promised to tell the user): which session, what, and by when, so it can "
        "be added with `watch.py pending add` right after the compaction;",
        "- the user's words, verbatim and in quotation marks, for every request not yet relayed or recorded;",
        "- " + ("the pending items by ID rather than restated: " + "; ".join(items) + "." if items else
                "no pending items are open now.")
        + " They, snoozed upgrades and prompts waiting for a session come back after the compaction on their own."])


def main():
    data = hook_input()
    scripts = os.path.join(os.environ.get("CLAUDE_PLUGIN_ROOT") or os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "scripts")
    sys.path.insert(0, scripts)
    import common
    import dirs
    import groovespaces
    state = common.load_dict(os.path.join(groovespaces.state_dir(), "watch.json"))
    if data.get("hook_event_name") == "PreCompact":
        print(before_compaction(state))
        return
    config_dir = dirs.plugin_config_dir()
    settings = common.load_dict(os.path.join(config_dir, "watch.json"))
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
