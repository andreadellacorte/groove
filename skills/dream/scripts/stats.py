#!/usr/bin/env python3
"""dream's numbers (/groove:dream --stats): is the loop compounding?

  dreams     dreams and their entries in the period, adopted into AGENTS.md, made tasks, posted to groovehub;
             lessons in learned/*.md and graduated, from before groove 4.0, when there are any
  adherence  daily logs over the last 5 business days, streak, weekly/monthly roll-ups, session ratings (if any)
  velocity   open and closed tasks, open mistakes and promises, commits

Usage: stats.py [week|month|all]   (default week). Read-only. Exit 1 without .groove/ or on a bad period.
"""
import datetime
import glob
import os
import re
import subprocess
import sys

PLUGIN_ROOT = os.environ.get("CLAUDE_PLUGIN_ROOT") or os.path.abspath(os.path.join(os.path.dirname(__file__), *[".."] * 3))
sys.path.insert(0, os.path.join(PLUGIN_ROOT, "lib"))
from groove import is_done, memory_tree, project_root, read, tasks  # noqa: E402

COVERAGE_DAYS = 5
DAYS = {"week": 7, "month": 30, "all": 100000}
DATE = r"(\d{4}-\d{2}-\d{2})"


def day(s):
    try:
        return datetime.date.fromisoformat(s)
    except ValueError:
        return None


def funnel(learned, since):
    captured, graduated = [], []
    for f in glob.glob(os.path.join(learned, "*.md")):
        if os.path.basename(f) == "signals.md":
            continue
        for line in read(f).splitlines():
            m = re.match(r"^##\s+" + DATE, line)
            if m and day(m.group(1)):
                captured.append(day(m.group(1)))
            graduated += [d for d in map(day, re.findall(r"\[graduated\s+" + DATE + r"\]", line)) if d]
    return len(captured), sum(d >= since for d in captured), len(graduated), sum(d >= since for d in graduated)


def adherence(mem, today):
    def has(d):
        return os.path.isfile(os.path.join(mem, "daily", d.isoformat() + ".md"))

    window, d = [], today
    while len(window) < COVERAGE_DAYS:
        if d.weekday() < 5:
            window.append(d)
        d -= datetime.timedelta(days=1)
    streak, d = 0, today
    while (today - d).days <= 400:
        if d.weekday() < 5:
            if not has(d):
                break
            streak += 1
        d -= datetime.timedelta(days=1)

    def fresh(sub, names):
        return any(os.path.isfile(os.path.join(mem, sub, n + ".md")) for n in names)

    week_ago, last_month = today - datetime.timedelta(days=7), today.replace(day=1) - datetime.timedelta(days=1)
    weekly = fresh("weekly", {x.strftime("%G-W%V") for x in (today, week_ago)})
    monthly = fresh("monthly", {x.strftime("%Y-%m") for x in (today, last_month)})
    return sum(has(x) for x in window), streak, weekly, monthly


def dreamt(mem, since):
    """(dreams, entries, adopted, tasked, posted) in the period, by the dreams' file dates."""
    files = [f for f in glob.glob(os.path.join(mem, "dreams", "*.md"))
             if day(os.path.basename(f)[:-3]) and day(os.path.basename(f)[:-3]) >= since]
    n, statuses = 0, []
    for f in files:
        text = read(f)
        n += len(re.findall(r"^## \d+\. ", text, re.M))
        statuses += re.findall(r"^- status: (\w+)", text, re.M)
    return len(files), n, statuses.count("adopted"), statuses.count("tasked"), statuses.count("posted")


def ratings(learned, since):
    out = []
    for line in read(os.path.join(learned, "signals.md")).splitlines():
        cells = [c.strip() for c in line.split("|")]
        if len(cells) > 2:
            d, r = re.match(DATE, cells[1]), re.match(r"(\d+)\s*/\s*5", cells[2])
            if d and r and day(d.group(1)) and day(d.group(1)) >= since:
                out.append(min(max(int(r.group(1)), 1), 5))
    return out


def commits(root, since):
    r = subprocess.run(["git", "-C", root, "log", "--oneline", "--since=" + since.isoformat()],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode == 0:
        return str(len(r.stdout.splitlines()))
    inside = subprocess.run(["git", "-C", root, "rev-parse", "--git-dir"], capture_output=True)
    return "0" if inside.returncode == 0 else "NA"   # a repo with no commits yet


def main():
    period = sys.argv[1] if len(sys.argv) > 1 else "week"
    if period not in DAYS:
        sys.exit("stats: unknown period '{}' (use week|month|all)".format(period))
    root = project_root()
    if not os.path.isdir(os.path.join(root, ".groove")):
        sys.exit("stats: no .groove/ here — run from a groove project root, or /groove:admin-install")
    today = datetime.date.today()
    since = today - datetime.timedelta(days=DAYS[period])
    mem = os.path.join(root, ".groove", "memory")
    learned = os.path.join(mem, "learned")

    cap, cap_p, grad, grad_p = funnel(learned, since)
    covered, streak, weekly, monthly = adherence(mem, today)
    rated = ratings(learned, since)
    all_tasks = tasks(root, archived=True)
    live = [t for t in all_tasks if not t["archived"]]
    tree = memory_tree(all_tasks)

    def open_in(ids):
        return sum(1 for t in live if str(t["id"]).lower() in ids and not is_done(t))

    def fresh(b):
        return "fresh" if b else "stale"

    span = "through {}".format(today) if period == "all" else "{} to {}".format(since, today)
    this = "" if period == "all" else " ({} this " + period + ")"
    print("## Groove Stats — {} ({})\n".format("all time" if period == "all" else period, span))
    files, entries, adopted, tasked, posted = dreamt(mem, since)
    print("### 🌙 Dreams")
    print("Dreams: {}   Entries: {}   Adopted: {}   Tasks: {}   Posted: {}".format(files, entries, adopted, tasked, posted))
    if cap or grad:
        print("learned/ (before 4.0): {} lessons{}, {} graduated{}".format(cap, this.format(cap_p), grad, this.format(grad_p)))
    print()
    print("### 📿 Adherence")
    print("Daily logs: {}/{} business days   Streak: {} days".format(covered, COVERAGE_DAYS, streak))
    print("Rollups: weekly {}, monthly {}".format(fresh(weekly), fresh(monthly)))
    if rated:
        print("Ratings: {} in period | avg {:.1f}/5  {}".format(
            len(rated), sum(rated) / len(rated), "".join("▁▂▄▆█"[r - 1] for r in rated)))
    print()
    print("### 🚀 Velocity")
    print("Tasks: {} open / {} closed   Commits: {} in period".format(
        sum(not is_done(t) for t in live), sum(is_done(t) for t in all_tasks), commits(root, since)))
    print("Open: {} mistakes, {} promises".format(open_in(tree["mistakes"]), open_in(tree["promises"])))


if __name__ == "__main__":
    main()
