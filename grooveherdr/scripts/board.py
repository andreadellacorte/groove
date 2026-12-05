#!/usr/bin/env python3
"""grooveherdr board: every groovespace, its herdr spaces and agents, and what needs you, live in a terminal.

Read-only: it never types into an agent except when you press `m` and write a message.

An agent that finished a turn since you last looked at it (went to it or peeked) is marked `finished` and listed
under NEEDS YOU, even when herdr shows it `idle`: herdr shows `done` only for panes that aren't focused. What you've
seen is kept in <state dir>/board-seen.json, so the marks survive a restart of the board.

Keys:  ↑↓ (or k j) select an agent    enter  go to it (herdr agent focus)    p  peek at its last lines
       m  send it a message           g      go to the grooveherdr chat       r  refresh now    q  quit

Usage: board.py [--once] [--report FILE] [--interval SECONDS]
  --once      print the board as plain text and exit (also used when there is no terminal)
  --report    read a saved `groovespaces.py --json` report instead of asking herdr (for tests)
Python 3.9, standard library only.
"""
import argparse
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import groovespaces  # noqa: E402

GLYPH = {"blocked": "?", "done": "✓", "finished": "✓", "working": "●", "idle": "○", "unknown": "·"}
# herdr redraws panes and pins the 8 basic colours to standard xterm values (red becomes #cd0000), whatever the
# terminal's theme. 256-colour indices pass through as they are, so the board uses ones close to Catppuccin.
COLORS_256 = {"blocked": 211, "done": 151, "finished": 151, "working": 223, "warn": 216, "idle": 245, "unknown": 245,
              "dim": 243}
SELECTED_BG_256 = 237
COLORS_8 = {"blocked": 1, "done": 2, "finished": 2, "working": 3, "warn": 3, "idle": -1, "unknown": -1, "dim": -1}
ORDER = {"blocked": 0, "done": 1, "finished": 1, "working": 2, "idle": 3, "unknown": 4}
COORDINATOR = "grooveherdr"


# ---------------------------------------------------------------- model

class Seen:
    """The completion_seq of each agent when you last looked at it, saved in the state folder. An agent seen for
    the first time, or whose number went down (herdr restarted), starts from its current number."""

    def __init__(self, path=None, persist=True):
        self.path = path or os.path.join(groovespaces.state_dir(), "board-seen.json")
        self.persist = persist
        try:
            with open(self.path) as f:
                self.seqs = json.load(f) if persist else {}
        except Exception:
            self.seqs = {}

    def update(self, report):
        changed = False
        for a in all_agents(report):
            pane, seq = a.get("pane_id"), int(a.get("completion_seq") or 0)
            if pane and (pane not in self.seqs or seq < self.seqs[pane]):
                self.seqs[pane], changed = seq, True
        if changed:
            self.save()
        return self.seqs

    def look(self, agent):
        if agent.get("pane_id"):
            self.seqs[agent["pane_id"]] = agent.get("seq", 0)
            self.save()

    def save(self):
        if not self.persist:
            return
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(self.path, "w") as f:
                json.dump(self.seqs, f)
        except Exception:
            pass


def all_agents(report):
    return [a for g in report.get("groovespaces", []) for a in g.get("agents_detail", [])] + report.get("other_agents", [])


def build_model(report, seen=None):
    """What the board shows, independent of how it's drawn.

    needs_you: blocked agents, then done and finished ones (a turn finished since you last looked; `seen` maps
               pane → completion_seq when you last looked), across every groovespace
    sections:  one per groovespace (plus "outside groovespaces"), each with its spaces and their agents
    order:     every agent once, in the order the selection moves through them
    """
    sections, order, needs = [], [], []

    def agent(a, gs):
        seq, state = int(a.get("completion_seq") or 0), a.get("state") or "unknown"
        if (seen is not None and state == "idle" and a.get("name") != COORDINATOR
                and seq > seen.get(a.get("pane_id"), seq)):
            state = "finished"  # herdr says idle (its pane is focused), but it finished a turn you haven't seen
        return {"pane_id": a.get("pane_id"), "space": a.get("workspace") or "?", "state": state, "seq": seq,
                "title": (a.get("title") or a.get("agent") or "").strip(), "groovespace": gs}

    for g in report.get("groovespaces", []):
        agents = [agent(a, g["name"]) for a in g.get("agents_detail", [])]
        tasks = ", ".join("{} {}".format(n, s) for s, n in sorted(g.get("tasks", {}).items())) or "no tasks"
        flags = list(g.get("needs_upgrade", []))
        if g.get("uncommitted"):
            flags.append("{} uncommitted".format(g["uncommitted"]))
        sections.append({"name": g["name"], "summary": "groove {} · {} · log today {}".format(
            g.get("groove_version") or "?", tasks, "✓" if g.get("daily_log_today") else "–"),
            "flags": flags, "spaces": group(agents)})
    other = [agent(a, None) for a in report.get("other_agents", [])]
    if other:
        sections.append({"name": "outside groovespaces", "summary": "", "flags": [], "spaces": group(other)})
    for sec in sections:
        for sp in sec["spaces"]:
            for a in sp["agents"]:
                if a["state"] in ("blocked", "done", "finished"):
                    needs.append(a)
    needs.sort(key=lambda a: ORDER.get(a["state"], 9))
    order = list(needs) + [a for sec in sections for sp in sec["spaces"] for a in sp["agents"] if a not in needs]
    watch = {"running": "watch on", "stale": "watch off"}.get(groovespaces.watch_state(), "")
    return {"needs_you": needs, "sections": sections, "order": order,
            "counts": {"groovespaces": len(report.get("groovespaces", [])), "agents": len(order), "needs_you": len(needs)},
            "notes": report.get("notes", []), "watch": watch}


def group(agents):
    spaces = {}
    for a in agents:
        spaces.setdefault(a["space"], []).append(a)
    return [{"space": name, "agents": sorted(items, key=lambda a: (ORDER.get(a["state"], 9), a["title"]))}
            for name, items in sorted(spaces.items(), key=lambda kv: kv[0].lower())]


# ---------------------------------------------------------------- plain text

def render_text(model, width=100):
    c = model["counts"]
    lines = ["grooveherdr board · {} groovespaces · {} agents · {} need you{}".format(
        c["groovespaces"], c["agents"], c["needs_you"], " · " + model["watch"] if model.get("watch") else ""), ""]
    lines.append("NEEDS YOU" if model["needs_you"] else "NEEDS YOU  nothing")
    for a in model["needs_you"]:
        lines.append("  {} {:<8} {} · {} · {}".format(GLYPH[a["state"]], a["state"], a["groovespace"] or "–",
                                                    a["space"], a["title"])[:width])
    for sec in model["sections"]:
        lines.append("")
        lines.append("{}  {}".format(sec["name"], sec["summary"]).rstrip()[:width])
        for f in sec["flags"]:
            lines.append("  ⚠ " + f)
        for sp in sec["spaces"]:
            glyphs = " ".join(GLYPH.get(a["state"], "·") for a in sp["agents"])
            lines.append("  {:<22} {}".format(sp["space"][:22], glyphs)[:width])
    for n in model["notes"]:
        lines.append("")
        lines.append("note: " + n)
    return "\n".join(lines)


# ---------------------------------------------------------------- herdr actions

def herdr(*args, timeout=15):
    try:
        p = subprocess.run(["herdr"] + list(args), capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout or p.stderr
    except Exception as e:
        return 1, str(e)


def peek(pane_id, lines=60):
    code, out = herdr("agent", "read", pane_id, "--source", "recent-unwrapped", "--lines", str(lines))
    return out if code == 0 else "couldn't read {}: {}".format(pane_id, out.strip()[:200])


# ---------------------------------------------------------------- curses UI

def run_ui(load, interval, look=lambda agent: None):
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
        model, loaded, sel, message = load(full=True), time.time(), 0, ""
        full_at = time.time()
        while True:
            if time.time() - loaded > interval:
                full = time.time() - full_at > 60
                model, loaded = load(full=full), time.time()
                if full:
                    full_at = time.time()
            order = model["order"]
            sel = max(0, min(sel, len(order) - 1)) if order else 0
            draw(scr, curses, model, sel, colors, message)
            key = scr.getch()
            if key == -1:
                continue
            message = ""
            if key in (ord("q"), 27):
                return
            if key in (curses.KEY_DOWN, ord("j")):
                sel += 1
            elif key in (curses.KEY_UP, ord("k")):
                sel -= 1
            elif key == ord("r"):
                model, loaded = load(full=True), time.time()
            elif key == ord("g"):
                code, out = herdr("agent", "focus", COORDINATOR)
                message = "went to the grooveherdr" if code == 0 else "no agent named grooveherdr"
            elif order and key in (curses.KEY_ENTER, 10, 13):
                code, out = herdr("agent", "focus", order[sel]["pane_id"])
                message = "went to {}".format(order[sel]["title"] or order[sel]["pane_id"]) if code == 0 else out[:120]
                if code == 0:
                    look(order[sel])
                    model, loaded = load(full=False), time.time()
            elif order and key == ord("p"):
                show(scr, curses, "peek: {} · {}".format(order[sel]["space"], order[sel]["title"]),
                     peek(order[sel]["pane_id"]))
                look(order[sel])
                model, loaded = load(full=False), time.time()
            elif order and key == ord("m"):
                text = ask(scr, curses, "message to {}: ".format(order[sel]["title"] or order[sel]["pane_id"]))
                if text:
                    code, out = herdr("agent", "prompt", order[sel]["pane_id"], text)
                    message = "sent" if code == 0 else "not sent: " + out.strip()[:120]

    curses.wrapper(main)


def draw(scr, curses, model, sel, colors, message):
    scr.erase()
    h, w = scr.getmaxyx()
    rows = []  # (text, attr, agent-or-None)
    c = model["counts"]
    rows.append(("grooveherdr board · {} groovespaces · {} agents · {} need you · {}{}".format(
        c["groovespaces"], c["agents"], c["needs_you"], time.strftime("%H:%M:%S"),
        " · " + model["watch"] if model.get("watch") else ""), curses.A_BOLD, None))
    rows.append(("", 0, None))
    rows.append(("NEEDS YOU" + ("" if model["needs_you"] else "  nothing"), curses.A_BOLD, None))
    for a in model["needs_you"]:
        rows.append(("  {} {} · {} · {}".format(GLYPH[a["state"]], a["groovespace"] or "–", a["space"], a["title"]),
                     colors.get(a["state"], 0), a))
    for sec in model["sections"]:
        rows.append(("", 0, None))
        rows.append(("{}  {}".format(sec["name"], sec["summary"]).rstrip(), curses.A_BOLD, None))
        for f in sec["flags"]:
            rows.append(("  ⚠ " + f, colors.get("warn", 0), None))
        for sp in sec["spaces"]:
            rows.append(("  " + sp["space"], colors.get("dim", curses.A_DIM), None))
            for a in sp["agents"]:
                if a in model["needs_you"]:
                    continue
                rows.append(("    {} {}".format(GLYPH.get(a["state"], "·"), a["title"] or a["pane_id"]),
                             colors.get(a["state"], 0), a))
    order = model["order"]
    current = order[sel] if order else None
    sel_row = next((i for i, r in enumerate(rows) if r[2] is current and current is not None), 0)
    top = max(0, sel_row - (h - 4) // 2)
    selected = colors.get("_selected", {})
    for y, (text, attr, a) in enumerate(rows[top:top + h - 3]):
        if a is not None and a is current:
            # a quiet bar with a marker, not reverse video: on herdr, reversed basic red is a solid #cd0000 block
            attr = selected.get(a["state"], curses.A_BOLD) | curses.A_BOLD
            text = "›" + text[1:] if text.startswith(" ") else text
            text = text.ljust(w - 1)
        try:
            scr.addnstr(y, 0, text, w - 1, attr)
        except curses.error:
            pass
    footer = message or "↑↓ select · enter go to agent · p peek · m message · g grooveherdr · r refresh · q quit"
    try:
        scr.addnstr(h - 1, 0, footer, w - 1, curses.A_DIM)
    except curses.error:
        pass
    scr.refresh()


def show(scr, curses, title, text):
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


def ask(scr, curses, prompt):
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

    seen = Seen(persist=not a.report)  # a saved report (tests) never touches the real state folder

    def load(full=True):
        if a.report:
            report = json.loads(open(a.report).read())
        else:
            report = groovespaces.collect(history=full)
        return build_model(report, seen.update(report))

    if a.once or not sys.stdout.isatty():
        model = load(full=True)
        print(json.dumps(model, indent=2) if a.json else render_text(model))
        return
    run_ui(load, a.interval, seen.look)


if __name__ == "__main__":
    main()
