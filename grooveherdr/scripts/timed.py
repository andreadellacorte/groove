#!/usr/bin/env python3
"""Timed prompts: "at 09:43, send this to that session", kept by the board instead of by a Claude session.

A Claude session's own scheduled jobs live only as long as the session: quit it, or have it restart, and next
morning's timer is gone. These live in grooveherdr's settings, and the board's tick (every two minutes) sends what's
due, so they survive restarts. They need the board running; they keep firing when the watch is turned off, since
each one is something the user asked for (`timed.py off` pauses them all).

Every prompt goes out in the relay format (relay.py): the user's words, verbatim and dated, then anything the
grooveherdr adds, then where it's recorded, under a "Scheduled for 09:43" line. A recorded decision can be the
words (--decision D-x).

  add --at HH:MM [--daily | --weekdays | --days DAYS | --on YYYY-MM-DD] --to <tab label | space/tab label | agent name | pane | session id>
      (--said "<the user's words>" --record <link | none> | --decision D-x [--in <groovespace>]) [--adds TEXT]
      [--from WHO]                              without --daily/--weekdays/--days/--on: once, at the next HH:MM.
                                                --days takes day names (fri, mon,thu) or weekends: every
                                                week on those days, for a weekly job
  add --when-idle [--at HH:MM] [--expires HOURS] --to <target> (...the same words and record...)
                                                once, as soon as the target is idle (and not before --at, when
                                                given): "when it has finished its run, after 22:00, send it this".
                                                Given up, and the user told, after --expires hours (default 24)
  list [--json]
  remove ID
  off | on                                      pause or resume every timed prompt
  check [--dry-run] [--now "YYYY-MM-DD HH:MM"]  send what's due (the board's tick runs this)

Due: from its time on a matching day until it has gone out that day. It goes out only when the target is ready and
idle and has no unsent text in its input, so it may go out a tick or two late; if it still can't after three hours,
the user is notified instead. A one-off is removed once it has gone out (or been given up). A target that isn't
there is notified once.

Settings: `timed` (and `timed_off`) in watch.json in grooveherdr's config folder. State: `timed` in watch.json in its
state folder. Python 3.9, standard library only.
"""
import argparse
import datetime
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from common import herdr_call, weekdays_of  # noqa: E402

GRACE = 3 * 3600  # seconds after its time that a prompt may still go out


def hhmm(value):
    if not re.match(r"^([01]\d|2[0-3]):[0-5]\d$", value or ""):
        sys.exit("timed: --at takes HH:MM (00:00 to 23:59), got {}".format(value))
    return value


def matches(entry, day):
    """Whether an entry is meant for a day (a date)."""
    when = entry.get("when", "daily")
    if when in ("daily", "idle"):
        return True
    if when == "weekdays":
        return day.weekday() < 5
    if when == "days":
        return day.weekday() in (weekdays_of(entry.get("days")) or frozenset())
    return when == day.isoformat()


def scheduled(entry, now):
    """Today's scheduled datetime for an entry, or None when it isn't meant for today."""
    if not matches(entry, now.date()):
        return None
    if not entry.get("at"):
        return now.replace(hour=0, minute=0, second=0, microsecond=0)
    h, m = map(int, entry["at"].split(":"))
    return now.replace(hour=h, minute=m, second=0, microsecond=0)


def text_of(entry):
    import relay
    head = ("Sent once {} was idle{}.\n".format(entry["to"], ", after " + entry["at"] if entry.get("at") else "")
            if entry.get("when") == "idle" else "Scheduled for {}.\n".format(entry["at"]))
    return head + relay.compose(
        entry.get("said", ""), entry.get("said_at"), entry.get("by") or "the user", entry.get("adds", ""),
        entry.get("record", ""))


def decide(entry, agent, typed, st, now):
    """What to do for one entry now: (action, state). Actions: ("send", text), ("notify", text), ("hold", why),
    ("remove", why) for a one-off that's done, or (None, "") when it isn't due."""
    st = dict(st or {})
    at = scheduled(entry, now)
    today = now.date().isoformat()
    if entry.get("when") == "idle":
        return decide_idle(entry, agent, typed, st, now, at)
    if at is None or now < at or st.get("done") == today:
        return (None, ""), st
    name = entry["to"]
    if now.timestamp() - at.timestamp() > GRACE:
        st["done"] = today
        return ("notify", "The prompt scheduled for {} to {} couldn't go out within {} hours{}; it's skipped "
                          "for today.".format(entry["at"], name, GRACE // 3600,
                                              "" if agent else " (no such session)")), st
    if agent is None:
        if st.get("missing") != today:
            st["missing"] = today
            return ("notify", "The prompt scheduled for {} has no session called {} to go to; it'll keep trying "
                              "for {} hours.".format(entry["at"], name, GRACE // 3600)), st
        return ("hold", "no session called " + name), st
    if not agent.get("interactive_ready") or agent.get("agent_status") not in ("idle", "done"):
        return ("hold", "{} is {}".format(name, agent.get("agent_status") or "not ready")), st
    if typed:
        return ("hold", "{} has unsent text in its input".format(name)), st
    st["done"] = today
    return ("send", text_of(entry)), st


def run(entries, state, now=None, dry_run=False):
    """Send what's due. Returns (lines to log, new state {id: ...}, ids of one-offs to remove)."""
    import keepalive
    import relay
    now = now or datetime.datetime.now()
    if not entries:
        return [], {}, []
    agents = herdr_call("agent", "list")[1].get("agents", [])
    tabs = herdr_call("tab", "list")[1].get("tabs", [])
    spaces = {w.get("workspace_id"): w.get("label") or ""
              for w in herdr_call("workspace", "list")[1].get("workspaces", [])}
    lines, new_state, gone = [], {}, []
    for entry in entries:
        eid = entry["id"]
        try:
            agent = keepalive.find(entry["to"], agents, tabs, spaces)
        except relay.Ambiguous as e:  # never send it to the wrong one: say so once, and keep it
            actions, new_state[eid] = keepalive.ambiguous_once("timed " + eid, str(e), (state or {}).get(eid))
            for _, text in actions:
                if not dry_run:
                    herdr_call("notification", "show", "grooveherdr", "--body", text, "--sound", "request")
                lines.append("timed {}: told the user: {}".format(eid, text[:120]))
            continue
        typed = relay.unsent(relay.screen_of(agent["pane_id"])) if agent else ""
        (action, detail), new_state[eid] = decide(entry, agent, typed, (state or {}).get(eid), now)
        if action == "send":
            if not dry_run and not herdr_call("agent", "prompt", agent["pane_id"], detail)[0]:
                new_state[eid].pop("done", None)  # herdr didn't take it: try again next tick
                lines.append("timed {}: herdr didn't take it; trying again".format(eid))
                continue
            lines.append("timed {}: sent to {}".format(eid, entry["to"]))
        elif action == "notify":
            if not dry_run:
                herdr_call("notification", "show", "grooveherdr", "--body", detail, "--sound", "request")
            lines.append("timed {}: told the user: {}".format(eid, detail[:120]))
        elif action == "hold":
            lines.append("timed {}: waiting ({})".format(eid, detail))
        if new_state[eid].get("done") == now.date().isoformat() and entry.get("when") not in ("daily", "weekdays", "days"):
            gone.append(eid)  # a one-off that went out, or was given up
    return lines, new_state, gone


def tick(dry_run=False, now=None):
    """The board's tick: send what's due, keep the state, drop finished one-offs. Returns the lines to log."""
    import watch
    cfg = watch.load(watch.settings_path(), {})
    if cfg.get("timed_off") or not cfg.get("timed"):
        return []
    state = watch.load(watch.snapshot_path(), {})
    lines, st, gone = run(cfg["timed"], state.get("timed"), now=now, dry_run=dry_run)
    if dry_run:
        return lines
    state = watch.load(watch.snapshot_path(), {})
    state["timed"] = {k: v for k, v in st.items() if k not in gone}
    watch.save(watch.snapshot_path(), state)
    if gone:
        cfg = watch.load(watch.settings_path(), {})
        cfg["timed"] = [e for e in cfg.get("timed", []) if e.get("id") not in gone]
        watch.save(watch.settings_path(), cfg)
    return lines


def next_once(at, now):
    """The date of the next HH:MM: today if it hasn't passed yet, else tomorrow."""
    h, m = map(int, at.split(":"))
    day = now.date() if (now.hour, now.minute) < (h, m) else now.date() + datetime.timedelta(days=1)
    return day.isoformat()


def decide_idle(entry, agent, typed, st, now, at):
    """A prompt for when its target is idle: once, as soon as it is (not before `not_before`: the first --at after it
    was set up), until it expires."""
    today, name = now.date().isoformat(), entry["to"]
    if st.get("done") or (entry.get("not_before") and now.timestamp() < float(entry["not_before"])):
        return (None, ""), st
    if entry.get("expires") and now.timestamp() > float(entry["expires"]):
        st["done"] = today
        return ("notify", "The prompt for when {} is idle didn't find it idle before it expired; it's dropped.".format(
            name)), st
    if agent is None:
        if st.get("missing") != today:
            st["missing"] = today
            return ("notify", "The prompt for when {} is idle has no session called {} to go to; it keeps "
                              "waiting.".format(name, name)), st
        return ("hold", "no session called " + name), st
    if not agent.get("interactive_ready") or agent.get("agent_status") not in ("idle", "done"):
        return ("hold", "waiting for {} to be idle ({})".format(name, agent.get("agent_status") or "not ready")), st
    if typed:
        return ("hold", "{} has unsent text in its input".format(name)), st
    st["done"] = today
    return ("send", text_of(entry)), st


def cmd_add(a):
    import watch
    if not a.at and not a.when_idle:
        sys.exit("timed: say when: --at HH:MM, or --when-idle")
    at = hhmm(a.at) if a.at else ""
    entry = {"at": at, "to": a.to, "adds": a.adds or ""}
    if a.when_idle:
        entry["when"] = "idle"
        now = datetime.datetime.now()
        if at:  # the next HH:MM: "after 22:00" set up at 23:00 means tomorrow's
            first = now.replace(hour=int(at[:2]), minute=int(at[3:]), second=0, microsecond=0)
            entry["not_before"] = (first if first > now else first + datetime.timedelta(days=1)).timestamp()
        entry["expires"] = max(now.timestamp(), entry.get("not_before", 0)) + float(a.expires) * 3600
    elif a.daily:
        entry["when"] = "daily"
    elif a.weekdays:
        entry["when"] = "weekdays"
    elif a.days:
        if not weekdays_of(a.days):
            sys.exit("timed: --days takes day names (fri, mon,thu), weekends or weekdays, got {}".format(a.days))
        entry["when"], entry["days"] = "days", a.days.strip().lower()
    elif a.on:
        try:
            datetime.date.fromisoformat(a.on)
        except ValueError:
            sys.exit("timed: --on takes YYYY-MM-DD, got {}".format(a.on))
        entry["when"] = a.on
    else:
        entry["when"] = next_once(at, datetime.datetime.now())
    if a.decision:
        import records
        import subprocess
        where = os.path.abspath(a.where)
        top = subprocess.run(["git", "-C", where, "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                             encoding="utf-8", errors="replace")
        # realpath: git writes C:/Users/... on Windows, and the record's path went out as C:/Users/...\.groove\...
        root = os.path.realpath(top.stdout.strip()) if top.returncode == 0 and top.stdout.strip() else where
        d = records.decision(root, a.decision)
        if not d:
            sys.exit("timed: no decision {} in {}".format(a.decision, records.path_of(root)))
        entry.update(said=d["said"], said_at=d["date"], by=d["by"] or "the user",
                     record="{} in {}".format(d["id"], records.path_of(root)))
    else:
        if not (a.said or "").strip():
            sys.exit("timed: no words from the user: a timed prompt carries what the user asked to send (--said), "
                     "or a recorded decision (--decision)")
        if not (a.record or "").strip():
            sys.exit("timed: say where it's recorded (--record <link or path>, or --record none)")
        entry.update(said=a.said, said_at=datetime.datetime.now().strftime("%Y-%m-%d %H:%M"), by=a.who or "the user",
                     record=a.record)
    text_of(entry)  # the relay format refuses what it can't send
    cfg = watch.load(watch.settings_path(), {})
    entries = cfg.get("timed", [])
    entry["id"] = "t{}".format(max([int(e["id"][1:]) for e in entries if re.match(r"^t\d+$", e.get("id", ""))],
                                   default=0) + 1)
    cfg["timed"] = entries + [entry]
    watch.save(watch.settings_path(), cfg)
    if entry["when"] == "idle":
        print("{}: once, when {} is idle{}".format(entry["id"], a.to, ", after " + at if at else ""))
    else:
        print("{}: {} at {}, to {}".format(entry["id"], {"daily": "every day", "weekdays": "on weekdays",
                                                          "days": "every " + entry.get("days", "")}.get(
            entry["when"], "once on " + entry["when"]), at, a.to))


def cmd_list(a):
    import watch
    cfg = watch.load(watch.settings_path(), {})
    entries = cfg.get("timed", [])
    if a.json:
        print(json.dumps({"off": bool(cfg.get("timed_off")), "timed": entries}, indent=2))
        return
    if cfg.get("timed_off"):
        print("(paused: timed.py on resumes them)")
    for e in entries:
        when = {"idle": "when idle", "days": "every " + e.get("days", "")}.get(e["when"], e["when"])
        print("{}  {:<5}  {:<10}  to {}  — {}".format(e["id"], e.get("at") or "-", when, e["to"],
                                                       e["said"].splitlines()[0][:60]))
    if not entries:
        print("no timed prompts")


def cmd_remove(a):
    import watch
    cfg = watch.load(watch.settings_path(), {})
    entries = cfg.get("timed", [])
    if not any(e.get("id") == a.id for e in entries):
        sys.exit("timed: no timed prompt {}".format(a.id))
    cfg["timed"] = [e for e in entries if e.get("id") != a.id]
    watch.save(watch.settings_path(), cfg)
    print("removed " + a.id)


def cmd_switch(off):
    import watch
    cfg = watch.load(watch.settings_path(), {})
    cfg["timed_off"] = off
    watch.save(watch.settings_path(), cfg)
    print("timed prompts " + ("paused" if off else "on"))


def main():
    ap = argparse.ArgumentParser(description="Timed prompts, kept by the board.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("add")
    p.add_argument("--at")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--when-idle", action="store_true", help="once, as soon as the target is idle (after --at)")
    g.add_argument("--daily", action="store_true")
    g.add_argument("--weekdays", action="store_true")
    g.add_argument("--days", help="every week on these days: fri, mon,thu, weekends")
    g.add_argument("--on")
    p.add_argument("--to", required=True)
    p.add_argument("--said", default="")
    p.add_argument("--record", default="")
    p.add_argument("--from", dest="who", default="")
    p.add_argument("--adds", default="")
    p.add_argument("--decision")
    p.add_argument("--in", dest="where", default=".")
    p.add_argument("--expires", type=float, default=24.0, help="with --when-idle: give up after this many hours")
    p = sub.add_parser("list")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("remove")
    p.add_argument("id")
    sub.add_parser("off")
    sub.add_parser("on")
    p = sub.add_parser("check")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--now", help='"YYYY-MM-DD HH:MM", for testing')
    a = ap.parse_args()
    if a.cmd == "add":
        cmd_add(a)
    elif a.cmd == "list":
        cmd_list(a)
    elif a.cmd == "remove":
        cmd_remove(a)
    elif a.cmd in ("off", "on"):
        cmd_switch(a.cmd == "off")
    else:
        now = datetime.datetime.strptime(a.now, "%Y-%m-%d %H:%M") if a.now else None
        print("\n".join(tick(a.dry_run, now)) or "nothing due")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # relay.Refused from the format check
        if type(e).__name__ == "Refused":
            sys.exit("timed: {}".format(e))
        raise
