#!/usr/bin/env python3
"""Session names that survive a herdr restart, and the grooveherdr chat's reload after an upgrade.

Names (#152): Claude Code keeps a session's name across a resume only when it was set with /rename (a `custom-title`
entry in the transcript). Its automatic names (the folder and two characters) live only in the running process, and
it can save a generated title over a name that wasn't set with /rename, so messaging a session by name breaks after
a herdr restart. So a Claude session herdr lists with no saved name, or one that reads like Claude Code's generated
titles (words with spaces), is named after its tab: the tab label as a name (`validator/tester` → `validator-tester`),
or `<groovespace>-<tab>` when another session's tab has the same label (`coordinator` in several groovespaces, say).
A plain saved name (no spaces) is one someone chose, and stays. The watch's tick reads each session's last saved name
and sends `/rename <name>` when it's idle, ready and has nothing typed: a local command, no turn. Left alone: the
grooveherdr chat (named by ensure_chat_name), tabs with only a number, and names two sessions would share.

The chat's reload (#154): after an upgrade, check_resume.py --reload moves the other sessions to the new plugins, but
not the session running it, the grooveherdr chat, mid-turn. An upgrade marks the chat due (`reload-chat`), and the
tick sends it `/reload-plugins` once it's idle, ready and has nothing typed.

  names.py show [--json]      each session's name now and the one it gets
  names.py apply [--dry-run]  rename the ones that differ (the tick does this on its own)
  names.py reload-chat        mark the grooveherdr chat for /reload-plugins once it's idle
Python 3.9, standard library only.
"""
import argparse
import glob
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from common import herdr_call  # noqa: E402

COORDINATOR = "grooveherdr"
TAIL = 512 * 1024  # bytes of a transcript read for its last saved name: Claude Code writes it again as it goes
TITLE = re.compile(r'"type":"custom-title","customTitle":"((?:[^"\\]|\\.)*)"')
NAME_OK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def claude_dir():
    return os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")


def wanted(sessions):
    """{pane_id: name} for sessions [{pane_id, tab, group}]: the tab label, or `<group>-<tab>` where another session's
    tab has the same label. No name for an empty or numeric tab, a name that isn't plain, or one two sessions share."""
    count = {}
    for s in sessions:
        if slug(s.get("tab")):
            count[slug(s["tab"])] = count.get(slug(s["tab"]), 0) + 1
    names = {}
    for s in sessions:
        tab = slug(s.get("tab"))
        if not tab or tab.isdigit():
            continue
        name = tab if count[tab] == 1 else "{}-{}".format(slug(s.get("group")), tab).strip("-")
        if NAME_OK.match(name):
            names[s["pane_id"]] = name
    taken = {}
    for pane, name in names.items():
        taken[name] = taken.get(name, 0) + 1
    return {p: n for p, n in names.items() if taken[n] == 1 and n != COORDINATOR}


def slug(text):
    """A label as a name: runs of anything but letters, digits, dot, dash and underscore become one dash."""
    return re.sub(r"[^A-Za-z0-9._-]+", "-", (text or "").strip()).strip("-")


def chosen(name):
    """Whether a saved name looks chosen by someone (plain, no spaces), not one of Claude Code's titles."""
    return bool(name and NAME_OK.match(name))


def saved_name(session_id, cache=None):
    """The session's last name saved with /rename (its transcript's last custom-title), "" when it has none, or None
    when its transcript isn't found. `cache` ({path: [mtime, name]}) skips a transcript that hasn't changed."""
    hits = glob.glob(os.path.join(claude_dir(), "projects", "*", session_id + ".jsonl"))
    if not hits:
        return None
    path = hits[0]
    mtime = os.path.getmtime(path)
    if cache is not None and path in cache and cache[path][0] == mtime:
        return cache[path][1]
    name = ""
    with open(path, "rb") as f:
        size = f.seek(0, 2)
        for start in ([max(0, size - TAIL), 0] if size > TAIL else [0]):
            f.seek(start)
            found = TITLE.findall(f.read().decode("utf-8", "replace"))
            if found:
                name = json.loads('"{}"'.format(found[-1]))
                break
    if cache is not None:
        cache[path] = [mtime, name]
    return name


def sessions_now(report):
    """[{pane_id, tab, group}] for every agent in a groovespaces report: its groovespace (or herdr space) as group."""
    out = []
    for g in report.get("groovespaces", []):
        for a in g.get("agents_detail", []):
            out.append({"pane_id": a.get("pane_id"), "tab": a.get("tab") or "", "group": g.get("name") or ""})
    for a in report.get("other_agents", []):
        out.append({"pane_id": a.get("pane_id"), "tab": a.get("tab") or "", "group": a.get("workspace") or ""})
    return out


def ready(agent):
    """Idle or done, and not known to be unready: herdr reports `interactive_ready` only for agents it has a name for,
    and an unnamed one (null there) is the session most likely to need a name."""
    return agent.get("agent") == "claude" and agent.get("interactive_ready") is not False and \
        agent.get("agent_status") in ("idle", "done")


def typed(pane):
    import relay
    return relay.unsent(relay.screen_of(pane))


def state_path():
    import groovespaces
    return os.path.join(groovespaces.state_dir(), "names.json")


def load_state():
    try:
        with open(state_path(), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_state(st):
    try:
        with open(state_path(), "w", encoding="utf-8") as f:
            json.dump(st, f, indent=1)
    except OSError:
        pass


def plan(report, agents, cache=None, chat_pane=None):
    """[(pane_id, session_id, now, wanted)] for every Claude session whose saved name isn't the one it should have."""
    want = wanted([s for s in sessions_now(report) if s["pane_id"] != chat_pane])
    out = []
    for a in agents:
        sid = ((a.get("agent_session") or {}).get("value") or "") if a.get("agent") == "claude" else ""
        name = want.get(a.get("pane_id"))
        if not sid or not name:
            continue
        have = saved_name(sid, cache)
        if have is not None and have != name and not chosen(have):
            out.append((a["pane_id"], sid, have, name))
    return out


def apply(report, agents, dry_run=False, chat_pane=None):
    """Rename what plan() finds, and reload the chat when it's due. Lines for the tick's log."""
    st = load_state()
    cache = st.setdefault("seen", {})
    by_pane = {a.get("pane_id"): a for a in agents}
    lines = []
    for pane, _, have, name in plan(report, agents, cache, chat_pane):
        if not ready(by_pane[pane]) or typed(pane):
            continue  # the next tick tries again
        if dry_run or herdr_call("agent", "prompt", pane, "/rename " + name)[0]:
            lines.append("named the session in {} {} (was {})".format(pane, name, repr(have) if have else "unnamed"))
    due = st.get("reload_chat")
    if due and chat_pane and by_pane.get(chat_pane) and ready(by_pane[chat_pane]) and not typed(chat_pane):
        if dry_run or herdr_call("agent", "prompt", chat_pane, "/reload-plugins")[0]:
            lines.append("reloaded the grooveherdr chat's plugins (due since {})".format(
                time.strftime("%H:%M", time.localtime(float(due)))))
            if not dry_run:
                st.pop("reload_chat", None)
    if not dry_run:
        save_state(st)
    return lines


def reload_chat_due():
    st = load_state()
    st["reload_chat"] = time.time()
    save_state(st)


def live():
    import groovespaces
    report = groovespaces.collect(history=False)
    return report, herdr_call("agent", "list")[1].get("agents", [])


def main():
    ap = argparse.ArgumentParser(description="session names that survive a restart; the chat's reload after upgrades")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("show")
    s.add_argument("--json", action="store_true")
    p = sub.add_parser("apply")
    p.add_argument("--dry-run", action="store_true")
    sub.add_parser("reload-chat")
    a = ap.parse_args()
    if a.cmd == "reload-chat":
        reload_chat_due()
        print("the grooveherdr chat gets /reload-plugins once it's idle")
        return
    report, agents = live()
    if a.cmd == "show":
        want = wanted(sessions_now(report))
        rows = []
        for ag in agents:
            sid = (ag.get("agent_session") or {}).get("value") or ""
            now = saved_name(sid) if sid else None
            rows.append({"pane_id": ag.get("pane_id"), "now": now,
                         "wanted": "" if chosen(now or "") else want.get(ag.get("pane_id"), "")})  # a chosen name stays
        if a.json:
            print(json.dumps(rows, indent=2))
        else:
            for r in rows:
                print("{:8} {:32} {}".format(r["pane_id"], r["now"] if r["now"] is not None else "?",
                                             "→ " + r["wanted"] if r["wanted"] and r["wanted"] != r["now"] else ""))
        return
    import watch
    for line in apply(report, agents, a.dry_run, watch.coordinator_pane()) or ["nothing to rename"]:
        print(line)


if __name__ == "__main__":
    main()
