#!/usr/bin/env python3
"""grooveherdr's look in herdr's own left sidebar: the Agents panel in the board's order and marks, so a separate
sidebar plugin isn't needed. Turned on with `setup.py sidebar on` ("use grooveherdr's sidebar").

herdr draws each Agents row from a template in its config.toml (`[ui.sidebar.agents] rows`), filled with tokens a
plugin reports for each pane (`herdr pane report-metadata --token name=value`). A segment whose token is unset
draws nothing, so each state has its own coloured token and only the current one is set. setup.py writes the
template (ROWS), and the board, which runs all the time, reports the tokens each time it reloads (publishing),
only for panes whose tokens changed. The panel's order is an `agent.view.set` sorted on `gh_order`: the
grooveherdr first, then every space in herdr's order with its sessions in tab order, as the board lists them. herdr
keeps a view in memory only, so it's set again every minute (and after a herdr restart). Where Python can't reach
herdr's socket API (Windows), herdr keeps its own order.

Tokens, all under the source `plugin:grooveherdr`:
  gh_group                      the space's label, on its first row only: a header line
  gh_mark_<mark>, gh_title_<mark>   the board's mark (● working, ? asking, ◆ unread, ○ idle) and the session's name,
                                in that state's colour; <mark> is working, asking, unread or idle. The name starts
                                with its role's mark, if it has one: ★ coordinator, ↻ loop, ◷ desk (roles in the
                                groovespace's .groove/index.md). herdr puts " · " between segments, so a separate
                                role segment read "○ · ★ · notes"; in the name it's "○ · ★ notes"
  gh_order                      the sort key

The panel's header says "grooveboard" (the view's label), next to herdr's own "agents".

  sidebar.py status | publish [--dry-run] | clear      (the board publishes on its own; these are for checks)
Python 3.9, standard library only.
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from common import herdr  # noqa: E402

SOURCE = "plugin:grooveherdr"
MARKS = ("working", "asking", "unread", "idle")
GLYPH = {"working": "●", "asking": "?", "unread": "◆", "idle": "○"}  # board.GLYPH: one language, board and sidebar
ROLE = {"coordinator": "★", "loop": "↻", "desk": "◷"}
# the board's own colours (board.COLORS_256: xterm 223, 211, 151, 245), so board and sidebar read the same
COLOR = {"working": "#ffd7af", "asking": "#ff87af", "unread": "#afd7af", "idle": "#8a8a8a", "group": "#a8abbd",
         "role": "#c3a6e8"}
LABEL = "grooveboard"  # the Agents panel's header, set with the view
NAMES = ["gh_group", "gh_role", "gh_order"]  # gh_role: written by the first version, still cleared + ["gh_mark_" + m for m in MARKS] + ["gh_title_" + m for m in MARKS]
VIEW_EVERY = 60  # seconds between setting the panel's order again (herdr forgets it on restart)


def cell(token, fg, bold=False):
    return '{{ token = "${}", fg = "{}", bold = {}, dim = false }}'.format(token, fg, "true" if bold else "false")


def rows():
    """The `[ui.sidebar.agents]` table setup.py writes: a header line for a space's first row, then the row."""
    line = [cell("gh_mark_" + m, COLOR[m], m != "idle") for m in MARKS] + \
        [cell("gh_title_" + m, COLOR[m], m in ("working", "asking")) for m in MARKS]
    return ("[ui.sidebar.agents]\n"
            "rows = [\n"
            "  [{}],\n"
            "  [{}],\n"
            "]\n").format(cell("gh_group", COLOR["group"], True), ", ".join(line))


def enabled():
    try:
        import watch
        return bool(watch.load(watch.settings_path(), {}).get("sidebar"))
    except Exception:
        return False


def tokens(model):
    """{pane_id: {token: value}} for every session the board shows, in the board's order: the grooveherdr first."""
    import board
    sessions = [s for sp in model.get("spaces", []) for s in sp.get("sessions", [])]
    chat = [s for s in sessions if s.get("agent_name") == board.COORDINATOR]
    out, seen, order = {}, set(), 0
    for s in chat + [s for s in sessions if s not in chat]:
        pane = s.get("pane_id")
        if not pane or pane in out:
            continue
        mark = s.get("mark") if s.get("mark") in MARKS else "idle"
        role = ROLE.get(s.get("role") or "")
        t = {"gh_order": "{:06d}".format(order), "gh_mark_" + mark: GLYPH[mark],
             "gh_title_" + mark: "{}{}".format(role + " " if role else "", s.get("name") or pane)}
        space = s.get("space") or ""
        if space not in seen:  # its space's first row carries the header
            seen.add(space)
            t["gh_group"] = space
        out[pane] = t
        order += 1
    return out


def report(pane, now, before, dry_run=False):
    """Set this pane's tokens to `now`: the changed ones set, the ones it no longer has cleared."""
    args = ["pane", "report-metadata", pane, "--source", SOURCE]
    for name in sorted(now):
        if before.get(name) != now[name]:
            args += ["--token", "{}={}".format(name, now[name])]
    for name in sorted(set(before) - set(now)):
        args += ["--clear-token", name]
    if len(args) == 5:
        return True
    if dry_run:
        print(" ".join(args))
        return True
    code, data = herdr(*args)
    return code == 0 and "error" not in data


def set_view():
    """The Agents panel sorted on gh_order: False where the socket API can't be reached (Windows: a named pipe)."""
    import socket
    if not hasattr(socket, "AF_UNIX"):
        return False
    try:
        import space
        res = space.rpc("agent.view.set", {"source": SOURCE, "label": LABEL,
                                           "sort": [{"field": {"token": "gh_order"}, "order": "asc"}]})
        return "error" not in res
    except Exception:
        return False


class Publisher:
    """What the board keeps between reloads: the tokens each pane has now, and when the view was last set."""

    def __init__(self):
        self.sent, self.view_at = {}, 0.0

    def publish(self, model, now=None, dry_run=False):
        now = time.time() if now is None else now
        want = tokens(model)
        for pane in set(want) | set(self.sent):
            if report(pane, want.get(pane, {}), self.sent.get(pane, {}), dry_run) or dry_run:
                if pane in want:
                    self.sent[pane] = dict(want[pane])
                else:
                    self.sent.pop(pane, None)
        if now - self.view_at >= VIEW_EVERY and not dry_run:
            set_view()
            self.view_at = now
        return want


def publishing(load):
    """The board's load, publishing the sidebar after each reload while it's turned on. A failure never stops the
    board: the sidebar just keeps what it had."""
    pub = Publisher()

    def wrapped(*args, **kwargs):
        model = load(*args, **kwargs)
        try:
            if enabled():
                pub.publish(model)
        except Exception:
            pass
        return model
    return wrapped


def clear():
    """Every gh_* token off every agent pane, and the panel's order back to herdr's own."""
    cleared = 0
    for a in herdr("agent", "list")[1].get("result", {}).get("agents", []):
        args = ["pane", "report-metadata", a["pane_id"], "--source", SOURCE]
        for name in NAMES:
            args += ["--clear-token", name]
        cleared += herdr(*args)[0] == 0
    import socket
    if hasattr(socket, "AF_UNIX"):
        try:
            import space
            space.rpc("agent.view.clear", {"source": SOURCE})
        except Exception:
            pass
    return cleared


def main():
    ap = argparse.ArgumentParser(description="grooveherdr's look in herdr's Agents panel")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    p = sub.add_parser("publish")
    p.add_argument("--dry-run", action="store_true")
    sub.add_parser("clear")
    a = ap.parse_args()
    if a.cmd == "status":
        print("grooveherdr's sidebar is {}".format("on" if enabled() else "off (setup.py sidebar on)"))
        return
    if a.cmd == "clear":
        print("cleared the sidebar tokens of {} session(s)".format(clear()))
        return
    import board
    import groovespaces
    want = Publisher().publish(board.build_model(groovespaces.collect(history=False)), dry_run=a.dry_run)
    print(json.dumps(want, indent=2, ensure_ascii=False) if a.dry_run else "published {} session(s)".format(len(want)))


if __name__ == "__main__":
    main()
