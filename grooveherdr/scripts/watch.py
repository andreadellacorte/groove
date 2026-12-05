#!/usr/bin/env python3
"""grooveherdr's watch: what changed since the last look, for the grooveherdr session to act on.

  check        compare herdr's agents, the groovespaces and (optionally) GitHub pull requests with the last
               check, print only what changed, and save the new snapshot. A turn an agent finished counts even
               when its state reads `idle` before and after: herdr's `completion_seq` goes up on every finished
               turn, and a focused pane never shows `done`. --notify posts a herdr notification for what needs
               the user: an agent newly blocked, a groovespace newly behind, a pull request newly ready or failing,
               the board down. `/grooveherdr:watch` runs this under `/loop 2m /grooveherdr:watch`.
  status       whether the watch loop is running (a check in the last few minutes), and whether this pane is
               the grooveherdr session's.
  ensure-loop  start the loop in the grooveherdr session if it has stopped: only when no check ran for a while
               (or none since --since), the session is ready and idle, and the watch is on. Never types into a
               shell, never starts a second loop on purpose. restart_herdr.py and `space.py open` run it.
  config       --follow DIR / --unfollow DIR: agents outside any groovespace to watch too, by folder (agents in
               groovespaces are always watched). --repo OWNER/NAME / --no-repo OWNER/NAME: repositories whose
               pull requests to watch (needs `gh`). --on / --off: the watch as a whole.

What it watches: every agent in a groovespace, and agents whose folder is under a followed one; never the
grooveherdr session itself (its own checks would count as finished turns). After a herdr restart the sequence
numbers start again, so an agent whose number went down is re-baselined, not reported.

Usage: watch.py check [--notify] [--json] [--report FILE] | status [--json] | ensure-loop [--wait S] [--since UNIX]
       | config [--follow DIR] [--unfollow DIR] [--repo R] [--no-repo R] [--on | --off]
State: <state dir>/watch.json and watch-heartbeat. Settings: <config dir>/watch.json. Python 3.9, standard library only.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import groovespaces  # noqa: E402
import runner  # noqa: E402

COORDINATOR = "grooveherdr"
LOOP_PROMPT = "/loop 2m /grooveherdr:watch"
NOTIFY = ("blocked", "behind", "pr-ready", "pr-failing", "board")


# ---------------------------------------------------------------- files

def snapshot_path():
    return os.path.join(groovespaces.state_dir(), "watch.json")


def settings_path():
    return os.path.join(runner.config_dir(), "watch.json")


def load(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return default


def save(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    os.replace(tmp, path)


def settings():
    s = load(settings_path(), {})
    return {"follow": s.get("follow", []), "repos": s.get("repos", []), "enabled": s.get("enabled", True)}


def beat(now):
    """Record a check, first thing, so a check that fails later still counts as the loop being alive."""
    ticks = (groovespaces.watch_ticks() + [now])[-6:]
    path = groovespaces.watch_heartbeat_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write("\n".join("{:.0f}".format(t) for t in ticks) + "\n")


def herdr(*args, timeout=15):
    try:
        p = subprocess.run(["herdr"] + list(args), capture_output=True, text=True, timeout=timeout)
        out = (p.stdout or "").strip() or (p.stderr or "").strip()
        return p.returncode, (json.loads(out) if out.startswith("{") else {"raw": out})
    except Exception as e:
        return 1, {"raw": str(e)}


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
                             "followed": gs is None}
    return out


def pr_rows(items):
    """Open pull requests from `gh pr list --json number,title,isDraft,mergeable,statusCheckRollup`, keyed by number,
    each with a verdict: ready (mergeable, not a draft, every check passed), failing (a check failed) or pending."""
    out = {}
    for pr in items:
        checks = pr.get("statusCheckRollup") or []
        results = [(c.get("conclusion") or c.get("state") or c.get("status") or "").upper() for c in checks]
        if any(r in ("FAILURE", "ERROR", "CANCELLED", "TIMED_OUT", "ACTION_REQUIRED") for r in results):
            verdict = "failing"
        elif pr.get("isDraft") or pr.get("mergeable") != "MERGEABLE" or any(
                r not in ("SUCCESS", "NEUTRAL", "SKIPPED") for r in results):
            verdict = "pending"
        else:
            verdict = "ready"
        out[str(pr.get("number"))] = {"title": pr.get("title", ""), "verdict": verdict}
    return out


def pull_requests(repos):
    if not repos or not shutil.which("gh"):
        return {}
    out = {}
    for repo in repos:
        try:
            p = subprocess.run(["gh", "pr", "list", "-R", repo, "--json",
                                "number,title,isDraft,mergeable,statusCheckRollup"],
                               capture_output=True, text=True, timeout=20)
            if p.returncode == 0:
                out[repo] = pr_rows(json.loads(p.stdout or "[]"))
        except Exception:
            pass
    return out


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
            "behind": {g["name"]: list(g.get("needs_upgrade") or []) for g in report.get("groovespaces", [])},
            "prs": prs or {}, "board": board}


# ---------------------------------------------------------------- the diff

def diff(old, new):
    """Events between two snapshots, most urgent first. A missing old snapshot is a baseline: no events.
    An agent seen for the first time is a baseline too, unless it's blocked. An agent whose completion_seq went
    down (herdr restarted) is re-baselined."""
    if old is None:
        return []
    events = []
    oa, na = old.get("agents", {}), new.get("agents", {})
    for pane, a in na.items():
        before = oa.get(pane)
        label = {"pane": pane, "where": a["where"], "title": a["title"], "followed": a["followed"]}
        if a["state"] == "blocked" and (before is None or before["state"] != "blocked"):
            events.append(dict(label, kind="blocked"))
        elif before is not None and a["seq"] > before["seq"]:
            events.append(dict(label, kind="finished", state=a["state"]))
    for pane, a in oa.items():
        if pane not in na:
            events.append({"kind": "gone", "pane": pane, "where": a["where"], "title": a["title"],
                           "followed": a["followed"]})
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
    if new.get("board") == "down" and old.get("board") != "down":
        events.append({"kind": "board"})
    order = ["blocked", "pr-failing", "pr-ready", "finished", "behind", "board", "pr-new", "pr-closed", "gone"]
    return sorted(events, key=lambda e: order.index(e["kind"]))


def describe(e):
    k = e["kind"]
    if k in ("blocked", "finished", "gone"):
        line = "{:<9} {} · {} [{}]".format(k, e["where"], e["title"] or "agent", e["pane"])
        if e.get("followed"):
            line += " (followed)"
        return line + (", now {}".format(e.get("state")) if k == "finished" else "")
    if k == "behind":
        return "behind    {}: {}".format(e["groovespace"], e["what"])
    if k.startswith("pr-"):
        return "{:<10} {}#{} {}".format(k, e["repo"], e["number"], e["title"])
    if k == "board":
        return "board     the grooveherdr board isn't running: `space.py board` starts it again"
    return json.dumps(e)


def notify(e):
    body = describe(e).split(None, 1)[-1]
    herdr("notification", "show", "grooveherdr", "--body", "{}: {}".format(e["kind"], body), "--sound", "request")


def loop_note(now):
    """A warning when checks come much faster than the loop's period: more than one watch loop is running."""
    recent = [t for t in groovespaces.watch_ticks() if now - t < groovespaces.WATCH_EVERY * 1.25]
    return "more than one watch loop seems to be running ({} checks in the last {}s): keep one".format(
        len(recent), int(groovespaces.WATCH_EVERY * 1.25)) if len(recent) >= 3 else ""


# ---------------------------------------------------------------- commands

def cmd_check(a):
    now = time.time()
    beat(now)
    cfg = settings()
    if a.report:
        report, prs, board = json.load(open(a.report)), {}, ""
    else:
        report = groovespaces.collect(history=False)
        prs, board = pull_requests(cfg["repos"]), board_state()
    new = snapshot(report, cfg, os.environ.get("HERDR_PANE_ID"), prs, board)
    stored = load(snapshot_path(), None)
    old = stored.get("snapshot") if isinstance(stored, dict) else None
    events = diff(old, new)
    notified = []
    if a.notify:
        for e in events:
            if e["kind"] in NOTIFY:
                notify(e)
                notified.append(e["kind"])
    save(snapshot_path(), {"at": now, "snapshot": new})
    warning = loop_note(now)
    if a.json:
        print(json.dumps({"baseline": old is None, "events": events, "notified": notified, "warning": warning,
                          "agents": len(new["agents"])}, indent=2))
        return
    if old is None:
        blocked = [x for x in new["agents"].values() if x["state"] == "blocked"]
        print("baseline: {} agents watched, {} groovespaces{}".format(
            len(new["agents"]), len(new["behind"]), ", {} blocked".format(len(blocked)) if blocked else ""))
    elif not events:
        print("no change")
    else:
        print("{} change{} since {}:".format(len(events), "" if len(events) == 1 else "s",
                                             time.strftime("%H:%M", time.localtime(stored.get("at", now)))))
        for e in events:
            print("  " + describe(e))
    if warning:
        print("⚠ " + warning)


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
    out = {"loop": groovespaces.watch_state(), "last_check": ticks[-1] if ticks else None,
           "enabled": settings()["enabled"], "coordinator_pane": pane,
           "here": bool(pane) and os.environ.get("HERDR_PANE_ID") == pane,
           "state": groovespaces.state_dir(), "settings": settings_path()}
    if a.json:
        print(json.dumps(out, indent=2))
    else:
        age = "{:.0f}s ago".format(time.time() - ticks[-1]) if ticks else "never"
        print("watch loop: {} (last check {}){}; this pane is {}the grooveherdr session's".format(
            out["loop"], age, "" if out["enabled"] else ", turned off", "" if out["here"] else "not "))


def ensure_loop(wait=0.0, since=None, sleep=time.sleep):
    """What happened: running, off, not in use, started, or why it wasn't started."""
    if not settings()["enabled"]:
        return "off"
    if groovespaces.watch_state() == "never":
        return "not in use"  # nobody has run the watch here: don't start a loop that costs tokens unasked
    deadline = time.time() + max(0.0, wait)
    while True:
        ticks = groovespaces.watch_ticks()
        if since is not None:
            alive = bool(ticks) and ticks[-1] > since
        else:
            alive = groovespaces.watch_state() == "running"
        if alive:
            return "running"
        if time.time() >= deadline:
            break
        sleep(5)
    pane = coordinator_pane()
    if not pane:
        return "no grooveherdr session"
    code, data = herdr("agent", "get", pane)
    agent = (data.get("result") or {}).get("agent") if code == 0 else None
    if not agent:
        return "no agent in the grooveherdr chat pane"
    if not agent.get("interactive_ready") or agent.get("agent_status") not in ("idle", "done"):
        return "the grooveherdr session is {}; not started".format(agent.get("agent_status") or "not ready")
    code, data = herdr("agent", "prompt", pane, LOOP_PROMPT)
    return "started" if code == 0 else "couldn't start it: {}".format(json.dumps(data)[:200])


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
    save(settings_path(), s)
    print(json.dumps(settings(), indent=2))


def main():
    ap = argparse.ArgumentParser(description="grooveherdr's watch")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("--notify", action="store_true", help="post a herdr notification for what needs the user")
    c.add_argument("--json", action="store_true")
    c.add_argument("--report", help="a saved `groovespaces.py --json` report instead of asking herdr (for tests)")
    s = sub.add_parser("status")
    s.add_argument("--json", action="store_true")
    e = sub.add_parser("ensure-loop")
    e.add_argument("--wait", type=float, default=0.0, help="seconds to wait for a check before starting the loop")
    e.add_argument("--since", type=float, help="count only checks after this time (unix seconds), e.g. a restart")
    g = sub.add_parser("config")
    g.add_argument("--follow", action="append", default=[])
    g.add_argument("--unfollow", action="append", default=[])
    g.add_argument("--repo", action="append", default=[])
    g.add_argument("--no-repo", action="append", default=[])
    g.add_argument("--on", action="store_true")
    g.add_argument("--off", action="store_true")
    a = ap.parse_args()
    if a.cmd == "check":
        cmd_check(a)
    elif a.cmd == "status":
        cmd_status(a)
    elif a.cmd == "ensure-loop":
        print(ensure_loop(a.wait, a.since))
    else:
        cmd_config(a)


if __name__ == "__main__":
    main()
