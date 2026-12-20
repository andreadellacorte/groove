#!/usr/bin/env python3
"""Messages the grooveherdr sends into other sessions for the user, in one format that keeps the user's words apart
from its own, so the receiving session can tell what the user said from what the grooveherdr thinks:

    From the user, 2026-12-08 12:00:
    > the user's words, verbatim, line by line

    the grooveherdr adds: its own words, if any

    Recorded: where the decision is written down (a link, a log entry), or "nowhere yet"

  send --to <tab label | space/tab label | agent name | pane id | session id> --said <words> [--said-at <when>] [--from <who>]
       [--adds <text>] --record <link or path | none> [--dry-run]
  send --to <target> --decision D-x [--in <groovespace>] [--adds <text>] [--dry-run]
       the user's words come from a recorded decision (groove's .groove/memory/decisions.md, in --in or the current
       repo), word for word, with its date and who said it, and it's the record: nobody re-types the words.
       Refuses (exit 2): without the user's words; without --record; when the target isn't found, or names more than
       one session (two spaces can each have a tab with that label: say which, as <space>/<tab label>); when it's asking
       something (that needs the user); when its input line holds text not sent yet (someone is typing there).
  input <target>
       Prints the target's unsent input text and exits 1 if there is some, 0 when the input line is empty. Use it
       before sending a session anything else, so nobody's half-written message gets mixed in.
  reply <text> [--dry-run]
       The fallback for a session that can't use Claude Code's session messaging (not listed, holding messages for
       approval, an older Claude Code): its answer to the grooveherdr, such as "ready for the upgrade now", typed into
       the grooveherdr's chat headed "From the session in <tab> (<space>), <when>, not from the user". A session
       answers with session messaging first (SendMessage to the session named `grooveherdr`), which doesn't type into
       the user's chat. Every message `send` delivers ends with both, in that order (#122). Refuses (exit 2) when the grooveherdr is asking the
       user something, or someone is typing in its input.
  drafts [--json]
       Every Claude session whose input line holds text not sent yet, one per line ("<where>: <text>"), and exits 1
       if there is any. A herdr restart, or closing the pane, loses that text: restart_herdr.py and the board check
       this first.

Python 3.9, standard library only.
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import herdr_call, herdr_json  # noqa: E402

ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
CUT_OFF = re.compile(r"\x1b(\[[0-9;?]*[ -/]*)?$")  # an escape sequence the screen read cut off at the end of a line
SGR = re.compile(r"\x1b\[([0-9;]*)m")
ADDS = "the grooveherdr adds: "


class Refused(Exception):
    pass


class Ambiguous(Refused):
    pass


def compose(said, said_at=None, who="the user", adds="", record=""):
    """The message, or Refused: the user's words verbatim (quoted line by line, so nothing reads as the
    grooveherdr's), then the grooveherdr's own words, then where the decision is recorded."""
    if not (said or "").strip():
        raise Refused("no words from the user to relay: the relay carries the user's words, verbatim")
    if not (record or "").strip():
        raise Refused("say where the decision is recorded (--record <link or path>, or --record none)")
    when = said_at or datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    lines = ["From {}, {}:".format(who or "the user", when)]
    lines += ["> " + l if l.strip() else ">" for l in said.strip("\n").splitlines()]
    if (adds or "").strip():
        lines += ["", ADDS + adds.strip()]
    lines += ["", "Recorded: " + ("nowhere yet" if record.strip().lower() == "none" else record.strip())]
    return "\n".join(lines)


COORDINATOR = "grooveherdr"


def reply_command():
    """The command a session runs to answer the grooveherdr: grooveherdr's runner, which finds the plugin wherever
    herdr installed it, so it works from any groovespace."""
    try:
        import os
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import runner
        path = runner.runner_path()
        # sessions run it with their Bash tool: sh, or Git Bash on Windows, where the runner is run.py and needs Python
        command = " ".join('"{}"'.format(x) for x in runner.runner_argv(path))
        return '{} relay.py reply "<your answer>"'.format(command) if os.path.isfile(path) else ""
    except Exception:
        return ""


def reply_hint():
    """How a session answers the grooveherdr: Claude Code's own session messaging first, which reaches it as a
    labelled message from another session rather than typed into the user's chat; the reply command when that isn't
    there."""
    hint = ("To answer the grooveherdr, send a message to the session named `{}` with Claude Code's session messaging "
            "(SendMessage).".format(COORDINATOR))
    command = reply_command()
    return hint + (" If you can't, run: " + command if command else "")


def caller():
    """Where this session is, in words: its tab and space, from $HERDR_PANE_ID."""
    import os
    pane = os.environ.get("HERDR_PANE_ID", "")
    me = next((a for a in herdr_json("agent", "list").get("agents", []) if a.get("pane_id") == pane), None)
    if not me:
        return "a session" + (" ({})".format(pane) if pane else "")
    tabs = {t.get("tab_id"): t.get("label") or "" for t in herdr_json("tab", "list").get("tabs", [])}
    tab = tabs.get(me.get("tab_id"), "")
    return "the session in {}{}".format(tab if tab and not tab.isdigit() else me.get("name") or pane,
                                        " ({})".format(space_labels().get(me.get("workspace_id"), "")) if
                                        me.get("workspace_id") else "")


def reply(text, dry_run=False):
    """A session's answer to the grooveherdr, marked as not the user's words."""
    import os
    if not (text or "").strip():
        raise Refused("nothing to say")
    target = find(COORDINATOR)
    if not target:
        raise Refused("no grooveherdr session in this herdr")
    if target.get("pane_id") == os.environ.get("HERDR_PANE_ID"):
        raise Refused("this is the grooveherdr itself")
    if target.get("agent_status") == "blocked":
        raise Refused("the grooveherdr is asking the user something; try again once that's answered")
    if unsent(screen_of(target["pane_id"])):
        raise Refused("someone is typing in the grooveherdr's input; try again in a minute")
    message = "From {}, {}, not from the user:\n".format(caller(), datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))
    message += "\n".join("> " + l if l.strip() else ">" for l in text.strip("\n").splitlines())
    if dry_run:
        print("would send to the grooveherdr ({}):\n{}".format(target["pane_id"], message))
        return
    if not herdr_call("agent", "prompt", target["pane_id"], message)[0]:
        raise Refused("herdr didn't take the message")
    print("sent to the grooveherdr ({})".format(target["pane_id"]))


def _grey(params, i):
    """Whether the colour at params[i] (38;5;n or 38;2;r;g;b) is a grey, and how many params it takes."""
    try:
        if params[i + 1] == 5:
            n = params[i + 2]
            return n == 8 or 237 <= n <= 250, 3
        if params[i + 1] == 2:
            rgb = params[i + 2:i + 5]
            return len(rgb) == 3 and max(rgb) - min(rgb) <= 24 and 64 <= sum(rgb) / 3 <= 192, 5
    except IndexError:
        pass
    return False, 1


def undimmed(line):
    """The text of a line, its ANSI codes gone, without what's drawn faint (SGR 2, until 22, 0 or `m`) or in a grey
    foreground (90, 38;5;8, a 38;5 or 38;2 grey, until another foreground, 39 or 0): Claude Code's placeholder."""
    out, faint, grey, at = [], False, False, 0
    for m in ANSI.finditer(line):
        if not (faint or grey):
            out.append(line[at:m.start()])
        at = m.end()
        sgr = SGR.fullmatch(m.group())
        if not sgr:
            continue
        params = [int(p) if p.isdigit() else 0 for p in sgr.group(1).split(";")]
        i = 0
        while i < len(params):
            p, step = params[i], 1
            if p == 0:
                faint = grey = False
            elif p == 2:
                faint = True
            elif p == 22:
                faint = False
            elif p == 90:
                grey = True
            elif p in (38, 48):
                is_grey, step = _grey(params, i)
                if p == 38:
                    grey = is_grey
            elif 30 <= p <= 37 or 91 <= p <= 97 or p == 39:
                grey = False
            i += step
    if not (faint or grey):
        out.append(line[at:])
    return "".join(out)


# the footer Claude Code draws under a question or a confirmation: "↑/↓ to navigate · enter to select · esc to cancel",
# "enter to submit · ctrl+g to edit in Notepad · esc to cancel", "enter to confirm · esc to cancel"
MENU = re.compile(r"(?mi)\benter to (?:select|submit|confirm)\b.*\besc to cancel")


def unsent(screen):
    """Text typed into a Claude Code input line and not sent yet, from `herdr agent read --source visible --ansi`.
    The input line is the last `❯` line on screen. Claude Code's own suggestion there is drawn dim or grey, and isn't
    text anyone typed. Never raises (#91): a `❯` that is itself dim leaves nothing typed.
    A question (AskUserQuestion) or a confirmation open on screen counts too, as "(a question is open: <option>)":
    herdr can list such a session as idle or done, and with the free-text option highlighted its empty field is drawn
    dim, so it looked free; the watch's `/rename` and its Enter went in as the question's answer (#96). Only a footer
    below the last `❯` counts: a question's footer sits under its highlighted option, while the same words in the
    conversation sit above an idle session's input line."""
    rows = ANSI.sub("", screen or "").splitlines()
    marks = [i for i, l in enumerate(rows) if "❯" in l]
    if MENU.search("\n".join(rows[marks[-1]:] if marks else rows)):  # anything typed, and its Enter, would answer it
        return "(a question is open{})".format(": " + rows[marks[-1]].split("❯", 1)[1].strip() if marks else "")
    lines = [l for l in (screen or "").splitlines() if "❯" in ANSI.sub("", l)]
    if not lines:
        return ""
    # a screen read can end mid-escape (`❯ \x1b[`): that's not text anyone typed (#95)
    parts = undimmed(CUT_OFF.sub("", lines[-1])).split("❯", 1)
    if len(parts) < 2:
        return ""
    return parts[1].replace("\xa0", " ").strip()


def matches(target, agents, tabs, spaces=None):
    """Every herdr agent a target names. A pane id, an agent name or a Claude session id names one. A tab label can
    name several: two spaces can each have a tab with that label, so `<space>/<tab label>` picks one.
    spaces: {workspace_id: label}."""
    raw = (target or "").strip()
    t = raw.lower()
    for a in agents:
        session = ((a.get("agent_session") or {}).get("value") or "").lower()
        if a.get("pane_id") == raw or (a.get("name") or "").lower() == t or (session and session == t):
            return [a]

    def by_label(label, in_spaces=None):
        ids = {x.get("tab_id") for x in tabs if (x.get("label") or "").strip().lower() == label
               and (in_spaces is None or x.get("workspace_id") in in_spaces)}
        return [a for a in agents if a.get("tab_id") in ids]

    space, slash, label = t.rpartition("/")
    if slash and spaces:
        named = {k for k, v in spaces.items() if (v or "").strip().lower() == space.strip()}
        if named:
            return by_label(label.strip(), named)
    return by_label(t)


def ambiguity(target, found, tabs, spaces=None):
    """What to say when a target names several sessions: each as <space>/<tab label>."""
    labels = {x.get("tab_id"): x.get("label") or "" for x in tabs}
    names = ["{}/{}".format((spaces or {}).get(a.get("workspace_id"), a.get("workspace_id") or "?"),
                            labels.get(a.get("tab_id"), a.get("name") or a.get("pane_id"))) for a in found]
    return "{} names {} sessions ({}); say which, as <space>/<tab label>".format(target, len(found), ", ".join(names))


def lookup(target, agents, tabs, spaces=None):
    """The one agent a target names, or None; Ambiguous when it names several."""
    found = matches(target, agents, tabs, spaces)
    if len(found) > 1:
        raise Ambiguous(ambiguity(target, found, tabs, spaces))
    return found[0] if found else None


def space_labels():
    return {w.get("workspace_id"): w.get("label") or "" for w in herdr_json("workspace", "list").get("workspaces", [])}


def find(target):
    """The herdr agent a target names (see matches), or None. Refuses a target that names several."""
    return lookup(target, herdr_json("agent", "list").get("agents", []), herdr_json("tab", "list").get("tabs", []),
                  space_labels())


def screen_of(pane):
    try:
        return subprocess.run(["herdr", "agent", "read", pane, "--source", "visible", "--lines", "20", "--ansi"],
                              capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=15, stdin=subprocess.DEVNULL).stdout
    except Exception:
        return ""


def drafts():
    """Every Claude session whose input line holds text not sent yet: [{pane_id, name, tab, space, text}]."""
    tabs = {t.get("tab_id"): (t.get("label") or "") for t in herdr_json("tab", "list").get("tabs", [])}
    spaces = {w.get("workspace_id"): (w.get("label") or "") for w in herdr_json("workspace", "list").get("workspaces", [])}
    found = []
    for a in herdr_json("agent", "list").get("agents", []):
        if (a.get("agent") or "claude") != "claude" or not a.get("pane_id"):
            continue
        try:
            text = unsent(screen_of(a["pane_id"]))
        except Exception:  # one unreadable screen doesn't stop the others being checked (#91)
            continue
        if text:
            tab = tabs.get(a.get("tab_id"), "")
            found.append({"pane_id": a["pane_id"], "name": a.get("name") or "", "space": spaces.get(a.get("workspace_id"), ""),
                          "tab": "" if tab.isdigit() else tab, "text": text})
    return found


def place(d):
    """Where a draft is, in words: the tab (or the session's name, or its pane) and its space."""
    name = d.get("tab") or d.get("name") or d.get("pane_id")
    return "{} in {}".format(name, d["space"]) if d.get("space") else name


def describe(found, limit=60):
    return "; ".join("{} ({!r})".format(place(d), d["text"][:limit]) for d in found)


def ready(target):
    """(agent, why not): the target's agent when a message can go in now."""
    agent = find(target)
    if not agent:
        raise Refused("no session called {}".format(target))
    if agent.get("agent_status") == "blocked":
        raise Refused("{} is asking something; that needs the user, not a message".format(target))
    typed = unsent(screen_of(agent["pane_id"]))
    if typed:
        raise Refused("{} has unsent text in its input ({!r}); not sending over it".format(target, typed[:80]))
    return agent


def main():
    ap = argparse.ArgumentParser(description="Relay the user's words to another session, in the relay format.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("send")
    s.add_argument("--to", required=True)
    s.add_argument("--said", default="", help="the user's words, verbatim")
    s.add_argument("--said-at", help="when the user said it (default: now)")
    s.add_argument("--from", dest="who", default="the user", help="who said it (default: the user)")
    s.add_argument("--adds", default="", help="the grooveherdr's own words, kept apart")
    s.add_argument("--record", default="", help="where the decision is recorded, or none")
    s.add_argument("--decision", help="send a recorded decision: its words, date and who said it, and it's the record")
    s.add_argument("--in", dest="where", default=".", help="the groovespace whose decisions record has --decision")
    s.add_argument("--dry-run", action="store_true")
    i = sub.add_parser("input")
    i.add_argument("target")
    d = sub.add_parser("drafts")
    d.add_argument("--json", action="store_true")
    r = sub.add_parser("reply")
    r.add_argument("text")
    r.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    try:
        if a.cmd == "reply":
            reply(a.text, a.dry_run)
            return
        if a.cmd == "drafts":
            found = drafts()
            print(json.dumps(found, indent=2) if a.json else "\n".join("{}: {}".format(place(x), x["text"]) for x in found))
            sys.exit(1 if found else 0)
        if a.cmd == "input":
            agent = find(a.target)
            if not agent:
                raise Refused("no session called {}".format(a.target))
            typed = unsent(screen_of(agent["pane_id"]))
            print(typed)
            sys.exit(1 if typed else 0)
        if a.decision:
            import os
            import subprocess as sp
            import records
            where = os.path.abspath(a.where)
            top = sp.run(["git", "-C", where, "rev-parse", "--show-toplevel"], capture_output=True, text=True)
            # realpath: git writes C:/Users/... on Windows, and the record's path went out as C:/Users/...\.groove\...
            root = os.path.realpath(top.stdout.strip()) if top.returncode == 0 and top.stdout.strip() else where
            d = records.decision(root, a.decision)
            if not d:
                raise Refused("no decision {} in {}".format(a.decision, records.path_of(root)))
            if a.said:
                raise Refused("--decision brings the user's words; don't give --said as well")
            a.said, a.said_at, a.who = d["said"], d["date"], d["by"] or a.who
            a.record = a.record or "{} in {}".format(d["id"], records.path_of(root))
        text = compose(a.said, a.said_at, a.who, a.adds, a.record)
        text += "\n\n" + reply_hint()
        agent = ready(a.to)
        if a.dry_run:
            print("would send to {} ({}):\n{}".format(a.to, agent["pane_id"], text))
            return
        if not herdr_call("agent", "prompt", agent["pane_id"], text)[0]:
            raise Refused("herdr didn't take the message for {}".format(a.to))
        print("sent to {} ({})".format(a.to, agent["pane_id"]))
    except Refused as e:
        print("relay: not sent: {}".format(e), file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
