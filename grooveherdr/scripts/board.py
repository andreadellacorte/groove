#!/usr/bin/env python3
"""grooveherdr board: every herdr space and the Claude sessions in it, what each is doing, and what needs you.

Spaces are listed in herdr's order, including spaces where no Claude session runs. Each session is named by its
herdr tab label, the name you gave the tab; when the tab still has herdr's default number, by Claude's own title
(and when several sessions share a tab, Claude's title follows in dim). Next to it: one mark and a one-line recap
(Claude's `※ recap:` line, or else the last line of its last reply).

A session is in one of four states, the words grooveherdr and groove use everywhere (`done` is for tasks only):
        ● working   taking a turn now
        ? asking    blocked on a question or a permission, or its unread last reply ends with a question
        ◆ unread    finished a turn you haven't looked at: herdr's own `done`, which clears once you focus the pane
                    (not the turn a grooveherdr /reload-plugins made in a session you'd read: reloadturns.py)
        ○ idle      waiting for your next message, nothing new

Keys:  ↑↓ (or k j) select    enter (or a click)  go to the session    p  peek at its last lines    m  send it a message
       x  close the session  X      close its space      g  go to the grooveherdr      r  refresh    q q  quit
       R  reload the board's code (after an update: it starts again in the same pane, from the plugin's current folder)
       h  groovehub: turn it on in a groovespace where it's off (asks once each; a no is remembered), or, where
          it's on everywhere, pick a groovespace and change its switches (read, post, reply, vote)
The header counts groovehub's drafts waiting and replies to our posts across groovespaces (`hub: 3 drafts · 2
replies`, read from their files; the groovehub view acts on them), and the groovespaces with groove 4.0 where
groovehub is off and nobody said no (`groovehub off in 2 — h`). Below GROOVESPACES, two sections show what's new,
read from the groovespaces' files, never the network:
  DREAMS      the last 7 days' dream entries, newest first: when, its groovespace, the title, its kind, and its next
              step while it's open (or what became of it)
  GROOVEHUB   drafts waiting for you, then the newest replies to ours, what we sent and threads from the last fetch
              (bold: not seen yet). The groovehub view (tab) acts on them.
tab switches between the board and groovehub, its second view (feed.py's sections and keys).
Closing asks first and names everything that will close. herdr closes a space with its last tab, so when a session
is the last thing in its space, the board leaves an empty shell tab there and the space stays. An idle or done
session gets `/exit` first, so it's saved; the board shows and logs (<state dir>/closed-sessions.log) the `claude --resume <id>` that brings it back.
A working session, one asking you something, or one with text typed in its input and not sent yet (the confirmation
shows it), closes only after you type `close`. The grooveherdr's own space, chat and board are never closed. Apart
from closing and `m`, the board never types into anything.
While a prompt or a confirmation is open, the board keeps its pid in <state dir>/board-modal, so `space.py board
--restart` doesn't send its reload key into what you're typing.
The watch ticks on a thread of its own (Ticker), never in the loop that reads keys: curses can block in getch() past
its timeout, for good, while it waits for the rest of a cut-off mouse report (ncurses 6.6 does with an SGR report
missing its final byte), and a prompt or a peek waits for a key. A board stuck like that made no tick for days.
Each tick also makes sure the sentinel runs (sentinel.py), which notices when the ticks stop all the same.

Usage: board.py [--once] [--json] [--report FILE] [--interval SECONDS]
  --once      print the board as plain text and exit (also used when there is no terminal)
  --report    read a saved `groovespaces.py --json` report instead of asking herdr (for tests); no recaps
Without curses (Python on Windows has none unless `pip install windows-curses`), the board refreshes as plain text,
with no keys, and says how to get the full one (#66).
Python 3.9, standard library only.
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import groovespaces  # noqa: E402
from common import herdr_json, herdr_text as herdr  # noqa: E402
import procs  # noqa: E402

GLYPH = {"working": "●", "asking": "?", "unread": "◆", "idle": "○"}
LABEL = {"working": "working", "asking": "asking", "unread": "unread", "idle": "idle"}
LEGEND = "● working  ? asking  ◆ unread  ○ idle"
VIEWS = ("board", "groovehub")  # tab goes from one to the other


def tabs_line(view):
    """The bar on top of both views: which one this is, and that tab switches."""
    return "  ".join("[{}]".format(v) if v == view else " {} ".format(v) for v in VIEWS) + "   · tab switches"
# herdr redraws panes and pins the 8 basic colours to standard xterm values (red becomes #cd0000), whatever the
# terminal's theme. 256-colour indices pass through as they are, so the board uses ones close to Catppuccin.
COLORS_256 = {"asking": 211, "unread": 151, "working": 223, "warn": 216, "idle": 245, "dim": 243}
SELECTED_BG_256 = 237
COLORS_8 = {"asking": 1, "unread": 2, "working": 3, "warn": 3, "idle": -1, "dim": -1}
ORDER = {"asking": 0, "unread": 1, "working": 2, "idle": 3}
COORDINATOR = "grooveherdr"
TASK_ID = re.compile(r"^[A-Za-z]+-\d+(\.\d+)*$")


def pid_path():
    return os.path.join(groovespaces.state_dir(), "board.pid")


def record_pid(running=True):
    """<state dir>/board.pid: {herdr pane id: pid} for each board running in a pane, so space.py can tell a live board
    even when herdr's process list comes back without command lines (Windows) and its screen read fails or is empty
    (#95). Added when the board starts, removed when it ends (a reload keeps the same pid). A pid that's no longer
    running doesn't count, and a board starting drops those: a board whose pane was closed never removed its own
    (#96)."""
    pane = os.environ.get("HERDR_PANE_ID")
    if not pane:
        return
    try:
        import procs
        path = pid_path()
        data = groovespaces.load_json(groovespaces.read(path)) or {}
        if running:
            data = {k: v for k, v in data.items() if k != pane and procs.pid_alive(v)}
            data[pane] = os.getpid()
        elif data.get(pane) == os.getpid():
            data.pop(pane)
        else:
            return
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)
    except Exception:
        pass


def modal_path():
    return os.path.join(groovespaces.state_dir(), "board-modal")


class modal(object):
    """While a prompt or a confirmation is open: <state dir>/board-modal holds this board's pid, so `space.py board
    --restart` waits rather than send `R` into it. Removed on the way out, only if it's still this board's."""

    def __enter__(self):
        try:
            os.makedirs(groovespaces.state_dir(), exist_ok=True)
            with open(modal_path(), "w", encoding="utf-8") as f:
                f.write(str(os.getpid()))
        except Exception:
            pass
        return self

    def __exit__(self, *exc):
        try:
            with open(modal_path(), encoding="utf-8") as f:
                mine = f.read().strip() == str(os.getpid())
            if mine:
                os.remove(modal_path())
        except Exception:
            pass
        return False


def draft_of(pane):
    """Text typed into a session's input and not sent yet ("" when none, or herdr can't say)."""
    try:
        import relay
        return relay.unsent(relay.screen_of(pane))
    except Exception:
        return ""


# ---------------------------------------------------------------- what a session is doing

def asks(text):
    """True when a line ends with a question."""
    return (text or "").rstrip().rstrip("`*\"' ").endswith("?")


def mark(state, recap=""):
    """working / asking / unread / idle, from herdr's state. Unread is herdr's `done`: a turn finished while you were
    elsewhere, and you haven't focused the pane since (herdr's own rule for read). An unread reply that ends with a
    question is asking. Once you've read it, the session is idle: it's waiting for your next message."""
    if state == "blocked":
        return "asking"
    if state == "working":
        return "working"
    if state == "done":
        return "asking" if asks(recap) else "unread"
    return "idle"


TOOL_CALL = re.compile(r"^([A-Z][a-z]+[A-Z][A-Za-z]*(\(|$)|[A-Z][A-Za-z]*\()")  # CronList, Bash(…), Skill(…)


RECAP = re.compile(r"^\s*※\s*recap:\s*(.*)$")


def current_recap(text):
    """The last `※ recap:` line Claude Code printed, when no reply (`⏺`) comes after it; else None. A recap printed
    after an earlier turn can still be on screen above a newer reply, and it's out of date (#178)."""
    for l in reversed([l.rstrip() for l in (text or "").splitlines()]):
        if l.startswith("⏺"):
            return None
        m = RECAP.match(l)
        if m:
            return re.sub(r"\s*\(turn off recaps in /config\)\s*$", "", m.group(1)).strip()
    return None


def recap_of(text):
    """One line on where a session is at, from its pane's last lines: the last `※ recap:` line Claude Code prints in
    an idle session, when no reply comes after it, or else the last line of its last reply (tool calls and their
    output skipped)."""
    recap = current_recap(text)
    if recap is not None:
        return recap
    lines = [l.rstrip() for l in (text or "").splitlines()]
    blocks, block = [], None
    for l in lines:
        m = re.match(r"^⏺\s+(.*)$", l)
        if m:
            body = m.group(1).strip()
            block = None if TOOL_CALL.match(body) else [body]
            if block is not None:
                blocks.append(block)
        elif block is not None and l.startswith("  ") and l.strip() and not l.strip().startswith("⎿"):
            block.append(l.strip())
        elif block is not None and l.strip() and not l.startswith("  "):
            block = None  # a status line, the prompt or a rule ends the reply
    return blocks[-1][-1] if blocks else ""


def peek(pane_id, lines=60):
    code, out = herdr("agent", "read", pane_id, "--source", "recent-unwrapped", "--lines", str(lines))
    return out if code == 0 else "couldn't read {}: {}".format(pane_id, out.strip()[:200])


def screen(pane_id):
    """What the pane shows now. The board reads recaps this way: on Windows, herdr 0.9.5 repaints a pane each time
    its `recent-unwrapped` lines are read, so reading every session once a minute made them all flicker (#96)."""
    code, out = herdr("agent", "read", pane_id, "--source", "visible")
    return out if code == 0 else ""


class Recaps:
    """Recaps read from the panes' screens, kept until the session finishes another turn or changes state, and read
    again on a full refresh until a current `※ recap:` line is found (Claude Code prints it some time after a session
    goes idle; one with a reply after it is an earlier turn's): a session whose recap is in isn't read again until it
    changes (#96). Only the board reads panes:
    groovespaces.py, which the watch and the tab bar run often, doesn't."""

    def __init__(self, read=None):
        self.read = read or screen
        self.cache = {}

    def update(self, report, full=False):
        out = {}
        for a in all_agents(report):
            pane = a.get("pane_id")
            key = (a.get("completion_seq"), a.get("state"))
            hit = self.cache.get(pane)
            if hit and hit[0] == key and (not full or hit[2]):
                out[pane] = hit[1]
                continue
            text = self.read(pane)
            recap = recap_of(text)
            self.cache[pane] = (key, recap, current_recap(text) is not None)
            out[pane] = recap
        return out


def all_agents(report):
    return [a for g in report.get("groovespaces", []) for a in g.get("agents_detail", [])] + report.get("other_agents", [])


# ---------------------------------------------------------------- model

def build_model(report, recaps=None):
    """What the board shows, independent of how it's drawn.

    needs_you:    sessions asking you something, then unread ones
    groovespaces: one line each (version, tasks, today's log) with its flags (behind, uncommitted)
    spaces:       every herdr space in herdr's order, each with its sessions in tab order (none for an empty space)
    order:        what the selection moves through, row by row as drawn (NEEDS YOU sits below GROOVEHUB, right
                  above the spaces): NEEDS YOU, then each space's sessions (a
                  session under NEEDS YOU comes again in its space, so it can be reached from either), or the space
                  itself when it's empty (so `X` can close it)
    """
    recaps = recaps or {}
    gs_of = {a.get("pane_id"): g["name"] for g in report.get("groovespaces", []) for a in g.get("agents_detail", [])}
    agents = all_agents(report)
    per_tab = {}
    for a in agents:
        per_tab[a.get("tab_id")] = per_tab.get(a.get("tab_id"), 0) + 1

    def session(a):
        state, seq, pane = a.get("state") or "unknown", int(a.get("completion_seq") or 0), a.get("pane_id")
        recap = recaps.get(pane) or ""
        title = (a.get("title") or a.get("agent") or "").strip()
        tab = groovespaces.tab_name(a.get("tab"))
        return {"kind": "session", "pane_id": pane, "tab_id": a.get("tab_id"), "workspace_id": a.get("workspace_id"),
                "space": a.get("workspace") or "?", "name": tab or title or pane,
                "detail": " · ".join(x for x in (a.get("role") or "",  # coordinator, loop or desk (#119)
                                                 title if tab and title and per_tab.get(a.get("tab_id"), 0) > 1 else "")
                                     if x),
                "role": a.get("role") or "",
                "tab": tab, "mark": mark(state, recap), "state": state, "seq": seq, "recap": recap,
                "groovespace": gs_of.get(pane), "agent_name": a.get("name") or "", "cwd": a.get("cwd") or ""}

    sessions = [session(a) for a in agents]
    spaces, placed = [], set()
    for w in report.get("spaces") or []:
        tab_order = {t.get("tab_id"): i for i, t in enumerate(w.get("tabs", []))}
        mine = sorted((s for s in sessions if s["workspace_id"] == w.get("workspace_id")),
                      key=lambda s: (tab_order.get(s["tab_id"], 99), s["pane_id"] or ""))
        placed.update(id(s) for s in mine)
        # A named tab with no Claude session in it (a setup wizard a task left running, a server): listed too, so
        # enter can go there. A tab with herdr's default label (its number) is a spare shell, and stays out.
        busy = {s["tab_id"] for s in mine}
        terminals = [{"kind": "tab", "tab_id": t.get("tab_id"), "workspace_id": w.get("workspace_id"),
                      "space": w.get("label") or "?", "name": groovespaces.tab_name(t.get("label"))}
                     for t in w.get("tabs", []) if t.get("tab_id") not in busy and groovespaces.tab_name(t.get("label"))]
        rows = sorted(mine + terminals, key=lambda s: (tab_order.get(s["tab_id"], 99), s.get("pane_id") or ""))
        spaces.append({"kind": "space", "workspace_id": w.get("workspace_id"), "space": w.get("label") or "?",
                       "sessions": mine, "terminals": terminals, "rows": rows, "tabs": w.get("tabs", [])})
    rest = {}
    for s in sessions:  # reports without `spaces` (older ones, tests): group by the space's label
        if id(s) not in placed:
            rest.setdefault(s["space"], []).append(s)
    for label in sorted(rest, key=str.lower):
        mine = sorted(rest[label], key=lambda s: (ORDER[s["mark"]], s["name"]))
        spaces.append({"kind": "space", "workspace_id": rest[label][0]["workspace_id"], "space": label,
                       "sessions": mine, "terminals": [], "rows": mine, "tabs": []})

    needs = sorted((s for s in sessions if s["mark"] in ("asking", "unread")), key=lambda s: (ORDER[s["mark"]], s["name"]))
    groove = []
    for g in report.get("groovespaces", []):
        tasks = ", ".join("{} {}".format(n, st) for st, n in sorted(g.get("tasks", {}).items())) or "no tasks"
        flags = list(g.get("needs_upgrade", []))
        if g.get("uncommitted"):
            flags.append("{} uncommitted".format(g["uncommitted"]))
        for name in g.get("others_in_home") or []:
            flags.append("{} in the grooveherdr's home".format(name))
        groove.append({"name": g["name"], "summary": "groove {} · {} · log today {}".format(
            g.get("groove_version") or "?", tasks, "✓" if g.get("daily_log_today") else "–"), "flags": flags})
    own = report.get("grooveherdr") or {}
    if own.get("behind"):  # grooveherdr itself; listed only when it's behind
        groove.append({"name": "grooveherdr", "summary": "update: tell the grooveherdr, or /grooveherdr:upgrade grooveherdr",
                       "flags": list(own["behind"])})
    order = list(needs)
    for sp in spaces:
        order += sp["rows"] or [sp]
    watch = {"running": "watch on", "stale": "watch off"}.get(groovespaces.watch_state(), "")
    return {"needs_you": needs, "groovespaces": groove, "spaces": spaces, "order": order,
            "counts": {"spaces": len(spaces), "sessions": len(sessions), "needs_you": len(needs)},
            "notes": report.get("notes", []), "watch": watch, "hub": hub_of(report), "recent": recent_of(report)}


def hub_of(report):
    """groovehub across the groovespaces, for the header: {"line": "3 drafts · 2 replies", "off": [rows]}. Read
    from the groovespaces' files (groovetools.py), never the network. Nothing for a report without paths."""
    try:
        import groovetools
        rows = [g for g in report.get("groovespaces", []) if g.get("path")]
        roots = [g["path"] for g in rows if groovetools.groove_root(g["path"])]
        return {"line": groovetools.hub_line(groovetools.total(roots)) if roots else "",
                "off": groovetools.off_spaces(rows) if roots else [],
                "spaces": [{"name": g.get("name") or os.path.basename(g["path"]), "path": g["path"]}
                           for g in rows if groovetools.groove_root(g["path"])]}
    except Exception:
        return {"line": "", "off": [], "spaces": []}


DREAM_ROWS, HUB_ROWS = 5, 6


def recent_of(report):
    """DREAMS and GROOVEHUB: {"dreams": [entries], "hub": [events]}, from the groovespaces' files (groovetools.py)."""
    try:
        import groovetools
        rows = [g for g in report.get("groovespaces", []) if g.get("path")]
        return {"dreams": groovetools.recent_dreams(rows), "hub": groovetools.hub_events(rows)}
    except Exception:
        return {"dreams": [], "hub": []}


def when(stamp, today=None):
    """"14:05" today, "19 Dec" before: from an ISO time (UTC, shown in local time) or a date."""
    today = today or datetime.date.today()
    try:
        if "T" in stamp:
            t = datetime.datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone()
            day, clock = t.date(), t.strftime("%H:%M")
        else:
            day, clock = datetime.date.fromisoformat(stamp[:10]), "today"
    except ValueError:
        return ""
    return clock if day == today else "{} {}".format(day.day, day.strftime("%b"))


def dream_text(e):
    """(when and groovespace, title, detail) of a dream entry's row: the groovespace first, so a narrow pane keeps it."""
    status = (e.get("status") or "open").split()[0]
    tail = [e.get("kind") or ""] + (["next " + e["next"]] if status == "open" and e.get("next") else
                                    [status] if status != "open" else [])
    return "{:<6} {} ·".format(when(e["day"]), e["space"]), e["title"], "".join(" · " + x for x in tail if x)


def hub_text(e):
    """(glyph, title, detail) of a groovehub event's row."""
    if e["kind"] == "draft":
        return "✎", 'draft {} "{}"'.format(e["what"], e["title"]), " · {} · {}".format(
            e["space"], "blocked by the scrub" if e.get("blocked") else "waiting for you")
    if e["kind"] == "reply":
        return "↩", '{} replied to "{}"'.format(e["author"], e["title"]), " · {} · {}".format(e["space"], when(e["when"]))
    if e["kind"] == "sent":
        return "↑", '{} "{}"'.format("posted" if e["what"] == "post" else "replied to", e["title"]), \
            " · {} · {}".format(e["space"], when(e["when"]))
    return "•", '"{}" by {}{}'.format(e["title"], e["author"], ", your agent" if e.get("yours") else ""), \
        " · {}{} · {}".format(e.get("category") or "?", " · ▲{}".format(e["votes"]) if e.get("votes") else "",
                               when(e["when"]))


def recent_sections(model):
    """[(title, note, [(lead, text, detail, strong)], more)] for DREAMS and GROOVEHUB; an empty one is left out."""
    rec = model.get("recent") or {}
    out = []
    dreams, hub = rec.get("dreams") or [], rec.get("hub") or []
    if dreams:
        out.append(("DREAMS", "last 7 days",
                    [dream_text(e) + ((e.get("status") or "open") == "open",) for e in dreams[:DREAM_ROWS]],
                    len(dreams) - DREAM_ROWS))
    if hub:
        out.append(("GROOVEHUB", "tab: the groovehub view acts on these",
                    [hub_text(e) + (bool(e.get("new")),) for e in hub[:HUB_ROWS]], len(hub) - HUB_ROWS))
    return out


def hub_header(model):
    """The header's groovehub part: " · hub: 3 drafts · 2 replies · groovehub off in 2 — h", or ""."""
    hub = model.get("hub") or {}
    parts = []
    if hub.get("line"):
        parts.append("hub: " + hub["line"])
    if hub.get("off"):
        parts.append("groovehub off in {} — h".format(len(hub["off"])))
    return "".join(" · " + p for p in parts)


TERMINAL = "▫ terminal"  # a named tab with no Claude session in it


def session_text(s):
    """The parts of a session's row: mark, name, dim detail and recap; a terminal tab's, its name only."""
    if s.get("kind") == "tab":
        return "{:<10}".format(TERMINAL), s["name"], "", ""
    return ("{} {:<8}".format(GLYPH[s["mark"]], LABEL[s["mark"]]), s["name"],
            " · " + s["detail"] if s["detail"] else "", " — " + s["recap"] if s["recap"] else "")


# ---------------------------------------------------------------- plain text

def render_text(model, width=100):
    c = model["counts"]
    lines = ["grooveherdr board · {} spaces · {} sessions · {} need you{}{}".format(
        c["spaces"], c["sessions"], c["needs_you"], " · " + model["watch"] if model.get("watch") else "",
        hub_header(model)), LEGEND, ""]
    if model["groovespaces"]:
        lines += ["GROOVESPACES"]
        for g in model["groovespaces"]:
            lines.append("  {}  {}".format(g["name"], g["summary"])[:width])
            lines += ["    ⚠ " + f for f in g["flags"]]
    for title, note, items, more in recent_sections(model):
        lines += ["", "{}  {}".format(title, note)]
        lines += ["  {} {}{}".format(lead, text, detail)[:width] for lead, text, detail, _ in items]
        if more > 0:
            lines.append("  +{} more".format(more))
    # NEEDS YOU comes right before the spaces: the selection moves from it into them with nothing in between to skip
    lines += ([""] if lines[-1] else []) + ["NEEDS YOU" if model["needs_you"] else "NEEDS YOU  nothing"]
    for s in model["needs_you"]:
        m, name, detail, recap = session_text(s)
        lines.append("  {} {}{} · {}{}".format(m, name, detail, s["space"], recap)[:width])
    for sp in model["spaces"]:
        lines += ["", sp["space"]]
        if not sp["rows"]:
            lines.append("  (no Claude sessions)")
        for s in sp["rows"]:
            m, name, detail, recap = session_text(s)
            lines.append("  {} {}{}{}".format(m, name, detail, recap)[:width])
    for n in model["notes"]:
        lines += ["", "note: " + n]
    return "\n".join(lines)


# ---------------------------------------------------------------- closing

def protected_spaces():
    """Workspace ids the board never closes: the grooveherdr space (its label from space.py's settings), the space of
    the agent named grooveherdr, and the space the board itself runs in."""
    ids = set()
    try:
        import space
        label = space.load_config().get("label", COORDINATOR)
    except Exception:
        label = COORDINATOR
    for w in herdr_json("workspace", "list").get("workspaces", []):
        if (w.get("label") or "").lower() == label.lower():
            ids.add(w.get("workspace_id"))
    coordinator = herdr_json("agent", "get", COORDINATOR).get("agent") or {}
    if coordinator.get("workspace_id"):
        ids.add(coordinator["workspace_id"])
    if os.environ.get("HERDR_WORKSPACE_ID"):
        ids.add(os.environ["HERDR_WORKSPACE_ID"])
    return ids


def session_id(pane):
    return ((herdr_json("agent", "get", pane).get("agent") or {}).get("agent_session") or {}).get("value") or ""


def last_in_space(s):
    """True when the session's pane is the only pane left in its space (closing it would close the space)."""
    panes = herdr_json("pane", "list", "--workspace", s.get("workspace_id") or "").get("panes", [])
    return bool(panes) and all(p.get("pane_id") == s.get("pane_id") for p in panes)


def session_plan(s, protected):
    """What closing a session means, before asking: {"refuse": why} or {"lines": [...], "word": "close"|None, "id": sid}."""
    if s.get("agent_name") == COORDINATOR or s.get("workspace_id") in protected \
            or s.get("pane_id") == os.environ.get("HERDR_PANE_ID"):
        return {"refuse": "that's the grooveherdr's own space or session; the board doesn't close it"}
    sid = session_id(s["pane_id"])
    lines = ["Close {} in {}?".format(s["name"], s["space"])]
    if sid:
        lines.append("Its Claude session is kept: `claude --resume {}`{}.".format(
            sid, " in {}".format(s["cwd"]) if s.get("cwd") else ""))
    if TASK_ID.match(s.get("tab") or ""):
        lines.append("This is task {}'s tab: closing it here skips /groove:session-park.".format(s["tab"]))
    if last_in_space(s):
        lines.append("It's the last tab in {}: an empty shell tab takes its place, so the space stays.".format(s["space"]))
    word = None
    if s["mark"] in ("working", "asking"):
        lines.append("It's {} right now.".format("working" if s["mark"] == "working" else "asking you something"))
        word = "close"
    typed = draft_of(s["pane_id"])
    if typed:
        lines.append("Its input holds text not sent yet, which closing loses: {!r}".format(typed[:120]))
        word = "close"
    return {"lines": lines, "word": word, "id": sid}


def log_closed(space, name, sid, cwd):
    if not sid:
        return
    try:
        path = os.path.join(groovespaces.state_dir(), "closed-sessions.log")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write("{} · {} · {} · claude --resume {}{}\n".format(time.strftime("%Y-%m-%d %H:%M"), space, name, sid,
                                                                  " · " + cwd if cwd else ""))
    except Exception:
        pass


def exit_session(pane, state, wait=15.0, sleep=time.sleep):
    """`/exit` an idle or done session so Claude saves it, and wait until herdr no longer lists its agent. A working or
    blocked session would take `/exit` as input to its turn or its dialog, so it isn't sent one."""
    if state not in ("idle", "done"):
        return
    herdr("agent", "prompt", pane, "/exit")
    end = time.time() + wait
    while time.time() < end and herdr_json("agent", "get", pane).get("agent"):
        sleep(0.5)


def close_session(s, sid, sleep=time.sleep):
    keep_space = last_in_space(s)  # herdr would close the space with its last tab
    exit_session(s["pane_id"], s["state"], sleep=sleep)
    if keep_space:
        herdr("tab", "create", "--workspace", s["workspace_id"], "--cwd", s.get("cwd") or os.path.expanduser("~"),
              "--no-focus")
    code, out = herdr("pane", "close", s["pane_id"])
    log_closed(s["space"], s["name"], sid, s.get("cwd"))
    if code != 0 and "not found" not in out:
        return "couldn't close {}: {}".format(s["name"], out.strip()[:120])
    return "closed {}{}".format(s["name"], "; resume: claude --resume {}".format(sid) if sid else "")


def space_plan(sp, model, protected):
    """What closing a space means: every tab in it, with its sessions (and their resume ids) or `shell`."""
    if sp.get("workspace_id") in protected:
        return {"refuse": "that's the grooveherdr's own space (or the board's); the board doesn't close it"}
    wid = sp["workspace_id"]
    known = {s["pane_id"]: s for s in model.get("order", []) + model.get("needs_you", []) if s.get("kind") == "session"}
    for other in model.get("spaces", []):
        for s in other["sessions"]:
            known.setdefault(s["pane_id"], s)
    tabs = herdr_json("tab", "list", "--workspace", wid).get("tabs", [])
    panes = herdr_json("pane", "list", "--workspace", wid).get("panes", [])
    lines, sessions, word, drafts = ["Close the space {} and everything in it?".format(sp["space"])], [], None, []
    for t in sorted(tabs, key=lambda t: t.get("number") or 0):
        here = [p for p in panes if p.get("tab_id") == t.get("tab_id")]
        label = t.get("label") or "?"
        parts = []
        for p in here:
            s = known.get(p.get("pane_id"))
            if p.get("agent") and s:
                sid = session_id(p["pane_id"])
                sessions.append((s, sid))
                notes = [LABEL[s["mark"]]] + (["claude --resume " + sid] if sid else [])
                if TASK_ID.match(s.get("tab") or ""):
                    notes.append("skips /groove:session-park")
                parts.append("{} ({})".format(s["name"], ", ".join(notes)))
                if s["mark"] in ("working", "asking"):
                    word = "close"
                typed = draft_of(p["pane_id"])
                if typed:
                    drafts.append("{}: {!r}".format(s["name"], typed[:80]))
                    word = "close"
            else:
                parts.append("shell")
        lines.append("  tab {}: {}".format(label, "; ".join(parts) or "empty"))
    if drafts:
        lines.append("Text not sent yet, which closing loses: " + "; ".join(drafts))
    if word:
        lines.append("Something in it is working, asking you something, or has text not sent yet.")
    return {"lines": lines, "word": word, "sessions": sessions}


def close_space(sp, sessions, sleep=time.sleep):
    for s, sid in sessions:
        exit_session(s["pane_id"], s["state"], sleep=sleep)
        log_closed(sp["space"], s["name"], sid, s.get("cwd"))
    code, out = herdr("workspace", "close", sp["workspace_id"])
    if code != 0:
        return "couldn't close {}: {}".format(sp["space"], out.strip()[:120])
    ids = [sid for _, sid in sessions if sid]
    return "closed {}{}".format(sp["space"], "; sessions kept, see closed-sessions.log" if ids else "")


# ---------------------------------------------------------------- curses UI

def start_tick():
    """The watch, every two minutes, in the background: `watch.py tick` checks without a Claude turn and wakes the
    grooveherdr session only when there's something for it to act on. Its last output goes to tick.log."""
    try:
        os.makedirs(groovespaces.state_dir(), exist_ok=True)
        # the tick gets its own copy of the handle: close ours, or every tick leaves one open
        with open(os.path.join(groovespaces.state_dir(), "tick.log"), "w", encoding="utf-8") as log:
            subprocess.Popen([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "watch.py"),
                              "tick"], stdin=subprocess.DEVNULL, stdout=log, stderr=log, **procs.detached())
    except Exception:
        pass
    try:  # the sentinel notices when these ticks stop (a hung or gone board): the board keeps it running
        import sentinel
        sentinel.ensure()
    except Exception:
        pass


class Ticker(object):
    """`tick` every `every` seconds on a daemon thread, the first at once, whatever the thread reading keys does: a
    blocked getch(), an open prompt, a peek. A tick that fails is the next tick's business. stop() ends it."""

    def __init__(self, tick, every=None):
        self.tick, self.every = tick, groovespaces.WATCH_EVERY if every is None else every
        self.stopped = threading.Event()
        self.thread = threading.Thread(target=self.run, name="grooveherdr-tick", daemon=True)

    def start(self):
        self.thread.start()
        return self

    def run(self):
        while not self.stopped.is_set():
            try:
                self.tick()
            except Exception:
                pass
            self.stopped.wait(self.every)

    def stop(self):
        self.stopped.set()


def ticking(tick):
    """A started Ticker for `tick`, or None without one (a board read from --report)."""
    return Ticker(tick).start() if tick else None


NO_CURSES = ("Plain board, no keys: this Python has no curses. For the full board: {} -m pip install windows-curses, "
             "then restart it (space.py board --restart, or close this pane and run space.py board)")


def run_text(load, interval, tick=None, rounds=None):
    """The board without curses: the plain-text board, redrawn every `interval` seconds, the watch ticking as in the
    full board. Runs until the pane closes (`rounds` stops it sooner, for tests)."""
    full_at, n = 0.0, 0
    ticker = ticking(tick)
    while rounds is None or n < rounds:
        full = time.time() - full_at > 60  # history and recaps once a minute, as the full board does
        if full:
            full_at = time.time()
        try:
            text = render_text(load(full=full))
        except Exception as e:
            text = "board: couldn't read herdr ({})".format(e)
        sys.stdout.write("\x1b[2J\x1b[H" + text + "\n\n" + NO_CURSES.format(sys.executable) + "\n")
        sys.stdout.flush()
        n += 1
        if rounds is None or n < rounds:
            time.sleep(interval)
    if ticker:
        ticker.stop()


PDCURSES_WHEEL = 0x02000000  # PDCurses' MOUSE_WHEEL_SCROLL, which windows-curses doesn't name


def wheel(curses):
    """The mouse wheel's (up, down) bits in this curses module's events. The newer ncurses mouse interface (version 2)
    names the down button BUTTON5_PRESSED, and so does windows-curses. The older one (macOS's own Python) has no button
    5: its wheel-down comes as REPORT_MOUSE_POSITION, which means nothing else here, since the board asks only for
    button events (xterm's mode 1000, no motion). The board's guess for it, 0x200000, is button 4's double click there:
    the wheel only went up (#186)."""
    up = getattr(curses, "BUTTON4_PRESSED", 0)
    down = getattr(curses, "BUTTON5_PRESSED", None)
    return up, getattr(curses, "REPORT_MOUSE_POSITION", 0) if down is None else down


def mouse_mask(curses, windows=os.name == "nt"):
    """The mouse events the board asks for: a left press, and the wheel (buttons 4 and 5). PDCurses, the curses on
    Windows, says which way the wheel turned only when its own wheel bit is asked for too: without it every turn came
    as an event with no button, and did nothing (#96). In ncurses that bit means something else, so only there."""
    up, down = wheel(curses)
    mask = getattr(curses, "BUTTON1_PRESSED", 0) | up | down
    return mask | PDCURSES_WHEEL if windows else mask


def mouse(event, hits, sel, curses):
    """What a mouse event does on the board: (selection, whether to go there). A left press on a row selects it and
    goes there, as enter does; the wheel moves the selection; anything else does nothing. `event` is
    curses.getmouse()'s (id, x, y, z, bstate); `hits` is draw()'s map of screen lines to selections."""
    _, _, y, _, state = event
    press = getattr(curses, "BUTTON1_PRESSED", 0) | getattr(curses, "BUTTON1_CLICKED", 0)
    up, down = wheel(curses)
    if state & up:
        return sel - 1, False
    if state & down:
        return sel + 1, False
    if state & press and y in hits:
        return hits[y], True
    return sel, False


WHEEL_TURN = 0.25  # seconds: on ncurses' older mouse interface, a wheel step against the last one counts after them


def wheel_turn(sel, moved, last, now, curses):
    """The selection after the wheel moved it from `sel` to `moved` (mouse()), and the wheel's last (step, time) after
    that. A trackpad's scroll up drifts sideways too, and herdr passes that on as the wheel's sideways buttons, 6 and
    7. ncurses' older mouse interface (macOS's own Python) reports every button above 4 as REPORT_MOUSE_POSITION, which
    is the board's wheel-down there (wheel()): mid-scroll the selection stepped down a row and back, and at the top of
    the list it flickered between the first two rows. There, a step against the last one within WHEEL_TURN is that
    drift, and is dropped; a real turn comes after a pause. `last` is the last step taken, not the last one read, or the
    up after a dropped down would be dropped too. Where button 5 is named, the sideways buttons aren't the wheel's down,
    and every step counts."""
    step = moved - sel
    if not step:
        return sel, last
    older = getattr(curses, "BUTTON5_PRESSED", None) is None
    if older and last and step != last[0] and now - last[1] < WHEEL_TURN:
        return sel, last
    return moved, (step, now)


QUIT_AGAIN = 3.0  # seconds: q quits the board only when pressed again within them (#190)
QUIT_ASK = "q again to quit: the sidebar and the watch stop with the board"


def quit_step(key, armed_at, now):
    """What a key does to quitting: (quit, armed_at). The board runs all the time, and the sidebar and the watch run in
    it, so one stray key mustn't end it (#190): the first q arms, a second within QUIT_AGAIN quits, any other key
    disarms."""
    if key != ord("q"):
        return False, 0.0
    if armed_at and now - armed_at < QUIT_AGAIN:
        return True, 0.0
    return False, now


def drop_alt(scr, timeout=250):
    """After an Esc. Esc isn't a board key: it quit the board, and is easy to press by accident (#190). An Alt or
    Option key sends Esc and then its key at once: read that key too and drop it, so Alt+R doesn't reload the board."""
    scr.timeout(0)
    try:
        scr.getch()
    finally:
        scr.timeout(timeout)


def run_ui(load, interval, tick=None):
    import curses

    def main(scr):
        curses.curs_set(0)
        curses.use_default_colors()
        colors, selected = {}, {}
        if curses.has_colors():
            rich = curses.COLORS >= 256
            table = COLORS_256 if rich else COLORS_8
            sel_bg = SELECTED_BG_256 if rich else -1
            n = 1
            for key in list(table) + ["text"]:
                fg = table.get(key, -1)
                curses.init_pair(n, fg, -1)
                colors[key] = curses.color_pair(n)
                curses.init_pair(n + 1, fg, sel_bg)
                selected[key] = curses.color_pair(n + 1) | (0 if rich else curses.A_BOLD)
                n += 2
        colors["_selected"] = selected
        scr.timeout(250)
        # a click goes to a session (herdr passes mouse events to a pane app that asks for them, ui.mouse_capture);
        # presses, not clicks, so a click acts at once rather than after curses' wait for a double click
        try:
            curses.mousemask(mouse_mask(curses))
            curses.mouseinterval(0)
        except Exception:
            pass
        hits = {}
        model, loaded, sel, message = load(full=True), time.time(), 0, ""
        full_at = time.time()
        # groovehub, the second view: feed.py's model, keys and drawing, from the groovespaces the board already has
        import feed
        feed.modal = modal  # its prompts hold the board's own modal record, so a reload waits for them too
        view, hub, hub_sel, hub_at = "board", None, 0, 0.0

        def load_hub():
            return feed.build_model((model.get("hub") or {}).get("spaces") or [])

        def reload(full):
            # keep the selection on the same row after a reload: the same session or space, under NEEDS YOU or in
            # its space as before, although rows above it may have come or gone
            nonlocal model, loaded, sel
            old = model["order"]
            was = old[sel] if old and sel < len(old) else None
            in_needs = was is not None and any(x is was for x in model["needs_you"]) and \
                sel < len(model["needs_you"])
            model, loaded = load(full=full), time.time()
            if was is not None:
                key = lambda x: (x.get("kind"), x.get("pane_id") or x.get("tab_id") or x.get("workspace_id"))  # noqa: E731
                hits = [i for i, x in enumerate(model["order"]) if key(x) == key(was)]
                needs_n = len(model["needs_you"])
                pick = [i for i in hits if (i < needs_n) == in_needs] or hits
                if pick:
                    sel = pick[0]

        quit_at, wheel_last = 0.0, None
        while True:
            if time.time() - loaded > interval:
                full = time.time() - full_at > 60
                reload(full)
                if full:
                    full_at = time.time()
            if quit_at and time.time() - quit_at >= QUIT_AGAIN:
                quit_at, message = 0.0, ""  # the second q didn't come: the board stays, and stops asking
            order = model["order"]
            sel = max(0, min(sel, len(order) - 1)) if order else 0
            if view == "groovehub":
                if hub is None or loaded > hub_at:  # again whenever the board's own model is
                    hub, hub_at = load_hub(), time.time()
                hub_sel = max(0, min(hub_sel, len(hub["order"]) - 1)) if hub["order"] else 0
                feed.draw(scr, curses, hub, hub_sel, message, tabs=tabs_line("groovehub"))
                hits = {}
            else:
                hits = draw(scr, curses, model, sel, colors, message) or {}
            key = scr.getch()
            if key == -1:
                continue
            if key == 27:
                drop_alt(scr)
                continue
            message = ""
            if key in (9, getattr(curses, "KEY_BTAB", -2)):
                view = VIEWS[(VIEWS.index(view) + 1) % len(VIEWS)]
                if view == "groovehub":
                    hub, hub_at = load_hub(), time.time()
                continue
            if view == "groovehub":
                if key == getattr(curses, "KEY_MOUSE", None):
                    try:
                        curses.getmouse()
                    except curses.error:
                        pass
                    continue
                leave, quit_at = quit_step(key, quit_at, time.time())
                if leave:
                    return None
                if quit_at:
                    message = QUIT_ASK
                    continue
                if key == ord("R"):
                    return "reload"
                if key in (curses.KEY_DOWN, ord("j")):
                    hub_sel += 1
                elif key in (curses.KEY_UP, ord("k")):
                    hub_sel -= 1
                else:
                    hub_sel, message, changed = feed.handle(scr, curses, hub, hub_sel, key)
                    if changed:
                        hub, hub_at = load_hub(), time.time()
                continue
            clicked = False
            if key == getattr(curses, "KEY_MOUSE", None):
                try:
                    moved, clicked = mouse(curses.getmouse(), hits, sel, curses)
                except curses.error:
                    continue
                if clicked:
                    sel = moved
                else:
                    sel, wheel_last = wheel_turn(sel, moved, wheel_last, time.time(), curses)
                sel = max(0, min(sel, len(order) - 1)) if order else 0
                if not clicked:
                    continue
            item = order[sel] if order else None
            is_session = bool(item) and item.get("kind") == "session"
            if clicked and not is_session:
                continue  # an empty space's row: selected, nothing to go to
            leave, quit_at = quit_step(key, quit_at, time.time())
            if leave:
                return None
            if quit_at:
                message = QUIT_ASK
                continue
            if key == ord("R"):
                return "reload"
            if key in (curses.KEY_DOWN, ord("j")):
                sel += 1
            elif key in (curses.KEY_UP, ord("k")):
                sel -= 1
            elif key == ord("r"):
                reload(True)
            elif key == ord("g"):
                code, out = herdr("agent", "focus", COORDINATOR)
                message = "went to the grooveherdr" if code == 0 else "no agent named grooveherdr"
            elif key == ord("h"):
                hub = model.get("hub") or {}
                import feed
                if hub.get("off"):
                    message = "; ".join(feed.offer(scr, curses, sp, guard=modal) for sp in hub["off"])
                else:
                    message = feed.pick_switches(scr, curses, hub.get("spaces") or [], guard=modal)
                model, loaded = load(full=False), time.time()
            elif item and item.get("kind") == "tab" and (clicked or key in (curses.KEY_ENTER, 10, 13)):
                code, out = herdr("tab", "focus", item["tab_id"])
                message = "went to {}".format(item["name"]) if code == 0 else out[:120]
            elif item and item.get("kind") == "tab" and key in (ord("p"), ord("m"), ord("x")):
                message = "{} runs no Claude session: enter goes there".format(item["name"])
            elif is_session and (clicked or key in (curses.KEY_ENTER, 10, 13)):
                code, out = herdr("agent", "focus", item["pane_id"])
                message = "went to {}".format(item["name"]) if code == 0 else out[:120]
                if code == 0:
                    reload(False)  # focusing the pane is what makes an unread session read, in herdr
            elif is_session and key == ord("p"):
                show(scr, curses, "peek: {} · {}".format(item["space"], item["name"]), peek(item["pane_id"]))
            elif is_session and key == ord("m"):
                text = ask(scr, curses, "message to {}: ".format(item["name"]))
                if text:
                    code, out = herdr("agent", "prompt", item["pane_id"], text)
                    message = "sent" if code == 0 else "not sent: " + out.strip()[:120]
            elif is_session and key == ord("x"):
                plan = session_plan(item, protected_spaces())
                if "refuse" in plan:
                    message = plan["refuse"]
                elif confirm(scr, curses, "close session", plan["lines"], plan["word"]):
                    message = close_session(item, plan["id"])
                    model, loaded = load(full=False), time.time()
                else:
                    message = "nothing closed"
            elif item and key == ord("X"):
                sp = item if item.get("kind") == "space" else next(
                    (x for x in model["spaces"] if x["workspace_id"] == item.get("workspace_id")), None)
                plan = space_plan(sp, model, protected_spaces()) if sp else {"refuse": "no space selected"}
                if "refuse" in plan:
                    message = plan["refuse"]
                elif confirm(scr, curses, "close space", plan["lines"], plan["word"]):
                    message = close_space(sp, plan["sessions"])
                    model, loaded = load(full=False), time.time()
                else:
                    message = "nothing closed"

    ticker = ticking(tick)
    try:
        return curses.wrapper(main)
    finally:
        if ticker:
            ticker.stop()


def reload_in_place():
    """Replace this process with the board started through the runner, which finds the plugin's current folder: the
    new code after an update, in the same pane. (Quitting instead would close the pane: herdr closes a pane when its
    command ends.)"""
    if procs.WINDOWS:
        # Windows has no exec that keeps the process: os.execv starts a new one and this one ends, which closes the
        # pane. Under a run.py that starts the board again, end with its reload code (#91). Under an older run.py,
        # or none, run the new board as a child and end with it.
        try:
            import runner
            path = runner.ensure_runner()  # the run.py the next start, and the reload after it, go through
            if os.environ.get("GROOVEHERDR_RELOAD") == str(runner.RELOAD):
                sys.exit(runner.RELOAD)
            argv = runner.runner_argv(path) + ["board.py"] + sys.argv[1:]
        except Exception:
            argv = [sys.executable, os.path.abspath(__file__)] + sys.argv[1:]
        sys.exit(subprocess.call(argv))
    try:
        import runner
        path = runner.ensure_runner()
        os.execv(path, [path, "board.py"] + sys.argv[1:])
    except Exception:
        os.execv(sys.executable, [sys.executable, os.path.abspath(__file__)] + sys.argv[1:])


def draw(scr, curses, model, sel, colors, message):
    scr.erase()
    h, w = scr.getmaxyx()
    dim = colors.get("dim", curses.A_DIM)
    rows = []  # ([(text, attr), ...], item-or-None)

    def session_row(s, indent):
        m, name, detail, recap = session_text(s)
        if s.get("kind") == "tab":
            return ([(indent + m + " ", dim), (name, 0)], s)
        return ([(indent + m + " ", colors.get(s["mark"], 0)), (name, curses.A_BOLD), (detail, dim), (recap, dim)], s)

    c = model["counts"]
    header = "grooveherdr board · {} spaces · {} sessions · {} need you · {}{}".format(
        c["spaces"], c["sessions"], c["needs_you"], time.strftime("%H:%M:%S"),
        " · " + model["watch"] if model.get("watch") else "")
    hub = hub_header(model)
    if not hub or len(header + hub) < w:
        rows.append(([(header + hub, curses.A_BOLD)], None))
    else:  # a narrow board pane (beside the chat) cut the groovehub part, `— h` included, off its header (#96)
        rows.append(([(header, curses.A_BOLD)], None))
        rows.append(([(hub[len(" · "):], curses.A_BOLD)], None))
    rows.insert(0, ([(tabs_line("board"), curses.A_BOLD)], None))
    rows.append(([(LEGEND, dim)], None))
    rows.append(([("", 0)], None))
    if model["groovespaces"]:
        rows.append(([("GROOVESPACES", curses.A_BOLD)], None))
        for g in model["groovespaces"]:
            rows.append(([("  " + g["name"] + "  ", curses.A_BOLD), (g["summary"], dim)], None))
            for f in g["flags"]:
                rows.append(([("    ⚠ " + f, colors.get("warn", 0))], None))
    for title, note, items, more in recent_sections(model):
        rows.append(([("", 0)], None))
        rows.append(([(title, curses.A_BOLD), ("  " + note, dim)], None))
        for lead, text, detail, strong in items:
            rows.append(([("  " + lead + " ", dim), (text, curses.A_BOLD if strong else 0), (detail, dim)], None))
        if more > 0:
            rows.append(([("  +{} more".format(more), dim)], None))
    # NEEDS YOU right before the spaces, so moving up out of them lands on it with nothing skipped in between
    if rows[-1][0][0][0]:
        rows.append(([("", 0)], None))
    rows.append(([("NEEDS YOU" + ("" if model["needs_you"] else "  nothing"), curses.A_BOLD)], None))
    for s in model["needs_you"]:
        segs, _ = session_row(s, "  ")
        rows.append((segs[:3] + [(" · " + s["space"], dim), segs[3]], s))
    for sp in model["spaces"]:
        rows.append(([("", 0)], None))
        if not sp["rows"]:
            rows.append(([(sp["space"], curses.A_BOLD), ("  (no Claude sessions)", dim)], sp))
            continue
        rows.append(([(sp["space"], curses.A_BOLD)], None))
        for s in sp["rows"]:  # all of them, also those under NEEDS YOU: a space shows everything in it
            rows.append(session_row(s, "  "))
    # rows with an item are selectable, in the same sequence as model["order"]: the selection is the sel-th of them
    # (a session under NEEDS YOU and in its space is two rows, and only the selected one is highlighted)
    slots = [i for i, r in enumerate(rows) if r[1] is not None]
    slot_of = {row: n for n, row in enumerate(slots)}
    sel_row = slots[sel] if 0 <= sel < len(slots) else 0
    top = max(0, sel_row - (h - 4) // 2)
    if sel == 0 and sel_row < h - 4:
        top = 0  # the first selectable row: show everything above it too (groovespaces, dreams, groovehub)
    selected = colors.get("_selected", {})
    hits = {}  # screen line -> the selection that line shows, for a mouse click
    for y, (segs, item) in enumerate(rows[top:top + h - 3]):
        if item is not None:
            hits[y] = slot_of[top + y]
        x = 0
        chosen = top + y == sel_row and item is not None
        for i, (text, attr) in enumerate(segs):
            if not text or x >= w - 1:
                continue
            if chosen:
                # a quiet bar with a marker, not reverse video: on herdr, reversed basic red is a solid #cd0000 block
                attr = selected.get(item.get("mark", "idle"), curses.A_BOLD) | curses.A_BOLD
                if i == 0:
                    text = "›" + text[1:] if text.startswith(" ") else "› " + text  # an empty space's row too
            try:
                scr.addnstr(y, x, text, w - 1 - x, attr)
            except curses.error:
                pass
            x += len(text)
        if chosen and x < w - 1:
            try:
                scr.addnstr(y, x, " " * (w - 1 - x), w - 1 - x, selected.get(item.get("mark", "idle"), curses.A_BOLD))
            except curses.error:
                pass
    footer = message or ("tab groovehub · ↑↓ select · enter or click go · p peek · m message · x close session · "
                         "X close space · g grooveherdr · " +
                         ("h switches · " if (model.get("hub") or {}).get("spaces") else "") + "r refresh · q q quit")
    try:
        scr.addnstr(h - 1, 0, footer, w - 1, curses.A_DIM)
    except curses.error:
        pass
    scr.refresh()
    return hits


def show(scr, curses, title, text):
    with modal():
        _show(scr, curses, title, text)


def _show(scr, curses, title, text):
    h, w = scr.getmaxyx()
    win = curses.newwin(h - 2, w - 4, 1, 2)
    win.box()
    win.addnstr(0, 2, " {} ".format(title), w - 10, curses.A_BOLD)
    body = text.splitlines()[-(h - 6):]
    for y, line in enumerate(body, 1):
        try:
            win.addnstr(y, 1, line, w - 7)
        except curses.error:
            pass
    win.addnstr(h - 3, 2, " any key to close ", w - 10, curses.A_DIM)
    win.refresh()
    scr.timeout(-1)
    scr.getch()
    scr.timeout(250)


def confirm(scr, curses, title, lines, word=None):
    """Show what will close and ask. Without `word`, `y` goes ahead; with it, the user has to type the word."""
    with modal():
        return _confirm(scr, curses, title, lines, word)


def _confirm(scr, curses, title, lines, word=None):
    h, w = scr.getmaxyx()
    height = min(h - 2, len(lines) + 5)
    win = curses.newwin(height, w - 4, max(1, (h - height) // 2), 2)
    win.box()
    win.addnstr(0, 2, " {} ".format(title), w - 10, curses.A_BOLD)
    for y, line in enumerate(lines[:height - 4], 1):
        try:
            win.addnstr(y, 2, line, w - 9)
        except curses.error:
            pass
    prompt = "type {} to go ahead, anything else cancels: ".format(word) if word else "y to go ahead, any other key cancels"
    win.addnstr(height - 2, 2, prompt, w - 9, curses.A_BOLD)
    win.refresh()
    scr.timeout(-1)
    try:
        if word:
            curses.echo()
            curses.curs_set(1)
            typed = win.getstr(height - 2, min(2 + len(prompt), w - 10), 20).decode("utf-8", "replace").strip()
            curses.noecho()
            curses.curs_set(0)
            return typed == word
        return win.getch() in (ord("y"), ord("Y"))
    finally:
        scr.timeout(250)


def ask(scr, curses, prompt):
    with modal():
        return _ask(scr, curses, prompt)


def _ask(scr, curses, prompt):
    h, w = scr.getmaxyx()
    scr.move(h - 1, 0)
    scr.clrtoeol()
    scr.addnstr(h - 1, 0, prompt, w - 1, curses.A_BOLD)
    curses.echo()
    curses.curs_set(1)
    scr.timeout(-1)
    try:
        text = scr.getstr(h - 1, min(len(prompt), w - 2), 400).decode("utf-8", "replace").strip()
    except Exception:
        text = ""
    curses.noecho()
    curses.curs_set(0)
    scr.timeout(250)
    return text


def main():
    ap = argparse.ArgumentParser(description="grooveherdr board")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--report")
    ap.add_argument("--interval", type=float, default=3.0)
    ap.add_argument("--json", action="store_true", help="with --once: print the model as JSON")
    a = ap.parse_args()
    recaps = Recaps()

    def load(full=True):
        if a.report:
            report = json.loads(open(a.report, encoding="utf-8").read())
            return build_model(report, {x.get("pane_id"): x.get("recap", "") for x in all_agents(report)})
        report = groovespaces.collect(history=full)
        return build_model(report, recaps.update(report, full))

    if not a.report:  # grooveherdr's sidebar, when it's on: published after each reload (sidebar.py)
        import sidebar
        load = sidebar.publishing(load)
    if a.once or not sys.stdout.isatty():
        model = load(full=True)
        print(json.dumps(model, indent=2, default=str) if a.json else render_text(model))
        return
    record_pid(True)
    reloading = False
    try:
        try:
            import curses  # noqa: F401
        except ImportError:
            run_text(load, a.interval, tick=None if a.report else start_tick)
            return
        reloading = run_ui(load, a.interval, tick=None if a.report else start_tick) == "reload"
    finally:
        if not reloading:
            record_pid(False)
    if reloading:
        reload_in_place()  # the same pid goes on running the board, so its record stays


if __name__ == "__main__":
    main()
