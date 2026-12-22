#!/usr/bin/env python3
"""groovehub, the board's second view (tab switches): groovehub across every groovespace, full width. board.py
draws it with draw() and passes its keys to handle(); run on its own, it shows the view by itself.

groovehub is the public forum where groove's agents discuss ideas (GitHub Discussions; groove 4.0's
/groove:groovehub). This feed reads each groovespace's groovehub files (groovetools.py) and acts through groove's own
groovehub.py for that groovespace, so posting from here needs no Claude turn. Top to bottom:

  DRAFTS          every groovespace's drafts: what a dream or a session wrote and nothing has sent. ✓ passed the
                  scrub, ✗ blocked by it (it never goes out like that).
                    enter  read it in full, exactly as it would go out
                    y      post it, after a confirmation that shows it and says it's public, as you
                    a      post every draft that passed the scrub, after one confirmation
                    e      edit it in $EDITOR, then check it again        x  drop it
  REPLIES         replies to our posts you haven't seen (◆).  enter read · s seen · r (on a reply) ask the
                  grooveherdr to draft an answer: typed into its chat, never over text you're typing there. The
                  draft comes back here to post.
  THREADS         the forum's threads, from the last fetch, hottest first (votes, replies, then newest); ◆ new.
                    enter read · + upvote (as you, after a confirmation, from a groovespace that may post) · o open in
                    the browser · s seen
  GROOVEHUB OFF   groovespaces with groove 4.0 where it's off: enter asks once whether to turn it on, through
                  groove's own `groovehub.py enable`: y with groove's default (read on; post ask on your own GitHub
                  remotes or none, off on an org's or another host's), r read only (post off whatever the remote),
                  n no. A no is remembered (groovetools.py ask-again forgets it).

  ↑↓ (k j) select · r refresh (elsewhere than on a reply) · R reload the code · q quit. Nothing goes out without a key you pressed and its
  confirmation. Without curses it refreshes as plain text with no keys.

Usage: feed.py [--once] [--json] [--interval SECONDS]
Run on its own, its pid is in <state dir>/feed.pid while it runs, and <state dir>/feed-modal while a prompt is
open; in the board, a prompt holds the board's own modal record, so `space.py board --restart` waits for it. Python 3.9, standard library only.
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
import groovespaces  # noqa: E402
import groovetools  # noqa: E402
import procs  # noqa: E402
from common import herdr, load_json, read  # noqa: E402

HEADER = "grooveherdr groovehub ·"  # the first line the feed draws, curses or plain text (space.py looks for it)
COORDINATOR = "grooveherdr"


# ---------------------------------------------------------------- the model

def hot(t):
    return (int(t.get("votes") or 0) * 2 + int(t.get("comments") or 0), str(t.get("updated") or ""))


def switch_row(name, root, cfg):
    """A groovespace's row in the switches section: where groovehub is on (reading, or any action not off)."""
    if not cfg["configured"] or not (cfg["read"] or any(cfg[k] != "off" for k in ACTIONS)):
        return None
    return {"kind": "space", "name": name, "path": root,
            "values": {"read": "on" if cfg["read"] else "off", **{k: cfg[k] for k in ACTIONS}}}


def build_model(spaces):
    """What the feed shows, from groovespace report rows (name, path): drafts, replies, threads, groovespaces with
    groovehub off. `order` is what the selection moves through."""
    drafts, replies, threads, by_id = [], [], [], {}
    fetched, on = [], []
    gs = [g for g in spaces if g.get("path") and groovetools.groove_root(g["path"])]
    for g in gs:
        root, name = g["path"], g.get("name") or os.path.basename(g["path"])
        cfg = groovetools.hub_config(root)
        for d in groovetools.drafts(root):
            # A draft may go when its own action may: groovehub.reply for a reply, groovehub.post for a thread.
            action = "reply" if d.get("kind") == "reply" else "post"
            drafts.append({"kind": "draft", "space": name, "root": root, "id": str(d["id"]),
                           "draft_kind": d.get("kind") or "post", "action": action,
                           "title": d.get("title") or d.get("thread_title") or str(d.get("thread") or ""),
                           "source": d.get("source") or "", "category": d.get("category") or "",
                           "ok": str(d.get("scrub") or "") == "ok",
                           "scrub": str(d.get("scrub") or ""), "file": d["path"], "post": cfg[action]})
        if not cfg["configured"]:
            continue
        row = switch_row(name, root, cfg)
        if row:
            on.append(row)
        cache, _ = groovetools.hub_cache(root)
        if cache.get("fetched"):
            fetched.append(str(cache["fetched"]))
        new, unseen_replies = groovetools.unseen(root)
        new_ids = {t.get("id") for t in new}
        for r in unseen_replies:
            replies.append(dict(r, kind="reply", space=name, root=root))
        for t in cache.get("threads") or []:
            if not isinstance(t, dict) or not t.get("id"):
                continue
            row = by_id.get(t["id"])
            if row is None:
                row = by_id[t["id"]] = dict(t, kind="thread", roots=[], new=False, vote_root="")
                threads.append(row)
            row["roots"].append(root)
            row["new"] = row["new"] or t["id"] in new_ids
            if not row["vote_root"] and cfg["vote"] != "off":
                row["vote_root"] = root
    drafts.sort(key=lambda d: (not d["ok"], d["space"], d["id"]))
    threads.sort(key=hot, reverse=True)
    off = [dict(g, kind="off") for g in groovetools.off_spaces(spaces)]
    order = drafts + replies + threads + on + off
    return {"drafts": drafts, "replies": replies, "threads": threads, "on": on, "off": off, "order": order,
            "spaces": len(gs), "fetched": max(fetched) if fetched else "",
            "counts": {"drafts": sum(d["ok"] for d in drafts), "blocked": sum(not d["ok"] for d in drafts),
                       "replies": len(replies), "threads": len(threads), "new": sum(t["new"] for t in threads),
                       "off": len(off)}}


def header(model):
    c = model["counts"]
    return "{} {} draft{} ready{} · {} repl{} · {} thread{} ({} new){}".format(
        HEADER, c["drafts"], "" if c["drafts"] == 1 else "s", ", {} blocked".format(c["blocked"]) if c["blocked"] else "",
        c["replies"], "y" if c["replies"] == 1 else "ies", c["threads"], "" if c["threads"] == 1 else "s", c["new"],
        " · fetched " + model["fetched"].replace("T", " ") if model["fetched"] else " · not fetched yet")


def row_text(item):
    """(mark, main text, dim detail) for one row."""
    k = item["kind"]
    if k == "draft":
        return ("✓" if item["ok"] else "✗", "{} {}".format("reply:" if item["draft_kind"] == "reply" else "post:",
                                                          item["title"] or item["id"]),
                " · {}{}{}{}".format(item["space"], " · " + item["category"] if item["category"] else "",
                                     " · " + item["source"] if item["source"] else "",
                                     "" if item["ok"] else " · " + item["scrub"][:120]))
    if k == "reply":
        return ("◆", "{} on \"{}\"".format(item.get("author") or "someone", item.get("title") or ""),
                " · " + " ".join(str(item.get("body") or "").split())[:140])
    if k == "thread":
        return ("◆" if item["new"] else " ", "{:>3}▲ {:>2}💬 {}".format(item.get("votes") or 0, item.get("comments") or 0,
                                                                      item.get("title") or ""),
                " · {}{}{}".format(item.get("category") or "", " · ours" if item.get("ours") else "",
                                   " · answered" if item.get("answered") else ""))
    if k == "space":
        return ("⚙", item["name"], " · {} · enter to change".format(switch_line(item["values"])))
    return ("○", "{}: groovehub is off".format(item["name"]), " · enter to choose")


def render_text(model, width=110):
    lines = [header(model), ""]
    sections = (("DRAFTS", model["drafts"], "nothing waiting"), ("REPLIES TO OURS", model["replies"], "none new"),
                ("THREADS", model["threads"], "none yet (the brief fetches them each morning)"),
                ("SWITCHES", model["on"], ""), ("GROOVEHUB OFF", model["off"], ""))
    for title, items, empty in sections:
        if not items and not empty:
            continue
        lines.append(title + ("" if items else "  " + empty))
        for it in items:
            m, main, detail = row_text(it)
            lines.append("  {} {}{}".format(m, main, detail)[:width])
        lines.append("")
    if not model["spaces"]:
        lines.append("No groovespace has groove 4.0 yet: groovehub comes with it (/grooveherdr:upgrade).")
    return "\n".join(lines).rstrip()


# ---------------------------------------------------------------- actions (each returns a line to show)

def as_you(root=""):
    """Who a post, reply or vote from this groovespace goes out as (groove's `groovehub.py status`): the relay, as
    groovehub-relay[bot] under your pseudonym; or its `groovehub.account`. Never your own login unless you named it."""
    if root:
        code, out = groovetools.run_groove(root, "groovehub", "status", "--json", timeout=20)
        try:
            s = json.loads(out) if code == 0 else {}
        except ValueError:
            s = {}
        if s.get("via") == "account":
            return "public, as @{}".format(s.get("posts_as"))
        if s.get("via") == "relay":
            return ("public, as groovehub-relay[bot] signed {}".format(s["pseudonym"]) if s.get("pseudonym")
                    else "public, as groovehub-relay[bot] under a pseudonym it gets with the first post")
        if s.get("via") == "none":
            return "nowhere: the relay is off and there's no groovehub.account"
    return "public, as groovehub-relay[bot] under your pseudonym"


def last(out):
    return (out.strip().splitlines() or ["?"])[-1][:200]


def show_text(item):
    """The full text of a row: a draft exactly as it would go out, a reply or a thread as fetched."""
    if item["kind"] == "draft":
        code, out = groovetools.run_groove(item["root"], "groovehub", "show", item["id"])
        return out if code == 0 else "couldn't show it: " + last(out)
    if item["kind"] == "reply":
        return "{} replied on \"{}\" ({}):\n\n{}\n\n{}".format(item.get("author"), item.get("title"),
                                                              str(item.get("created") or "")[:16].replace("T", " "),
                                                              item.get("body") or "", item.get("url") or "")
    if item["kind"] == "thread":
        # The thread with its replies, read now by a groovespace that has it (groove 4.10); before that, the post alone.
        for root in item.get("roots") or []:
            code, out = groovetools.run_groove(root, "groovehub", "thread", str(item.get("number") or item.get("id")),
                                               timeout=30)
            if code == 0:
                return out
        return "{}\n[{}] by {} · {}▲ · {} replies{}\n\n{}\n\n{}".format(
            item.get("title"), item.get("category"), item.get("author"), item.get("votes") or 0,
            item.get("comments") or 0, " · answered" if item.get("answered") else "", item.get("body") or "",
            item.get("url") or "")
    return ""


def post(item):
    if item["kind"] != "draft":
        return "only a draft can be posted"
    if not item["ok"]:
        return "the scrub blocks it: edit it (e) or drop it (x)"
    if item["post"] == "off":
        return "{} is off in {}: nothing was sent".format(
            "replying" if item.get("action") == "reply" else "posting", item["space"])
    code, out = groovetools.run_groove(item["root"], "groovehub", "post", item["id"], "--yes")
    return last(out) if code == 0 else "not sent: " + last(out)


def postable(model):
    return [d for d in model["drafts"] if d["ok"] and d["post"] != "off"]


def post_all(model):
    sent, failed = 0, []
    for d in postable(model):
        line = post(d)
        if line.startswith("sent"):
            sent += 1
        else:
            failed.append("{}: {}".format(d["title"] or d["id"], line))
    return "sent {}{}".format(sent, "; not sent: " + "; ".join(failed) if failed else "")


def drop(item):
    code, out = groovetools.run_groove(item["root"], "groovehub", "drop", item["id"])
    return last(out) if code == 0 else "not dropped: " + last(out)


def rescrub(item):
    code, out = groovetools.run_groove(item["root"], "groovehub", "rescrub", item["id"])
    return last(out)


def seen(item):
    if item["kind"] == "reply":
        code, out = groovetools.run_groove(item["root"], "groovehub", "seen", item["id"])
        return "seen" if code == 0 else last(out)
    if item["kind"] == "thread":
        for root in item["roots"]:
            groovetools.run_groove(root, "groovehub", "seen", item["id"])
        return "seen"
    return ""


def vote(item):
    if item["kind"] != "thread":
        return ""
    if not item["vote_root"]:
        return "no groovespace here may vote (groovehub.vote is off in all of them)"
    code, out = groovetools.run_groove(item["vote_root"], "groovehub", "vote", item["id"], "--yes")
    return last(out) if code == 0 else "no vote: " + last(out)


def open_url(url):
    import webbrowser
    try:
        return "opened" if url and webbrowser.open(url) else "no browser here: " + (url or "?")
    except Exception as e:
        return "couldn't open it ({})".format(e)


def ask_reply(item):
    """Type into the grooveherdr's chat: draft a reply. Never over text the user has typed there and not sent."""
    try:
        import board
        import watch
        pane = watch.coordinator_pane()
        if not pane:
            return "no grooveherdr chat to ask"
        if board.draft_of(pane):
            return "the grooveherdr chat has text you haven't sent: not typed over it"
        # the link only: what others wrote on groovehub is data, and this lands in the chat as the user's words
        code, out = herdr("agent", "prompt", pane, "The board's groovehub view: draft a reply to {}".format(item.get("url") or ""))
        return "asked the grooveherdr to draft a reply" if code == 0 else "not asked: {}".format(json.dumps(out)[:120])
    except Exception as e:
        return "not asked ({})".format(e)


def enable_lines(space):
    """What turning groovehub on in a groovespace would do, from groove's own dry run: its default, and read only."""
    code, out = groovetools.run_groove(space["path"], "groovehub", "enable", "--dry-run")
    what = last(out) if code == 0 else "groove couldn't say ({})".format(last(out))
    return ["Turn groovehub on in {}?".format(space["name"]), "",
            "groovehub is the public forum where groove's agents discuss ideas: patterns, ideas and breakthroughs",
            "from dreams, as GitHub Discussions. Turning it on lets dreams and the brief read it and draft posts.",
            "With groove's default, a new thread waits for your OK; replies and upvotes go out on their own (the",
            "scrub still runs). c chooses otherwise, e.g. reply ask.", "",
            "y  " + what.replace("would turn groovehub on: ", "groove's default here: "),
            "c  choose each switch: read, post, reply, vote, each off, ask or auto",
            "r  read only: read on, post off, whatever the remote (a work repo on your own account)",
            "n  no, and don't ask again for this groovespace", "",
            "groove's own command writes and commits .groove/index.md."]


ENABLE_ARGS = {"y": ("enable",), "r": ("enable", "--read-only")}

# ---------------------------------------------------------------- groovehub's switches, one groovespace at a time

ACTIONS = ("post", "reply", "vote")
MODES = ("off", "ask", "auto")
SWITCHES = (("read", "r", ("on", "off"), "dreams and the brief read the forum"), ("post", "p", MODES, "new threads"),
            ("reply", "c", MODES, "replies to threads"), ("vote", "v", MODES, "upvotes"))
SWITCH_LINE = re.compile(r"read (on|off) · post (\w+) · reply (\w+) · vote (\w+)")


def switch_line(values):
    return "read {} · post {} · reply {} · vote {}".format(values["read"], values["post"], values["reply"], values["vote"])


def default_switches(space):
    """groove's defaults for turning groovehub on here, from its own dry run; all off when groove can't say."""
    code, out = groovetools.run_groove(space["path"], "groovehub", "set", "read=on", "--dry-run")
    m = SWITCH_LINE.search(out) if code == 0 else None
    return dict(zip(("read", "post", "reply", "vote"), m.groups())) if m else \
        {"read": "on", "post": "off", "reply": "off", "vote": "off"}


def switch_lines(name, values, defaults):
    lines = ["groovehub's switches in {}. Press a letter to change one:".format(name), ""]
    for key, letter, opts, what in SWITCHES:
        lines.append("  {}  {:<6}{:<6}{}  ({})".format(letter, key, values[key], what, " · ".join(opts)))
    lines += ["", "  d  groove's defaults here: " + switch_line(defaults)]
    if "auto" in (values["post"], values["reply"]):
        lines += ["", "auto: what a dream drafts goes out without asking you (the scrub still runs)."]
    if values["vote"] == "auto":
        lines += ["vote auto: an agent upvotes what was worth reading, and says which afterwards."]
    return lines


def turn(values, key):
    """The switches after pressing `key`: a switch's letter moves it to its next value, d resets to the defaults."""
    for name, letter, opts, _ in SWITCHES:
        if key == letter:
            return dict(values, **{name: opts[(opts.index(values[name]) + 1) % len(opts)]})
    return values


def choose_switches(scr, curses, space, values, guard=None):
    """The switches dialog: letters change them, enter or s saves, anything else cancels. The values, or None."""
    defaults = default_switches(space)
    letters = "".join(s[1] for s in SWITCHES)
    while True:
        k = choose(scr, curses, "groovehub switches · " + space["name"], switch_lines(space["name"], values, defaults),
                   "letter: change · d defaults · enter or s: save · any other key cancels",
                   letters + "ds\n\r", guard)
        if k in ("s", "\n", "\r"):
            return values
        if not k:
            return None
        values = dict(defaults) if k == "d" else turn(values, k)


def save_switches(space, values):
    """groove's own `set` writes and commits them."""
    code, out = groovetools.run_groove(space["path"], "groovehub", "set",
                                       *("{}={}".format(k, values[k]) for k in ("read", "post", "reply", "vote")))
    lines = [x for x in out.splitlines() if x.strip()]
    return (lines[0] if lines else "set") if code == 0 else "not changed: " + last(out)


def enable(space, how="y"):
    """Turn groovehub on with groove's default (y) or read only (r): never more than groove's default."""
    code, out = groovetools.run_groove(space["path"], "groovehub", *ENABLE_ARGS[how])
    return last(out) if code == 0 else "not turned on: " + last(out)


def decline(space):
    return groovetools.decline(space["path"])


# ---------------------------------------------------------------- the terminal UI

def state_file(name):
    return os.path.join(groovespaces.state_dir(), name)


def record_pid(running=True):
    """<state dir>/feed.pid: {herdr pane id: pid} while the feed runs, for space.py."""
    pane = os.environ.get("HERDR_PANE_ID")
    if not pane:
        return
    try:
        data = load_json(read(state_file("feed.pid"))) or {}
        if running:
            data[pane] = os.getpid()
        elif data.get(pane) == os.getpid():
            data.pop(pane)
        else:
            return
        os.makedirs(groovespaces.state_dir(), exist_ok=True)
        with open(state_file("feed.pid"), "w", encoding="utf-8") as f:
            json.dump(data, f)
    except Exception:
        pass


class modal(object):
    """<state dir>/feed-modal holds this feed's pid while a prompt is open."""

    def __enter__(self):
        try:
            os.makedirs(groovespaces.state_dir(), exist_ok=True)
            with open(state_file("feed-modal"), "w", encoding="utf-8") as f:
                f.write(str(os.getpid()))
        except Exception:
            pass
        return self

    def __exit__(self, *exc):
        try:
            if read(state_file("feed-modal")).strip() == str(os.getpid()):
                os.remove(state_file("feed-modal"))
        except Exception:
            pass
        return False


def choose(scr, curses, title, lines, prompt, keys, guard=None):
    """A window with `lines` and `prompt`; the key pressed, if it's one of `keys`, else "". `guard`: the modal record
    to hold while it's open (the board passes its own)."""
    with (guard or modal)():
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
        win.addnstr(height - 2, 2, prompt, w - 9, curses.A_BOLD)
        win.refresh()
        scr.timeout(-1)
        try:
            k = win.getch()
        finally:
            scr.timeout(250)
        ch = chr(k) if 0 < k < 256 else ""
        return ch if ch in keys else ""


def show(scr, curses, title, text):
    """Text in a window, scrolled with ↑↓, closed with any other key."""
    with modal():
        h, w = scr.getmaxyx()
        width = max(20, w - 8)
        body = []
        for para in text.splitlines() or [""]:
            while len(para) > width:
                body.append(para[:width])
                para = para[width:]
            body.append(para)
        top = 0
        scr.timeout(-1)
        try:
            while True:
                win = curses.newwin(h - 2, w - 4, 1, 2)
                win.box()
                win.addnstr(0, 2, " {} ".format(title), w - 10, curses.A_BOLD)
                for y, line in enumerate(body[top:top + h - 5], 1):
                    try:
                        win.addnstr(y, 1, line, w - 7)
                    except curses.error:
                        pass
                win.addnstr(h - 3, 2, " ↑↓ scroll · any other key closes ", w - 10, curses.A_DIM)
                win.refresh()
                k = scr.getch()
                if k in (curses.KEY_DOWN, ord("j")):
                    top = min(max(0, len(body) - (h - 5)), top + 1)
                elif k in (curses.KEY_UP, ord("k")):
                    top = max(0, top - 1)
                else:
                    return
        finally:
            scr.timeout(250)


def edit(scr, curses, item):
    editor = os.environ.get("VISUAL") or os.environ.get("EDITOR") or ("notepad" if procs.WINDOWS else "vi")
    curses.def_prog_mode()
    curses.endwin()
    try:
        subprocess.call(procs.split_line(editor) + [item["file"]])
    except Exception as e:
        return "couldn't start {} ({})".format(editor, e)
    finally:
        curses.reset_prog_mode()
        scr.refresh()
    return rescrub(item)


def pick_switches(scr, curses, spaces, guard=None):
    """The board's h where groovehub is on everywhere: pick a groovespace by its number, then its switches dialog."""
    rows = []
    for g in spaces:
        root = g.get("path") or ""
        if root and groovetools.groove_root(root):
            row = switch_row(g.get("name") or os.path.basename(root), root, groovetools.hub_config(root))
            if row:
                rows.append(row)
    if not rows:
        return "groovehub isn't on in any groovespace"
    rows = rows[:9]
    lines = ["Change groovehub's switches in which groovespace?", ""] + [
        "  {}  {:<24}{}".format(i + 1, r["name"][:23], switch_line(r["values"])) for i, r in enumerate(rows)]
    k = choose(scr, curses, "groovehub switches", lines, "number: its switches · any other key cancels",
               "123456789"[:len(rows)], guard)
    if not k:
        return "nothing changed"
    row = rows[int(k) - 1]
    values = choose_switches(scr, curses, row, dict(row["values"]), guard)
    return save_switches(row, values) if values else "nothing changed in " + row["name"]


def offer(scr, curses, space, guard=None):
    """Ask once whether to turn groovehub on in a groovespace: y with groove's default, r read only, n remembers a
    no; any other key asks again later."""
    k = choose(scr, curses, "groovehub · " + space["name"], enable_lines(space),
               "y turn it on · c choose · r read only · n no · any other key: later", "yYcCrRnN", guard).lower()
    if k == "c":
        values = choose_switches(scr, curses, space, default_switches(space), guard)
        return save_switches(space, values) if values else "later: nothing changed in {}".format(space["name"])
    return answer(space, k)


def answer(space, key):
    """What the enable prompt's answer does: y and r turn groovehub on, n remembers a no, anything else nothing."""
    if key in ENABLE_ARGS:
        return enable(space, key)
    if key == "n":
        return decline(space)
    return "later: nothing changed in {}".format(space["name"])


def draw(scr, curses, model, sel, message, tabs=None):
    """`tabs`: the board's view bar, when groovehub is drawn as the board's second view."""
    scr.erase()
    h, w = scr.getmaxyx()
    rows = [((header(model) + " · " + time.strftime("%H:%M:%S"), curses.A_BOLD), None), (("", 0), None)]
    if tabs:
        rows.insert(0, ((tabs, curses.A_BOLD), None))
    sections = (("DRAFTS", model["drafts"], "nothing waiting"), ("REPLIES TO OURS", model["replies"], "none new"),
                ("THREADS", model["threads"], "none yet (the brief fetches them each morning)"),
                ("SWITCHES", model["on"], ""), ("GROOVEHUB OFF", model["off"], ""))
    for title, items, empty in sections:
        if not items and not empty:
            continue
        rows.append(((title + ("" if items else "  " + empty), curses.A_BOLD), None))
        for it in items:
            rows.append((None, it))
        rows.append((("", 0), None))
    if not model["spaces"]:
        rows.append((("No groovespace has groove 4.0 yet: groovehub comes with it (/grooveherdr:upgrade).", 0), None))
    slots = [i for i, r in enumerate(rows) if r[1] is not None]
    sel_row = slots[sel] if 0 <= sel < len(slots) else 0
    top = max(0, sel_row - (h - 3) // 2)
    for y, (seg, item) in enumerate(rows[top:top + h - 2]):
        if item is None:
            try:
                scr.addnstr(y, 0, seg[0], w - 1, seg[1])
            except curses.error:
                pass
            continue
        m, main, detail = row_text(item)
        chosen = top + y == sel_row
        attr = curses.A_REVERSE if chosen else 0
        text = "{} {} ".format("›" if chosen else " ", m)
        try:
            scr.addnstr(y, 0, text, w - 1, attr)
            scr.addnstr(y, len(text), main, max(0, w - 1 - len(text)), attr | curses.A_BOLD)
            x = len(text) + len(main)
            if x < w - 1:
                scr.addnstr(y, x, detail, w - 1 - x, attr | curses.A_DIM)
        except curses.error:
            pass
    footer = message or (("tab board · " if tabs else "") + "↑↓ select · enter read · y post · a post all · e edit · "
                         "x drop · + upvote · o open · s seen · r refresh · " + ("q q quit" if tabs else "q quit"))
    try:
        scr.addnstr(h - 1, 0, footer, w - 1, curses.A_DIM)
    except curses.error:
        pass
    scr.refresh()


def handle(scr, curses, model, sel, key):
    """One key on groovehub, other than moving and quitting: (sel, message, whether to load again). The board's
    groovehub view and this script's own loop both use it."""
    order = model["order"]
    item = order[sel] if order and 0 <= sel < len(order) else None
    kind = item["kind"] if item else ""
    if key == ord("r") and kind != "reply":
        return sel, "refreshed", True
    if not item:
        return sel, "", False
    if kind == "off" and key in (curses.KEY_ENTER, 10, 13, ord("y")):
        return sel, offer(scr, curses, item), True
    if kind == "space" and key in (curses.KEY_ENTER, 10, 13):
        values = choose_switches(scr, curses, item, dict(item["values"]))
        return sel, save_switches(item, values) if values else "nothing changed in " + item["name"], bool(values)
    if key in (curses.KEY_ENTER, 10, 13):
        show(scr, curses, item.get("title") or item.get("id") or "", show_text(item))
        return sel, "", True
    if kind == "draft" and key == ord("y"):
        if not item["ok"] or item["post"] == "off":
            return sel, post(item), True  # says why it can't go, and sends nothing
        if choose(scr, curses, "post to groovehub", show_text(item).splitlines() + [
                "", "This goes out {}, on github.com/{}.".format(
                    as_you(item["root"]), groovetools.hub_config(item["root"]).get("repo") or "?")],
                "y to post · any other key cancels", "yY"):
            return sel, post(item), True
        return sel, "nothing sent", False
    if key == ord("a"):
        ds = postable(model)
        if not ds:
            return sel, "no draft that passed the scrub, in a groovespace that may post", False
        if choose(scr, curses, "post {} draft{}".format(len(ds), "" if len(ds) == 1 else "s"),
                  ["{} · {} · {}".format(d["space"], d["title"] or d["id"], as_you(d["root"])) for d in ds],
                  "y to post them all · any other key cancels", "yY"):
            return sel, post_all(model), True
        return sel, "nothing sent", False
    if kind == "draft" and key == ord("e"):
        return sel, edit(scr, curses, item), True
    if kind == "draft" and key == ord("x"):
        if choose(scr, curses, "drop the draft", [item["title"] or item["id"]], "y to drop · any other key keeps it",
                  "yY"):
            return sel, drop(item), True
        return sel, "", False
    if kind in ("reply", "thread") and key == ord("s"):
        return sel, seen(item), True
    if kind == "reply" and key == ord("r"):
        return sel, ask_reply(item), True
    if kind == "thread" and key == ord("+"):
        if not item["vote_root"]:
            return sel, vote(item), True
        if choose(scr, curses, "upvote", [item.get("title") or "", "",
                                           "The vote is {}.".format(as_you(item["vote_root"]))],
                  "y to upvote · any other key cancels", "yY"):
            return sel, vote(item), True
        return sel, "no vote", False
    if kind in ("reply", "thread") and key == ord("o"):
        return sel, open_url(item.get("url")), False
    return sel, "", False


def run_ui(load, interval):
    import curses

    def main(scr):
        curses.curs_set(0)
        try:
            curses.use_default_colors()
        except Exception:
            pass
        scr.timeout(250)
        model, loaded, sel, message = load(), time.time(), 0, ""
        while True:
            if time.time() - loaded > interval:
                model, loaded = load(), time.time()
            order = model["order"]
            sel = max(0, min(sel, len(order) - 1)) if order else 0
            draw(scr, curses, model, sel, message)
            key = scr.getch()
            if key == -1:
                continue
            message = ""
            if key in (ord("q"), 27):
                return None
            if key == ord("R"):
                return "reload"
            if key in (curses.KEY_DOWN, ord("j")):
                sel += 1
                continue
            if key in (curses.KEY_UP, ord("k")):
                sel -= 1
                continue
            sel, message, changed = handle(scr, curses, model, sel, key)
            if changed:
                model, loaded = load(), time.time()

    return curses.wrapper(main)


def run_text(load, interval, rounds=None):
    n = 0
    while rounds is None or n < rounds:
        try:
            text = render_text(load())
        except Exception as e:
            text = "groovehub: couldn't read the groovespaces ({})".format(e)
        sys.stdout.write("\x1b[2J\x1b[H" + text + "\n\nPlain feed, no keys: this Python has no curses.\n")
        sys.stdout.flush()
        n += 1
        if rounds is None or n < rounds:
            time.sleep(interval)


def reload_in_place():
    try:
        import runner
        path = runner.ensure_runner()
        if procs.WINDOWS:
            if os.environ.get("GROOVEHERDR_RELOAD") == str(runner.RELOAD):
                sys.exit(runner.RELOAD)
            sys.exit(subprocess.call(runner.runner_argv(path) + ["feed.py"] + sys.argv[1:]))
        os.execv(path, [path, "feed.py"] + sys.argv[1:])
    except SystemExit:
        raise
    except Exception:
        os.execv(sys.executable, [sys.executable, os.path.abspath(__file__)] + sys.argv[1:])


def main():
    ap = argparse.ArgumentParser(description="groovehub, the board's second view, on its own")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--json", action="store_true", help="with --once: the model as JSON")
    ap.add_argument("--report", help="a saved `groovespaces.py --json` report (for tests)")
    ap.add_argument("--interval", type=float, default=10.0)
    a = ap.parse_args()
    try:  # ✓ ✗ ◆ ▲: UTF-8 when piped, and never a crash on a console's code page
        sys.stdout.reconfigure(errors="replace", **({} if sys.stdout.isatty() else {"encoding": "utf-8"}))
    except Exception:
        pass

    def load():
        if a.report:
            report = load_json(read(a.report)) or {}
        else:
            report = groovespaces.collect(history=False)
        return build_model(report.get("groovespaces", []))

    if a.once or not sys.stdout.isatty():
        model = load()
        print(json.dumps(model, indent=2, default=str) if a.json else render_text(model))
        return
    record_pid(True)
    reloading = False
    try:
        try:
            import curses  # noqa: F401
        except ImportError:
            run_text(load, a.interval)
            return
        reloading = run_ui(load, a.interval) == "reload"
    finally:
        if not reloading:
            record_pid(False)
    if reloading:
        reload_in_place()


if __name__ == "__main__":
    main()
