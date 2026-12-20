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

Whose transcript (#169): herdr takes a pane's session from the last Claude Code session that started in it, and a
`claude` started from the pane's own shell (`claude -p`, say) is one too, so herdr can pair a pane with another
session's transcript. A rename read from that transcript never takes, and was sent every tick. So a transcript
counts for a pane only when a folder it ran in is the pane's folder, inside it or around it (or either isn't known),
and a `/rename` goes once per pane, session and name: one that didn't take is logged, not sent again.

The chat's reload (#154): after an upgrade, check_resume.py --reload moves the other sessions to the new plugins, but
not the session running it, the grooveherdr chat, mid-turn. An upgrade marks the chat due (`reload-chat`), and the
tick sends it `/reload-plugins` once it's idle, ready and has nothing typed.

Workers told (#159): a session adopted as a task's worker after it started (its tab relabelled with the task ID, or
the task's `session:` set to it) never got the task's brief, so it doesn't know its hub or its coordinator. The tick
finds every Claude session that is an open task's worker in a groovespace (by `session:`, else by a tab labelled with
the task ID) and whose transcript never mentions the task's brief, and sends it one message naming its task, its hub
and its coordinator (the hub's `roles:` coordinator, else the grooveherdr), once it's idle, ready and has nothing
typed. Once per session (`told` in names.json); a session briefed by /groove:session-start is left alone.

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
from common import herdr_call, roles_of  # noqa: E402
import reloadturns  # noqa: E402

COORDINATOR = "grooveherdr"
TAIL = 512 * 1024  # bytes of a transcript read for its last saved name: Claude Code writes it again as it goes
TITLE = re.compile(r'"type":"custom-title","customTitle":"((?:[^"\\]|\\.)*)"')
CWD = re.compile(r'"cwd":"((?:[^"\\]|\\.)*)"')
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


def unquote(text):
    try:
        return json.loads('"{}"'.format(text))
    except ValueError:
        return text


def transcript(session_id, cache=None):
    """(last name saved with /rename, "" when none; the folders its last entries ran in) for a session, or None when
    its transcript isn't found. `cache` ({path: [[mtime, size], name, folders]}) skips a transcript that hasn't
    changed: by size too, since a file's time can stay the same across two quick writes."""
    hits = glob.glob(os.path.join(claude_dir(), "projects", "*", session_id + ".jsonl"))
    if not hits:
        return None
    path = hits[0]
    st = os.stat(path)
    stamp = [st.st_mtime, st.st_size]
    hit = (cache or {}).get(path)
    if hit and len(hit) == 3 and hit[0] == stamp:
        return hit[1], hit[2]
    name, folders = "", None
    with open(path, "rb") as f:
        size = f.seek(0, 2)
        for start in ([max(0, size - TAIL), 0] if size > TAIL else [0]):
            f.seek(start)
            text = f.read().decode("utf-8", "replace")
            if folders is None:
                folders = sorted({unquote(c) for c in CWD.findall(text)})
            found = TITLE.findall(text)
            if found:
                name = unquote(found[-1])
                break
    if cache is not None:
        cache[path] = [stamp, name, folders or []]
    return name, folders or []


def saved_name(session_id, cache=None):
    """The session's last name saved with /rename (its transcript's last custom-title), "" when it has none, or None
    when its transcript isn't found."""
    t = transcript(session_id, cache)
    return None if t is None else t[0]


def near(a, b):
    """Whether two folders are the same, or one is inside the other."""
    a, b = a.rstrip("/\\") or a, b.rstrip("/\\") or b
    return a == b or a.startswith(b + os.sep) or b.startswith(a + os.sep) or \
        a.startswith(b + "/") or b.startswith(a + "/")


def belongs(agent, folders):
    """Whether a transcript that ran in `folders` is the pane's session's (#169): one of them is the pane's folder
    (herdr's cwd or foreground_cwd), inside it or around it. True when either isn't known."""
    here = [p for p in (agent.get("cwd"), agent.get("foreground_cwd")) if p]
    if not here or not folders:
        return True
    here = [os.path.normcase(p) for p in here + [os.path.realpath(p) for p in here]]
    theirs = [os.path.normcase(f) for f in folders + [os.path.realpath(f) for f in folders]]
    return any(near(f, p) for f in theirs for p in here)


def strangers(agents, cache=None):
    """[(pane_id, session_id, a folder its transcript ran in)] for every Claude pane herdr pairs with a session whose
    transcript ran somewhere else."""
    out = []
    for a in agents:
        sid = ((a.get("agent_session") or {}).get("value") or "") if a.get("agent") == "claude" else ""
        t = transcript(sid, cache) if sid else None
        if t is not None and not belongs(a, t[1]):
            out.append((a.get("pane_id"), sid, t[1][-1]))
    return out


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
        t = transcript(sid, cache)
        if t is None or not belongs(a, t[1]):
            continue
        have = t[0]
        if have != name and not chosen(have):
            out.append((a["pane_id"], sid, have, name))
    return out


def transcript_text(session_id):
    """A session's whole transcript, "" when it isn't found."""
    hits = glob.glob(os.path.join(claude_dir(), "projects", "*", session_id + ".jsonl"))
    try:
        with open(hits[0], encoding="utf-8", errors="replace") as f:
            return f.read()
    except (IndexError, OSError):
        return ""


def open_tasks(report):
    """[(groovespace, task)] for every task not Done in the report's groovespaces (daily.tasks_of's dicts)."""
    import daily
    out = []
    for g in report.get("groovespaces", []):
        try:
            out += [(g, t) for t in daily.tasks_of(g.get("path") or "")
                    if not t["archived"] and t["id"] and t["status"].lower() != "done"]
        except Exception:
            continue
    return out


def to_tell(report, agents, told, chat_pane=None):
    """[(pane_id, session_id, groovespace, task, briefed)] for each Claude session that is an open task's worker and
    hasn't been told: by the task's `session:`, else by its tab label being the task's ID (one match only). briefed:
    its transcript names the task's brief, so /groove:session-start already told it everything."""
    tasks = open_tasks(report)
    if not tasks:
        return []
    tabs = {s["pane_id"]: s["tab"] for s in sessions_now(report)}
    out = []
    for a in agents:
        sid = ((a.get("agent_session") or {}).get("value") or "") if a.get("agent") == "claude" else ""
        if not sid or sid in told or a.get("pane_id") == chat_pane:
            continue
        hits = [(g, t) for g, t in tasks if t["session"] == sid]
        label = (tabs.get(a.get("pane_id")) or "").strip().lower()
        if not hits and label:
            hits = [(g, t) for g, t in tasks if t["id"].lower() == label]
        if len(hits) != 1:
            continue
        seen = transcript(sid)
        if seen is not None and not belongs(a, seen[1]):
            continue
        g, t = hits[0]
        out.append((a["pane_id"], sid, g, t, t["id"] + ".brief.md" in transcript_text(sid)))
    return out


def worker_message(g, t):
    """The one message an adopted worker gets: its task, its hub, its coordinator and how to reach it."""
    hub = g.get("path") or ""
    coord = (roles_of(hub).get("coordinator") or [""])[0]
    brief = os.path.join(hub, ".groove", "handoffs", t["id"] + ".brief.md")
    folder = os.path.realpath(os.path.expanduser(t["worktree"] or t["repo"] or hub)) if hub else ""
    parts = ["grooveherdr: this session is the worker for task {} ({}) of the groovespace {}, whose hub is {}.".format(
        t["id"], t["title"] or "untitled", g.get("name") or os.path.basename(hub), hub)]
    if os.path.isfile(brief):
        parts.append("Its brief is {}.".format(brief))
    if coord:
        parts.append("Your coordinator is the session `{}`: message it by Claude Code session messaging (SendMessage "
                     "to that name) when you're stuck or done, rather than guessing another session.".format(coord))
    else:
        parts.append("{} names no coordinator: report to its lead, or to the session `{}` by Claude Code session "
                     "messaging (SendMessage to that name).".format(g.get("name") or "It", COORDINATOR))
    if folder and folder != os.path.realpath(hub):
        parts.append("Your task's record lives in the hub: don't write under `.groove/` where you run.")
    parts.append("No reply needed.")
    return " ".join(parts)


def apply(report, agents, dry_run=False, chat_pane=None):
    """Rename what plan() finds, tell adopted workers who their coordinator is, and reload the chat when it's due.
    Lines for the tick's log."""
    st = load_state()
    cache = st.setdefault("seen", {})
    by_pane = {a.get("pane_id"): a for a in agents}
    lines = []
    known = st.setdefault("strangers", {})  # {pane: session}: logged once
    now_strange = {}
    for pane, sid, folder in strangers(agents, cache):
        now_strange[pane] = sid
        if known.get(pane) != sid:
            lines.append("herdr pairs {} with session {}, whose transcript ran in {}: not renamed or told until the "
                         "pane's own session reports again".format(pane, sid[:8], folder))
    st["strangers"] = now_strange
    sent = st.setdefault("renames", {})  # {pane: [session, name]}: a /rename goes once
    todo = plan(report, agents, cache, chat_pane)
    for pane in [p for p in sent if p not in {t[0] for t in todo}]:
        sent.pop(pane)  # it took, or the pane's gone
    renamed = set()  # no second prompt to a pane this tick
    for pane, sid, have, name in todo:
        if sent.get(pane, [None])[:2] == [sid, name]:
            if len(sent[pane]) == 2:
                sent[pane].append("logged")
                lines.append("the session in {} kept {} after /rename {}: not sent again".format(
                    pane, repr(have) if have else "no name", name))
            continue
        if not ready(by_pane[pane]) or typed(pane):
            continue  # the next tick tries again
        if dry_run or herdr_call("agent", "prompt", pane, "/rename " + name)[0]:
            renamed.add(pane)
            sent[pane] = [sid, name]
            lines.append("named the session in {} {} (was {})".format(pane, name, repr(have) if have else "unnamed"))
    told = st.setdefault("told", {})
    for pane, sid, g, t, briefed in to_tell(report, agents, told, chat_pane):
        if briefed:
            told[sid] = {"task": t["id"], "at": time.time(), "briefed": True}
            continue
        if pane in renamed or not ready(by_pane[pane]) or typed(pane):
            continue
        if dry_run or herdr_call("agent", "prompt", pane, worker_message(g, t))[0]:
            lines.append("told the session in {} it works on {} for {} (coordinator {})".format(
                pane, t["id"], g.get("name"), (roles_of(g.get("path") or "").get("coordinator") or [COORDINATOR])[0]))
            if not dry_run:
                told[sid] = {"task": t["id"], "at": time.time()}
    due = st.get("reload_chat")
    if due and chat_pane and by_pane.get(chat_pane) and ready(by_pane[chat_pane]) and not typed(chat_pane):
        if dry_run or herdr_call("agent", "prompt", chat_pane, "/reload-plugins")[0]:
            lines.append("reloaded the grooveherdr chat's plugins (due since {})".format(
                time.strftime("%H:%M", time.localtime(float(due)))))
            if not dry_run:
                st.pop("reload_chat", None)
                if by_pane[chat_pane].get("agent_status") == "idle":  # read: the reload's turn isn't news (#189)
                    reloadturns.settle({chat_pane: reloadturns.seq_of(by_pane[chat_pane])})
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
