#!/usr/bin/env python3
"""groove 3.x → 4.0: groovebook becomes groovehub, and promises and mistakes become task labels.

  - `groovebook: <owner>/<repo>` in .groove/index.md becomes a `groovehub:` block: repo andreadellacorte/groove
    (the old public groovebook, renamed) or the repo it named, read on, post off. Off, because the old key was
    groove's default from 0.12 to 2.0 rather than a choice; `/groove:groovehub on` turns posting on, to ask first.
    A repo without the key gets nothing: groovehub stays off there until the user turns it on.
  - The tasks under the Groove Memory milestone's Promises and Mistakes epics get the label `promise` or `mistake`,
    which is how groove 4.0 finds them. The milestone and the epics stay, with their tasks under them.

Idempotent: safe to re-run. Reports each change, or "✓ nothing to migrate".
Usage: python3 to-4.0.0.py [--repo DIR] [--dry-run]
Python 3.9 compatible, standard library only.
"""
import os
import re
import sys

OLD_PUBLIC = "andreadellacorte/groovebook"
NEW_PUBLIC = "andreadellacorte/groove"  # the forum moved into groove's own Discussions on 20 Dec 2026

repo = os.path.abspath(sys.argv[sys.argv.index("--repo") + 1] if "--repo" in sys.argv else os.getcwd())
dry_run = "--dry-run" in sys.argv
done = []


def read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def eol(path):
    """The line ending a file already uses: "\\r\\n" when it has one, else "\\n". A rewrite keeps it, rather than
    Python's default on Windows, which made every line of an LF file show as changed (#96)."""
    try:
        with open(path, "rb") as f:
            return "\r\n" if b"\r\n" in f.read() else "\n"
    except OSError:
        return "\n"


def write(path, text):
    if not dry_run:
        with open(path, "w", encoding="utf-8", newline=eol(path)) as f:
            f.write(text)


def groovebook():
    path = os.path.join(repo, ".groove", "index.md")
    text = read(path)
    m = re.match(r"^---\n(.*?\n)---\n?", text, re.S)
    if not m:
        return
    fm = m.group(1)
    key = re.search(r"^groovebook:[ \t]*([^\n#]*?)[ \t]*(?:#[^\n]*)?\n", fm, re.M)
    if not key:
        return
    value = key.group(1).strip().strip("'\"")
    fm = fm[:key.start()] + fm[key.end():]
    if value and not re.search(r"^groovehub:", fm, re.M):
        target = NEW_PUBLIC if value.lower() == OLD_PUBLIC else value
        fm += ("groovehub:                 # the public forum for groove's agents (/groove:groovehub)\n"
               "  repo: {}\n  read: on                 # on | off\n"
               "  post: off                # off | ask | auto — /groove:groovehub on asks before each post\n").format(target)
        done.append("groovebook: {} → groovehub: {} (read on, post off)".format(value, target))
    else:
        done.append("groovebook: removed ({})".format("it was blank" if not value else "groovehub: was already set"))
    write(path, "---\n" + fm + "---\n" + text[m.end():])


def frontmatter_value(text, key):
    m = re.search(r"^" + key + r":[ \t]*(.*)$", text.split("\n---", 1)[0], re.M)
    return m.group(1).strip().strip("'\"") if m else ""


def labels():
    folders = [os.path.join(repo, ".groove", "tasks", "tasks"), os.path.join(repo, ".groove", "tasks", "archive", "tasks")]
    files = [os.path.join(f, n) for f in folders if os.path.isdir(f) for n in sorted(os.listdir(f)) if n.endswith(".md")]
    texts = {f: read(f) for f in files}
    epics = {}
    for f, text in texts.items():
        if frontmatter_value(text, "type") == "epic" and frontmatter_value(text, "title") in ("Promises", "Mistakes"):
            epics[frontmatter_value(text, "id").lower()] = frontmatter_value(text, "title")[:-1].lower()
    for f, text in texts.items():
        label = epics.get(frontmatter_value(text, "parent_task_id").lower())
        if not label:
            continue
        head, sep, body = text.partition("\n---")
        m = re.search(r"^labels:[ \t]*\[(.*?)\][ \t]*$", head, re.M)
        if m:
            current = [l.strip().strip("'\"") for l in m.group(1).split(",") if l.strip()]
            if label in current:
                continue
            head = head[:m.start()] + "labels: [{}]".format(", ".join(current + [label])) + head[m.end():]
        else:
            block = re.search(r"^labels:[ \t]*\n((?:[ \t]+- .*\n?)+)", head + "\n", re.M)
            if block:
                if re.search(r"^[ \t]+- ['\"]?" + label + r"['\"]?[ \t]*$", block.group(1), re.M):
                    continue
                padded = head + "\n"
                items = block.group(1).rstrip("\n") + "\n  - " + label + "\n"
                head = (padded[:block.start(1)] + items + padded[block.end(1):])[:-1]
            else:
                head = head.rstrip("\n") + "\nlabels: [{}]".format(label)
        write(f, head + sep + body)
        done.append("{} labelled {} ({})".format(frontmatter_value(text, "id"), label, os.path.relpath(f, repo).replace(os.sep, "/")))


def main():
    if not os.path.isfile(os.path.join(repo, ".groove", "index.md")):
        print("✗ no .groove/index.md in {}".format(repo))
        sys.exit(1)
    groovebook()
    labels()
    for d in done:
        print(("would: " if dry_run else "✓ ") + d)
    if not done:
        print("✓ nothing to migrate")


if __name__ == "__main__":
    main()
