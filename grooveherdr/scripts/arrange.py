#!/usr/bin/env python3
"""Rearrange the user's herdr spaces when asked, with undo (#37): move a session to another space, close one that's
finished, apply what "suggest a layout" proposed, and undo the last of these.

  move <session> --to <space> [--dry-run]       the session's pane goes to that space as a tab of its own, under its
                                                tab label. A space it leaves empty gets an empty shell tab, so it stays
  close <session> [--yes] [--dry-run]           without --yes: what closing means (exit 3), for the user to answer.
                                                Refused while it works, asks something or has unsent text. It gets
                                                /exit first, so its Claude session is kept and undo can resume it
  undo [--dry-run]                              reverses the last request: every move or close it made
  log [--json]                                  the changes undo can reverse, newest last
  suggested [--json]                            what "suggest a layout" proposes that this can apply, numbered
  apply <n> [--yes] [--dry-run]                 one of those: a gather is its moves; a close asks first (needs --yes)

<session> is a tab label, <space>/<tab label>, an agent name or a pane id, found as relay.py finds them; a name two
sessions share is refused with the matches. <space> is a space's label, any case.
Never touched: the grooveherdr's own space and session, and the space the board runs in. Nothing else moves or closes
than what the request names.

State: <state dir>/arrange.json, the last 30 changes. Each one records what undo needs: a move, where the pane came
from (its terminal id finds it again, since herdr gives a moved pane a new id); a close, the Claude session to resume.
Python 3.9, standard library only.
"""
import argparse
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import groovespaces  # noqa: E402
from common import herdr, herdr_json, load_file  # noqa: E402

KEEP = 30
RESUME_WAIT = 120  # seconds herdr waits for a resumed Claude session to be ready
AGENT_NAME = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")


class Refused(Exception):
    pass


# ---------------------------------------------------------------- state

def log_path():
    return os.path.join(groovespaces.state_dir(), "arrange.json")


def load_log():
    data = load_file(log_path(), {})
    return data.get("changes", []) if isinstance(data, dict) else []


def save_log(changes):
    path = log_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"changes": changes[-KEEP:]}, f, indent=2)
        f.write("\n")
    os.replace(tmp, path)


# ---------------------------------------------------------------- herdr

def call(*args, timeout=30):
    """herdr's result, or Refused with herdr's own words."""
    code, data = herdr(*args, timeout=timeout)
    if code != 0 or "error" in data:
        raise Refused("herdr {}: {}".format(" ".join(args[:2]), (data.get("error") or data.get("raw") or data)))
    return data.get("result") or {}


def spaces():
    return herdr_json("workspace", "list").get("workspaces", [])


def tabs():
    return herdr_json("tab", "list").get("tabs", [])


def panes(workspace=None):
    args = ("pane", "list", "--workspace", workspace) if workspace else ("pane", "list")
    return herdr_json(*args).get("panes", [])


def protected():
    import board
    return board.protected_spaces()


def space_named(label):
    found = [w for w in spaces() if (w.get("label") or "").lower() == label.strip().lower()]
    if len(found) != 1:
        raise Refused("{} space called {}{}".format("no" if not found else "more than one", label,
                                                    "" if found else " (there are: {})".format(
                                                        ", ".join(w.get("label") or "?" for w in spaces()))))
    return found[0]


def session(target):
    """The herdr agent a target names, refusing the grooveherdr's own and a name several sessions share."""
    import relay
    try:
        agent = relay.find(target)
    except Exception as e:  # relay.Ambiguous: never pick one of several
        raise Refused(str(e))
    if not agent:
        raise Refused("no session called {}".format(target))
    if agent.get("name") == groovespaces.COORDINATOR_AGENT or agent.get("workspace_id") in protected() \
            or agent.get("pane_id") == os.environ.get("HERDR_PANE_ID"):
        raise Refused("{} is the grooveherdr's own space or session: never moved or closed".format(target))
    return agent


def tab_label(agent):
    tab = next((t for t in tabs() if t.get("tab_id") == agent.get("tab_id")), {})
    label = (tab.get("label") or "").strip()
    return (label if label and not label.isdigit() else agent.get("name") or agent.get("pane_id")), tab


# ---------------------------------------------------------------- move

def move(target, to, batch, dry_run=False):
    agent = session(target)
    dest = space_named(to)
    if dest.get("workspace_id") in protected():
        raise Refused("{} is the grooveherdr's own space: nothing is moved into it".format(to))
    if dest.get("workspace_id") == agent.get("workspace_id"):
        return None, "{} is already in {}".format(target, to)
    label, tab = tab_label(agent)
    here = next((w for w in spaces() if w.get("workspace_id") == agent.get("workspace_id")), {})
    alone_in_space = all(p.get("pane_id") == agent["pane_id"] for p in panes(agent.get("workspace_id")))
    what = "move {} from {} to {}".format(label, here.get("label") or "?", dest.get("label"))
    if dry_run:
        return None, "would " + what + (" (an empty shell tab keeps {})".format(here.get("label")) if alone_in_space else "")
    placeholder = ""
    if alone_in_space:  # herdr closes a space with its last pane: keep the space, as the board does when it closes one
        made = call("tab", "create", "--workspace", agent["workspace_id"], "--cwd",
                    agent.get("cwd") or os.path.expanduser("~"), "--no-focus")
        placeholder = ((made.get("tab") or {}).get("tab_id")) or ""
    moved = call("pane", "move", agent["pane_id"], "--new-tab", "--workspace", dest["workspace_id"], "--label", label,
                 "--no-focus").get("move_result") or {}
    pane = moved.get("pane") or {}
    change = {"do": "move", "batch": batch, "at": time.time(), "label": label,
              "terminal": pane.get("terminal_id") or "", "pane": pane.get("pane_id") or "",
              "from": {"space": here.get("label") or "", "workspace_id": agent.get("workspace_id"),
                       "tab_id": agent.get("tab_id"), "alone_in_tab": int(tab.get("pane_count") or 1) <= 1},
              "to": {"space": dest.get("label"), "workspace_id": dest.get("workspace_id")},
              "placeholder_tab": placeholder}
    return change, what


def undo_move(c, dry_run=False):
    now = next((p for p in panes() if c.get("terminal") and p.get("terminal_id") == c["terminal"]), None)
    if not now:
        return "{} is gone (closed since it moved): nothing to move back".format(c["label"])
    src = c["from"]
    if not any(w.get("workspace_id") == src["workspace_id"] for w in spaces()):
        raise Refused("{} was moved from {}, which no longer exists".format(c["label"], src["space"]))
    back_into_tab = not src.get("alone_in_tab") and any(t.get("tab_id") == src["tab_id"] for t in tabs())
    if dry_run:
        return "would move {} back to {}".format(c["label"], src["space"])
    if back_into_tab:
        call("pane", "move", now["pane_id"], "--tab", src["tab_id"], "--split", "right", "--no-focus")
    else:
        call("pane", "move", now["pane_id"], "--new-tab", "--workspace", src["workspace_id"], "--label", c["label"],
             "--no-focus")
    ph = c.get("placeholder_tab")
    if ph:  # the empty shell tab that kept the space: close it if it's still only that
        tab = next((t for t in tabs() if t.get("tab_id") == ph), None)
        busy = any(a.get("tab_id") == ph for a in herdr_json("agent", "list").get("agents", []))
        if tab and int(tab.get("pane_count") or 1) <= 1 and not busy:
            herdr("tab", "close", ph)
    return "moved {} back to {}".format(c["label"], src["space"])


# ---------------------------------------------------------------- close

def board_session(agent):
    """The board's view of a session (what closing it means and does is the board's: board.session_plan)."""
    import board
    model = board.build_model(groovespaces.collect(history=False))
    s = next((x for x in model["order"] + model["needs_you"] if x.get("kind") == "session"
              and x.get("pane_id") == agent["pane_id"]), None)
    if not s:
        raise Refused("the board doesn't list {}".format(agent.get("pane_id")))
    return s


def close(target, batch, yes=False, dry_run=False):
    import board
    agent = session(target)
    s = board_session(agent)
    plan = board.session_plan(s, protected())
    if plan.get("refuse"):
        raise Refused(plan["refuse"])
    if plan.get("word"):  # working, asking, or unsent text: #37 never closes those
        raise Refused(" ".join(plan["lines"][1:]) + " It's left open.")
    if dry_run or not yes:
        return None, "\n".join(plan["lines"])
    label, _ = tab_label(agent)
    text = board.close_session(s, plan.get("id") or "")
    change = {"do": "close", "batch": batch, "at": time.time(), "label": label, "session": plan.get("id") or "",
              "cwd": s.get("cwd") or "", "agent_name": s.get("agent_name") or "",
              "from": {"space": s.get("space") or "", "workspace_id": s.get("workspace_id")}}
    return change, text


def saved_conversation(sid):
    """Whether Claude Code saved this session's conversation: a session closed before its first message has none,
    and `claude --resume` then has nothing to open (seen live)."""
    import glob
    roots = [os.environ.get("CLAUDE_CONFIG_DIR") or "", os.path.expanduser("~/.claude")]
    return any(glob.glob(os.path.join(r, "projects", "*", sid + ".jsonl")) for r in roots if r)


def undo_close(c, dry_run=False):
    if not c.get("session"):
        raise Refused("{} had no Claude session to resume".format(c["label"]))
    if not saved_conversation(c["session"]):
        raise Refused("{}'s conversation wasn't saved (it had no messages), so there's nothing to resume".format(
            c["label"]))
    src = c["from"]
    if not any(w.get("workspace_id") == src["workspace_id"] for w in spaces()):
        raise Refused("{} was in {}, which no longer exists".format(c["label"], src["space"]))
    name = c.get("agent_name") if AGENT_NAME.match(c.get("agent_name") or "") else \
        (re.sub(r"[^a-z0-9_-]+", "-", c["label"].lower()).strip("-") or "session")[:32]
    if not re.match(r"^[a-z]", name):
        name = ("s-" + name)[:32]
    if dry_run:
        return "would reopen {} in {}, resuming its Claude session".format(c["label"], src["space"])
    made = call("tab", "create", "--workspace", src["workspace_id"], "--cwd", c.get("cwd") or os.path.expanduser("~"),
                "--label", c["label"], "--no-focus")
    pane = (made.get("root_pane") or {}).get("pane_id")
    try:  # resuming loads the conversation first: more than herdr's default 30 s before it's ready (seen live)
        call("agent", "start", name, "--kind", "claude", "--pane", pane, "--timeout", str(RESUME_WAIT * 1000), "--",
             "--resume", c["session"], timeout=RESUME_WAIT + 30)
    except Refused as e:
        herdr("tab", "close", (made.get("tab") or {}).get("tab_id") or "")  # no empty tab left behind
        raise Refused("couldn't resume {} ({}); by hand: claude --resume {} in {}".format(
            c["label"], e, c["session"], c.get("cwd") or "its folder"))
    return "reopened {} in {}, resuming its Claude session".format(c["label"], src["space"])


# ---------------------------------------------------------------- suggestions

def suggested():
    """What `shape.py suggest` proposes that arrange can do: gathers (moves) and closes, numbered from 1."""
    import shape
    report = groovespaces.collect(live=True, history=False)
    p = shape.picture(report or {}, herdr_json("agent", "list").get("agents", []),
                      os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"), shape.settings(),
                      time.time())
    return [x for x in shape.suggestions(p) if x.get("kind") in ("gather", "close") and x.get("sessions")]


# ---------------------------------------------------------------- commands

def record(changes):
    if changes:
        save_log(load_log() + changes)


def main():
    ap = argparse.ArgumentParser(description="rearrange herdr spaces when asked, with undo (#37)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("move")
    m.add_argument("session")
    m.add_argument("--to", required=True)
    c = sub.add_parser("close")
    c.add_argument("session")
    c.add_argument("--yes", action="store_true")
    u = sub.add_parser("undo")
    lg = sub.add_parser("log")
    lg.add_argument("--json", action="store_true")
    sg = sub.add_parser("suggested")
    sg.add_argument("--json", action="store_true")
    ap_ = sub.add_parser("apply")
    ap_.add_argument("n", type=int)
    ap_.add_argument("--yes", action="store_true")
    for p in (m, c, u, ap_):
        p.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    batch = "b{:.0f}".format(time.time() * 1000)
    try:
        if a.cmd == "move":
            change, text = move(a.session, a.to, batch, a.dry_run)
            record([change] if change else [])
            print(("moved " + text[len("move "):]) if change else text)
        elif a.cmd == "close":
            change, text = close(a.session, batch, a.yes, a.dry_run)
            record([change] if change else [])
            print(text)
            if not change and not a.dry_run:
                sys.exit(3)  # the user answers first: then again with --yes
        elif a.cmd == "undo":
            changes = load_log()
            if not changes:
                print("nothing to undo")
                return
            last = changes[-1].get("batch")
            todo = [x for x in changes if x.get("batch") == last]
            for x in reversed(todo):
                print((undo_move if x["do"] == "move" else undo_close)(x, a.dry_run))
            if not a.dry_run:
                save_log([x for x in changes if x.get("batch") != last])
        elif a.cmd == "log":
            changes = load_log()
            if a.json:
                print(json.dumps(changes, indent=2))
            for x in changes if not a.json else []:
                print("{} {} {} {}".format(time.strftime("%m-%d %H:%M", time.localtime(x["at"])), x["do"], x["label"],
                                           "{} → {}".format(x["from"]["space"], x["to"]["space"]) if x["do"] == "move"
                                           else "in " + x["from"]["space"]))
        elif a.cmd == "suggested":
            found = suggested()
            if a.json:
                print(json.dumps(found, indent=2))
            else:
                print("\n".join("{}. {} — {}".format(i, x["change"], x["reason"]) for i, x in enumerate(found, 1))
                      or "nothing this can apply: the moves and closes look tidy")
        else:
            found = suggested()
            if not 1 <= a.n <= len(found):
                raise Refused("there's no suggestion {} (arrange.py suggested lists them)".format(a.n))
            x, done = found[a.n - 1], []
            try:
                for who in x["sessions"]:
                    if x["kind"] == "gather":
                        change, text = move(who, x["to"], batch, a.dry_run)
                    else:
                        change, text = close(who, batch, a.yes, a.dry_run)
                    done += [change] if change else []
                    print(text)
            finally:
                record(done)  # whatever went through, so undo reverses it
            if x["kind"] == "close" and not a.yes and not a.dry_run:
                sys.exit(3)
    except Refused as e:
        sys.exit("arrange: {}".format(e))


if __name__ == "__main__":
    main()
