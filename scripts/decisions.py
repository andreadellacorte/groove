#!/usr/bin/env python3
"""groove's decisions record: the user's decisions in their own words, in .groove/memory/decisions.md.

A decision is said once, by the user, and then quoted by its ID (D-0003) wherever it travels: a brief, a relay,
a task's `decisions:` field. Nobody restates or paraphrases it, so the agent doing the work reads what the user
actually said. A deviation (doing something else for now, on purpose) is written down under the decision, with a
date to review it.

  add --title T --said "<the user's words, verbatim>" [--by WHO] [--at "YYYY-MM-DD HH:MM"] [--supersedes D-x]
      [--source WHERE]                              prints the new ID; refuses without the user's words
  deviate D-x --what "<what's done differently, and why>" --review YYYY-MM-DD [--on YYYY-MM-DD]
  review D-x [--n N] (--close "<note>" | --next YYYY-MM-DD)
                                                    close a deviation, or move its review date (the first open one,
                                                    or number N)
  show D-x [--json]                                 one decision, with the user's words verbatim
  list [--all] [--json]                             the active decisions (--all: superseded ones too)
  due [--today YYYY-MM-DD] [--json]                 open deviations whose review date has come
  since YYYY-MM-DD [--json]                         decisions recorded on or after a day

The file is created on first use. Exit codes: 0 done, 1 refused or not found (with a message). Python 3.9,
standard library only.
"""
import argparse
import datetime
import json
import os
import re
import sys

PLUGIN_ROOT = os.environ.get("CLAUDE_PLUGIN_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PLUGIN_ROOT, "lib"))
from groove import DECISION, decisions_path, deviations_due, parse_decisions, project_root, read  # noqa: E402

HEADER = ("# Decisions\n\nThe user's decisions, in their own words, newest last. Recorded with /groove:decision; "
          "quote them by ID instead of restating them.\n")


def today():
    return datetime.date.today().isoformat()


def valid_day(value, what):
    try:
        datetime.date.fromisoformat(value)
    except (TypeError, ValueError):
        sys.exit("decisions: {} takes YYYY-MM-DD, got {}".format(what, value))
    return value


def load(root):
    path = decisions_path(root)
    return path, read(path)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text if text.endswith("\n") else text + "\n")


def block(text, did):
    """(start, end) of a decision's block in the file, or exit when there's no such decision."""
    heads = list(DECISION.finditer(text))
    for i, m in enumerate(heads):
        if m.group(1).lower() == did.lower():
            return m.start(), heads[i + 1].start() if i + 1 < len(heads) else len(text)
    sys.exit("decisions: no decision {}".format(did))


def quote(words):
    return "\n".join("> " + l if l.strip() else ">" for l in words.strip("\n").splitlines())


def cmd_add(root, a):
    if not (a.said or "").strip():
        sys.exit("decisions: no words from the user: a decision is recorded in the user's own words (--said)")
    if not (a.title or "").strip():
        sys.exit("decisions: give it a short title (--title)")
    path, text = load(root)
    existing = parse_decisions(text)
    if a.supersedes and not any(d["id"].lower() == a.supersedes.lower() for d in existing):
        sys.exit("decisions: no decision {} to supersede".format(a.supersedes))
    nums = [int(d["id"].split("-")[1]) for d in existing]
    did = "D-{:04d}".format(max(nums, default=0) + 1)
    when = a.at or datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    lines = ["## {} — {}".format(did, a.title.strip()),
             "- date: {} · by: {} · status: active".format(when, a.by or "the user")]
    if a.supersedes:
        lines.append("- supersedes: {}".format(a.supersedes.upper()))
    if a.source:
        lines.append("- source: {}".format(a.source.strip()))
    new = "\n".join(lines) + "\n\n" + quote(a.said) + "\n"
    if a.supersedes:
        start, end = block(text, a.supersedes)
        part = re.sub(r"status: active\b", "status: superseded by " + did, text[start:end], count=1)
        text = text[:start] + part + text[end:]
    text = (text.rstrip("\n") + "\n\n" if text.strip() else HEADER + "\n") + new
    write(path, text)
    print(did)


def cmd_deviate(root, a):
    if not (a.what or "").strip():
        sys.exit("decisions: say what's done differently, and why (--what)")
    path, text = load(root)
    start, end = block(text, a.id)
    part = text[start:end].rstrip("\n")
    line = "- {}: {} · review {} · open".format(valid_day(a.on or today(), "--on"), a.what.strip(),
                                               valid_day(a.review, "--review"))
    part += ("\n" if "\n### Deviations" in part else "\n\n### Deviations\n") + line
    text = text[:start] + part + "\n" + ("\n" + text[end:].lstrip("\n") if text[end:].strip() else "")
    write(path, text)
    print("{}: deviation recorded, review {}".format(a.id.upper(), a.review))


def cmd_review(root, a):
    path, text = load(root)
    start, end = block(text, a.id)
    d = next(x for x in parse_decisions(text[start:end]))
    open_ones = [v for v in d["deviations"] if v["state"] == "open"]
    target = next((v for v in d["deviations"] if v["n"] == a.n), None) if a.n else (open_ones[0] if open_ones else None)
    if not target or target["state"] != "open":
        sys.exit("decisions: {} has no open deviation{}".format(a.id.upper(), " {}".format(a.n) if a.n else ""))
    old = "- {}: {} · review {} · open".format(target["date"], target["what"], target["review"])
    if a.close is not None:
        new = "- {}: {} · review {} · closed {}: {}".format(target["date"], target["what"], target["review"], today(),
                                                            a.close.strip() or "reviewed")
    else:
        new = "- {}: {} · review {} · open".format(target["date"], target["what"], valid_day(a.next, "--next"))
    part = text[start:end].replace(old, new, 1)
    write(path, text[:start] + part + text[end:])
    print("{}: deviation {} {}".format(a.id.upper(), target["n"], "closed" if a.close is not None else "moved to " + a.next))


def show(d):
    lines = ["{} — {}".format(d["id"], d["title"]), "said {} by {} · {}".format(d["date"], d["by"] or "the user", d["status"])]
    if d["supersedes"]:
        lines.append("supersedes " + d["supersedes"])
    lines += ["", quote(d["said"])]
    for v in d["deviations"]:
        lines.append("deviation {} ({}): {} · review {}{}".format(v["n"], v["date"], v["what"], v["review"],
                                                                  "" if v["state"] == "open" else " · closed " + v["closed"]))
    return "\n".join(lines)


def cmd_show(root, a):
    d = next((x for x in parse_decisions(load(root)[1]) if x["id"].lower() == a.id.lower()), None)
    if not d:
        sys.exit("decisions: no decision {}".format(a.id))
    print(json.dumps(d, indent=2) if a.json else show(d))


def cmd_list(root, a):
    ds = [d for d in parse_decisions(load(root)[1]) if a.all or d["status"] == "active"]
    if a.json:
        print(json.dumps(ds, indent=2))
        return
    for d in ds:
        print("{}  {}  {}{}".format(d["id"], d["date"][:10], d["title"], "" if d["status"] == "active" else "  (" + d["status"] + ")"))
    if not ds:
        print("no decisions recorded" if not a.all else "no decisions")


def cmd_due(root, a):
    due = deviations_due(parse_decisions(load(root)[1]), valid_day(a.today or today(), "--today"))
    if a.json:
        print(json.dumps([{"id": d["id"], "title": d["title"], **v} for d, v in due], indent=2))
        return
    for d, v in due:
        print("{} deviation {}: {} (review {})".format(d["id"], v["n"], v["what"], v["review"]))


def cmd_since(root, a):
    day = valid_day(a.day, "the day")
    ds = [d for d in parse_decisions(load(root)[1]) if d["date"][:10] >= day]
    if a.json:
        print(json.dumps(ds, indent=2))
        return
    for d in ds:
        print("{}  {}  {}".format(d["id"], d["date"][:10], d["title"]))


def main():
    ap = argparse.ArgumentParser(description="groove's decisions record: the user's decisions, in their own words.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("add")
    p.add_argument("--title")
    p.add_argument("--said", help="the user's words, verbatim")
    p.add_argument("--by")
    p.add_argument("--at", help='when they said it, "YYYY-MM-DD HH:MM" (default: now)')
    p.add_argument("--supersedes")
    p.add_argument("--source")
    p = sub.add_parser("deviate")
    p.add_argument("id")
    p.add_argument("--what")
    p.add_argument("--review", required=True)
    p.add_argument("--on")
    p = sub.add_parser("review")
    p.add_argument("id")
    p.add_argument("--n", type=int)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--close")
    g.add_argument("--next")
    for name in ("show",):
        p = sub.add_parser(name)
        p.add_argument("id")
        p.add_argument("--json", action="store_true")
    p = sub.add_parser("list")
    p.add_argument("--all", action="store_true")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("due")
    p.add_argument("--today")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("since")
    p.add_argument("day")
    p.add_argument("--json", action="store_true")
    a = ap.parse_args()
    root = project_root()
    if not os.path.exists(os.path.join(root, ".groove", "index.md")):
        sys.exit("decisions: {} isn't set up for groove (no .groove/index.md)".format(root))
    {"add": cmd_add, "deviate": cmd_deviate, "review": cmd_review, "show": cmd_show, "list": cmd_list,
     "due": cmd_due, "since": cmd_since}[a.cmd](root, a)


if __name__ == "__main__":
    main()
