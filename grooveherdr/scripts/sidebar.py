#!/usr/bin/env python3
"""The grooveboard: the board in herdr's own left sidebar, so no separate sidebar plugin is needed. On by default
since 0.34.0 (`setup.py install` writes its rows); `setup.py sidebar off` ("turn the sidebar off") turns it off. The approach, the token rows and the working spinner come from
kriuchkov/herdr-scope (MIT), done again here with the board's marks, colours and order.

herdr's sidebar has two parts: spaces on top, agents below. Only an agent's row can be clicked to go to that session
(a click in spaces focuses the space), and neither part can be hidden, but the line between them can be dragged
(seen on herdr 0.9.5; herdr doesn't document it, and grooveherdr can't set it). So:
  - agents (headed "grooveboard") is the board: a header for each space, in herdr's order, then its sessions in
    tab order, each with the board's mark (● working, ? asking, ◆ unread, ○ idle) and its name in that state's
    colour. A name starts with its role's mark: ★ coordinator, ↻ loop, ◷ desk (roles in the groovespace's
    .groove/index.md). The grooveherdr comes first. A click goes to the session;
  - spaces is herdr's own, one line a space, so it can be dragged small.
A working session's mark is herdr-scope's braille spinner (⣷⣯⣟⡿⢿⣻⣽⣾, a step every 150 ms) where herdr's socket
API can be reached; on Windows it stays ●.

How: setup.py writes the row templates (rows()); herdr fills the agents rows with tokens reported per pane under
the source `plugin:grooveherdr`, and a segment whose token is unset draws nothing, so each state has its own
coloured token and only the current one is set. The board, which runs all the time, hands each model it loads to
one background thread (publishing()), which reports only what changed, steps the spinner, sets the panel's order
every minute (herdr keeps a view in memory only) and every few minutes compares with what herdr holds, so tokens
herdr lost come back and tokens nobody wants go (#170: an earlier board's, after a restart, or an old state's that
changed at that moment). One thread does all of it, so the spinner can't race a state change. 0.27.0 put the board in
spaces as workspace tokens; those are cleared once, and by `clear`.

  sidebar.py status | publish [--dry-run] | clear      (the board publishes on its own; these are for checks)
Python 3.9, standard library only.
"""
import argparse
import json
import os
import socket
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from common import herdr  # noqa: E402

SOURCE = "plugin:grooveherdr"
LABEL = "grooveboard"  # the Agents section's header, set with the view
MARKS = ("working", "asking", "unread", "idle")
GLYPH = {"working": "●", "asking": "?", "unread": "◆", "idle": "○"}  # board.GLYPH: one language, board and sidebar
SPIN = ("⣷", "⣯", "⣟", "⡿", "⢿", "⣻", "⣽", "⣾")  # herdr-scope's working spinner
SPIN_STEP = 0.15
# herdr indents a row's later lines, so a space's first session (under its header) sits two columns in; the others
# start their row, so their mark carries the same two columns. herdr trims a value's whitespace: the zero-width
# space in front keeps it (herdr-scope's way).
INDENT = "\u200b  "
ROLE = {"coordinator": "★", "loop": "↻", "desk": "◷"}
# the board's own colours (board.COLORS_256: xterm 223, 211, 151, 245), so board and sidebar read the same
COLOR = {"working": "#ffd7af", "asking": "#ff87af", "unread": "#afd7af", "idle": "#8a8a8a", "group": "#a8abbd"}
SPACE_LINES = 15  # 0.27.0 put the board in spaces, 15 session lines a space: its tokens, to clear
PER_REPORT = 16  # tokens one report may carry
VIEW_EVERY = 60  # seconds between setting the panel's order again
RESEND_EVERY = 300  # seconds between comparing with what herdr holds
HOLD_TRIES = 2  # publishes a row whose new position failed holds back the rows after it; then they go ahead
LOG_LINES = 200  # sidebar.log keeps about this many lines
CHECK_EVERY = 2.0  # seconds between looks at whether the sidebar is on


# ---------------------------------------------------------------- the templates

def cell(token, fg, bold=False):
    return '{{ token = "${}", fg = "{}", bold = {}, dim = false }}'.format(token, fg, "true" if bold else "false")


def line(prefix):
    """One session line: its mark and its name, a coloured token for each state (only the current one is set)."""
    return [cell(prefix + "mark_" + m, COLOR[m], m != "idle") for m in MARKS] + \
        [cell(prefix + "title_" + m, COLOR[m], m in ("working", "asking")) for m in MARKS]


def rows():
    """What setup.py writes in grooveherdr's block: spaces as herdr's own single line a space (small, to drag the
    line between the parts up), and agents as the board, a header line on each space's first session."""
    return ("[ui.sidebar.spaces]\nrows = [[\"state_icon\", \"workspace\"]]\n\n"
            "[ui.sidebar.agents]\nrows = [\n"
            "  [{}],\n"
            "  [{}],\n"
            "]\n").format(cell("gh_group", COLOR["group"], True), ", ".join(line("gh_")))


def space_names():
    return ["gh_space"] + ["gh_s{}_{}_{}".format(i, kind, m) for i in range(1, SPACE_LINES + 1)
                           for kind in ("mark", "title") for m in MARKS]


def pane_names():
    return ["gh_order", "gh_group"] + ["gh_{}_{}".format(kind, m) for kind in ("mark", "title") for m in MARKS]


# ---------------------------------------------------------------- what to show

def enabled():
    try:
        import watch
        return watch.load(watch.settings_path(), {}).get("sidebar", True) is not False  # on by default (0.34.0)
    except Exception:
        return False


def title(s):
    role = ROLE.get(s.get("role") or "")
    return "{}{}".format(role + " " if role else "", s.get("name") or s.get("pane_id") or "")


def tokens(model):
    """(spaces, panes): {pane_id: {token: value}} for the board's sessions, the grooveherdr's space first, then each
    space in herdr's order with its sessions in tab order, a header (gh_group) on each space's first session.
    `spaces` is {}: spaces is herdr's own now (0.27.0's workspace tokens get cleared)."""
    import board
    panes, order = {}, 0
    groups = [sp for sp in model.get("spaces", []) if sp.get("sessions")]
    pinned = [sp for sp in groups if any(s.get("agent_name") == board.COORDINATOR for s in sp["sessions"])]
    for sp in pinned + [sp for sp in groups if sp not in pinned]:
        header = sp.get("space") or sp.get("workspace_id") or ""
        for s in sp["sessions"]:
            if not s.get("pane_id") or s["pane_id"] in panes:
                continue
            mark = s.get("mark") if s.get("mark") in MARKS else "idle"
            t = {"gh_order": "{:06d}".format(order), "gh_mark_" + mark: INDENT + GLYPH[mark],
                 "gh_title_" + mark: title(s)}
            if header:  # the space's first session carries the header line, and herdr indents what's under it
                t["gh_group"], t["gh_mark_" + mark], header = header, GLYPH[mark], ""
            panes[s["pane_id"]] = t
            order += 1
    return {}, panes


UNKNOWN = object()  # a token herdr may hold: never equal to a value, so it's sent, and cleared when not wanted


def sending_order(want, sent):
    """The targets in the order their reports go, so no two rows cross in herdr's sorted list while their positions
    change (#176): herdr sorts between two reports, and one session opening or closing moves every later row by one.
    Panes leaving go first, then rows moving up (a smaller gh_order) from the top, then the rest, then rows moving
    down or new from the bottom. A row moved across others can still tie for a moment: no order avoids that."""
    leaving, up, same, down = [], [], [], []
    for target in sorted(set(want) | set(sent)):
        if target not in want:
            leaving.append(target)
            continue
        new, old = want[target].get("gh_order"), (sent.get(target) or {}).get("gh_order")
        if not isinstance(new, str) or new == old:
            same.append(target)
        elif isinstance(old, str) and new < old:
            up.append(target)
        else:
            down.append(target)
    order = lambda t: want[t].get("gh_order") or ""  # noqa: E731
    return leaving + sorted(up, key=order) + same + sorted(down, key=order, reverse=True)


def changes(now, before, names):
    """{token: value, or None to clear} taking a target from `before` to `now`."""
    out = {k: v for k, v in now.items() if before.get(k) != v}
    out.update({k: None for k in before if k not in now and k in names})
    return out


def frame(step):
    return SPIN[step % len(SPIN)]


# ---------------------------------------------------------------- talking to herdr

def describe(error):
    """herdr's error as one short line: `pane_not_found: pane w1:p9 not found`."""
    if isinstance(error, dict):
        return ": ".join(str(error[k]) for k in ("code", "message") if error.get(k)) or json.dumps(error)
    return str(error)


def log(text, path=None):
    """A line in sidebar.log, in grooveherdr's state folder, which keeps its last LOG_LINES or so."""
    try:
        if path is None:
            import groovespaces
            path = os.path.join(groovespaces.state_dir(), "sidebar.log")
        with open(path, "a", encoding="utf-8") as f:
            f.write("{} {}\n".format(time.strftime("%Y-%m-%d %H:%M:%S"), text))
        with open(path, encoding="utf-8") as f:
            lines = f.readlines()
        if len(lines) > 2 * LOG_LINES:
            with open(path, "w", encoding="utf-8") as f:
                f.writelines(lines[-LOG_LINES:])
    except Exception:
        pass


class Socket:
    """herdr's socket API over one connection kept open (the spinner sends a few reports a step), reopened when it
    drops."""

    def __init__(self):
        self.s, self.buf = None, b""

    def call(self, method, params):
        for attempt in (1, 2):
            try:
                if self.s is None:
                    import space
                    self.s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                    self.s.settimeout(5)
                    self.s.connect(space.socket_path())
                    self.buf = b""
                self.s.sendall((json.dumps({"id": "grooveherdr:sidebar", "method": method, "params": params}) +
                                "\n").encode())
                while b"\n" not in self.buf:
                    chunk = self.s.recv(65536)
                    if not chunk:
                        raise OSError("closed")
                    self.buf += chunk
                answer, self.buf = self.buf.split(b"\n", 1)
                return json.loads(answer.decode() or "{}")
            except Exception:
                self.close()
                if attempt == 2:
                    return {"error": "no answer"}
        return {"error": "no answer"}

    def close(self):
        try:
            if self.s:
                self.s.close()
        except Exception:
            pass
        self.s = None


class Transport:
    """Reports go over the socket where Python has AF_UNIX, else through herdr's CLI (no spinner, no view then:
    Windows, where herdr's API is a named pipe)."""

    def __init__(self, live=None):
        self.sock = Socket() if (live if live is not None else hasattr(socket, "AF_UNIX")) else None
        self.error = ""  # herdr's answer to the last report that failed

    def report(self, kind, target, changed):
        items, ok = list(changed.items()), True
        for i in range(0, len(items), PER_REPORT):
            part = dict(items[i:i + PER_REPORT])
            if self.sock:
                key = "pane_id" if kind == "pane" else "workspace_id"
                res = self.sock.call(kind + ".report_metadata", {key: target, "source": SOURCE, "tokens": part})
                if "error" in res:
                    ok, self.error = False, describe(res["error"])
            else:
                args = [kind, "report-metadata", target, "--source", SOURCE]
                for k, v in sorted(part.items()):
                    args += ["--clear-token", k] if v is None else ["--token", "{}={}".format(k, v)]
                code, data = herdr(*args)
                if code != 0 or "error" in data:
                    ok, self.error = False, describe(data.get("error") or "exit {}".format(code))
        return ok

    def view(self):
        if not self.sock:
            return False
        res = self.sock.call("agent.view.set", {"source": SOURCE, "label": LABEL,  # the board's order
                                                "sort": [{"field": {"token": "gh_order"}, "order": "asc"}]})
        return "error" not in res

    def live(self):
        return self.sock is not None

    def held(self):
        """{pane_id: {token: value}} for the grooveboard's tokens herdr holds now, from `herdr agent list` (on every
        platform), or None when herdr didn't answer."""
        code, data = herdr("agent", "list")
        agents = (data.get("result") or {}).get("agents") if code == 0 and "error" not in data else None
        if not isinstance(agents, list):
            return None
        names, out = set(pane_names()), {}
        for a in agents:
            t = {k: v for k, v in (a.get("tokens") or {}).items() if k in names}
            if t and a.get("pane_id"):
                out[a["pane_id"]] = t
        return out


# ---------------------------------------------------------------- the publisher

class Publisher:
    """What herdr holds, kept between models: per workspace and per pane. spin() animates the spinner.

    `sent` starts from what herdr holds, read on the first publish and every few minutes after: a board that started
    from nothing cleared only what it had sent itself, so an earlier board's tokens for another state stayed, and the
    row showed two marks and the name twice (#170). When herdr can't be read, a pane not yet sent to gets every other
    token cleared.

    A report herdr refuses for a session the board shows goes in sidebar.log, with herdr's answer, and in `refused`
    (sidebar.py status). A row whose new position was refused holds back the rows after it for HOLD_TRIES publishes,
    so none crosses it; after that they go ahead, so one session herdr keeps refusing can't freeze the others. Seen:
    after a tab moved into another space, a new session there stayed empty and every row after it kept its old place
    and state, which is what a refused report for the moved session leaves; why herdr refused is unknown."""

    def __init__(self, transport=None, log=log):
        self.t = transport or Transport()
        self.log = log
        self.refused = {}  # target: {"error", "times"}, for a session the board shows whose reports herdr refuses
        self.sent = {"workspace": {}, "pane": {}}
        self.blind = False  # what herdr holds couldn't be read
        self.view_at = self.resend_at = 0.0
        self.old_spaces = True  # 0.27.0's workspace tokens (the board in spaces) still to clear

    def publish(self, model, now=None):
        now = time.time() if now is None else now
        if now - self.resend_at >= RESEND_EVERY:  # tokens herdr lost (a restart) come back, unwanted ones go
            held = self.t.held()
            self.sent = {"workspace": {}, "pane": dict(held or {})}
            self.blind = held is None
            self.resend_at = now
        spaces, panes = tokens(model)
        if self.old_spaces:
            for sp in model.get("spaces", []):
                if sp.get("workspace_id"):
                    self.t.report("workspace", sp["workspace_id"], {k: None for k in space_names()})
            self.old_spaces = False
        for kind, want, names in (("workspace", spaces, set(space_names())), ("pane", panes, set(pane_names()))):
            moved = True  # every position sent so far went through
            for target in sending_order(want, self.sent[kind]):
                before = self.sent[kind].get(target)
                if before is None:
                    before = dict.fromkeys(names, UNKNOWN) if kind == "pane" and self.blind else {}
                diff = changes(want.get(target, {}), before, names)
                if "gh_order" in diff and target in want and not moved:
                    continue  # a position after one that failed would cross it: the next publish sends both
                if diff and not self.t.report(kind, target, diff):
                    if target in want:  # a pane that's gone fails too: it's expected, and holds nothing up
                        times = self.refuse(kind, target, diff)
                        if "gh_order" in diff and times <= HOLD_TRIES:
                            moved = False
                    continue
                self.refused.pop(target, None)
                if target in want:
                    self.sent[kind][target] = dict(want[target])
                else:
                    self.sent[kind].pop(target, None)
        self.refused = {t: r for t, r in self.refused.items() if t in panes or t in spaces}  # gone: nothing to refuse
        if now - self.view_at >= VIEW_EVERY:
            self.t.view()
            self.view_at = now
        return spaces, panes

    def refuse(self, kind, target, diff):
        """Count a refused report; log the first, and the one after which the rows after it stop waiting."""
        error = getattr(self.t, "error", "") or "no reason given"
        r = self.refused.setdefault(target, {"error": error, "times": 0})
        r["times"], r["error"] = r["times"] + 1, error
        if r["times"] == 1 or r["times"] == HOLD_TRIES + 1:
            self.log("{} {} refused{}: {} (tokens: {})".format(
                kind, target, "" if r["times"] == 1 else " {} times; the rows after it no longer wait".format(r["times"]),
                error, ", ".join(sorted(diff))))
        return r["times"]

    def spin(self, step):
        """The spinner's next frame on every working mark. It's sent, not remembered, so publish() still knows the
        state: it set ●, and clears the token when the session stops working."""
        if not self.t.live():
            return 0
        n, glyph = 0, frame(step)
        for kind in ("workspace", "pane"):
            for target, toks in self.sent[kind].items():
                working = {k: v[:-1] + glyph for k, v in toks.items() if k.endswith("mark_working")}  # indent kept
                if working:
                    self.t.report(kind, target, working)
                    n += 1
        return n


def record(spaces, panes, refused=None):
    try:
        import groovespaces
        path = os.path.join(groovespaces.state_dir(), "sidebar.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"at": time.time(), "pid": os.getpid(), "spaces": len(spaces), "sessions": len(panes),
                       "refused": refused or {}}, f)
    except Exception:
        pass


class Runner(threading.Thread):
    """The board's helper: the latest model in, everything published and animated from this one thread."""

    def __init__(self):
        super().__init__(daemon=True)
        self.model, self.version, self.done = None, 0, 0
        self.pub = Publisher()

    def hand(self, model):
        self.model, self.version = model, self.version + 1

    def run(self):
        step, on, checked, recorded = 0, False, 0.0, 0.0
        while True:
            now = time.time()
            try:
                if now - checked >= CHECK_EVERY:
                    on, checked = enabled(), now
                if on and self.model is not None:
                    if self.version != self.done or now - self.pub.view_at >= VIEW_EVERY:
                        spaces, panes = self.pub.publish(self.model, now)
                        self.done = self.version
                        if now - recorded >= 10:
                            record(spaces, panes, self.pub.refused)
                            recorded = now
                    self.pub.spin(step)
            except Exception:
                pass
            step += 1
            time.sleep(SPIN_STEP)


def publishing(load):
    """The board's load, handing each model to the sidebar's thread (started on the first load). A failure never
    stops the board: the sidebar just keeps what it had."""
    runner = Runner()

    def wrapped(*args, **kwargs):
        model = load(*args, **kwargs)
        try:
            if not runner.is_alive():
                runner.start()
            runner.hand(model)
        except Exception:
            pass
        return model
    return wrapped


# ---------------------------------------------------------------- by hand

def clear():
    """Every gh_* token off every space and agent pane, and the panel's order back to herdr's own."""
    t, n = Transport(), 0
    for w in herdr("workspace", "list")[1].get("result", {}).get("workspaces", []):
        n += t.report("workspace", w["workspace_id"], {k: None for k in space_names()})
    for a in herdr("agent", "list")[1].get("result", {}).get("agents", []):
        n += t.report("pane", a["pane_id"], {k: None for k in pane_names()})
    if t.sock:
        t.sock.call("agent.view.clear", {"source": SOURCE})
    return n


def main():
    ap = argparse.ArgumentParser(description="the grooveboard: the board in herdr's own sidebar")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    p = sub.add_parser("publish")
    p.add_argument("--dry-run", action="store_true")
    sub.add_parser("clear")
    a = ap.parse_args()
    if a.cmd == "status":
        text = "the grooveboard is {}".format("on" if enabled() else "off (setup.py sidebar on)")
        try:
            import groovespaces
            with open(os.path.join(groovespaces.state_dir(), "sidebar.json"), encoding="utf-8") as f:
                last = json.load(f)
            text += "; the board (pid {}) last published {:.0f}s ago: {} spaces, {} sessions".format(
                last.get("pid"), time.time() - last.get("at", 0), last.get("spaces"), last.get("sessions"))
            for target, r in sorted((last.get("refused") or {}).items()):
                text += "\n  herdr refuses {}'s row ({} times): {} (sidebar.log)".format(target, r.get("times"),
                                                                                      r.get("error"))
        except Exception:
            text += "; nothing published yet"
        print(text)
        return
    if a.cmd == "clear":
        print("cleared {} space(s) and session(s)".format(clear()))
        return
    import board
    import groovespaces
    model = board.build_model(groovespaces.collect(history=False))
    if a.dry_run:
        spaces, panes = tokens(model)
        print(json.dumps({"spaces": spaces, "sessions": panes}, indent=2, ensure_ascii=False))
        return
    spaces, panes = Publisher().publish(model)
    print("published {} space(s) and {} session(s)".format(len(spaces), len(panes)))


if __name__ == "__main__":
    main()
