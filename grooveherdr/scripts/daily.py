#!/usr/bin/env python3
"""grooveherdr's day across every groovespace: one brief in the morning, one close at night, written by the
grooveherdr in its home's daily log. groove's own /groove:daily-start and -end still work per repo.

  gather start|end [--day YYYY-MM-DD] [--json]
        start: for each groovespace, what needs the user (open tasks labelled `needs-you`: one action only they
        can do, such as a slash command in a session's tab), the last day it logged (its Work log headings), what's
        In Progress, the next few ready tasks, what's blocked, agents asking or unread, and whether it's behind.
        end lists the open `needs-you` tasks too (#112).
        end: for each groovespace, today's commits, the tasks Done today with their Final Summaries, today's Work
        log headings, what's still In Progress, and uncommitted files.
  fill [--day YYYY-MM-DD]
        at the close: a groovespace that had commits or Done tasks today but no Work log entry gets one in today's
        log (`### Day summary — from the grooveherdr`), committed alone (`git commit -- <log>`). A log that's
        already uncommitted, or one .gitignore keeps out of git, is written but not committed. Never the home.
        start also gives, for each groovespace with groove 4.0, the open entries of the dreams written since the
        last brief (`dreams`: what they noticed; `wonders`: the questions they wondered about), and groovehub's counts (`groovehub`: drafts ready and blocked by the scrub, new
        threads, replies to ours), read from the files (groovetools.py).
  write start|end --file PATH [--day YYYY-MM-DD]
        put the brief (start) or the close (end) from PATH into the home's daily log, once a day each (a marker
        says it's there), and commit that log alone.
  due [--now HH:MM] [--json]
        which of start and end is due in the home: start after the day starts (default 08:00) until a brief is
        written, end after the day ends (default 18:00) until a close is written, on the days `daily_days` names
        (weekdays by default; `watch.py config --daily-days`). The watch's tick uses it.

The home is the grooveherdr session's home (`space.py config --home`). Python 3.9, standard library only.
"""
import argparse
import datetime
import glob
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import groovespaces  # noqa: E402
from common import commit_message, read, weekdays_of  # noqa: E402

BRIEF, CLOSE = "<!-- grooveherdr:brief -->", "<!-- grooveherdr:close -->"
FILL = "### Day summary — from the grooveherdr"
NEEDS_YOU = "needs-you"  # a task label: blocked on one action only the user can do (#112)
PRIORITY = {"critical": 0, "high": 1, "normal": 2, "": 2, "low": 3, "deferred": 4}
MEMORY_TITLES = {"Groove Memory", "Promises", "Mistakes"}
MEMORY_LABELS = {"promise", "mistake"}  # groove 4.0 keeps promises and mistakes as labelled tasks
DREAMS_SHOWN = 6  # open dream entries a groovespace gives the brief, newest first
WONDERS_SHOWN = 3  # and wonders (kind: wonder), which the brief shows one of
TEMPLATE = "# {day}\n\n## Plan for today\n\n- \n\n## Work log\n\n"


def git(root, *args, timeout=20):
    try:
        p = subprocess.run(["git", "-C", root] + list(args), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout,
                           stdin=subprocess.DEVNULL)
        return p.returncode, p.stdout
    except Exception as e:
        return 1, str(e)


# ---------------------------------------------------------------- a groovespace's own records

def field(text, key):
    """A top-level frontmatter value: on one line, a plain value that goes on in indented lines, a quoted one that
    closes on a later line, or a block scalar (`key: >-` then indented lines, as Backlog.md writes a long title)."""
    m = re.search(r"^{}:[ \t]*(.*)$".format(re.escape(key)), text, re.M)
    if not m:
        return ""
    v = m.group(1).strip()
    more = []
    for line in text[m.end():].split("\n")[1:]:
        if line.strip() and not line[:1].isspace():
            break
        more.append(line.strip())
    while more and not more[-1]:
        more.pop()
    if re.match(r"^[|>][+-]?[1-9]?[+-]?([ \t]+#.*)?$", v):
        if v[0] == "|":
            return "\n".join(more)
        parts = []  # folded: a line break is a space, an empty line a line break
        for line in more:
            parts.append("\n" if not line else (" " + line if parts and parts[-1] != "\n" else line))
        return "".join(parts).strip()
    if more and (v[:1] not in "'\"[" or not (len(v) >= 2 and v.endswith(v[0]))):
        v = " ".join([v] + [l for l in more if l])
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
        return v[1:-1].replace("''", "'") if v[0] == "'" else re.sub(r'\\(["\\/])', r"\1", v[1:-1])
    return v


def list_field(text, key):
    m = re.search(r"^{}:[ \t]*\[(.*?)\]".format(re.escape(key)), text, re.M)
    if m:
        return [x.strip().strip("'\"") for x in m.group(1).split(",") if x.strip()]
    m = re.search(r"^{}:[ \t]*\n((?:[ \t]*-[ \t].*\n)+)".format(re.escape(key)), text, re.M)
    return [l.split("-", 1)[1].strip().strip("'\"") for l in m.group(1).splitlines()] if m else []


def tasks_of(root):
    out = []
    for archived, folder in ((False, "tasks"), (True, os.path.join("archive", "tasks"))):
        for path in sorted(glob.glob(os.path.join(root, ".groove", "tasks", folder, "*.md"))):
            text = read(path)
            fm = re.match(r"---\n(.*?)\n---", text, re.S)
            if not fm:
                continue
            f = fm.group(1)
            summary = re.search(r"<!-- SECTION:FINAL_SUMMARY:BEGIN -->\n?(.*?)\n?<!-- SECTION:FINAL_SUMMARY:END -->",
                                text, re.S)
            out.append({"id": field(f, "id"), "title": field(f, "title"), "status": field(f, "status"),
                        "priority": field(f, "priority"), "type": field(f, "type"),
                        "parent": field(f, "parent_task_id"), "labels": list_field(f, "labels"),
                        "dependencies": list_field(f, "dependencies"),
                        "updated": field(f, "updated_date") or field(f, "created_date"),
                        "summary": summary.group(1).strip() if summary else "", "archived": archived,
                        "session": field(f, "session"), "repo": field(f, "repo"), "worktree": field(f, "worktree")})
    return out


def is_memory(t, by_id):
    """Promises and mistakes (labelled, since groove 4.0) and the Groove Memory tree groove kept them in before
    (the milestone, its epics, the tasks under them): not work."""
    if MEMORY_LABELS & {str(l).lower() for l in t.get("labels") or []}:
        return True
    seen = 0
    while t and seen < 5:
        if t["title"] in MEMORY_TITLES and t["type"] in ("milestone", "epic"):
            return True
        t, seen = by_id.get(t["parent"].lower()), seen + 1
    return False


def board(root):
    ts = tasks_of(root)
    by_id = {t["id"].lower(): t for t in ts}
    done = {t["id"].lower() for t in ts if t["status"].lower() == "done"}
    work = [t for t in ts if not t["archived"] and not is_memory(t, by_id) and t["type"] not in ("milestone", "epic")]
    key = lambda t: (PRIORITY.get(t["priority"].lower(), 2), t["id"])  # noqa: E731
    in_progress = sorted((t for t in work if t["status"] == "In Progress"), key=key)
    todo = sorted((t for t in work if t["status"] == "To Do" and "draft" not in t["labels"]), key=key)
    ready = [t for t in todo if all(d.lower() in done for d in t["dependencies"])]
    blocked = [dict(t, waits_on=[d for d in t["dependencies"] if d.lower() not in done]) for t in todo if t not in ready]
    return ts, by_id, in_progress, ready, blocked


def needs_you(ts):
    """Open tasks labelled needs-you, oldest first: each is one action only the user can do (#112)."""
    return [short(t) for t in sorted((t for t in ts if NEEDS_YOU in [l.lower() for l in t["labels"]]
                                      and t["status"].lower() != "done" and not t["archived"]), key=lambda t: t["id"])]


def log_path(root, day):
    return os.path.join(root, ".groove", "memory", "daily", day + ".md")


def work_log(root, day):
    """The `### ` headings under today's ## Work log."""
    text = read(log_path(root, day))
    m = re.search(r"^## Work log\s*\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    return [l[4:].strip() for l in (m.group(1) if m else "").splitlines() if l.startswith("### ")]


def threads(titles, keep=4):
    """A day's Work log threads in one short line: all of them when there are a few, else how many and the latest."""
    if not titles:
        return "no Work log entries"
    if len(titles) <= keep:
        return "; ".join(titles)
    return "{} threads, latest: {}".format(len(titles), "; ".join(titles[-keep:]))


def last_logged(root, before):
    days = sorted(os.path.basename(p)[:-3] for p in glob.glob(os.path.join(root, ".groove", "memory", "daily", "*.md"))
                  if re.match(r"\d{4}-\d{2}-\d{2}\.md$", os.path.basename(p)) and os.path.basename(p)[:-3] < before)
    return days[-1] if days else ""


def commits(root, day):
    code, out = git(root, "log", "--oneline", "--since={} 00:00".format(day), "--until={} 23:59:59".format(day))
    return out.strip().splitlines() if code == 0 and out.strip() else []


def short(t):
    return "{} {}".format(t["id"], t["title"])


# ---------------------------------------------------------------- commands

def spaces(include_home=True):
    groovespaces.refresh_marketplace()  # so `behind` knows about a release made since the last check
    report = groovespaces.collect(history=True)
    home = groovespaces.coordinator_home()
    return [g for g in report.get("groovespaces", []) if include_home or os.path.realpath(g["path"]) != home], home


def stale_sessions():
    """{groovespace root: ["name (groove X)", ...]}: sessions whose groove is older than the one installed for their
    groovespace, by version alone (check_resume.py's rule), so the brief can name them rather than say it can wait."""
    try:
        import check_resume
        from common import herdr_json
        claude = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
        found = check_resume.collect(None, claude, {"result": herdr_json("agent", "list")})
        return {os.path.realpath(r): e["stale"] for r, e in found.items() if e["stale"] and r != "(no groovespace)"}
    except Exception:
        return {}


def last_brief(home, before):
    """The last day before `before` whose home log has a brief, or ""."""
    days = sorted((os.path.basename(p)[:-3] for p in glob.glob(os.path.join(home or "", ".groove", "memory", "daily",
                                                                          "*.md"))), reverse=True)
    for d in days:
        if re.match(r"^\d{4}-\d{2}-\d{2}$", d) and d < before and BRIEF in read(log_path(home, d)):
            return d
    return ""


def dreams_and_hub(root, since):
    """(open dream entries since `since` that noticed something, its open wonders, groovehub's counts or None) for a
    groovespace with groove 4.0; ([], [], None) for one without."""
    import groovetools
    if not groovetools.groove_root(root):
        return [], [], None
    entries = [{k: e[k] for k in ("id", "kind", "title", "next", "seen")} for e in groovetools.dream_entries(root, since)]
    counts = groovetools.hub_counts(root)
    return ([e for e in entries if e["kind"] != "wonder"][:DREAMS_SHOWN],
            [e for e in entries if e["kind"] == "wonder"][:WONDERS_SHOWN], counts if counts["configured"] else None)


def gather(kind, day):
    gs, home = spaces()
    stale = stale_sessions() if kind == "start" else {}
    out = []
    for g in gs:
        root = g["path"]
        ts, by_id, in_progress, ready, blocked = board(root)
        agents = g.get("agents_detail", [])
        row = {"name": g["name"], "path": root, "home": os.path.realpath(root) == home,
               "groove": g.get("groove_version", ""),
               "needs_you": needs_you(ts),
               "coordinator": ", ".join((g.get("roles") or {}).get("coordinator") or []),  # #119
               "no_roles": bool(agents) and not any((g.get("roles") or {}).get(k) for k in ("coordinator", "loops",
                                                                                            "desks")),  # #155
               "in_progress": [short(t) for t in in_progress],
               "behind": g.get("needs_upgrade", []),
               "asking": [a.get("name") or a.get("title") or a["pane_id"] for a in agents if a.get("state") == "blocked"],
               "unread": [a.get("name") or a.get("title") or a["pane_id"] for a in agents if a.get("state") == "done"]}
        if kind == "start":
            import records
            since = last_brief(home, day) or (datetime.date.fromisoformat(day) - datetime.timedelta(days=7)).isoformat()
            row["dreams"], row["wonders"], row["groovehub"] = dreams_and_hub(root, since)
            last = last_logged(root, day)
            row.update(decisions_new=records.since(root, last or day), deviations_due=records.due(root, day),
                       stale=stale.get(os.path.realpath(root), []))
            row.update(last_day=last, last_day_log=work_log(root, last) if last else [],
                       ready=[short(t) for t in ready[:3]], more_ready=max(0, len(ready) - 3),
                       blocked=["{} (waits on {})".format(short(t), ", ".join(t["waits_on"])) for t in blocked])
        else:
            done_today = [t for t in ts if t["status"].lower() == "done" and t["updated"][:10] == day
                          and not is_memory(t, by_id)]
            row.update(commits=commits(root, day), work_log=work_log(root, day),
                       done=[{"task": short(t), "summary": t["summary"] or "(no Final Summary)",
                              "scrapped": "scrapped" in t["labels"]} for t in done_today],
                       uncommitted=g.get("uncommitted") or 0)
        out.append(row)
    return {"kind": kind, "day": day, "home": home, "groovespaces": out}


def text(report):
    lines = ["{} · {} groovespace{}".format("Brief" if report["kind"] == "start" else "Close", len(report["groovespaces"]),
                                           "" if len(report["groovespaces"]) == 1 else "s")]
    for g in report["groovespaces"]:
        lines.append("\n## {}{}{}".format(g["name"], " (home)" if g["home"] else "",
                                           " · groove " + g["groove"] if g.get("groove") else ""))
        if g.get("needs_you"):
            lines.append("needs you: " + "; ".join(g["needs_you"]))
        if g.get("coordinator"):
            lines.append("coordinator: " + g["coordinator"])
        elif g.get("no_roles"):
            lines.append("no roles set: propose them (`roles.py suggest`)")
        if report["kind"] == "start":
            if g["last_day"]:
                lines.append("last logged {}: {}".format(g["last_day"], threads(g["last_day_log"])))
            for label, items in (("in progress", g["in_progress"]), ("ready next", g["ready"]), ("blocked", g["blocked"])):
                if items:
                    lines.append("{}: {}".format(label, "; ".join(items)))
            if g["more_ready"]:
                lines.append("and {} more ready".format(g["more_ready"]))
            if g.get("decisions_new"):
                lines.append("decisions recorded: " + "; ".join(g["decisions_new"]))
            if g.get("deviations_due"):
                lines.append("deviations due for review: " + "; ".join(g["deviations_due"]))
            if g.get("stale"):
                lines.append("sessions on an older groove: {} (`check_resume.py --reload` moves the idle ones to the "
                             "installed one's hooks and skills; a restart or /clear brings the new context)".format(
                                 ", ".join(g["stale"])))
            for e in g.get("dreams") or []:
                lines.append("dreamt {} [{}] {} → {}".format(e["id"], e["kind"], e["title"], e["next"]))
            for e in g.get("wonders") or []:
                lines.append("wondered {} {} → {}".format(e["id"], e["title"], e["next"]))
            if g.get("groovehub"):
                h = g["groovehub"]
                lines.append("groovehub: {} draft(s) ready, {} blocked by the scrub, {} new thread(s), {} repl{} to "
                             "ours".format(h["drafts"], h["blocked"], h["threads_new"], h["replies"],
                                           "y" if h["replies"] == 1 else "ies"))
        else:
            lines.append("{} commit{} today; Work log: {}".format(len(g["commits"]), "" if len(g["commits"]) == 1 else "s",
                                                                 "; ".join(g["work_log"]) or "none"))
            for d in g["done"]:
                lines.append("done: {}{} — {}".format(d["task"], " (scrapped)" if d["scrapped"] else "", d["summary"]))
            if g["in_progress"]:
                lines.append("still in progress: " + "; ".join(g["in_progress"]))
            if g["uncommitted"]:
                lines.append("{} uncommitted file(s)".format(g["uncommitted"]))
        for label in ("asking", "unread", "behind"):
            if g[label]:
                lines.append("{}: {}".format(label, "; ".join(g[label])))
    return "\n".join(lines)


def commit_alone(root, path, message):
    rel = os.path.relpath(path, root)
    if git(root, "check-ignore", "-q", rel)[0] == 0:
        return "written (kept out of git by .gitignore)"
    git(root, "add", "--", rel)
    code, out = git(root, "commit", "-q", "-m", commit_message(root, message), "--", rel)
    return "written and committed" if code == 0 else "written, not committed ({})".format(out.strip()[:120])


def fill(day):
    gs, _ = spaces(include_home=False)
    lines = []
    for g in gs:
        root = g["path"]
        made = commits(root, day)
        ts, by_id, *_ = board(root)
        done_today = [t for t in ts if t["status"].lower() == "done" and t["updated"][:10] == day and not is_memory(t, by_id)]
        if not made and not done_today:
            continue
        if work_log(root, day):
            continue  # its own sessions logged the day
        path = log_path(root, day)
        rel = os.path.relpath(path, root)
        was_dirty = bool(git(root, "status", "--porcelain", "--", rel)[1].strip())
        text_now = read(path) or TEMPLATE.format(day=day)
        if "## Work log" not in text_now:
            text_now = text_now.rstrip("\n") + "\n\n## Work log\n\n"
        entry = [FILL, "- {} commit{} today: {}".format(len(made), "" if len(made) == 1 else "s",
                                                       "; ".join(c.split(" ", 1)[-1] for c in made[:5]) or "none")]
        entry += ["- Done: {} — {}".format(short(t), t["summary"] or "no Final Summary") for t in done_today]
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text_now.rstrip("\n") + "\n\n" + "\n".join(entry) + "\n")
        result = "written, not committed (the log had uncommitted changes)" if was_dirty else \
            commit_alone(root, path, "Log the day (grooveherdr close)")
        lines.append("{}: {}".format(g["name"], result))
    print("\n".join(lines) or "nothing to fill: every groovespace with activity today logged it")


def write(kind, src, day):
    home = groovespaces.coordinator_home()
    if not home:
        sys.exit("daily: no grooveherdr home set (space.py config --home)")
    path = log_path(home, day)
    current = read(path) or TEMPLATE.format(day=day)
    marker = BRIEF if kind == "start" else CLOSE
    if marker in current:
        print("already written today")
        return
    body = read(src).strip()
    if not body:
        sys.exit("daily: {} is empty".format(src))
    if kind == "start":
        block = "### Across groovespaces\n{}\n{}\n".format(marker, body)
        if "## Plan for today" in current:
            current = re.sub(r"(## Plan for today\s*\n)(\s*-\s*\n)?", lambda m: m.group(1) + "\n" + block + "\n", current, count=1)
        else:
            current = current.rstrip("\n") + "\n\n## Plan for today\n\n" + block
    else:
        current = current.rstrip("\n") + "\n\n## Day close across groovespaces\n{}\n{}\n".format(marker, body)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(current)
    print(commit_alone(home, path, "grooveherdr: {} for {}".format("brief" if kind == "start" else "day close", day)))


def due(now=None, settings=None):
    """[] / ["start"] / ["end"] / both, for the home today."""
    s = settings or {}
    if s.get("daily") is False:
        return []
    home = groovespaces.coordinator_home()
    if not home:
        return []
    now = now or datetime.datetime.now()
    if now.weekday() not in (weekdays_of(s.get("daily_days")) or frozenset(range(5))):
        return []  # not a day for a brief and a close (#106): Monday's brief starts from each one's last log
    day = now.date().isoformat()
    log = read(log_path(home, day))
    clock = now.strftime("%H:%M")
    out = []
    if clock >= s.get("day_start", "08:00") and BRIEF not in log:
        out.append("start")
    if clock >= s.get("day_end", "18:00") and CLOSE not in log:
        out.append("end")
    return out


def main():
    ap = argparse.ArgumentParser(description="grooveherdr's day across groovespaces")
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("gather")
    g.add_argument("kind", choices=("start", "end"))
    g.add_argument("--day")
    g.add_argument("--json", action="store_true")
    f = sub.add_parser("fill")
    f.add_argument("--day")
    w = sub.add_parser("write")
    w.add_argument("kind", choices=("start", "end"))
    w.add_argument("--file", required=True)
    w.add_argument("--day")
    d = sub.add_parser("due")
    d.add_argument("--now", help="HH:MM, for tests")
    d.add_argument("--json", action="store_true")
    a = ap.parse_args()
    day = getattr(a, "day", None) or datetime.date.today().isoformat()
    if a.cmd == "gather":
        report = gather(a.kind, day)
        print(json.dumps(report, indent=2) if a.json else text(report))
    elif a.cmd == "fill":
        fill(day)
    elif a.cmd == "write":
        write(a.kind, a.file, day)
    else:
        now = datetime.datetime.combine(datetime.date.today(), datetime.time.fromisoformat(a.now)) if a.now else None
        import watch
        result = due(now, watch.settings())
        print(json.dumps(result) if a.json else (" ".join(result) or "nothing due"))


if __name__ == "__main__":
    main()
