#!/usr/bin/env python3
"""The setup at a glance, and what could be tidier (#121): every groovespace, the herdr spaces its sessions are in,
each session with its role and state, and what keep-alive and timed prompts do for them.

  show [--json]                 one picture: "show me my setup"
  suggest [--json] [--idle-days N]
                                proposed changes, each with its reason: "suggest a layout". Nothing is changed:
                                applying one is the user's call (gathers and closes: arrange.py, #37). It proposes to
                                  - close a tab whose session has been idle for N days (2) with no role, open task,
                                    keep-alive or timed prompt;
                                  - park a worker whose task is done;
                                  - gather a groovespace whose sessions are spread over several spaces into one
                                    (not when every space is named after it: those are focus areas, on purpose);
                                  - name a coordinator for a groovespace that has sessions and none (roles, #119);
                                  - make a one-off timed prompt that reads as weekly a weekly one (timed.py --days);
                                  - fix a keep-alive or timed prompt whose session isn't there;
                                  - compact a role's sessions sooner: a loop at 200k, a coordinator or a desk at
                                    400k, set per folder (compaction.py set, #161);
                                  - turn idle compaction on where it's off and a coordinator or a desk sits idle.

A session's role comes from the groovespace's `roles:` (#119) when it has one: coordinator, loop or desk. Without
it, roles show as unknown. A worker is a session named after a task its groovespace has (as the watch decides).
"Last active" is when its Claude transcript last changed. Its context is its last reply's tokens, from the same
transcript, and its window and idle compaction come from its folder's settings files (compaction.py).

For tests: --report FILE (a saved `groovespaces.py --json` report), --agents FILE (a saved `herdr agent list`),
--claude-dir DIR, --now UNIX. Python 3.9, standard library only.
"""
import argparse
import datetime
import glob
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import compaction  # noqa: E402
import groovespaces  # noqa: E402

GLYPH = {"working": "●", "asking": "?", "unread": "◆", "idle": "○"}
WEEKLY = re.compile(r"\b(week|weekly|every|mondays?|tuesdays?|wednesdays?|thursdays?|fridays?|saturdays?|sundays?)\b",
                    re.I)
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def roles_api():
    """common.roles_of and role_of (#119), or (None, None) before roles exist."""
    try:
        from common import role_of, roles_of
        return roles_of, role_of
    except ImportError:
        return None, None


def ago(seconds):
    if seconds is None:
        return ""
    if seconds < 3600:
        return "{:.0f} min ago".format(max(1, seconds // 60))
    if seconds < 2 * 86400:
        return "{:.0f} h ago".format(seconds // 3600)
    return "{:.0f} days ago".format(seconds // 86400)


def home(path):
    h = os.path.expanduser("~")
    return "~" + path[len(h):] if path and (path == h or path.startswith(h + os.sep)) else path


def transcripts(agents, claude_dir):
    """{pane_id: its Claude session's transcript}."""
    out = {}
    for a in agents:
        sid = (a.get("agent_session") or {}).get("value")
        if not sid:
            continue
        hits = glob.glob(os.path.join(claude_dir, "projects", "*", sid + ".jsonl"))
        if hits:
            out[a.get("pane_id")] = hits[0]
    return out


def last_active(agents, claude_dir, found=None):
    """{pane_id: unix time its Claude transcript last changed}."""
    out = {}
    for pane, path in (transcripts(agents, claude_dir) if found is None else found).items():
        try:
            out[pane] = os.path.getmtime(path)
        except OSError:
            pass
    return out


def settings():
    try:
        import watch
        return watch.settings()
    except Exception:
        return {}


def name_of(s):
    tab = (s.get("tab") or "").strip()
    return tab if tab and not tab.isdigit() else (s.get("name") or s.get("title") or s.get("pane_id") or "?")


def targets(entry_target, s):
    """Whether a keep-alive or timed target names this session (relay.py's rule, without herdr)."""
    t = (entry_target or "").strip().lower()
    names = {(s.get("name") or "").lower(), (s.get("tab") or "").lower(), (s.get("pane_id") or "").lower(),
             "{}/{}".format(s.get("workspace") or "", s.get("tab") or "").lower()}
    return bool(t) and t in names


def when_of(e):
    if e.get("when") == "days":
        return "{} {}".format(e.get("days"), e.get("at"))
    if e.get("when") == "idle":
        return "when idle" + (", after " + e["at"] if e.get("at") else "")
    return "{} {}".format(e.get("when"), e.get("at"))


def picture(report, agents, claude_dir, cfg, now):
    """The setup as data: groovespaces with their sessions, the sessions outside any, keep-alive and timed."""
    import watch
    roles_of, role_of = roles_api()
    found = transcripts(agents, claude_dir)
    active = last_active(agents, claude_dir, found)
    keep = cfg.get("keep_alive") or []
    timed = cfg.get("timed") or []

    def session(s, roles, ids, root=""):
        names = [n for n in (s.get("name"), s.get("tab"), "{}/{}".format(s.get("workspace"), s.get("tab"))) if n]
        role = (role_of(roles, names) if role_of and roles is not None else "") or ""
        name = name_of(s)
        task = name.upper() if watch.TASK_AGENT.match(name.lower()) and (ids is None or name.lower() in ids) else ""
        seen = active.get(s.get("pane_id"))
        model, context = compaction.context_of(found[s["pane_id"]]) if s.get("pane_id") in found else ("", None)
        folder = s.get("cwd") or root
        return {"name": name, "space": s.get("workspace") or "", "state": groovespaces.word(s.get("state")),
                "role": role or ("worker" if task else ""), "task": task, "pane_id": s.get("pane_id"),
                "last_active": seen, "idle_for": (now - seen) if seen else None,
                "kept_going": [k["target"] for k in keep if targets(k.get("target"), s)],
                "timed": [when_of(e) for e in timed if targets(e.get("to"), s)],
                "cwd": folder, "model": model, "context": context, **compaction.resolved(folder, model, claude_dir)}

    out = []
    for g in report.get("groovespaces", []):
        root = g.get("path") or ""
        roles = g.get("roles") if "roles" in g else (roles_of(root) if roles_of else None)
        ids = watch.task_ids(root)
        sessions = [session(s, roles, ids, root) for s in g.get("agents_detail", [])]
        out.append({"name": g.get("name"), "path": root, "roles": roles,
                    "spaces": sorted({s["space"] for s in sessions if s["space"]}), "sessions": sessions,
                    "open_tasks": sorted(open_tasks(root))})
    other = [session(s, None, set()) for s in report.get("other_agents", [])]
    live = [s for g in out for s in g["sessions"]] + other
    return {"groovespaces": out, "outside": other, "timed": timed,
            "kept_going": [{"target": k["target"], "heartbeat": heartbeat(k, now),
                            "found": any(targets(k["target"], s) for s in live)} for k in keep],
            "space_labels": (report.get("herdr") or {}).get("space_labels", [])}


def heartbeat(entry, now):
    try:
        return now - os.path.getmtime(os.path.expanduser(entry.get("heartbeat") or ""))
    except OSError:
        return None


def open_tasks(root):
    """Task IDs (upper case) not Done in a groovespace's backlog."""
    try:
        import daily
        return {t["id"].upper() for t in daily.tasks_of(root) if t["status"].lower() != "done"}
    except Exception:
        return set()


def show_text(p):
    lines = []
    for g in p["groovespaces"]:
        coord = (g["roles"] or {}).get("coordinator") if g["roles"] is not None else None
        head = "{} ({})".format(g["name"], home(g["path"]))
        head += " · spaces: " + (", ".join(g["spaces"]) or "none open")
        head += " · roles: " + ("not set" if g["roles"] is None or not any(g["roles"].values()) else
                                "coordinator " + (", ".join(coord) if isinstance(coord, list) else coord or "none"))
        lines.append(head)
        for space in g["spaces"]:
            lines.append("  " + space)
            for s in [x for x in g["sessions"] if x["space"] == space]:
                lines.append("    " + session_line(s))
    if p["outside"]:
        lines.append("outside groovespaces")
        for space in sorted({s["space"] for s in p["outside"]}):
            lines.append("  " + space)
            for s in [x for x in p["outside"] if x["space"] == space]:
                lines.append("    " + session_line(s))
    if p["kept_going"]:
        lines.append("kept going: " + "; ".join("{} ({}{})".format(
            k["target"], ("heartbeat " + ago(k["heartbeat"])) if k["heartbeat"] is not None else "no heartbeat yet",
            "" if k["found"] else ", no session") for k in p["kept_going"]))
    if p["timed"]:
        lines.append("timed prompts: " + "; ".join("{} {} → {}".format(e.get("id"), when_of(e), e.get("to"))
                                                  for e in p["timed"]))
    return "\n".join(lines) or "no groovespaces or sessions found"


def session_line(s):
    extra = []
    if s["timed"]:
        extra.append("timed " + ", ".join(s["timed"]))
    if s["kept_going"]:
        extra.append("kept going")
    if s["state"] == "idle" and s["idle_for"] and s["idle_for"] > 86400:
        extra.append("last active " + ago(s["idle_for"]))
    if s.get("context"):
        extra.append("{} of {} context".format(compaction.tokens(s["context"]), compaction.window_text(s["window"])))
    role = s["role"] + (" " + s["task"] if s["role"] == "worker" and s["task"] != s["name"].upper() else "")
    return "{:<22} {:<12} {} {}{}".format(s["name"][:22], role, GLYPH.get(s["state"], "○"), s["state"],
                                         " · " + " · ".join(extra) if extra else "")


def suggestions(p, idle_days=2.0):
    """Proposed changes: [{kind, change, reason}]. Nothing is applied."""
    out = []
    groups = [(g, g["sessions"]) for g in p["groovespaces"]] + [(None, p["outside"])]
    for g, sessions in groups:
        for s in sessions:
            where = "{}/{}".format(s["space"], s["name"])
            if s["role"] == "worker" and g is not None and s["task"] and s["task"] not in g["open_tasks"]:
                out.append({"kind": "park", "change": "park {} (/groove:session-park {} in {})".format(
                    where, s["task"], g["name"]), "reason": "its task {} is done".format(s["task"]), "sessions": [where]})
            elif (s["state"] == "idle" and not s["role"] and not s["kept_going"] and not s["timed"]
                  and s["idle_for"] is not None and s["idle_for"] > idle_days * 86400):
                out.append({"kind": "close", "change": "close the tab {}".format(where), "sessions": [where],
                            "reason": "idle, last active {}, with no role, task, keep-alive or timed prompt".format(
                                ago(s["idle_for"]))})
    for g in p["groovespaces"]:
        named = all(x.lower().startswith((g["name"] or "").lower()) for x in g["spaces"])
        if len(g["spaces"]) > 1 and not named:  # spaces all named after the groovespace are focus areas, on purpose
            own = [x for x in g["spaces"] if x.lower() == (g["name"] or "").lower()]
            target = own[0] if own else max(g["spaces"], key=lambda x: sum(s["space"] == x for s in g["sessions"]))
            moving = ["{}/{}".format(s["space"], s["name"]) for s in g["sessions"] if s["space"] != target]
            out.append({"kind": "gather", "change": "gather {}'s sessions into the space {}: move {}".format(
                g["name"], target, ", ".join(moving)), "reason": "its sessions are spread over {} spaces ({})".format(
                    len(g["spaces"]), ", ".join(g["spaces"])), "sessions": moving, "to": target})
        if g["roles"] is not None and g["sessions"]:
            coords = [s for s in g["sessions"] if s["role"] == "coordinator"]
            if not (g["roles"].get("coordinator") or coords):
                candidates = [s for s in g["sessions"] if s["name"].lower() == (g["name"] or "").lower()
                              or s["space"].lower() == (g["name"] or "").lower()]
                pick = [s for s in (candidates or g["sessions"]) if not s["role"]] or candidates or g["sessions"]
                out.append({"kind": "coordinator", "change": "name a coordinator for {}, such as {} (roles.py set {} "
                            "coordinator {})".format(g["name"], pick[0]["name"], g["name"], pick[0]["name"]),
                            "reason": "it has {} session(s) and none is its coordinator".format(len(g["sessions"]))})
            elif len(coords) > 1:
                out.append({"kind": "coordinator", "change": "rename one of {}'s coordinators: {}".format(
                    g["name"], ", ".join("{}/{}".format(s["space"], s["name"]) for s in coords)),
                    "reason": "more than one session answers to its coordinator's name"})
    for e in p["timed"]:
        if re.match(r"^\d{4}-\d{2}-\d{2}$", str(e.get("when") or "")) and WEEKLY.search(e.get("said") or ""):
            day = DAYS[datetime.date.fromisoformat(e["when"]).weekday()]
            out.append({"kind": "weekly", "change": "make {} weekly: timed.py add --days {} --at {} --to {} with the same "
                        "words, then timed.py remove {}".format(e.get("id"), day, e.get("at"), e.get("to"), e.get("id")),
                        "reason": "it's a one-off for {} {}, and its words read as a weekly job".format(day, e["when"])})
    out += compaction.suggestions(p)
    for k in p["kept_going"]:
        if not k["found"]:
            out.append({"kind": "keep-alive", "change": "point keep-alive {} at a session that exists, or drop it "
                        "(watch.py config --no-keep-alive {})".format(k["target"], k["target"]),
                        "reason": "no session answers to {}".format(k["target"])})
    return out


def main():
    ap = argparse.ArgumentParser(description="The setup at a glance, and what could be tidier.")
    ap.add_argument("cmd", choices=("show", "suggest"))
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--idle-days", type=float, default=2.0)
    ap.add_argument("--report", help=argparse.SUPPRESS)
    ap.add_argument("--agents", help=argparse.SUPPRESS)
    ap.add_argument("--claude-dir", default=os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"))
    ap.add_argument("--now", type=float, help=argparse.SUPPRESS)
    a = ap.parse_args()
    report = groovespaces.load_json(groovespaces.read(a.report)) if a.report else \
        groovespaces.collect(live=True, history=False)
    if a.agents:
        agents = groovespaces.herdr_list(groovespaces.load_json(groovespaces.read(a.agents)), "agents")
    else:
        from common import herdr_json
        agents = herdr_json("agent", "list").get("agents", [])
    p = picture(report or {}, agents, a.claude_dir, settings(), a.now or time.time())
    if a.cmd == "show":
        print(json.dumps(p, indent=2) if a.json else show_text(p))
        return
    found = suggestions(p, a.idle_days)
    if a.json:
        print(json.dumps(found, indent=2))
    else:
        print("\n".join("- {} — {}".format(x["change"], x["reason"]) for x in found) or
              "nothing to suggest: the setup looks tidy")


if __name__ == "__main__":
    main()
