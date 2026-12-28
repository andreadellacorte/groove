#!/usr/bin/env python3
"""grooveherdr's watch: what changed since the last look, for the grooveherdr session to act on.

  check        compare herdr's agents, the groovespaces and (optionally) GitHub pull requests with the last
               check, print only what changed, and save the new snapshot. A turn an agent finished counts even
               when its state reads `idle` before and after: herdr's `completion_seq` goes up on every finished
               turn, and a focused pane never shows `done`. --notify posts a herdr notification for what needs
               the user: an agent newly asking (blocked), a groovespace newly behind, a pull request newly ready or failing,
               the board down. `/grooveherdr:watch` runs this when asked; `tick` runs it on a timer.
  tick         what the board runs every two minutes, so the watch costs no Claude turns: the same check with
               --notify, and then it wakes the grooveherdr session (`/grooveherdr:watch act <what happened>`) only
               for what it acts on: an upgrade due, a task's worker that finished or went away, an agent in the
               grooveherdr's home, a pull request newly failing, a groovespace due a dream (`dream-due <path>`:
               groove 4.0's dream.py says there's something new to dream on, it hasn't dreamt today, and all its
               sessions have been idle for 30 minutes or the day's close is written; once a day each, never while the
               brief or the close is due), a groovespace due a groovehub visit (`visit-due <path>`: groove 4.6's
               groovehub.py due says something new came on the forum since its last visit, none in the last 3 hours;
               checked hourly, every 3 hours at most each, never while the brief or the close is due). A wake that finds the session busy waits
               for the next
               tick. A tick within a minute and a half of the last check does nothing, so a second board (the popup)
               doesn't double it. Before anything else, every tick sends the timed prompts that are due
               (timed.py), even with the watch off: each is something the user asked for.
               A tick that comes over five minutes after the last one (the computer slept, or the board was off)
               only records its time: no timed prompts, keep-alive, check or wake. A Mac in sleep wakes for a
               second or two every quarter of an hour (a dark wake), and a turn started then is cut off by the
               next sleep, then sent again at the next dark wake. The next tick, if the computer is still awake,
               acts as usual (#99).
  status       whether the watch loop is running (a check in the last few minutes), whether this pane is
               the grooveherdr session's, whether the sentinel runs (sentinel.py: it notices when the ticks stop),
               and the upgrades snoozed or held, and why.
  ensure-loop  make sure the watch runs: the board runs `tick`, so this makes sure the board runs (`space.py board`),
               with no Claude turn. restart_herdr.py and `space.py open` run it. --wait, --since and --later are kept
               for older callers.
  Each check first refreshes Claude Code's copy of the groove marketplace when it's over an hour old, so new
  releases of groove and grooveherdr show up as `behind` without anyone refreshing by hand. With auto-upgrade on
  (the default; config --auto-upgrade off turns it off), whatever is behind is also printed as `upgrade due`, at most once an hour each,
  for the grooveherdr to run `/grooveherdr:upgrade <target> --auto`. Before it wakes the grooveherdr for a
  groovespace, it asks `upgrade.py check` (no Claude turn) whether the upgrade can go ahead: a clean tree and no
  migration. A held one (the tree not clean, a migration pending) starts no turn: the user gets one herdr
  notification per hold (a new reason or a new target version is a new hold; a dirty tree whose files change isn't),
  `status` lists it, and once it clears the next check has it due straight away. A check that fails counts as due.
  snooze TARGET [--until WHEN] [--note TEXT] / unsnooze TARGET: no `upgrade due` for a target until then (HH:MM,
               YYYY-MM-DD HH:MM, or +90m / +2h), or, without --until, until unsnoozed: for a groovespace whose
               session works all the time and agreed a window, so the watch doesn't ask every hour meanwhile.
  config       --follow DIR / --unfollow DIR: agents outside any groovespace to watch too, by folder (agents in
               groovespaces are always watched). --repo OWNER/NAME / --no-repo OWNER/NAME: repositories whose
               pull requests to watch (needs `gh`). --on / --off: the watch as a whole. --auto-upgrade on|off (on by default):
               let the grooveherdr upgrade groovespaces and itself on its own. --daily on|off, --day-start HH:MM,
               --day-end HH:MM, --daily-days weekdays|every|mon,tue,...: the brief and the close across
               groovespaces, on weekdays unless set otherwise. --keep-alive TARGET --heartbeat FILE
               [--stale MINUTES] [--resume-message TEXT] / --no-keep-alive TARGET: sessions to keep going
               (keepalive.py). --keep-awake on|off (off by default): on a Mac, hold off idle sleep while a
               session is kept going (caffeinate). --dream on|off (on by default): wake the grooveherdr to dream in
               groovespaces that have something new and have gone quiet. --visit on|off (on by default): wake it to
               visit groovehub (upvote, reply) from groovespaces where something new came. Timed prompts have their
               own script: timed.py.

What it watches: every agent in a groovespace, and agents whose folder is under a followed one; never the
grooveherdr session itself (its own checks would count as finished turns). After a herdr restart the sequence
numbers start again, so an agent whose number went down is re-baselined, not reported.

  pending add WHAT [--with TARGET] [--until WHEN] / pending list [--json] / pending done ID [--note TEXT]:
               coordination in flight, kept where compaction and restarts can't lose it: a window agreed with a
               session, a signal being waited for. When one's time comes the tick wakes the grooveherdr with
               `pending due`, once. grooveherdr's SessionStart hook puts the open ones in front of the grooveherdr
               after a compaction, a resume or a restart.

Usage: watch.py check [--notify] [--json] [--report FILE] | tick [--report FILE] | status [--json]
       | snooze TARGET [--until WHEN] [--note TEXT] | unsnooze TARGET
       | pending add WHAT [--with T] [--until WHEN] | pending list [--json] | pending done ID [--note TEXT]
       | ensure-loop [--wait S] [--since UNIX] [--later]
       | config [--follow DIR] [--unfollow DIR] [--repo R] [--no-repo R] [--on | --off] [--auto-upgrade on|off]
                [--daily on|off] [--day-start HH:MM] [--day-end HH:MM] [--keep-alive T --heartbeat F ...] [--no-keep-alive T]
                [--keep-awake on|off] [--dream on|off]
State: <state dir>/watch.json, watch-heartbeat and tick-at. Settings: <config dir>/watch.json. Python 3.9, standard library only.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import groovespaces  # noqa: E402
import procs  # noqa: E402
from common import herdr, load_file as load, weekdays_of  # noqa: E402
import runner  # noqa: E402

COORDINATOR = "grooveherdr"
WAKE_PROMPT = "/grooveherdr:watch act "  # followed by one line per thing to act on
TASK_AGENT = __import__("re").compile(r"^[a-z][a-z]*-\d+(\.\d+)?$")  # session-start names a worker after its task
POLL = 5.0  # seconds between looks at a busy or not yet resumed grooveherdr session
NOTIFY = ("asking", "behind", "in-home", "pr-ready", "pr-failing", "board")
UPGRADE_EVERY = 3600  # seconds between automatic upgrade attempts for the same target
AWAY = 2.5 * groovespaces.WATCH_EVERY  # a tick this long after the last one follows a sleep: it only records (#99)
CATCH_UP = 3 * 3600  # a tick that acts this long after the last one that did lists what went undone meanwhile (#162)
DAILY_RETRY = 45 * 60  # seconds before a brief or close still not written is asked for again (#106)
DAILY_TRIES = 3  # asks a day, at most
AWAKE_FOR = 600  # seconds each `caffeinate -i -t` lasts; renewed by the tick, so it lapses soon after the board stops
DREAM_IDLE = 30 * 60  # seconds every session in a groovespace must have been idle before it's due a dream
DREAM_CHECK = 30 * 60  # seconds between asking a groovespace's dream.py whether a dream is due, once it said no
VISIT_CHECK = 60 * 60  # seconds between asking a groovespace's groovehub.py whether a visit is due, once it said no
VISIT_EVERY = 3 * 60 * 60  # seconds between two visits to the forum from one groovespace (groove's own rule, 4.7)


# ---------------------------------------------------------------- files

def snapshot_path():
    return os.path.join(groovespaces.state_dir(), "watch.json")


def settings_path():
    return os.path.join(runner.config_dir(), "watch.json")


def save(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    os.replace(tmp, path)


def settings():
    s = load(settings_path(), {})
    return {"follow": s.get("follow", []), "repos": s.get("repos", []), "enabled": s.get("enabled", True),
            "auto_upgrade": s.get("auto_upgrade", True),  # on unless turned off (0.6.0)
            "daily": s.get("daily", True), "day_start": s.get("day_start", "08:00"), "day_end": s.get("day_end", "18:00"),
            "keep_alive": s.get("keep_alive", []), "timed": s.get("timed", []), "timed_off": s.get("timed_off", False),
            "keep_awake": s.get("keep_awake", False), "daily_days": s.get("daily_days", "weekdays"),
            "dream": s.get("dream", True), "visit": s.get("visit", True)}


def beat(now):
    """Record a check, first thing, so a check that fails later still counts as the loop being alive."""
    ticks = (groovespaces.watch_ticks() + [now])[-6:]
    path = groovespaces.watch_heartbeat_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join("{:.0f}".format(t) for t in ticks) + "\n")


# ---------------------------------------------------------------- the snapshot

def under(path, folders):
    path = os.path.realpath(path or "")
    return any(path == f or path.startswith(f.rstrip(os.sep) + os.sep)
               for f in (os.path.realpath(os.path.expanduser(x)) for x in folders))


def agents_of(report, follow, own_pane=None):
    """{pane_id: {...}} for the agents the watch follows: every agent in a groovespace, those outside under a
    followed folder; never the grooveherdr session or the pane running this check."""
    out = {}
    rows = [(a, g["name"]) for g in report.get("groovespaces", []) for a in g.get("agents_detail", [])]
    rows += [(a, None) for a in report.get("other_agents", []) if under(a.get("cwd"), follow)]
    for a, gs in rows:
        if a.get("pane_id") == own_pane or a.get("name") == COORDINATOR:
            continue
        out[a["pane_id"]] = {"seq": int(a.get("completion_seq") or 0), "state": a.get("state") or "unknown",
                             "where": " · ".join(x for x in (gs, a.get("workspace")) if x),
                             "title": (a.get("title") or a.get("agent") or "").strip(), "name": a.get("name") or "",
                             "followed": gs is None, "role": a.get("role") or ""}
    return out


def pr_rows(items):
    """Open pull requests from `gh pr list --json number,title,isDraft,mergeable,statusCheckRollup`, keyed by number,
    each with a verdict: ready (mergeable, not a draft, every check passed), failing (a check failed) or pending.
    A job GitHub cancelled before it ran a step (no runner came, #156) is pending, not failing: nothing was tested."""
    out = {}
    for pr in items:
        checks = pr.get("statusCheckRollup") or []
        results = [(c.get("conclusion") or c.get("state") or c.get("status") or "").upper() for c in checks]
        results = ["PENDING" if r == "CANCELLED" and ran_steps(c) == 0 else r for r, c in zip(results, checks)]
        if any(r in ("FAILURE", "ERROR", "CANCELLED", "TIMED_OUT", "ACTION_REQUIRED") for r in results):
            verdict = "failing"
        elif pr.get("isDraft") or pr.get("mergeable") != "MERGEABLE" or any(
                r not in ("SUCCESS", "NEUTRAL", "SKIPPED") for r in results):
            verdict = "pending"
        else:
            verdict = "ready"
        out[str(pr.get("number"))] = {"title": pr.get("title", ""), "verdict": verdict}
    return out


_STEPS = {}  # type: dict


def ran_steps(check):
    """How many steps a check's job ran, from its job's details link (…/actions/runs/<run>/job/<job>), or None when
    that can't be known. Asked once a job: a cancelled job's steps don't change."""
    m = re.search(r"github\.com/([^/]+/[^/]+)/actions/runs/\d+/job/(\d+)", check.get("detailsUrl") or "")
    if not m:
        return None
    if m.group(2) not in _STEPS:
        try:
            p = subprocess.run(["gh", "api", "repos/{}/actions/jobs/{}".format(m.group(1), m.group(2)), "--jq",
                                "[.steps[]? | select(.conclusion != null and .conclusion != \"skipped\")] | length"],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10,
                               stdin=subprocess.DEVNULL, creationflags=procs.NO_WINDOW)
            _STEPS[m.group(2)] = int(p.stdout.strip()) if p.returncode == 0 and p.stdout.strip().isdigit() else None
        except Exception:
            return None
    return _STEPS[m.group(2)]


PR_TIMEOUT = 20.0  # seconds for every `gh pr list` of a check together: a slow GitHub costs a check at most this


def pull_requests(repos, timeout=PR_TIMEOUT):
    """({repo: rows} for the repositories gh answered, {repo: why} for the ones it didn't). The calls run side by side
    under one deadline, each in its own process group, killed as a whole when the deadline passes, so a slow network
    or GitHub never holds the check up (it used to, for minutes, and checks piled up behind it)."""
    import signal
    if not repos or not shutil.which("gh"):
        return {}, {}
    started, out, unknown = {}, {}, {}
    for repo in repos:
        try:
            started[repo] = subprocess.Popen(["gh", "pr", "list", "-R", repo, "--json",
                                            "number,title,isDraft,mergeable,statusCheckRollup"],
                                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                                           text=True, encoding="utf-8", errors="replace", **procs.detached())
        except Exception as e:
            unknown[repo] = "gh didn't start ({})".format(e)
    deadline = time.time() + timeout
    for repo, p in started.items():
        try:
            stdout, _ = p.communicate(timeout=max(0.1, deadline - time.time()))
        except subprocess.TimeoutExpired:
            groovespaces.stop(p, signal)
            unknown[repo] = "gh didn't answer in {:.0f}s".format(timeout)
            continue
        try:
            if p.returncode != 0:
                raise ValueError("gh exited {}".format(p.returncode))
            out[repo] = pr_rows(json.loads(stdout or "[]"))
        except ValueError as e:
            unknown[repo] = str(e)[:120]
    return out, unknown


def with_last_known(prs, unknown, old):
    """The pull requests to compare: a repository gh didn't answer for keeps its state from the last snapshot, so
    nothing seems opened, closed or changed just because the answer didn't come."""
    last = (old or {}).get("prs", {})
    return dict(prs, **{repo: last[repo] for repo in unknown if repo in last})


def board_state():
    """running / down / "" (no grooveherdr space here). Read-only: `space.py board` is what starts it again."""
    try:
        import space
        ws = space.find_space(space.load_config().get("label", COORDINATOR))
        if not ws:
            return ""
        pane = next((p for p in space.panes_of(ws["workspace_id"]) if (p.get("label") or "") == "board"), None)
        return "running" if pane and space.board_running(pane["pane_id"]) else "down"
    except Exception:
        return ""


def snapshot(report, cfg, own_pane=None, prs=None, board=""):
    return {"agents": agents_of(report, cfg["follow"], own_pane),
            "behind": dict({g["name"]: list(g.get("needs_upgrade") or []) for g in report.get("groovespaces", [])},
                           grooveherdr=list((report.get("grooveherdr") or {}).get("behind", []))),
            "prs": prs or {}, "board": board,
            # by pane (#133); in_home_names says who each is
            "in_home": sorted(p for g in report.get("groovespaces", []) for p in home_panes(g)),
            "in_home_names": {p: n for g in report.get("groovespaces", []) for p, n in home_panes(g).items()}}


def home_panes(g):
    """{pane: name} of the other sessions in the grooveherdr's home. A report from before #133 has names only."""
    return g.get("others_in_home_panes") or {n: n for n in g.get("others_in_home") or []}


# ---------------------------------------------------------------- the diff

def diff(old, new):
    """Events between two snapshots, most urgent first. A missing old snapshot is a baseline: no events.
    An agent seen for the first time is a baseline too, unless it's asking (blocked). An agent whose completion_seq went
    down (herdr restarted) is re-baselined."""
    if old is None:
        return []
    events = []
    oa, na = old.get("agents", {}), new.get("agents", {})
    for pane, a in na.items():
        before = oa.get(pane)
        label = {"pane": pane, "where": a["where"], "title": a["title"], "followed": a["followed"],
                 "name": a.get("name", ""), "role": a.get("role", "")}
        if a["state"] == "blocked" and (before is None or before["state"] != "blocked"):
            events.append(dict(label, kind="asking"))
        elif before is not None and a["seq"] > before["seq"]:
            events.append(dict(label, kind="finished", state=a["state"]))
    for pane, a in oa.items():
        if pane not in na:
            events.append({"kind": "gone", "pane": pane, "where": a["where"], "title": a["title"],
                           "followed": a["followed"], "name": a.get("name", ""), "role": a.get("role", "")})
    for gs, lines in new.get("behind", {}).items():
        for l in lines:
            if l not in old.get("behind", {}).get(gs, []):
                events.append({"kind": "behind", "groovespace": gs, "what": l})
    for repo, prs in new.get("prs", {}).items():
        before = old.get("prs", {}).get(repo)
        if before is None:
            continue  # a newly followed repository: baseline
        for n, pr in prs.items():
            was = before.get(n, {}).get("verdict")
            if pr["verdict"] != was and pr["verdict"] in ("ready", "failing"):
                events.append({"kind": "pr-" + pr["verdict"], "repo": repo, "number": n, "title": pr["title"]})
            elif n not in before:
                events.append({"kind": "pr-new", "repo": repo, "number": n, "title": pr["title"]})
        for n, pr in before.items():
            if n not in prs:
                events.append({"kind": "pr-closed", "repo": repo, "number": n, "title": pr["title"]})
    was = old.get("in_home", [])
    names = new.get("in_home_names") or {}
    if "in_home_names" in old or not was:  # a snapshot from before #133 kept names: take this one as the baseline
        for pane in new.get("in_home", []):
            if pane not in was:
                events.append({"kind": "in-home", "agent": names.get(pane, pane), "pane": pane})
    if new.get("board") == "down" and old.get("board") != "down":
        events.append({"kind": "board"})
    order = ["asking", "in-home", "pr-failing", "pr-ready", "finished", "behind", "board", "pr-new", "pr-closed", "gone"]
    return sorted(events, key=lambda e: order.index(e["kind"]))


def describe(e):
    k = e["kind"]
    if k in ("asking", "finished", "gone"):
        line = "{:<9} {} · {} [{}]".format(k, e["where"], e["title"] or "agent", e["pane"])
        if e.get("followed"):
            line += " (followed)"
        return line + (", now {}".format(groovespaces.word(e.get("state"))) if k == "finished" else "")
    if k == "behind":
        return "behind    {}: {}".format(e["groovespace"], e["what"])
    if k.startswith("pr-"):
        return "{:<10} {}#{} {}".format(k, e["repo"], e["number"], e["title"])
    if k == "board":
        return "board     the grooveherdr board isn't running: `space.py board` starts it again"
    if k == "in-home":
        return "in-home   {} works in the grooveherdr's home: only the grooveherdr writes there; move it to its own repo".format(e["agent"])
    return json.dumps(e)


def upgrades_due(report, cfg, tried, now, snoozed=None):
    """With auto-upgrade on: the targets for `/grooveherdr:upgrade <target> --auto`, each groovespace behind and
    grooveherdr itself, unless one was tried in the last UPGRADE_EVERY seconds or is snoozed.
    `tried`: {target: unix time}; `snoozed`: {target: {"until": unix time, or None until unsnoozed}}."""
    if not cfg.get("auto_upgrade"):
        return []
    targets = [g["name"] for g in report.get("groovespaces", []) if g.get("needs_upgrade")]
    if (report.get("grooveherdr") or {}).get("behind"):
        targets.append("grooveherdr")
    return [t for t in targets if now - tried.get(t, 0) >= UPGRADE_EVERY and not is_snoozed(snoozed, t, now)]


def hold_of(root):
    """Whether a due upgrade of a groovespace can go ahead, asked of `upgrade.py check` (a `git status` and a few
    files: no Claude turn). None: it can (behind, a clean tree, no migration). "current": nothing to upgrade after
    all (up to date, or ahead of this machine's groove). Else the hold: {"reasons": ["migration", "dirty"],
    "target", "key", "migrations", "dirty", "dirty_count", "path"}. Raises when the check itself fails."""
    import upgrade
    if not root or not os.path.isfile(os.path.join(root, ".groove", "index.md")):
        raise ValueError("no groovespace at {}".format(root))
    c = upgrade.check(os.path.realpath(root))
    if not c["behind"]:
        return "current"
    if not c.get("status_ok", True):
        raise RuntimeError("git status failed in {}".format(root))
    reasons = (["migration"] if c["migrations"] else []) + \
        ([] if c.get("migrations_known", True) else ["migrations-unknown"]) + ([] if c["clean"] else ["dirty"])
    if not reasons:
        return None
    # the key is what the user is told about once: the files of a dirty tree can change and it's the same hold
    return {"reasons": reasons, "target": c["target"], "key": "{}@{}".format("+".join(reasons), c["target"]),
            "migrations": [m["to"] for m in c["migrations"]], "dirty": c["dirty"][:3],
            "dirty_count": c.get("dirty_count", len(c["dirty"])), "path": root}


def describe_hold(target, h):
    why = []
    if "migration" in h.get("reasons", []):
        why.append("a migration is pending ({}): that's /grooveherdr:upgrade {}, with the user's say-so".format(
            ", ".join(h.get("migrations") or []) or "?", target))
    if "migrations-unknown" in h.get("reasons", []):
        why.append("which migrations are due can't be told yet (no copy of the new version's migrations here)")
    if "dirty" in h.get("reasons", []):
        files = ", ".join(h.get("dirty") or [])
        more = h.get("dirty_count", 0) - len(h.get("dirty") or [])
        why.append("the tree isn't clean ({}{})".format(files or "?", ", +{} more".format(more) if more > 0 else ""))
    return "{} → groove {}: {}, in {}".format(target, h.get("target") or "?", "; ".join(why), h.get("path") or "?")


def upgrades_sorted(report, cfg, tried, held, now, snoozed=None, check=None):
    """The due upgrades split by script, so a held one starts no turn: (due, held, new_holds).
    `due`: the targets to wake the grooveherdr for: upgrades_due's, plus every held target whose hold has cleared,
    straight away, whatever the hour says. A groovespace's is woken for only when its tree is clean and no migration
    is pending; if the check fails, it's due as before. grooveherdr itself isn't checked.
    `held`: {target: hold} for targets still behind (a snoozed one keeps its hold, so it isn't announced again).
    `new_holds`: the targets whose hold is new (a new target, reason or version), to tell the user about once.
    A target that turns out to have nothing to upgrade from here is marked in `tried`, so it's asked hourly."""
    check = check or hold_of
    if not cfg.get("auto_upgrade"):
        return [], {}, []
    behind = {g["name"] for g in report.get("groovespaces", []) if g.get("needs_upgrade")}
    roots = {g["name"]: g.get("path") for g in report.get("groovespaces", [])}
    held = {t: h for t, h in (held or {}).items() if t in behind}
    candidates = upgrades_due(report, cfg, tried, now, snoozed)
    candidates += [t for t in sorted(held) if t not in candidates and not is_snoozed(snoozed, t, now)]
    due, fresh = [], []
    for t in candidates:
        if t == "grooveherdr" and t not in behind:
            due.append(t)
            continue
        try:
            h = check(roots.get(t))
        except Exception:
            h = None  # the check failed: behave as before rather than go quiet
            held.pop(t, None)
        if h is None:
            held.pop(t, None)
            due.append(t)
        elif h == "current":
            held.pop(t, None)
            tried[t] = now  # nothing to upgrade from here: asked again in an hour, like a target tried
        else:
            before = held.get(t) or {}
            same = before.get("key") == h["key"]
            held[t] = dict(h, since=before.get("since", now) if same else now,
                           notified=before.get("notified") if same else None)
            if not same:
                fresh.append(t)
    return due, held, fresh


def is_snoozed(snoozed, target, now):
    s = (snoozed or {}).get(target)
    return bool(s) and (s.get("until") is None or now < float(s["until"]))


def when(text, now=None):
    """A time to snooze until, as unix seconds: HH:MM (the next one), YYYY-MM-DD HH:MM, or +90m / +2h."""
    import datetime as dt
    now = now or time.time()
    t = (text or "").strip()
    rel = re.match(r"^\+(\d+)\s*([mh])$", t)
    if rel:
        return now + int(rel.group(1)) * (60 if rel.group(2) == "m" else 3600)
    base = dt.datetime.fromtimestamp(now)
    try:
        if re.match(r"^\d{1,2}:\d{2}$", t):
            at = base.replace(hour=int(t.split(":")[0]), minute=int(t.split(":")[1]), second=0, microsecond=0)
            return (at if at.timestamp() > now else at + dt.timedelta(days=1)).timestamp()
        return dt.datetime.strptime(t, "%Y-%m-%d %H:%M").timestamp()
    except ValueError:
        raise SystemExit("watch: --until takes HH:MM, YYYY-MM-DD HH:MM, +90m or +2h, not {!r}".format(text))


def pending_due(now=None):
    """Wake lines for pending coordination whose time has come, each once."""
    now = now or time.time()
    state = load(snapshot_path(), {})
    items, lines = state.get("pending") or [], []
    for p in items:
        if p.get("until") and now >= float(p["until"]) and not p.get("reminded"):
            p["reminded"] = now
            lines.append("pending due: {} {}{}".format(p["id"], p["what"], " (with {})".format(p["with"])
                                                      if p.get("with") else ""))
    if lines:
        state["pending"] = items
        save(snapshot_path(), state)
    return lines


def describe_pending(p):
    return "{}  {}{}{}".format(p["id"], p["what"], " · with " + p["with"] if p.get("with") else "",
                               " · by " + time.strftime("%Y-%m-%d %H:%M", time.localtime(p["until"]))
                               if p.get("until") else "")


def cmd_pending(a):
    state = load(snapshot_path(), {})
    items = state.get("pending") or []
    if a.action == "add":
        if not (a.what or "").strip():
            sys.exit("watch: say what's pending")
        pid = "p{}".format(max([int(p["id"][1:]) for p in items if re.match(r"^p\d+$", p.get("id", ""))], default=0) + 1)
        item = {"id": pid, "what": a.what.strip(), "with": a.target or "", "since": time.time(),
                "until": when(a.until) if a.until else None}
        items.append(item)
        print("pending " + describe_pending(item))
    elif a.action == "done":
        match = [p for p in items if p["id"] == a.what]
        if not match:
            sys.exit("watch: nothing pending called {}".format(a.what))
        items = [p for p in items if p["id"] != a.what]
        print("done: {}{}".format(describe_pending(match[0]), " ({})".format(a.note) if a.note else ""))
    elif a.json:
        print(json.dumps(items, indent=2))
        return
    else:
        print("\n".join(describe_pending(p) for p in items) or "nothing pending")
        return
    state["pending"] = items
    save(snapshot_path(), state)


def cmd_snooze(a):
    state = load(snapshot_path(), {})
    snoozed = state.get("snoozed") or {}
    if a.cmd == "unsnooze":
        gone = snoozed.pop(a.target, None)
        print("unsnoozed {}".format(a.target) if gone else "{} wasn't snoozed".format(a.target))
    else:
        until = when(a.until) if a.until else None
        snoozed[a.target] = {"until": until, "note": a.note or "", "since": time.time()}
        print("snoozed {}: no `upgrade due` {}".format(a.target, "until " + time.strftime("%Y-%m-%d %H:%M", time.localtime(until))
                                                       if until else "until it's unsnoozed (watch.py unsnooze {})".format(a.target)))
    state["snoozed"] = snoozed
    save(snapshot_path(), state)


def notify_user(e):
    body = describe(e).split(None, 1)[-1]
    herdr("notification", "show", "grooveherdr", "--body", "{}: {}".format(e["kind"], body), "--sound", "request")


def notify_hold(target, h):
    herdr("notification", "show", "grooveherdr", "--body", "upgrade held: " + describe_hold(target, h),
          "--sound", "request")


def loop_note(now):
    """A warning when checks come much faster than the loop's period: more than one watch loop is running."""
    recent = [t for t in groovespaces.watch_ticks() if now - t < groovespaces.WATCH_EVERY * 1.25]
    return "more than one watch loop seems to be running ({} checks in the last {}s): keep one".format(
        len(recent), int(groovespaces.WATCH_EVERY * 1.25)) if len(recent) >= 3 else ""


# ---------------------------------------------------------------- commands

def task_ids(root):
    """The task IDs (lower case) in a groovespace's Backlog.md folders, or None when it has no Backlog.md store."""
    folder = os.path.join(root or "", ".groove", "tasks")
    if not root or not os.path.isdir(folder):
        return None
    ids = set()
    for sub in ("tasks", "completed", "drafts", "archive"):
        try:
            names = os.listdir(os.path.join(folder, sub))
        except OSError:
            continue
        for n in names:
            m = re.match(r"^([A-Za-z]+-\d+(?:\.\d+)*) - ", n)
            if m:
                ids.add(m.group(1).lower())
    return ids


def worker_test(report, pending):
    """is_worker(event) for wake_lines: a session named like a task (session-start names a worker after its task)
    whose groovespace has that task, or one the grooveherdr has a pending item open with. A tab that only looks
    like a task ID ("goals-2027") woke the grooveherdr for every turn it finished, with nothing to act on (#109).
    Outside a groovespace, or in one with no Backlog.md folder, the name alone still decides."""
    roots = {g.get("name"): g.get("path") for g in report.get("groovespaces", [])}
    withs = {str(p.get("with") or "").strip().lower() for p in pending or []} - {""}
    known = {}

    def is_worker(e):
        name = (e.get("name") or "").strip()
        if e.get("role") or not TASK_AGENT.match(name):
            return False  # a coordinator, a loop or a desk (#119) is never a task's worker, whatever its name
        if {name.lower(), str(e.get("pane") or "").lower(), str(e.get("title") or "").strip().lower()} & withs:
            return True
        gs = (e.get("where") or "").split(" · ")[0] if not e.get("followed") else None
        root = roots.get(gs) if gs else None
        if root not in known:
            known[root] = task_ids(root)
        return known[root] is None or name.lower() in known[root]
    return is_worker


def wake_lines(events, due, is_worker=None):
    """The lines that wake the grooveherdr session: what it acts on, not everything the watch saw."""
    lines = []
    for e in events:
        k, name = e["kind"], ""
        if k in ("finished", "gone"):
            name = (e.get("name") or "").strip()
            if not (is_worker or (lambda x: TASK_AGENT.match((x.get("name") or "").strip())))(e):
                continue  # an ordinary session's turn: the user's own business
            lines.append("{} {}: {}".format("worker-finished" if k == "finished" else "worker-gone", name.upper(),
                                            describe(e)))
        elif k in ("in-home", "pr-failing"):
            lines.append(describe(e))
    lines += ["upgrade-due {}".format(t) for t in due]
    return lines


def still_wanted(lines, due_now):
    """The wake lines worth sending now, in order, each once: an undelivered line can wait in pending_wake for many
    checks, so repeats are collapsed, and a `daily-<start|end>-due` that's no longer due (the brief or the close was
    written meanwhile, say) is dropped. A `dream-due` waits for no brief or close: one still waiting when either
    comes due is dropped, and the groovespace dreams another day; a `visit-due` the same."""
    out = []
    for l in lines:
        m = re.match(r"^daily-(start|end)-due$", l or "")
        if not l or l in out or (m and m.group(1) not in due_now) or \
                (due_now and l.startswith(("dream-due ", "visit-due "))):
            continue
        out.append(l)
    return out


def run_check(report_file=None, notify=False):
    """One check: compare, notify, save. Returns what cmd_check and cmd_tick print or act on."""
    now = time.time()
    beat(now)
    cfg = settings()
    refreshed, unknown = "", {}
    stored = load(snapshot_path(), None)
    old = stored.get("snapshot") if isinstance(stored, dict) else None
    if report_file:
        report, prs, board = json.load(open(report_file, encoding="utf-8")), {}, ""
    else:
        refreshed = groovespaces.refresh_marketplace()  # at most once an hour: new releases show as behind
        report = groovespaces.collect(history=False)
        prs, unknown = pull_requests(cfg["repos"])
        prs, board = with_last_known(prs, unknown, old), board_state()
    new = snapshot(report, cfg, os.environ.get("HERDR_PANE_ID"), prs, board)
    events = diff(old, new)
    notified = []
    if notify:
        for e in events:
            if e["kind"] in NOTIFY:
                notify_user(e)
                notified.append(e["kind"])
    tried = (stored.get("upgrades") if isinstance(stored, dict) else None) or {}
    snoozed = {t: s for t, s in ((stored.get("snoozed") if isinstance(stored, dict) else None) or {}).items()
               if s.get("until") is None or now < float(s["until"])}  # a snooze whose time came goes away
    held_before = (stored.get("held") if isinstance(stored, dict) else None) or {}
    due, held, fresh = upgrades_sorted(report, cfg, tried, held_before, now, snoozed)
    tried.update({t: now for t in due})
    if notify:
        for t, h in held.items():  # once per hold: a notification that didn't go out is tried at the next check
            if h.get("notified") != h["key"]:
                notify_hold(t, h)
                h["notified"] = h["key"]
    # keep every other key (daily_woken among them): saving only these four used to drop daily_woken on every
    # other check, and the morning brief was asked for again and again
    state = dict(stored) if isinstance(stored, dict) else {}
    state.update({"at": now, "snapshot": new, "upgrades": tried, "snoozed": snoozed, "held": held,
                  "pending_wake": (state.get("pending_wake") or [])})
    save(snapshot_path(), state)
    return {"now": now, "report": report, "new": new, "old": old, "stored": stored, "events": events,
            "notified": notified, "due": due, "held": held, "new_holds": fresh, "refreshed": refreshed,
            "prs_unknown": unknown}


def daily_lines(stored, now=None):
    """`daily-start-due` / `daily-end-due`: the brief and the close across groovespaces, once it's due, and again
    DAILY_RETRY after the last ask while it's still due (no marker in the log: the turn may have died on a usage
    limit or a sleep), at most DAILY_TRIES times a day (#106). `daily_woken` keeps {day, at, n} for each."""
    import datetime
    import daily
    now = now or datetime.datetime.now()
    today, t = now.date().isoformat(), now.timestamp()
    woken = dict(stored.get("daily_woken") or {})
    out, changed = [], False
    for k in daily.due(now, settings()):
        w = woken.get(k)
        if isinstance(w, str):  # from an older grooveherdr: the day only, so count it as asked just now
            w = {"day": w, "at": t, "n": 1}
            woken[k], changed = w, True
        if not isinstance(w, dict) or w.get("day") != today:
            woken[k] = {"day": today, "at": t, "n": 1}
        elif int(w.get("n") or 1) < DAILY_TRIES and t - float(w.get("at") or 0) >= DAILY_RETRY:
            woken[k] = dict(w, at=t, n=int(w.get("n") or 1) + 1)
        else:
            continue
        out.append("daily-{}-due".format(k))
        changed = True
    if changed:
        state = load(snapshot_path(), {})
        state["daily_woken"] = woken
        save(snapshot_path(), state)
    return out


def quiet_since(report, old, stored, now):
    """{groovespace path: unix time since when every session there has been idle}: a session working or asking, or
    one whose turn count went up since the last check, makes its groovespace busy now; the grooveherdr's own session
    doesn't count (it's the one that dreams). A groovespace seen for the first time counts as busy now, so nothing is
    due in the first half hour of watching it."""
    before = dict(stored.get("quiet_since") or {})
    old_agents = (old or {}).get("agents", {})
    out = {}
    for g in report.get("groovespaces", []):
        path = g.get("path") or g.get("name")
        busy = any((a.get("state") in ("working", "blocked")) or
                   int(a.get("completion_seq") or 0) > int((old_agents.get(a.get("pane_id")) or {}).get("seq", 1 << 30))
                   for a in g.get("agents_detail", []) if a.get("name") != COORDINATOR)
        out[path] = now if busy or path not in before else float(before[path])
    return out


def dream_lines(report, old, stored, now=None, close_written=None, due_now=None, dream_due=None):
    """`dream-due <path>`, one per groovespace due a dream: the watch's `dream` setting on, groove 4.0's dream.py
    there says one is due (something new since the last dream, none today), and every session there idle for
    DREAM_IDLE, or the day's close already written in the home. At most one a groovespace a day, and none while the
    brief or the close is due. Records what it needs in the watch's state."""
    import datetime
    now = now or time.time()
    today = datetime.date.fromtimestamp(now).isoformat()
    state = load(snapshot_path(), {})
    quiet = quiet_since(report, old, stored, now)
    state["quiet_since"] = quiet
    out = []
    if settings().get("dream", True):
        if due_now is None:
            import daily
            due_now = daily.due(datetime.datetime.fromtimestamp(now), settings())
        if not due_now:
            if close_written is None:
                close_written = closed_today(today)
            dreamt = {p: d for p, d in (state.get("dream_woken") or {}).items() if d == today}
            checked = dict(state.get("dream_checked") or {})
            import groovetools
            for g in report.get("groovespaces", []):
                path = g.get("path")
                if not path or path in dreamt or not groovetools.groove_root(path):
                    continue
                if not close_written and now - float(quiet.get(path, now)) < DREAM_IDLE:
                    continue
                if now - float(checked.get(path) or 0) < DREAM_CHECK:
                    continue
                checked[path] = now
                due = dream_due(path) if dream_due else groovetools.run_groove(path, "dream", "due", timeout=60)[0] == 0
                if due:
                    dreamt[path] = today
                    out.append("dream-due {}".format(path))
            state["dream_woken"], state["dream_checked"] = dreamt, checked
    save(snapshot_path(), state)
    return out


def visit_lines(report, due_now=None, now=None, visit_due=None):
    """`visit-due <path>`, one per groovespace due a groovehub visit: the watch's `visit` setting on, and groove
    4.6's `groovehub.py due` there says something new came on the forum since its last visit (groove 4.7: none in
    the last 3 hours; 4.6: none today). Asked at most hourly, a wake at most every VISIT_EVERY a groovespace, and
    none while the brief or the close is due."""
    import datetime
    now = now or time.time()
    out = []
    if not settings().get("visit", True):
        return out
    if due_now is None:
        import daily
        due_now = daily.due(datetime.datetime.fromtimestamp(now), settings())
    if due_now:
        return out
    state = load(snapshot_path(), {})
    woken = {p: t for p, t in (state.get("visit_woken") or {}).items()
             if isinstance(t, (int, float)) and now - t < VISIT_EVERY}  # 0.37's were days: dropped
    checked = dict(state.get("visit_checked") or {})
    import groovetools
    for g in report.get("groovespaces", []):
        path = g.get("path")
        if not path or path in woken or not groovetools.groove_root(path):
            continue
        if now - float(checked.get(path) or 0) < VISIT_CHECK:
            continue
        checked[path] = now
        if not groovetools.hub_config(path)["read"]:
            continue
        due = visit_due(path) if visit_due else groovetools.run_groove(path, "groovehub", "due", timeout=60)[0] == 0
        if due:
            woken[path] = now
            out.append("visit-due {}".format(path))
    state["visit_woken"], state["visit_checked"] = woken, checked
    save(snapshot_path(), state)
    return out


def closed_today(day):
    """Whether today's close across groovespaces is written in the grooveherdr's home log."""
    try:
        import daily
        home = groovespaces.coordinator_home()
        return bool(home) and daily.CLOSE in daily.read(daily.log_path(home, day))
    except Exception:
        return False


def deliver(text):
    """Prompt the grooveherdr session once, only if it's ready and idle and nobody's typing in its input. (sent, why)."""
    pane = coordinator_pane()
    if not pane:
        return False, "no grooveherdr session"
    code, data = herdr("agent", "get", pane)
    agent = (data.get("result") or {}).get("agent") if code == 0 else None
    if not agent:
        return False, "no agent in the grooveherdr chat pane"
    if not agent.get("interactive_ready") or agent.get("agent_status") not in ("idle", "done"):
        return False, BUSY + (agent.get("agent_status") or "not ready")
    import relay
    try:
        typed = relay.unsent(relay.screen_of(pane))
    except Exception as e:  # the tick goes on; the wake waits for the next one (#91)
        return False, "couldn't read the grooveherdr chat's input ({}); the wake waits".format(e)
    if typed:
        return False, "the grooveherdr chat's input holds text not sent yet; the wake waits rather than type over it"
    code, data = herdr("agent", "prompt", pane, text)
    return (code == 0 and "error" not in data), json.dumps(data)[:200]


def timed_prompts():
    """Send the timed prompts that are due (timed.py). First in every tick, and even with the watch off."""
    try:
        import timed
        for line in timed.tick():
            print(line)
    except Exception as e:  # a broken timed prompt must not stop the watch
        print("timed: {}".format(e))


def tick_at_path():
    return os.path.join(groovespaces.state_dir(), "tick-at")


def back_from_away(now):
    """Record this tick's time, and return how long (seconds) it has been since the last tick when that's more
    than AWAY, else 0. Every tick counts, the watch on or off: watch-heartbeat only counts checks."""
    path = tick_at_path()
    try:
        with open(path, encoding="utf-8") as f:
            last = float(f.read().strip())
    except (OSError, ValueError):
        last = None
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("{:.0f}\n".format(now))
    return now - last if last is not None and now - last > AWAY else 0


def missed(since, now, s=None, timed_state=None):
    """What should have gone out between `since` and `now` (unix) on the days before today: timed prompts not sent,
    and briefs and closes not written. Today's are left to their own checks, which send them late or say they were
    skipped. A kept session stopped that long has keep-alive's own question (keepalive.ASK_AFTER). A list of short
    items, oldest first."""
    import datetime
    import daily
    import timed
    s = settings() if s is None else s
    if timed_state is None:
        timed_state = load(snapshot_path(), {}).get("timed") or {}
    start, end = datetime.datetime.fromtimestamp(since), datetime.datetime.fromtimestamp(now)
    out, day = [], start.date()

    def at(d, hhmm):
        h, m = map(int, hhmm.split(":"))
        return datetime.datetime.combine(d, datetime.time(h, m))
    while day < end.date():
        name = day.strftime("%a %d %b")
        for e in ([] if s.get("timed_off") else s.get("timed") or []):
            if e.get("when") == "idle" or not e.get("at") or not timed.matches(e, day) or at(day, e["at"]) < start:
                continue
            if (timed_state.get(e.get("id")) or {}).get("done") != day.isoformat():
                out.append("timed {} ({} {}{}, to {})".format(e.get("id"), name, e["at"],
                                                             "" if e.get("when") in ("daily", "weekdays", "days")
                                                             else ", once", e.get("to")))
        for kind in daily.due(at(day, "23:59"), s):
            if at(day, s.get("day_start", "08:00") if kind == "start" else s.get("day_end", "18:00")) >= start:
                out.append("{} {} (--day {})".format("brief" if kind == "start" else "close", name, day.isoformat()))
        day += datetime.timedelta(days=1)
    return out


def catch_up(now):
    """On the first tick that acts after CATCH_UP or more without one (the board was down, the computer off or
    asleep), what went undone meanwhile (missed()), as one wake line for the grooveherdr to offer the user, or a
    notification with the watch off. None of it goes out on its own: a reminder or a brief days late may no longer be
    wanted (#162). Returns the line, or ""."""
    state = load(snapshot_path(), {})
    last = state.get("acted_at")
    state["acted_at"] = now
    if not isinstance(last, (int, float)) or now - last < CATCH_UP:
        save(snapshot_path(), state)
        return ""
    items = missed(last, now)
    line = "missed {} to {}: {}".format(time.strftime("%a %d %b %H:%M", time.localtime(last)),
                                        time.strftime("%a %d %b %H:%M", time.localtime(now)),
                                        "; ".join(items)) if items else ""
    if line and settings()["enabled"]:
        state["pending_wake"] = (state.get("pending_wake") or []) + [line]
    save(snapshot_path(), state)
    if line and not settings()["enabled"]:
        herdr("notification", "show", "grooveherdr", "--body", line[:400], "--sound", "request")
    return line


def cmd_tick(a):
    now = time.time()
    away = back_from_away(now)
    if away:
        # the first tick after a sleep may be a dark wake, a second or two long: act from the next tick (#99)
        if settings()["enabled"]:
            beat(now)  # the loop is alive: `watch_state()` stays running, so nothing starts a second board
        print("back after {:.0f} min with no tick (the computer slept, or the board was off): only recorded; timed "
              "prompts, keep-alive and wakes go out from the next tick".format(away / 60))
        return
    if not a.report:
        line = catch_up(now)
        if line:
            print(line)
        timed_prompts()
    if not settings()["enabled"]:
        print("watch off")
        return
    ticks = groovespaces.watch_ticks()
    if ticks and time.time() - ticks[-1] < groovespaces.WATCH_EVERY * 0.75 and not a.report:
        print("skipped: checked {:.0f}s ago".format(time.time() - ticks[-1]))
        return
    r = run_check(a.report, notify=True)
    if not a.report:
        note = ensure_chat_name()
        if note:
            print(note)
        try:  # saved session names (#152), and the chat's reload after an upgrade (#154)
            import names
            for note in names.apply(r["report"], herdr_agents(), chat_pane=coordinator_pane()):
                print(note)
        except Exception:
            pass
    keep_alive()
    note = keep_awake()
    if note:
        print(note)
    if r["old"] is None:
        print("baseline")
        return
    is_worker = worker_test(r["report"], load(snapshot_path(), {}).get("pending") or [])
    lines = [l for l in (r["stored"] or {}).get("pending_wake", []) if l] + wake_lines(r["events"], r["due"], is_worker)
    lines += daily_lines(r["stored"] or {})
    try:
        lines += dream_lines(r["report"], r["old"], r["stored"] or {})
    except Exception as e:  # a groovespace's dream check must not stop the watch
        print("dream: {}".format(e))
    try:
        lines += visit_lines(r["report"])
    except Exception as e:  # nor its groovehub check
        print("visit: {}".format(e))
    lines += pending_due()
    import daily
    lines = still_wanted(lines, daily.due(None, settings()))
    if not lines:
        print("no wake ({} events)".format(len(r["events"])))
        return
    sent, why = deliver(WAKE_PROMPT + " | ".join(lines))
    state = load(snapshot_path(), {})
    state["pending_wake"] = [] if sent else lines[-20:]
    save(snapshot_path(), state)
    print(("woke the grooveherdr: " if sent else "wake pending ({}): ".format(why)) + " | ".join(lines))


def keep_alive():
    """The sessions set to keep going (keepalive.py): resume one whose heartbeat went stale, tell the user about a
    disconnected browser extension. Runs in the board's tick, so it outlives the grooveherdr session."""
    entries = settings()["keep_alive"]
    if not entries:
        return
    import keepalive
    state = load(snapshot_path(), {})
    lines, state["keep_alive"] = keepalive.run(entries, state.get("keep_alive"))
    save(snapshot_path(), state)
    for line in lines:
        print(line)


def keep_awake(now=None, popen=None):
    """With `config --keep-awake on` and a session kept going, hold off the Mac's idle sleep: a `caffeinate -i -t
    AWAKE_FOR`, started again when less than two ticks of it are left. It lapses on its own once the board stops,
    and a closed lid still sleeps. Where there's no caffeinate (Linux, Windows) it does nothing (#99)."""
    s = settings()
    if not s.get("keep_awake") or not s.get("keep_alive"):
        return ""
    caffeinate = shutil.which("caffeinate")
    if not caffeinate:
        return "keep-awake: no caffeinate here (macOS only), so the computer may sleep"
    now = time.time() if now is None else now
    state = load(snapshot_path(), {})
    if now < float(state.get("awake_until") or 0) - 2 * groovespaces.WATCH_EVERY:
        return ""
    try:
        (popen or subprocess.Popen)([caffeinate, "-i", "-t", str(AWAKE_FOR)], stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **procs.detached())
    except OSError as e:
        return "keep-awake: couldn't start caffeinate ({})".format(e)
    state["awake_until"] = now + AWAKE_FOR
    save(snapshot_path(), state)
    return "keep-awake: held for {:.0f} min".format(AWAKE_FOR / 60)


def cmd_check(a):
    r = run_check(a.report, notify=a.notify)
    now, report, new, old, stored = r["now"], r["report"], r["new"], r["old"], r["stored"]
    events, notified, due, refreshed = r["events"], r["notified"], r["due"], r["refreshed"]
    warning = loop_note(now)
    if refreshed.startswith("failed"):
        warning = (warning + "; " if warning else "") + "couldn't refresh the groove marketplace (" + refreshed + ")"
    for repo, why in sorted(r["prs_unknown"].items()):
        warning = (warning + "; " if warning else "") + "pull requests unknown for {} ({}; kept the last state)".format(
            repo, why)
    if a.json:
        print(json.dumps({"baseline": old is None, "events": events, "notified": notified, "warning": warning,
                          "agents": len(new["agents"]), "upgrade_due": due, "upgrade_held": r["held"],
                          "refresh": refreshed,
                          "prs_unknown": r["prs_unknown"]}, indent=2))
        return
    if old is None:
        asking = [x for x in new["agents"].values() if x["state"] == "blocked"]
        print("baseline: {} agents watched, {} groovespaces{}".format(
            len(new["agents"]), len(report.get("groovespaces", [])), ", {} asking".format(len(asking)) if asking else ""))
    elif not events and not due and not r["new_holds"]:
        print("no change")
    elif events:
        print("{} change{} since {}:".format(len(events), "" if len(events) == 1 else "s",
                                             time.strftime("%H:%M", time.localtime(stored.get("at", now)))))
        for e in events:
            print("  " + describe(e))
    for t in due:
        print("upgrade due: {} (run /grooveherdr:upgrade {} --auto)".format(t, t))
    for t in r["new_holds"]:
        print("upgrade held: " + describe_hold(t, r["held"][t]))
    if warning:
        print("⚠ " + warning)


def ensure_chat_name(pane=None):
    """herdr can lose the grooveherdr chat's agent name, after a resume or a server restart (#133). Everything that
    finds the grooveherdr by that name then misses it. Give it back: only the chat pane of the grooveherdr space, only
    when an agent runs there under another name or none. Returns a line for the tick's log, or ""."""
    pane = pane or coordinator_pane()
    if not pane:
        return ""
    code, data = herdr("agent", "get", pane)
    agent = (data.get("result") or {}).get("agent") if code == 0 else None
    if not agent or agent.get("name") == COORDINATOR:
        return ""
    code, data = herdr("agent", "rename", pane, COORDINATOR)
    if code != 0 or "error" in data:
        return ""  # another agent may hold the name: the pane check (groovespaces.is_coordinator_pane) still knows it
    return "the grooveherdr chat's agent was {}: renamed it {} again".format(
        repr(agent.get("name")) if agent.get("name") else "unnamed", COORDINATOR)


def herdr_agents():
    code, data = herdr("agent", "list")
    return (data.get("result") or {}).get("agents", []) if code == 0 else []


def coordinator_pane():
    """The pane of the grooveherdr session: the chat pane of the grooveherdr space."""
    try:
        import space
        ws = space.find_space(space.load_config().get("label", COORDINATOR))
        if ws:
            chat = next((p for p in space.panes_of(ws["workspace_id"]) if (p.get("label") or "") == "chat"), None)
            return chat.get("pane_id") if chat else None
    except Exception:
        pass
    return None


def cmd_status(a):
    ticks = groovespaces.watch_ticks()
    pane = coordinator_pane()
    now = time.time()
    state = load(snapshot_path(), {})
    snoozed = {t: s for t, s in (state.get("snoozed") or {}).items() if is_snoozed({t: s}, t, now)}
    held = state.get("held") or {}
    try:
        import sentinel
        guard = {"running": bool(sentinel.running()), "alarm": (load(sentinel.state_path(), {}) or {}).get("alarm")}
    except Exception:
        guard = {"running": False, "alarm": None}
    out = {"loop": groovespaces.watch_state(), "last_check": ticks[-1] if ticks else None,
           "enabled": settings()["enabled"], "coordinator_pane": pane,
           "here": bool(pane) and os.environ.get("HERDR_PANE_ID") == pane,
           "state": groovespaces.state_dir(), "settings": settings_path(), "snoozed": snoozed,
           "held": held, "sentinel": guard, "keep_awake": settings()["keep_awake"]}
    if a.json:
        print(json.dumps(out, indent=2))
    else:
        age = "{:.0f}s ago".format(now - ticks[-1]) if ticks else "never"
        print("watch loop: {} (last check {}){}{}; this pane is {}the grooveherdr session's".format(
            out["loop"], age, "" if out["enabled"] else ", turned off",
            ", keeping the Mac awake while sessions are kept going" if out["keep_awake"] else "",
            "" if out["here"] else "not "))
        for t, s in sorted(snoozed.items()):
            print("snoozed: {} {}{}".format(t, "until " + time.strftime("%Y-%m-%d %H:%M", time.localtime(s["until"]))
                                           if s.get("until") else "until unsnoozed",
                                           " ({})".format(s["note"]) if s.get("note") else ""))
        print("sentinel: {}{}".format("running" if guard["running"] else "not running (the board's next tick starts it)",
                                      "; last alarm {}: {}".format(time.strftime("%Y-%m-%d %H:%M", time.localtime(
                                          guard["alarm"]["at"])), guard["alarm"].get("action", ""))
                                      if guard.get("alarm") else ""))
        for t, h in sorted(held.items()):
            print("upgrade held since {}: {}".format(time.strftime("%Y-%m-%d %H:%M", time.localtime(h.get("since") or now)),
                                                     describe_hold(t, h)))


BUSY = "the grooveherdr session is "


def ensure_loop(wait=0.0, since=None, sleep=time.sleep, poll=None):
    """Make sure the watch runs: the board runs `tick`, so make sure the board runs. No Claude turn.
    What happened: off, running, board started, or why not. --since and --wait are kept for older callers."""
    if not settings()["enabled"]:
        return "off"
    if since is None and groovespaces.watch_state() == "running" and board_state() == "running":
        return "running"
    try:
        p = subprocess.run([sys.executable, os.path.join(HERE, "space.py"), "board", "--wait", str(max(wait, 0.0))],
                           capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=max(wait, 0.0) + 60)
        out = (p.stdout or p.stderr).strip()
        return "board started ({})".format(out[:120]) if p.returncode == 0 else "couldn't start the board: " + out[:200]
    except Exception as e:
        return "couldn't start the board: {}".format(e)


def ensure_loop_later(wait=1800, poll=None):
    """Hand the wait for a busy session to a background ensure-loop, so the caller (a key binding) returns now."""
    try:
        subprocess.Popen([sys.executable, os.path.abspath(__file__), "ensure-loop", "--wait", str(wait),
                          "--poll", str(POLL if poll is None else poll)],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         **procs.detached())  # on Windows too: start_new_session does nothing there (#91)
        return "busy; the watch starts when the grooveherdr session is idle"
    except Exception as e:
        return "busy, and couldn't wait in the background ({})".format(e)


def cmd_config(a):
    s = load(settings_path(), {})
    follow, repos = s.get("follow", []), s.get("repos", [])
    for d in a.follow:
        d = os.path.realpath(os.path.expanduser(d))
        if d not in follow:
            follow.append(d)
    follow = [d for d in follow if d not in {os.path.realpath(os.path.expanduser(x)) for x in a.unfollow}]
    for r in a.repo:
        if r not in repos:
            repos.append(r)
    repos = [r for r in repos if r not in a.no_repo]
    s.update(follow=follow, repos=repos)
    if a.on or a.off:
        s["enabled"] = bool(a.on)
    if a.auto_upgrade:
        s["auto_upgrade"] = a.auto_upgrade == "on"
    if a.daily:
        s["daily"] = a.daily == "on"
    for key in ("day_start", "day_end"):
        v = getattr(a, key)
        if v:
            if not __import__("re").match(r"^\d{2}:\d{2}$", v):
                sys.exit("watch: {} takes HH:MM".format(key.replace("_", "-")))
            s[key] = v
    if a.keep_alive:
        if not a.heartbeat:
            sys.exit("watch: --keep-alive needs --heartbeat <file>, the file the session touches as it runs")
        entry = {"target": a.keep_alive, "heartbeat": os.path.realpath(os.path.expanduser(a.heartbeat)),
                 "stale": a.stale or 30}
        if a.resume_message:
            entry["message"] = a.resume_message
        s["keep_alive"] = [e for e in s.get("keep_alive", []) if e.get("target") != a.keep_alive] + [entry]
    if a.no_keep_alive:
        s["keep_alive"] = [e for e in s.get("keep_alive", []) if e.get("target") != a.no_keep_alive]
    if a.keep_awake:
        s["keep_awake"] = a.keep_awake == "on"
    if a.dream:
        s["dream"] = a.dream == "on"
    if a.visit:
        s["visit"] = a.visit == "on"
    if a.daily_days:
        if not weekdays_of(a.daily_days):
            sys.exit("watch: --daily-days takes weekdays, weekends, every, or day names like mon,tue,wed")
        s["daily_days"] = a.daily_days.strip().lower()
    save(settings_path(), s)
    print(json.dumps(settings(), indent=2))


def main():
    ap = argparse.ArgumentParser(description="grooveherdr's watch")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("--notify", action="store_true", help="post a herdr notification for what needs the user")
    c.add_argument("--json", action="store_true")
    c.add_argument("--report", help="a saved `groovespaces.py --json` report instead of asking herdr (for tests)")
    k = sub.add_parser("tick")
    k.add_argument("--report", help="a saved `groovespaces.py --json` report instead of asking herdr (for tests)")
    s = sub.add_parser("status")
    s.add_argument("--json", action="store_true")
    e = sub.add_parser("ensure-loop")
    e.add_argument("--wait", type=float, default=0.0,
                   help="seconds to keep waiting for the grooveherdr session to be ready and idle")
    e.add_argument("--since", type=float,
                   help="a restart time (unix seconds): checks from before don't count, and the start is sent anyway")
    e.add_argument("--poll", type=float, default=POLL, help=argparse.SUPPRESS)
    e.add_argument("--later", action="store_true",
                   help="if the session is busy, keep waiting in the background (--wait, default 30 minutes)")
    pe = sub.add_parser("pending")
    pe.add_argument("action", choices=("add", "list", "done"))
    pe.add_argument("what", nargs="?", default="", help="add: what's pending, in a line; done: its ID")
    pe.add_argument("--with", dest="target", help="add: the session it's with")
    pe.add_argument("--until", help="add: when it's due (HH:MM, YYYY-MM-DD HH:MM, +90m, +2h)")
    pe.add_argument("--note", help="done: how it ended")
    pe.add_argument("--json", action="store_true")
    for name in ("snooze", "unsnooze"):
        z = sub.add_parser(name)
        z.add_argument("target", help="a groovespace's name, or grooveherdr")
        if name == "snooze":
            z.add_argument("--until", help="HH:MM, YYYY-MM-DD HH:MM, +90m or +2h (none: until unsnoozed)")
            z.add_argument("--note", help="why, such as the window agreed with that space's session")
    g = sub.add_parser("config")
    g.add_argument("--follow", action="append", default=[])
    g.add_argument("--unfollow", action="append", default=[])
    g.add_argument("--repo", action="append", default=[])
    g.add_argument("--no-repo", action="append", default=[])
    g.add_argument("--on", action="store_true")
    g.add_argument("--off", action="store_true")
    g.add_argument("--auto-upgrade", choices=("on", "off"))
    g.add_argument("--daily", choices=("on", "off"), help="the brief and close across groovespaces, on their own")
    g.add_argument("--keep-alive", metavar="TARGET", help="keep a session going: its tab label, agent name or session id")
    g.add_argument("--heartbeat", metavar="FILE", help="with --keep-alive: the file the session touches as it runs")
    g.add_argument("--stale", type=float, metavar="MINUTES", help="with --keep-alive: how old the heartbeat may get (30)")
    g.add_argument("--resume-message", help="with --keep-alive: what to tell it ({file} and {minutes} are filled in)")
    g.add_argument("--no-keep-alive", metavar="TARGET", help="stop keeping a session going")
    g.add_argument("--keep-awake", choices=("on", "off"),
                   help="on a Mac, hold off idle sleep while a session is kept going (off by default)")
    g.add_argument("--dream", choices=("on", "off"),
                   help="wake the grooveherdr to dream in groovespaces that have something new and went quiet (on)")
    g.add_argument("--visit", choices=("on", "off"),
                   help="wake the grooveherdr to visit groovehub in groovespaces where something new came (on)")
    g.add_argument("--daily-days", metavar="DAYS",
                   help="the days the brief and close are due: weekdays (default), every, or names like mon,thu")
    g.add_argument("--day-start", help="HH:MM: the brief is due from then (default 08:00)")
    g.add_argument("--day-end", help="HH:MM: the close is due from then (default 18:00)")
    a = ap.parse_args()
    if a.cmd == "check":
        cmd_check(a)
    elif a.cmd == "tick":
        cmd_tick(a)
    elif a.cmd == "status":
        cmd_status(a)
    elif a.cmd in ("snooze", "unsnooze"):
        cmd_snooze(a)
    elif a.cmd == "pending":
        cmd_pending(a)
    elif a.cmd == "ensure-loop":
        # with --later, try once now and leave any waiting to a background process
        result = ensure_loop(0 if a.later else a.wait, a.since, poll=a.poll)
        if a.later and result and result.startswith(BUSY):
            result = ensure_loop_later(a.wait or 1800, a.poll)
        print(result)
    else:
        cmd_config(a)


if __name__ == "__main__":
    main()
