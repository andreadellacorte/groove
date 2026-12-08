#!/usr/bin/env python3
"""Read a groovespace's decisions record (.groove/memory/decisions.md, written by groove's /groove:decision and
scripts/decisions.py), for the relay, timed prompts and the daily brief. Read-only, and self-contained: grooveherdr
doesn't import groove's code. The format is groove's:

    ## D-0003 — <short title>
    - date: 2026-12-08 12:00 · by: the user · status: active
    > the user's words, verbatim
    ### Deviations
    - 2026-12-08: <what's done differently> · review 2026-12-22 · open

Python 3.9, standard library only.
"""
import os
import re

DECISION = re.compile(r"^## (D-\d+) — (.*)$", re.M)
DEVIATION = re.compile(r"^- (\d{4}-\d{2}-\d{2}): (.*) · review (\d{4}-\d{2}-\d{2}) · (open|closed)")


def path_of(root):
    return os.path.join(root, ".groove", "memory", "decisions.md")


def decisions(root):
    """[{id, title, date, by, status, said, deviations: [{what, review, state}]}] in file order; [] without a file."""
    try:
        with open(path_of(root), encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return []
    out, heads = [], list(DECISION.finditer(text))
    for i, m in enumerate(heads):
        block = text[m.end():heads[i + 1].start() if i + 1 < len(heads) else len(text)]
        body, _, devs = block.partition("\n### Deviations")
        d = {"id": m.group(1), "title": m.group(2).strip(), "date": "", "by": "", "status": "active", "said": "",
             "deviations": []}
        said = []
        for line in body.splitlines():
            if line.startswith("- "):
                for part in line[2:].split(" · "):
                    key, sep, value = part.partition(": ")
                    if sep and key.strip() in ("date", "by", "status"):
                        d[key.strip()] = value.strip()
            elif line.startswith(">"):
                said.append(line[2:] if line.startswith("> ") else line[1:])
        d["said"] = "\n".join(said).strip("\n")
        d["deviations"] = [{"what": v.group(2), "review": v.group(3), "state": v.group(4)}
                           for v in (DEVIATION.match(l.strip()) for l in devs.splitlines()) if v]
        out.append(d)
    return out


def decision(root, did):
    return next((d for d in decisions(root) if d["id"].lower() == (did or "").strip().lower()), None)


def due(root, today):
    """Open deviations whose review date has come: ["D-0003: <what> (review YYYY-MM-DD)"]."""
    return ["{}: {} (review {})".format(d["id"], v["what"], v["review"])
            for d in decisions(root) for v in d["deviations"] if v["state"] == "open" and v["review"] <= today]


def since(root, day):
    """Decisions recorded on or after a day: ["D-0007 <title>"]."""
    return ["{} {}".format(d["id"], d["title"]) for d in decisions(root) if d["date"][:10] >= day]
