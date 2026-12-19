#!/usr/bin/env python3
"""Keep chosen sessions going. A session meant to run continuously (a loop that does its own scheduling, say)
stops when its Claude session restarts or sleeps: its scheduled jobs live only as long as the session, and a
browser-extension drop just gets logged. The board's tick runs `check`, so the keeping survives restarts too.

For each session set with `watch.py config --keep-alive <target> --heartbeat <file> --stale <minutes>` (the target
is its tab label, its herdr agent name or its Claude session id; the session touches the heartbeat file as it runs):
  - its heartbeat file is older than the limit (or missing) and the session is idle: it gets a resume message, at
    most once per limit while the heartbeat stays old;
  - its last output says the browser extension isn't connected: the user is notified with how to reconnect, once
    per occurrence, and for one limit no resume message goes out (it would hit the same wall); after that the
    heartbeat decides again, even with the line still on screen. A line telling of a past drop (a clock time,
    "had", "when", "is back", "reconnected" ...) doesn't count (#104);
  - it shows as working and its heartbeat is over STUCK_AFTER limits old: the user is told once per stall that it
    may be stuck (a background job that hangs, a turn the computer's sleep cut off). Nothing is typed into it or
    interrupted: that's the user's call (#103);
  - it has no session: the user is notified once, until it's back.
Otherwise a working session, or one asking something, is left alone.

When is a heartbeat stale? A heartbeat that is JSON can say so itself: `stale_after` (an ISO time) wins, else
`next_wake_at` plus GRACE_AFTER_WAKE; otherwise it's the file's age against --stale. After a herdr restart (the time
restart_herdr.py records), a session whose heartbeat hasn't changed since is resumed on the next check rather than
when the heartbeat goes stale: a restart drops what lives only in a session (/loop, scheduled wake-ups, background
waits). Then the heartbeat's `restart_prompt`, when it has one, is the message.

Usage: keepalive.py check [--dry-run] [--json]     (the tick imports run() instead)
Settings: `keep_alive` in watch.json in grooveherdr's config folder. State: `keep_alive` in watch.json in its state
folder. Python 3.9, standard library only.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from common import herdr_call, herdr_json  # noqa: E402

STALE_MINUTES = 30
RESUME = ("Carry on with what you were running. Your heartbeat ({file}) hasn't changed for {minutes} minutes, so "
          "your loop seems to have stopped, perhaps with a restart. If its schedule was lost, set it up again.")
EXTENSION = re.compile(r"(browser|chrome)[^\n]{0,60}?(extension|connection)?[^\n]{0,40}?"
                       r"(disconnected|not connected|isn't connected|lost (the )?connection|no longer connected)", re.I)
PAST = re.compile(r"\b([01]?\d|2[0-3]):[0-5]\d\b|\b(had|was|were|when|earlier|yesterday|is back|"
                  r"came back|reconnected|reconnecting)\b", re.I)  # a line telling of a drop that's over (#104)
STUCK_AFTER = 2  # limits: a working session whose heartbeat is older than this many may be stuck (#103)
STUCK = ("{name} has been working for over {minutes} min with no heartbeat since {since}: it may be stuck, on a "
         "background job that hangs or a turn the computer's sleep cut off. Have a look; if it's stuck, interrupt it "
         "(Esc) and tell it to carry on.")
RECONNECT = ("{name}: the browser extension isn't connected. Reconnect it (open the browser, click the Claude "
             "extension and connect it), then tell {name} to carry on.")


def extension_problem(text):
    """The last line of a session's output that says the browser extension isn't connected, or ""."""
    for line in reversed((text or "").splitlines()):
        if EXTENSION.search(line) and not PAST.search(line):
            return line.strip()[:200]
    return ""


HELD = ("{name} has stopped, but its input holds text not sent yet, so the board didn't resume it (it would type "
        "over that). Send or clear it, and the board resumes it on its next check.")


ASK_AFTER = 12 * 3600  # a heartbeat this old (the board was down, the computer off): the user decides (#162)
ASK = ("{name} stopped {hours:.0f} hours ago (its heartbeat), too long ago for the board to resume it on its own: what "
       "it was running may be out of date. Resume it yourself, or ask the grooveherdr to, if it should carry on.")
RESTART_WINDOW = 30 * 60  # a restart this recent still gets its sessions resumed straight away
GRACE_AFTER_WAKE = 15 * 60  # a loop that said when it wakes next is late this long after it


def heartbeat_age(path, now):
    """Seconds since the heartbeat file changed, or None when it doesn't exist."""
    try:
        return now - os.path.getmtime(os.path.expanduser(path))
    except OSError:
        return None


def heartbeat_data(path):
    """A heartbeat file's JSON object, or {} (a plain file, or one that isn't JSON)."""
    try:
        with open(os.path.expanduser(path), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def unix(stamp):
    """An ISO time (2026-12-09T10:48:20+00:00, or with Z) as unix seconds, or None."""
    import datetime as dt
    try:
        t = dt.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
        return t.timestamp() if t.tzinfo else time.mktime(t.timetuple())
    except Exception:
        return None


def fresh(entry, data, age, now):
    """Whether the heartbeat says the loop is alive: its own stale_after, else next_wake_at plus a grace, else the
    file's age against the entry's --stale minutes. None when there's no heartbeat at all."""
    stale_after = unix(data.get("stale_after")) if data.get("stale_after") else None
    if stale_after:
        return now < stale_after
    wake = unix(data.get("next_wake_at")) if data.get("next_wake_at") else None
    if wake:
        return now < wake + GRACE_AFTER_WAKE
    if age is None:
        return None
    return age < float(entry.get("stale") or STALE_MINUTES) * 60


def find(target, agents, tabs, spaces=None):
    """The herdr agent a target names: a tab label, `<space>/<tab label>`, an agent name, a Claude session id or a
    pane id (relay.py's rule). None when nothing matches; relay.Ambiguous when it names several sessions."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import relay
    return relay.lookup(target, agents, tabs, spaces)


def ambiguous_once(name, why, st):
    """Tell the user once that a target now names several sessions, and send nothing until it names one."""
    st = dict(st or {})
    if st.get("ambiguous") == why:
        return [], st
    st["ambiguous"] = why
    return [("notify", "{}: not sent: {}".format(name, why))], st


def decide(entry, agent, age, output, st, now, typed="", alive=None, restarted=None, restart_text=""):
    """What to do for one keep-alive entry: (actions, state). Actions are ("prompt", text) or ("notify", text).
    `typed`: text in the session's input not sent yet. The resume message would go in on top of it, so it waits,
    and tells the user once. `alive`: what the heartbeat says (fresh()); by default its age against --stale.
    `restarted`: when herdr last restarted (unix); `restart_text`: what to send after one."""
    st, name = dict(st or {}), entry["target"]
    stale = float(entry.get("stale") or STALE_MINUTES) * 60
    if alive is None and age is not None:
        alive = age < stale
    if agent is None:
        if not st.get("missing"):
            st["missing"] = True
            return [("notify", "{}: no session to keep going (closed, or not started). Start it again and the "
                               "board keeps it going.".format(name))], st
        return [], st
    st["missing"] = False
    problem = extension_problem(output)
    if problem:
        occurrence = "{}:{}".format(agent.get("completion_seq") or 0, problem)
        if st.get("extension") != occurrence:
            st["extension"], st["extension_at"] = occurrence, now
            return [("notify", RECONNECT.format(name=name))], st
        if now - float(st.get("extension_at") or 0) < stale:
            return [], st  # the user was told: a limit's time to reconnect before any resume
        # told over a limit ago and still on screen: the heartbeat decides, so the line can't silence keep-alive (#104)
    ready = agent.get("interactive_ready") and agent.get("agent_status") in ("idle", "done")
    beat = now - age if age is not None else None  # when the heartbeat last changed
    # stopped this long (the board down, the computer off): even right after a restart, the user decides (#162)
    long_stop = not alive and age is not None and age > max(ASK_AFTER, stale)
    if restarted and now - float(restarted) < RESTART_WINDOW and float(restarted) > float(st.get("restart_seen") or 0) \
            and not long_stop:
        # a herdr restart drops what lives only in the session: resume it now, not when the heartbeat goes stale
        if beat is not None and beat > float(restarted):
            st["restart_seen"] = restarted  # it has beaten since: its loop is going
        elif ready and not typed and (output or "").strip():
            # its screen reads back: herdr lists a restored agent before its pane is up, and a prompt then fails
            st["restart_seen"], st["prompted"] = restarted, now
            return [("prompt", restart_text or (entry.get("message") or RESUME).format(
                file=entry.get("heartbeat", ""), minutes="{:.0f}".format(age / 60) if age is not None else "?"))], st
        else:
            return [], st
    if alive:
        st["prompted"], st["stuck"] = 0, ""  # alive: the next stop gets a resume message straight away
        return [], st
    if agent.get("agent_status") == "working" and (age is None or age > STUCK_AFTER * stale):
        stall = "{:.0f}".format(beat) if beat is not None else "no heartbeat"
        if st.get("stuck") != stall:  # once per stall: a heartbeat that moves again starts a new one
            st["stuck"] = stall
            return [("notify", STUCK.format(
                name=name, minutes="{:.0f}".format((age if age is not None else stale * STUCK_AFTER) / 60),
                since=time.strftime("%H:%M", time.localtime(beat)) if beat is not None else "it started"))], st
        return [], st
    if long_stop:
        if st.get("asked") != "{:.0f}".format(beat):  # once per stop: a heartbeat that moves again starts over
            st["asked"] = "{:.0f}".format(beat)
            return [("notify", ASK.format(name=name, hours=age / 3600))], st
        return [], st
    last = st.get("prompted")  # unset or 0: never resumed since it was last alive
    if not ready or (last and now - float(last) < stale):
        return [], st
    if typed:
        if st.get("held") != typed[:80]:
            st["held"] = typed[:80]
            return [("notify", HELD.format(name=name))], st
        return [], st
    st["held"] = ""
    st["prompted"] = now
    minutes = "over {:.0f}".format(stale / 60) if age is None else "{:.0f}".format(age / 60)
    text = (entry.get("message") or RESUME).format(file=entry.get("heartbeat", ""), minutes=minutes)
    return [("prompt", text)], st


def read_output(pane, lines=30):
    try:
        return subprocess.run(["herdr", "agent", "read", pane, "--source", "recent-unwrapped", "--lines", str(lines)],
                              capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=15, stdin=subprocess.DEVNULL).stdout
    except Exception:
        return ""


def last_restart():
    """When restart_herdr.py last restarted herdr (unix), or None."""
    try:
        import groovespaces
        with open(os.path.join(groovespaces.state_dir(), "last-restart.json"), encoding="utf-8") as f:
            return float(json.load(f).get("restarted_unix") or 0) or None
    except Exception:
        return None


def unsent(pane):
    """Text in a session's input not sent yet (relay.py's reading of the input line)."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import relay
    return relay.unsent(relay.screen_of(pane))


def run(entries, state, now=None, dry_run=False):
    """Check every keep-alive entry, act, and return (lines to log, new state {target: ...})."""
    now = now or time.time()
    if not entries:
        return [], {}
    restarted = last_restart()
    agents = herdr_json("agent", "list").get("agents", [])
    tabs = herdr_json("tab", "list").get("tabs", [])
    spaces = {w.get("workspace_id"): w.get("label") or "" for w in herdr_json("workspace", "list").get("workspaces", [])}
    out, new_state = [], {}
    for entry in entries:
        try:
            agent = find(entry["target"], agents, tabs, spaces)
        except Exception as e:  # relay.Ambiguous: never resume the wrong one
            actions, new_state[entry["target"]] = ambiguous_once(entry["target"], str(e),
                                                                 (state or {}).get(entry["target"]))
            for _, text in actions:
                if not dry_run:
                    herdr_json("notification", "show", "grooveherdr", "--body", text, "--sound", "request")
                out.append("keep-alive {}: notified {}".format(entry["target"], text[:100]))
            continue
        age = heartbeat_age(entry.get("heartbeat", ""), now)
        output = read_output(agent["pane_id"]) if agent else ""
        typed = unsent(agent["pane_id"]) if agent else ""
        data = heartbeat_data(entry.get("heartbeat", ""))
        text = data.get("restart_prompt") if isinstance(data.get("restart_prompt"), str) else ""
        actions, new_state[entry["target"]] = decide(entry, agent, age, output, (state or {}).get(entry["target"]), now,
                                                     typed, fresh(entry, data, age, now), restarted, text.strip())
        for kind, text in actions:
            if not dry_run and kind == "prompt":
                if not herdr_call("agent", "prompt", agent["pane_id"], text)[0]:
                    # not sent: the state stays as it was, so the next check tries again (#153)
                    new_state[entry["target"]] = dict((state or {}).get(entry["target"]) or {})
                    out.append("keep-alive {}: couldn't send the resume; trying again next check".format(
                        entry["target"]))
                    continue
            elif not dry_run:
                herdr_json("notification", "show", "grooveherdr", "--body", text, "--sound", "request")
            out.append("keep-alive {}: {} {}".format(entry["target"], "resumed" if kind == "prompt" else "notified",
                                                     text[:100]))
    return out, new_state


def main():
    ap = argparse.ArgumentParser(description="Keep chosen sessions going.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("--dry-run", action="store_true")
    c.add_argument("--json", action="store_true")
    a = ap.parse_args()
    import watch
    state = watch.load(watch.snapshot_path(), {})
    lines, ka = run(watch.load(watch.settings_path(), {}).get("keep_alive", []), state.get("keep_alive"),
                    dry_run=a.dry_run)
    if not a.dry_run:
        state = watch.load(watch.snapshot_path(), {})
        state["keep_alive"] = ka
        watch.save(watch.snapshot_path(), state)
    print(json.dumps({"lines": lines, "state": ka}, indent=2) if a.json else ("\n".join(lines) or "nothing to do"))


if __name__ == "__main__":
    main()
