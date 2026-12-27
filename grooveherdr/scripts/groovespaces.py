#!/usr/bin/env python3
"""List the groovespaces on this machine and what is running in each. Read-only, except the registry.

A groovespace is one repo with a .groove/index.md, together with its git worktrees. They are found in
  - herdr's live panes (`herdr pane list`, `herdr workspace list`),
  - herdr's saved session (session.json in the session directory `herdr session list --json` reports),
  - Claude Code's history (the cwd recorded in each project's newest transcript),
  - the registry this script keeps, so a groovespace stays listed after its panes close.

It also reports grooveherdr's own versions on both sides (`grooveherdr`): the Claude Code plugin and the herdr
plugin, each against the newest copy Claude Code has seen (its plugin cache and its clone of the marketplace, the
same repo herdr installs from), so grooveherdr can tell when it's behind itself.

For each groovespace it reports the repo's groove-version, the groove plugin version installed for it and
the newest one available, the task store and its task counts, today's daily log, uncommitted files, and
the herdr spaces and agents (by state) whose panes run in it. Each agent carries herdr's `completion_seq`,
which goes up every time it finishes a turn, even when its state reads `idle` before and after (a focused pane
never shows `done`), so a watch can tell that a turn finished between two looks.

Usage:
  groovespaces.py [--json | --line] [--no-live] [--no-history]
                  [--panes FILE --workspaces FILE [--agents FILE] [--tabs FILE]] [--session-file FILE] [--claude-dir DIR]
                  [--plugins-dir DIR] [--registry FILE] [--forget PATH] [--unforget PATH] [--add PATH]
                  [--herdr-plugins FILE] [--refresh]
--refresh first brings Claude Code's copy of the groove marketplace up to date when it's more than an hour old
(`claude plugin marketplace update groove`), so a new groove or grooveherdr release shows as `behind`.

--line prints one short status line for herdr's tab bar (live panes and the registry only, so it's quick).
Groovespaces under the system temp dirs or the cache folder (dirs.cache_home(), ~/.cache by default: test repos and
scratch work) are skipped unless --include-temp. --forget drops a groovespace for good: the registry remembers it,
so live panes and history can't bring it back; --unforget lists it again. --add lists a new groovespace before any
pane or transcript has run in it (newspace.py does it as it sets one up).
--panes/--workspaces/--agents/--tabs read saved `herdr pane list` / `workspace list` / `agent list` / `tab list` output
instead of asking herdr. The report's `spaces` lists every herdr space in herdr's order, with its tabs, including spaces
where no agent runs; each agent carries its tab's label (`tab`, empty when the tab has herdr's default number).
Python 3.9, standard library only. Exits 0; problems with one source are reported as notes, never fatal.
"""
import argparse
import glob
import json
import os
import re
import subprocess
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dirs  # noqa: E402
import procs  # noqa: E402
import reloadturns  # noqa: E402
from common import load_json, read, role_of, roles_of, run, version_tuple  # noqa: E402,F401  (other scripts use them from here too)

STATES = ("working", "blocked", "done", "idle", "unknown")  # herdr's own states, as the JSON report keeps them
# The words grooveherdr and groove show for a session's state (`done` is for tasks only): herdr's blocked is asking,
# its done (a turn finished that you haven't focused since) is unread, and unknown counts as idle.
WORDS = {"working": "working", "blocked": "asking", "done": "unread", "idle": "idle", "unknown": "idle"}


def word(state):
    return WORDS.get(state or "unknown", "idle")
# macOS keeps per-user temp folders under /var/folders even when $TMPDIR points elsewhere; dirs.temp_dir() adds
# the one Python uses ($TMPDIR, %TEMP% on Windows...).
TEMP_ROOTS = ("/tmp/", "/private/tmp/", "/var/folders/", "/private/var/folders/")


def herdr_list(data, key):
    """The list under `key` in herdr's JSON: {"result": {key: [...]}} (herdr 0.9), or {key: [...]}, or a list."""
    if isinstance(data, dict):
        inner = data.get("result") if isinstance(data.get("result"), dict) else data
        value = inner.get(key)
        return [d for d in value if isinstance(d, dict)] if isinstance(value, list) else []
    return [d for d in data if isinstance(d, dict)] if isinstance(data, list) else []


def run_bounded(cmd, timeout):
    """(returncode, stdout), or (None, "") when it didn't finish in `timeout` seconds. The command runs in its own
    process group, killed as a whole on a timeout, so nothing it started (git under claude, say) can keep the caller
    waiting on its output."""
    import signal
    try:
        p = subprocess.Popen(procs.resolve(cmd), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
                             **procs.detached())
    except Exception:
        return 1, ""
    try:
        out, _ = p.communicate(timeout=timeout)
        return p.returncode, out or ""
    except subprocess.TimeoutExpired:
        stop(p, signal)
        return None, ""


def stop(p, signal):
    """Kill a process started with procs.detached(), and everything it started (on Windows too, #91). `signal` is
    unused: callers still pass it."""
    if not procs.kill_tree(p.pid):  # gone already, or the tree couldn't be killed: at least the process itself
        try:
            p.kill()
        except Exception:
            pass
    try:
        p.communicate(timeout=2)
    except Exception:
        pass


# ---------------------------------------------------------------- resolving a folder to its groovespace

_cache = {}


def groovespace_of(path):
    """The groovespace root a folder belongs to, or None. Worktrees resolve to their main repo."""
    if not path:
        return None
    path = os.path.realpath(os.path.expanduser(path))
    if path in _cache:
        return _cache[path]
    root = None
    if os.path.isdir(path):
        code, out = run(["git", "-C", path, "rev-parse", "--path-format=absolute", "--git-common-dir"])
        common = out.strip()
        if code == 0 and common.endswith("/.git"):
            # git answers with forward slashes on Windows (C:/Users/...): realpath gives the form every other folder
            # here has, so the root matches --forget's, the registry's and installed_plugins.json's (#95)
            main = os.path.realpath(os.path.dirname(common))
            if os.path.isfile(os.path.join(main, ".groove", "index.md")):
                root = main
        if root is None:
            d = path
            while d and d != os.path.dirname(d):
                if os.path.isfile(os.path.join(d, ".groove", "index.md")):
                    root = d
                    break
                d = os.path.dirname(d)
    _cache[path] = root
    return root


# ---------------------------------------------------------------- sources

def live_herdr(panes_file=None, workspaces_file=None, agents_file=None, tabs_file=None):
    """(panes, workspaces, note). Each pane: workspace_id, tab_id, cwd, agent, agent_status, its tab's label
    (`tab_label`), and for agents the `completion_seq` and `agent_name` from `herdr agent list` (pane list doesn't
    carry them). Each workspace gets its `tabs` from `herdr tab list`."""
    if panes_file:
        panes = herdr_list(load_json(read(panes_file)), "panes")
        workspaces = herdr_list(load_json(read(workspaces_file)), "workspaces") if workspaces_file else []
        agents = herdr_list(load_json(read(agents_file)), "agents") if agents_file else []
        tabs = herdr_list(load_json(read(tabs_file)), "tabs") if tabs_file else []
        return with_tabs(with_agents(panes, agents), workspaces, tabs), workspaces, None
    code, out = run(["herdr", "pane", "list"])
    if code != 0:
        return [], [], "herdr isn't reachable, so live panes aren't included"
    panes = herdr_list(load_json(out), "panes")
    code, out = run(["herdr", "workspace", "list"])
    workspaces = herdr_list(load_json(out), "workspaces") if code == 0 else []
    code, out = run(["herdr", "agent", "list"])
    agents = herdr_list(load_json(out), "agents") if code == 0 else []
    code, out = run(["herdr", "tab", "list"])
    tabs = herdr_list(load_json(out), "tabs") if code == 0 else []
    return with_tabs(with_agents(panes, agents), workspaces, tabs), workspaces, None


def tab_name(label):
    """A tab's label as a name, or "" for herdr's default label (the tab's number)."""
    label = (label or "").strip()
    return "" if label.isdigit() else label


def with_tabs(panes, workspaces, tabs):
    """Add each pane's tab label, and each workspace's tabs (in herdr's order)."""
    by_id = {t.get("tab_id"): t for t in tabs}
    for p in panes:
        p["tab_label"] = tab_name((by_id.get(p.get("tab_id")) or {}).get("label"))
    for w in workspaces:
        w["tabs"] = sorted(({"tab_id": t.get("tab_id"), "label": t.get("label") or "", "number": t.get("number") or 0}
                            for t in tabs if t.get("workspace_id") == w.get("workspace_id")), key=lambda t: t["number"])
    return panes


def with_agents(panes, agents, reloads=None):
    """Add each agent's completion_seq (0 before its first finished turn: herdr leaves it out until then, and
    resets it when the server restarts) and its herdr name to its pane. A session that's done only with the turn a
    grooveherdr `/reload-plugins` made is read (#189, reloadturns.py): `reloads` is that record, read when not given."""
    by_pane = {a.get("pane_id"): a for a in agents}
    reloads = reloadturns.load() if reloads is None else reloads
    for p in panes:
        a = by_pane.get(p.get("pane_id"))
        if a is not None and p.get("agent_status") == "done" and reloadturns.made(reloads.get(p.get("pane_id")), a):
            p["agent_status"] = "idle"
        if a is not None:
            try:
                p["completion_seq"] = int(a.get("completion_seq") or 0)
            except (TypeError, ValueError):
                p["completion_seq"] = 0
            p["agent_name"] = a.get("name") or ""
    return panes


def session_file():
    """herdr's saved session for the default session (session.json in its session directory)."""
    code, out = run(["herdr", "session", "list", "--json"])
    data = load_json(out) if code == 0 else None
    for s in (data or {}).get("sessions", []):
        if s.get("default") and s.get("session_dir"):
            return os.path.join(s["session_dir"], "session.json")
    return dirs.herdr("session.json")


def saved_session_cwds(path):
    data = load_json(read(path)) or {}
    out = []
    for ws in data.get("workspaces", []):
        for tab in ws.get("tabs", []):
            for pane in (tab.get("panes") or {}).values():
                if isinstance(pane, dict) and pane.get("cwd"):
                    out.append(pane["cwd"])
        if ws.get("identity_cwd"):
            out.append(ws["identity_cwd"])
    return out


def history_cwds(claude_dir):
    """The cwd recorded in each Claude Code project's newest transcript."""
    out = []
    for project in glob.glob(os.path.join(claude_dir, "projects", "*")):
        transcripts = glob.glob(os.path.join(project, "*.jsonl"))
        if not transcripts:
            continue
        newest = max(transcripts, key=os.path.getmtime)
        try:
            with open(newest, encoding="utf-8", errors="replace") as f:
                for i, line in enumerate(f):
                    m = re.search(r'"cwd"\s*:\s*"((?:[^"\\]|\\.)*)"', line)
                    if m:
                        out.append(json.loads('"{}"'.format(m.group(1))))
                        break
                    if i > 200:
                        break
        except Exception:
            continue
    return out


def cache_dir():
    return dirs.cache_home()


def is_temp(path):
    """Folders under the system temp dirs or the cache folder: test repos and scratch work, such as the
    groove × herdr check's fixture in ~/.cache, not groovespaces."""
    under = lambda d: os.path.normcase(os.path.join(os.path.realpath(d), ""))  # noqa: E731  (trailing separator)
    p = under(path)
    return p.startswith(TEMP_ROOTS) or any(p.startswith(under(d)) for d in (dirs.temp_dir(), cache_dir()))


def load_registry(path):
    """(groovespaces, forgotten): the roots seen so far, and the ones the user dropped with --forget. Each as its real
    path, once: on Windows a registry written before groovespace_of() used realpath can hold a groovespace twice, in
    git's spelling with forward slashes and in realpath's (#95)."""
    data = load_json(read(path)) or {}
    pick = lambda key: list(dict.fromkeys(  # noqa: E731
        os.path.realpath(p) for p in data.get(key, []) if isinstance(p, str) and p))
    return pick("groovespaces"), pick("forgotten")


def save_registry(path, roots, forgotten=()):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"groovespaces": sorted(roots), "forgotten": sorted(set(forgotten))}, f, indent=2)
            f.write("\n")
    except Exception:
        pass


def register(path, registry=None):
    """List a groovespace in the registry, and take it off the forgotten list. Its root, or None when the folder isn't
    a groovespace (no .groove/index.md)."""
    root = os.path.realpath(os.path.expanduser(path))
    if not os.path.isfile(os.path.join(root, ".groove", "index.md")):
        return None
    registry = registry or default_registry()
    known, forgotten = load_registry(registry)
    save_registry(registry, set(known) | {root}, [f for f in forgotten if f != root])
    return root


# ---------------------------------------------------------------- status of one groovespace

def plugin_versions(plugins_dir, root):
    """(installed for this repo, newest available, path of the newest cached copy) for groove@groove."""
    installed = ""
    data = load_json(read(os.path.join(plugins_dir, "installed_plugins.json"))) or {}
    entries = (data.get("plugins") or data).get("groove@groove", []) if isinstance(data, dict) else []
    for e in entries if isinstance(entries, list) else []:
        if e.get("scope") == "project" and os.path.realpath(e.get("projectPath", "")) == root:
            installed = e.get("version", "")
            break
    else:
        installed = next((e.get("version", "") for e in entries if e.get("scope") == "user"), "")
    cached = [os.path.basename(d) for d in glob.glob(os.path.join(plugins_dir, "cache", "groove", "groove", "*"))]
    market = load_json(read(os.path.join(plugins_dir, "marketplaces", "groove", ".claude-plugin", "plugin.json"))) or {}
    candidates = [v for v in cached + [market.get("version", "")] if re.match(r"^\d+\.\d+\.\d+$", v or "")]
    available = max(candidates, key=version_tuple) if candidates else ""
    path = os.path.join(plugins_dir, "cache", "groove", "groove", available)
    return installed, available, path if available and os.path.isdir(path) else ""


def own_versions(plugins_dir, herdr_plugins):
    """grooveherdr's own versions: {"claude": {...}, "herdr": {...}, "projects": [...], "behind": [...]}, or {} when
    it's installed on neither side. `installed` on the Claude Code side is the lowest across the folders it's installed
    for (any one behind counts); `available` is the newest copy Claude Code has seen. herdr_plugins: `herdr plugin
    list` entries."""
    data = load_json(read(os.path.join(plugins_dir, "installed_plugins.json"))) or {}
    entries = (data.get("plugins") or data).get("grooveherdr@groove", []) if isinstance(data, dict) else []
    entries = [e for e in entries if isinstance(e, dict) and re.match(r"^\d+\.\d+\.\d+$", e.get("version") or "")]
    plugin = next((p for p in herdr_plugins or [] if p.get("plugin_id") == "grooveherdr"), None)
    if not entries and not plugin:
        return {}
    market = os.path.join(plugins_dir, "marketplaces", "groove", "grooveherdr")
    market_claude = (load_json(read(os.path.join(market, ".claude-plugin", "plugin.json"))) or {}).get("version", "")
    m = re.search(r'^version\s*=\s*"([\d.]+)"', read(os.path.join(market, "herdr-plugin.toml")), re.M)
    market_herdr = m.group(1) if m else ""
    cached = [os.path.basename(d) for d in glob.glob(os.path.join(plugins_dir, "cache", "groove", "grooveherdr", "*"))]
    newest = lambda vs: max((v for v in vs if re.match(r"^\d+\.\d+\.\d+$", v or "")), key=version_tuple, default="")  # noqa: E731
    claude = {"installed": min((e["version"] for e in entries), key=version_tuple, default=""),
              "available": newest(cached + [market_claude])}
    herdr = {"installed": (plugin or {}).get("version", ""), "available": newest([market_herdr, market_claude])}
    behind = []
    for side, v in (("Claude Code", claude), ("herdr", herdr)):
        if v["installed"] and v["available"] and version_tuple(v["installed"]) < version_tuple(v["available"]):
            behind.append("{} side {} → {}".format(side, v["installed"], v["available"]))
    return {"claude": claude, "herdr": herdr, "behind": behind,
            "projects": sorted({e.get("projectPath", "") for e in entries if e.get("projectPath")})}


MARKETPLACE = "groove"
REFRESH_EVERY = 3600  # seconds: how stale Claude Code's copy of the marketplace may get before a refresh
REFRESH_TIMEOUT = 30  # seconds a refresh may take before it's abandoned (it runs inside the watch's check)


def marketplace_age(plugins_dir, name=MARKETPLACE, now=None):
    """Seconds since Claude Code last refreshed its copy of the marketplace (its own `lastUpdated`), or None."""
    import time
    from datetime import datetime
    data = load_json(read(os.path.join(plugins_dir, "known_marketplaces.json"))) or {}
    stamp = (data.get(name) or {}).get("lastUpdated") if isinstance(data, dict) else None
    if not stamp:
        return None
    try:
        when = datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None
    return (now or time.time()) - when


STALE_COPY = 24 * 3600  # seconds: past this, versions read from the marketplace copy come with its age 


def marketplace_note(plugins_dir, now=None):
    """A line saying how old Claude Code's copy of the groove marketplace is, when that's over a day: every
    `behind` and `up to date` is measured against it, and a copy that stopped refreshing read as up to date for
    days. "" when it's fresh, or when there's no copy to date."""
    age = marketplace_age(plugins_dir, now=now)
    if age is None or age < STALE_COPY:
        return ""
    import time
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime((now or time.time()) - age))
    return ("the groove marketplace copy was last refreshed {} ({:.0f} days ago): versions may be newer than shown; "
            "`claude plugin marketplace update groove` refreshes it").format(when, age / 86400)


def latest_release(repo):
    """The newest vX.Y.Z tag of a GitHub repository, from one `git ls-remote` (no auth, a few hundred bytes), or ""."""
    if os.environ.get("GROOVEHERDR_NO_REMOTE") == "1" or not repo:
        return ""
    code, out = run(["git", "ls-remote", "--tags", "--refs", "https://github.com/{}.git".format(repo), "v*"], timeout=10)
    tags = re.findall(r"refs/tags/v(\d+(?:\.\d+)*)\s*$", out, re.M) if code == 0 else []
    return max(tags, key=version_tuple) if tags else ""


def refresh_marketplace(plugins_dir=None, name=MARKETPLACE, every=REFRESH_EVERY, now=None, latest=None):
    """Bring Claude Code's copy of the marketplace up to date when it's older than `every` seconds, or at once when
    the repository has a release newer than the copy (`latest`, default: one `git ls-remote` for its tags): the
    versions `behind` compares with come from it, and Claude Code refreshes it only now and then. Returns fresh,
    refreshed, no marketplace, or failed: <why>. Never raises."""
    plugins_dir = plugins_dir or os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"),
                                              "plugins")
    data = load_json(read(os.path.join(plugins_dir, "known_marketplaces.json"))) or {}
    if not (isinstance(data, dict) and name in data):
        return "no marketplace"
    age = marketplace_age(plugins_dir, name, now)
    if age is not None and age < every:
        entry = data.get(name) or {}
        copy = entry.get("installLocation") or os.path.join(plugins_dir, "marketplaces", name)
        have = (load_json(read(os.path.join(copy, ".claude-plugin", "plugin.json"))) or {}).get("version", "")
        try:
            newest = latest() if latest else latest_release((entry.get("source") or {}).get("repo", ""))
        except Exception:
            newest = ""
        if not (newest and have and version_tuple(newest) > version_tuple(have)):
            return "fresh"
    code, out = run_bounded(["claude", "plugin", "marketplace", "update", name], REFRESH_TIMEOUT)
    if code is None:
        return "failed: no answer in {}s".format(REFRESH_TIMEOUT)
    return "refreshed" if code == 0 else "failed: " + (out.strip().splitlines() or ["claude didn't answer"])[-1][:160]


def task_counts(root):
    """(store, {status: n}): "backlog" and its tasks' statuses, or "none" when the repo has no Backlog.md store."""
    counts = {}
    if os.path.isfile(os.path.join(root, "backlog.config.yml")):
        for f in glob.glob(os.path.join(root, ".groove", "tasks", "tasks", "*.md")):
            m = re.search(r"^status:\s*['\"]?([^'\"\n]+)", read(f), re.M)
            s = m.group(1).strip() if m else "?"
            counts[s] = counts.get(s, 0) + 1
        return "backlog", counts
    return "none", counts


COORDINATOR_AGENT = "grooveherdr"  # space.AGENT: the herdr agent name of the grooveherdr chat


def coordinator_space():
    """The grooveherdr space's label (space.json's `label`), "grooveherdr" by default."""
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import runner
        with open(os.path.join(runner.config_dir(), "space.json"), encoding="utf-8") as f:
            return json.load(f).get("label") or COORDINATOR_AGENT
    except Exception:
        return COORDINATOR_AGENT


def is_coordinator_pane(p, labels, space_label=None):
    """Whether a pane is the grooveherdr chat: by herdr's agent name, or, when herdr has lost that (a resume, a
    server restart), as the pane labelled `chat` in the grooveherdr space, as the home guard knows it (#133)."""
    if p.get("agent_name") == COORDINATOR_AGENT:
        return True
    space = (space_label or coordinator_space()).lower()
    return (p.get("label") or "") == "chat" and str(labels.get(p.get("workspace_id")) or "").lower() == space


def coordinator_home():
    """The grooveherdr session's home folder (space.json's `home`), or ""."""
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import runner
        with open(os.path.join(runner.config_dir(), "space.json"), encoding="utf-8") as f:
            home = json.load(f).get("home") or ""
        return os.path.realpath(home) if home else ""
    except Exception:
        return ""


def status(root, plugins_dir, panes, labels, home=""):
    index = read(os.path.join(root, ".groove", "index.md"))
    m = re.search(r"^groove-version:\s*['\"]?([\w.]+)", index, re.M)
    repo_version = m.group(1) if m else ""
    installed, available, available_path = plugin_versions(plugins_dir, root)
    store, counts = task_counts(root)
    log = os.path.join(root, ".groove", "memory", "daily", date.today().isoformat() + ".md")
    code, out = run(["git", "-C", root, "status", "--porcelain"])
    mine = [p for p in panes if groovespace_of(p.get("foreground_cwd") or p.get("cwd")) == root]
    agents = {s: 0 for s in STATES}
    for p in mine:
        if p.get("agent"):
            s = p.get("agent_status") if p.get("agent_status") in STATES else "unknown"
            agents[s] += 1
    spaces = sorted({labels.get(p.get("workspace_id"), p.get("workspace_id", "?")) for p in mine})
    behind = []
    # upgraded on another machine past any groove this machine has: not behind, only this machine's marketplace is
    ahead = bool(repo_version and available) and version_tuple(repo_version) > version_tuple(available)
    if not ahead and available and installed and version_tuple(installed) < version_tuple(available):
        behind.append("plugin {} → {}".format(installed, available))
    if repo_version and installed and version_tuple(repo_version) < version_tuple(installed):
        behind.append("repo state {} → {} (/groove:admin-update)".format(repo_version, installed))
    roles = roles_of(root)
    in_home = bool(home) and os.path.realpath(root) == home
    chat_space = coordinator_space() if in_home else None
    others = [(p.get("pane_id"), p.get("agent_name") or p.get("terminal_title_stripped") or p.get("pane_id"))
              for p in mine if in_home and p.get("agent") and not is_coordinator_pane(p, labels, chat_space)]
    return {
        "name": os.path.basename(root),
        "path": root,
        "groove_version": repo_version,
        "plugin_installed": installed,
        "plugin_available": available,
        "plugin_available_path": available_path,
        "needs_upgrade": behind,
        "ahead": "groove-version {} is newer than groove here ({}): refresh the marketplace".format(
            repo_version, available) if ahead else "",
        "task_store": store,
        "tasks": counts,
        "daily_log_today": os.path.isfile(log),
        "uncommitted": len([l for l in out.splitlines() if l.strip()]) if code == 0 else None,
        "spaces": spaces,
        "panes": len(mine),
        "agents": agents,
        "roles": roles,  # who's the coordinator, the loops and the desks (#119); empty lists when unset
        "agents_detail": [dict(a, role=role_of(roles, [a["name"], a["tab"], "{}/{}".format(a["workspace"], a["tab"])]))
                          for a in (agent_detail(p, labels) for p in mine if p.get("agent"))],
        # grooveherdr's home: only the grooveherdr writes there; any other agent in it is flagged
        "home": bool(home) and os.path.realpath(root) == home,
        "others_in_home": [n for _, n in others],
        # by pane: a session's title changes with every tool call, so a name alone looked new on each check (#133)
        "others_in_home_panes": dict(others),
    }


def agent_detail(p, labels):
    return {"pane_id": p.get("pane_id"), "workspace": labels.get(p.get("workspace_id"), p.get("workspace_id")),
            "agent": p.get("agent"), "name": p.get("agent_name", ""), "state": p.get("agent_status"),
            "completion_seq": p.get("completion_seq", 0), "title": p.get("terminal_title_stripped", ""),
            "cwd": p.get("foreground_cwd") or p.get("cwd"), "tab": p.get("tab_label", ""), "tab_id": p.get("tab_id"),
            "workspace_id": p.get("workspace_id"), "role": ""}


# ---------------------------------------------------------------- output

def text(report):
    lines = []
    spaces = report["herdr"]["spaces"]
    lines.append("groovespaces ({}){}".format(len(report["groovespaces"]),
                 "   herdr: {} spaces, {} agents".format(spaces, report["herdr"]["agents"]) if report["herdr"]["live"] else ""))
    for g in report["groovespaces"]:
        tasks = ", ".join("{} {}".format(n, s) for s, n in sorted(g["tasks"].items())) or "no tasks"
        lines.append("")
        lines.append("{}  groove {}  {}".format(g["name"], g["groove_version"] or "?", g["path"]))
        lines.append("  tasks ({}): {}".format(g["task_store"], tasks))
        counts = {}
        for st, n in g["agents"].items():
            counts[word(st)] = counts.get(word(st), 0) + n
        busy = ", ".join("{} {}".format(counts[w], w) for w in ("working", "asking", "unread", "idle") if counts.get(w)) or "none"
        lines.append("  herdr: {} spaces, {} panes, agents: {}".format(len(g["spaces"]), g["panes"], busy))
        extras = ["log today: {}".format("yes" if g["daily_log_today"] else "no")]
        if g["uncommitted"]:
            extras.append("{} uncommitted".format(g["uncommitted"]))
        lines.append("  " + ", ".join(extras))
        for b in g["needs_upgrade"]:
            lines.append("  ⚠ " + b)
        if g.get("ahead"):
            lines.append("  ⚠ " + g["ahead"])
    for b in (report.get("grooveherdr") or {}).get("behind", []):
        lines.append("")
        lines.append("grooveherdr ⚠ " + b + " (/grooveherdr:upgrade grooveherdr)")
    for n in report["notes"]:
        lines.append("")
        lines.append("note: " + n)
    return "\n".join(lines)


def state_dir():
    """grooveherdr's state folder: $HERDR_PLUGIN_STATE_DIR when herdr runs us, else <state home>/grooveherdr."""
    return dirs.state_dir()


def default_registry():
    return os.path.join(state_dir(), "groovespaces.json")


# The watch (watch.py) touches this file at the start of every check, so its age says whether the loop that runs
# `/grooveherdr:watch` is still going. It holds the last few check times, one per line.
WATCH_EVERY = 120        # seconds between checks: the board runs `watch.py tick` this often
WATCH_STALE = 3 * WATCH_EVERY


def watch_heartbeat_path():
    return os.path.join(state_dir(), "watch-heartbeat")


def watch_ticks():
    """The watch's recent check times (unix seconds), oldest first; [] if it never ran."""
    out = []
    for l in read(watch_heartbeat_path()).split():
        try:
            out.append(float(l))
        except ValueError:
            pass
    return out


def watch_state(now=None):
    """never (no watch has run here), running (a check within WATCH_STALE), or stale."""
    import time
    ticks = watch_ticks()
    if not ticks:
        return "never"
    return "running" if (now or time.time()) - ticks[-1] < WATCH_STALE else "stale"


def collect(live=True, history=True, panes_file=None, workspaces_file=None, session_path=None, claude_dir=None, home=None,
            plugins_dir=None, registry=None, forget=(), include_temp=False, agents_file=None, unforget=(),
            tabs_file=None, herdr_plugins_file=None):
    """The report: every groovespace with its status, plus herdr's agents outside any groovespace."""
    claude_dir = claude_dir or os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    plugins_dir = plugins_dir or os.path.join(claude_dir, "plugins")
    registry = registry or default_registry()
    notes = []
    panes, workspaces = [], []
    if panes_file or live:
        panes, workspaces, note = live_herdr(panes_file, workspaces_file, agents_file, tabs_file)
        if note:
            notes.append(note)
    labels = {w.get("workspace_id"): w.get("label") or w.get("workspace_id") for w in workspaces}
    if herdr_plugins_file:
        herdr_plugins = herdr_list(load_json(read(herdr_plugins_file)), "plugins")
    elif live and panes:
        code, out = run(["herdr", "plugin", "list", "--json"])
        herdr_plugins = herdr_list(load_json(out), "plugins") if code == 0 else []
    else:
        herdr_plugins = []

    candidates = [p.get("foreground_cwd") or p.get("cwd") for p in panes]
    if history:
        candidates += saved_session_cwds(session_path or session_file())
        candidates += history_cwds(claude_dir)
    known, forgotten = load_registry(registry)
    resolve = lambda p: os.path.realpath(os.path.expanduser(p))  # noqa: E731
    gone = (set(forgotten) | {resolve(p) for p in forget}) - {resolve(p) for p in unforget}
    roots = {r for r in (groovespace_of(c) for c in candidates) if r}
    roots |= {r for r in known if os.path.isfile(os.path.join(r, ".groove", "index.md"))}
    roots -= gone
    if not include_temp:
        roots = {r for r in roots if not is_temp(r)}
    save_registry(registry, roots, gone)

    other = [agent_detail(p, labels)
             for p in panes if p.get("agent") and groovespace_of(p.get("foreground_cwd") or p.get("cwd")) not in roots]
    return {
        "herdr": {"live": bool(panes), "spaces": len(workspaces), "agents": sum(1 for p in panes if p.get("agent")),
                  "space_labels": [labels[k] for k in labels]},
        "groovespaces": sorted((status(r, plugins_dir, panes, labels, coordinator_home() if home is None else home)
                                for r in roots), key=lambda g: g["name"].lower()),
        "spaces": [{"workspace_id": w.get("workspace_id"), "label": w.get("label") or w.get("workspace_id"),
                    "number": w.get("number") or 0, "tabs": w.get("tabs", [])}
                   for w in sorted(workspaces, key=lambda w: w.get("number") or 0)],
        "other_agents": other,
        "grooveherdr": own_versions(plugins_dir, herdr_plugins),
        "registry": registry,
        "forgotten": sorted(gone),
        "marketplace_age": marketplace_age(plugins_dir),
        "notes": notes + [n for n in [marketplace_note(plugins_dir)] if n],
    }


def line(report):
    """One short status line for herdr's tab bar: what needs the user, which groovespaces are behind."""
    agents = [a for g in report["groovespaces"] for a in g["agents_detail"]] + report.get("other_agents", [])
    asking = sum(1 for a in agents if a.get("state") == "blocked")
    unread = sum(1 for a in agents if a.get("state") == "done")
    behind = [g["name"] for g in report["groovespaces"] if g["needs_upgrade"]]
    parts = ["groove"]
    if asking:
        parts.append("{} asking".format(asking))
    if unread:
        parts.append("{} unread".format(unread))
    if behind:
        parts.append("{} behind".format(behind[0] if len(behind) == 1 else len(behind)))
    if (report.get("grooveherdr") or {}).get("behind"):
        parts.append("grooveherdr behind")
    if watch_state() == "stale":
        parts.append("watch off")
    if len(parts) == 1:
        parts.append("all quiet")
    return " · ".join(parts)


def main():
    ap = argparse.ArgumentParser(description="List the groovespaces on this machine.")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--line", action="store_true", help="one short status line, for herdr's tab bar")
    ap.add_argument("--no-live", action="store_true", help="don't ask herdr for live panes")
    ap.add_argument("--no-history", action="store_true", help="skip herdr's saved session and Claude Code's history")
    ap.add_argument("--panes")
    ap.add_argument("--workspaces")
    ap.add_argument("--agents")
    ap.add_argument("--tabs")
    ap.add_argument("--herdr-plugins", help="saved `herdr plugin list --json` output")
    ap.add_argument("--refresh", action="store_true",
                    help="refresh Claude Code's copy of the groove marketplace first, if it's over an hour old")
    ap.add_argument("--session-file")
    ap.add_argument("--claude-dir")
    ap.add_argument("--plugins-dir")
    ap.add_argument("--registry")
    ap.add_argument("--forget", action="append", default=[], help="drop a groovespace for good (--unforget undoes it)")
    ap.add_argument("--unforget", action="append", default=[], help="list a forgotten groovespace again")
    ap.add_argument("--add", action="append", default=[], help="list a new groovespace in the registry")
    ap.add_argument("--include-temp", action="store_true",
                    help="keep groovespaces under the system temp dirs and the cache folder")
    a = ap.parse_args()
    added = [(p, register(p, a.registry)) for p in a.add]
    refreshed = refresh_marketplace(a.plugins_dir or (os.path.join(a.claude_dir, "plugins") if a.claude_dir else None)) \
        if a.refresh else ""
    report = collect(live=not a.no_live, history=not (a.no_history or a.line), panes_file=a.panes,
                     workspaces_file=a.workspaces, session_path=a.session_file, claude_dir=a.claude_dir,
                     plugins_dir=a.plugins_dir, registry=a.registry, forget=a.forget, include_temp=a.include_temp,
                     agents_file=a.agents, unforget=a.unforget, tabs_file=a.tabs, herdr_plugins_file=a.herdr_plugins)
    report["notes"] += ["{} isn't a groovespace (no .groove/index.md), so it wasn't added".format(p)
                        for p, root in added if not root]
    if refreshed.startswith("failed"):
        report["notes"].append("couldn't refresh the groove marketplace, so new releases may not show: " + refreshed)
    if a.line:
        print(line(report))
    else:
        print(json.dumps(report, indent=2) if a.json else text(report))


if __name__ == "__main__":
    main()
