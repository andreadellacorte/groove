#!/usr/bin/env python3
"""groove SessionStart hook (--text prints the context as plain text, for tests and debugging).

Adds groove's context at session start, on resume and fork, after /clear and after compaction:
  1. groove's rules (instructions/*.md in the plugin), budget-tested in tests/
  2. a few status lines computed from the repo (each one fails on its own, silently)
  3. .groove/IDENTITY.md, unless the repo's CLAUDE.md already imports it
  4. this session's role, when the repo's `roles:` (written by grooveherdr) names it: its tab label or agent name,
     asked of herdr in the pane (#130). So a coordinator still knows it's the coordinator after /clear or compaction
After a compaction (source `compact`), when groove's PreCompact hook saved this session's prompts (#164), a short
section names that file and asks the session to record what the summary lists as not yet recorded. In a groove repo it
also removes saved prompts older than 7 days, and writes a session's off-the-record marker when $GROOVE_OFF_RECORD
says so (#166).
A task's worker outside its hub (a worktree, or a code repo with or without .groove/) gets a short worker note
instead, naming its brief and its coordinator: from $GROOVE_WORKER, a task's worktree, or the session id on stdin
matching an open task's `session:` in a known groovespace (lib/groove.py worker()).

No network calls. Silent outside groove repos (no .groove/index.md), unless the session is a task's worker.
Python 3.9 compatible.
"""
from __future__ import annotations

import json
import os
import re
import sys
from datetime import date, timedelta
from typing import Any, Callable, Dict, List

PLUGIN_ROOT = os.environ.get("CLAUDE_PLUGIN_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
sys.path.insert(0, os.path.join(PLUGIN_ROOT, "lib"))
# On Windows, `python3` is often the Microsoft Store placeholder (#66). Skills show their scripts as `python3 ...`;
# rather than change each one, Windows sessions get this rule. hooks/py is the launcher the hooks run through.
WINDOWS = os.name == "nt"
WINDOWS_RULE = ('On Windows, run the `python3 ...` commands skills give as `sh "${CLAUDE_PLUGIN_ROOT}/hooks/py" ...`: '
                '`python3` may be the Microsoft Store placeholder.')
from groove import BELOW_2, NO_WINDOW, Frontmatter, below_2, capture, compacted_path, config, env_off_record, mark_off_record, prune_compacted, coordinator, coordinator_line, decisions, deviations_due, get, plugin_version, read, remember_hub, tasks as task_files, version_tuple, worker, worklog_gate  # noqa: E402


def python3_works() -> bool:
    """Whether `python3` runs a real Python 3.9 or later, not the Microsoft Store placeholder. Where it does, the
    skills' `python3 ...` commands match their allowed-tools as they are, and the Windows rule would only bring
    permission prompts (#91)."""
    import subprocess
    try:
        return subprocess.run(["python3", "-c", "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)"],
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              creationflags=NO_WINDOW, timeout=5).returncode == 0
    except Exception:
        return False


def msys(path: str) -> str:
    """A Windows path as Git Bash writes it on PATH: C:\\Users\\me -> /c/Users/me (a drive's colon would split PATH)."""
    path = path.replace("\\", "/")
    m = re.match(r"^([A-Za-z]):/?(.*)$", path)
    return "/{}/{}".format(m.group(1).lower(), m.group(2)) if m else path


def python3_for_bash() -> bool:
    """Whether the skills' `python3 ...` commands run in this session's Bash tool as written: when python3 is real, or
    once hooks/bin is first on the Bash tool's PATH. Claude Code runs CLAUDE_ENV_FILE's exports before every Bash
    command; hooks/bin/python3 hands over to hooks/py, so the commands still match the skills' allowed-tools and ask
    for no permission (#91). Without CLAUDE_ENV_FILE the session gets WINDOWS_RULE instead."""
    if python3_works():
        return True
    env_file = os.environ.get("CLAUDE_ENV_FILE")
    if not env_file:
        return False
    line = 'export PATH="{}:$PATH"\n'.format(msys(os.path.join(PLUGIN_ROOT, "hooks", "bin")))
    try:
        if line not in read(env_file):
            with open(env_file, "a", encoding="utf-8", newline="\n") as f:
                f.write(line)
        return True
    except Exception:
        return False


def rules(cfg: Frontmatter) -> str:
    out: List[str] = []
    for name in sorted(os.listdir(os.path.join(PLUGIN_ROOT, "instructions"))):
        if not name.endswith(".md"):
            continue
        text = read(os.path.join(PLUGIN_ROOT, "instructions", name)).strip().replace("${CLAUDE_PLUGIN_ROOT}", PLUGIN_ROOT)
        if name.endswith("keep-track.md"):
            gate = worklog_gate(cfg)
            if gate not in ("on", "strict"):
                continue
            mode = ("strict: any uncommitted file in the repo this session changed counts" if gate == "strict"
                    else "only uncommitted groove files this session changed count")
            graph = get(cfg, "graph.path")
            graph_line = ("\n- When a new person, team, product or resource comes up, add or update its node in {} with `/groove:graph-node`.".format(graph)
                          if graph else "")
            template = get(cfg, "commits.template")
            commits = " Messages follow this repo's convention: `{}` ({{subject}} is yours).".format(template) if template else ""
            text = text.replace("{mode}", mode).replace("{graph}", graph_line).replace("{commits}", commits)
        out.append(text)
    if WINDOWS and not python3_for_bash():
        out.append(WINDOWS_RULE.replace("${CLAUDE_PLUGIN_ROOT}", PLUGIN_ROOT.replace("\\", "/")))
    return "\n\n".join(out)


def status_lines(cfg: Frontmatter) -> str:
    lines: List[str] = []

    def add(fn: Callable[[], str]) -> None:
        try:
            line = fn()
            if line:
                lines.append("- " + line)
        except Exception:
            pass

    def version() -> str:
        installed, repo = plugin_version(), get(cfg, "groove-version", "0.0.0")
        old = below_2(cfg)
        if old:
            text = BELOW_2.format(old)
            return text[0].upper() + text[1:] + "."
        if installed and version_tuple(repo) < version_tuple(installed):
            return "groove {} is installed but this repo is at {}. Run `/groove:admin-update` to apply its migrations.".format(installed, repo)
        return ""

    def today_log() -> str:
        path = os.path.join(ROOT, ".groove", "memory", "daily", date.today().isoformat() + ".md")
        if not os.path.exists(path):
            return "Today's log: not started (`/groove:daily-start` creates it)."
        text = read(path)
        # one `### <thread>` heading per thread of work, between `## Work log` and the next `## ` heading
        work = text.split("## Work log", 1)[1] if "## Work log" in text else ""
        work = re.split(r"^## ", work, maxsplit=1, flags=re.M)[0]
        entries = len(re.findall(r"^### ", work, re.M))
        return "Today's log: {} Work log {}.".format(entries, "entry" if entries == 1 else "entries")

    def pending_capture() -> str:
        text = read(os.path.join(ROOT, ".groove", ".cache", "pending-capture.md"))
        if not text.strip():
            return ""
        m = re.search(r"^# Pending capture — (.*)$", text, re.M)
        return "Unsaved session capture from {}: review it with `/groove:daily-end` or `/groove:work-compound`.".format(
            m.group(1) if m else "a previous session")

    def tasks() -> str:
        if not os.path.exists(os.path.join(ROOT, "backlog.config.yml")):
            return "Tasks: not set up yet (`/groove:admin-install`)."
        # Read the task files directly (lib/groove.py): fast, and no CLI needed.
        counts: Dict[str, int] = {}
        for t in task_files(ROOT):
            counts[t.get("status", "?")] = counts.get(t.get("status", "?"), 0) + 1
        parts = ["{} {}".format(counts[s], s) for s in ("In Progress", "To Do") if counts.get(s)]
        return "Tasks: " + (", ".join(parts) if parts else "none open") + " (`/groove:task-list` for details)."

    def decided() -> str:
        ds = decisions(ROOT)
        if not ds:
            return ""
        active = [d for d in ds if d["status"] == "active"]
        due = deviations_due(ds, date.today().isoformat())
        return "Decisions: {} active, latest {} ({}){} (`/groove:decision`).".format(
            len(active), ds[-1]["id"], ds[-1]["date"][:10],
            "; {} deviation{} due for review".format(len(due), "" if len(due) == 1 else "s") if due else "")

    def graph() -> str:
        path = get(cfg, "graph.path")
        if not path:
            return ""
        full = os.path.join(ROOT, path)
        nodes = sum(1 for d, _, fs in os.walk(full) for f in fs if f.endswith(".md") and f != "README.md")
        return "Graph: {} ({} nodes).".format(path, nodes)

    def dreamt() -> str:
        # the latest dream's open entries, for a week; groovehub's drafts and replies waiting (local files only)
        parts = []
        folder = os.path.join(ROOT, ".groove", "memory", "dreams")
        names = sorted(n for n in (os.listdir(folder) if os.path.isdir(folder) else [])
                       if re.fullmatch(r"\d{4}-\d{2}-\d{2}\.md", n))
        if names and names[-1][:10] >= (date.today() - timedelta(days=7)).isoformat():
            text = read(os.path.join(folder, names[-1]))
            entries = len(re.findall(r"^## \d+\. ", text, re.M))
            done = len(re.findall(r"^- status: (?!open)\S", text, re.M))
            if entries > done:
                parts.append("dream of {}: {} open entr{} (`/groove:dream list`)".format(
                    names[-1][:10], entries - done, "y" if entries - done == 1 else "ies"))
        hub = os.path.join(ROOT, ".groove", ".cache", "groovehub")
        drafts = [n for n in (os.listdir(os.path.join(hub, "drafts")) if os.path.isdir(os.path.join(hub, "drafts")) else [])
                  if n.endswith(".md")]
        if drafts and get(cfg, "groovehub.post", "off") != "off":
            parts.append("{} groovehub draft{} waiting for your OK (`/groove:groovehub drafts`)".format(
                len(drafts), "" if len(drafts) == 1 else "s"))
        return ("Dreams: " + "; ".join(parts) + ".") if parts else ""

    def coordinated() -> str:
        name, named = coordinator(ROOT)
        if not named:
            return ""
        return ("Coordinator: the session `{}` (message it with SendMessage; `python3 \"{}/lib/groove.py\" coordinator` "
                "looks it up from any folder).").format(name, PLUGIN_ROOT)

    for fn in (version, today_log, pending_capture, tasks, decided, graph, dreamt, coordinated):
        add(fn)
    return "## Status\n" + "\n".join(lines) if lines else ""


def identity() -> str:
    path = os.path.join(ROOT, ".groove", "IDENTITY.md")
    text = read(path).strip()
    if not text:
        return ""
    for claude_md in (os.path.join(ROOT, "CLAUDE.md"), os.path.join(ROOT, ".claude", "CLAUDE.md")):
        if re.search(r"^@\.groove/IDENTITY\.md\s*$", read(claude_md), re.M):
            return ""  # Claude Code loads it through the import
    return "## Identity (.groove/IDENTITY.md)\n\n" + text


ROLES = (("coordinator", "coordinator"), ("loops", "loop"), ("desks", "desk"))


def herdr_list(what: str) -> List[Dict[str, Any]]:
    """`herdr <what> list`'s items in this pane's herdr, [] when herdr isn't there or takes over two seconds."""
    code, out = capture([os.environ.get("HERDR_BIN_PATH") or "herdr", what[:-1], "list"], timeout=2)
    try:
        items = json.loads(out).get("result", {}).get(what) if code == 0 else []
    except Exception:
        return []
    return [i for i in items or [] if isinstance(i, dict)]


def role_line(cfg: Frontmatter) -> str:
    """The line telling a session its role in this groovespace (#130), from `roles:` in .groove/index.md (written by
    grooveherdr's /grooveherdr:roles): "" with no roles, outside herdr, or when no role names this session. A
    session is named by its tab label, its agent name or <space>/<tab label>, as grooveherdr names it."""
    roles = cfg.get("roles")
    tab_id, pane = os.environ.get("HERDR_TAB_ID", ""), os.environ.get("HERDR_PANE_ID", "")
    if not isinstance(roles, dict) or not (tab_id or pane):
        return ""
    wanted = {role: [str(n).strip() for n in (v if isinstance(v, list) else [v]) if str(n).strip()]
              for key, role in ROLES for v in [roles.get(key) or []]}
    if not any(wanted.values()):
        return ""
    tab = next((t for t in herdr_list("tabs") if t.get("tab_id") == tab_id), {})
    label = str(tab.get("label") or "").strip()
    names = {label.lower()} if label and not label.isdigit() else set()

    def match() -> str:
        return next((role for role, ns in wanted.items() if any(n.lower() in names for n in ns)), "")

    if not match() and pane:  # its agent name, then <space>/<tab label>
        names |= {str(a.get("name") or "").lower() for a in herdr_list("agents") if a.get("pane_id") == pane} - {""}
    if not match() and label and any("/" in n for ns in wanted.values() for n in ns):
        space = next((w for w in herdr_list("workspaces") if w.get("workspace_id") == tab.get("workspace_id")), {})
        names.add("{}/{}".format(space.get("label") or "", label).lower())
    role = match()
    if not role:
        return ""
    what = {"coordinator": "this groovespace's coordinator: you lead it, answer the grooveherdr, and open workers "
                           "with /groove:session-start",
            "loop": "one of this groovespace's loops: you run all the time",
            "desk": "one of this groovespace's desks: you do its standing jobs"}[role]
    return "## Your role\n\nYou are {} (the `{}` tab; `roles:` in .groove/index.md). IDENTITY.md says more.".format(
        what, label or "this")


def build() -> str:
    if not read(os.path.join(ROOT, ".groove", "index.md")):
        return ""
    cfg = config(ROOT)
    parts = ["<!-- groove {} -->".format(plugin_version())]
    parts_of: List[Callable[[], str]] = [lambda: rules(cfg), lambda: status_lines(cfg), identity, lambda: role_line(cfg)]
    for fn in parts_of:
        try:
            part = fn()
            if part:
                parts.append(part)
        except Exception:
            pass
    return "\n\n".join(parts)


def worker_note(task_id: str, hub: str) -> str:
    """A task's worker outside its hub gets this instead of groove's context (#22): its record belongs in the hub, and
    it reports to the groovespace's coordinator, wherever it runs (a worktree, or a code repo without .groove/)."""
    where = hub or "the hub repo"
    worktree = os.path.isfile(os.path.join(ROOT, ".git"))  # a linked worktree has a .git file, not a folder
    return ("<!-- groove {} -->\n\n# groove: worker for {}\n\nThis session is a herdr worker for task {}, in {}. groove's "
            "daily loop isn't for this folder: don't create, write or commit anything under `.groove/` here (no daily "
            "log, no task edits){}. Your brief is `{}/.groove/handoffs/{}.brief.md`; write your report where it says, "
            "in the hub. The hub logs your work when it parks the task.\n\n{} If you're unsure, "
            "`python3 \"{}/lib/groove.py\" coordinator {}` prints its name: don't guess.").format(
        plugin_version(), task_id, task_id, "that task's worktree" if worktree else "`{}`".format(ROOT),
        ", since the task branch must merge cleanly" if worktree else "", where, task_id, coordinator_line(hub),
        PLUGIN_ROOT, hub or ".")


def hook_input() -> Dict[str, Any]:
    """The hook's JSON on stdin (session_id, source), {} without it."""
    try:
        if sys.stdin is None or sys.stdin.isatty():
            return {}
        data = json.loads(sys.stdin.read() or "{}")
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def after_compaction(session_id: str) -> str:
    """After a compaction: record what the summary lists as not yet recorded, quoting the prompts the PreCompact hook
    saved (#164). "" when it saved none for this session. Outside the 3,000-character budget, and under 500 (a test
    checks): it's added only once, after a compaction."""
    path = compacted_path(ROOT, session_id) if session_id else ""
    if not path or not os.path.isfile(path):
        return ""
    return ("## After compaction\nBefore going on, record what the summary lists as not yet recorded in groove (decisions "
            "with `/groove:decision`, tasks, today's log). Quote the user from `{}`, this session's prompts verbatim, not "
            "from the summary.").format(os.path.relpath(path, ROOT).replace(os.sep, "/"))


def main() -> None:
    groove_repo = os.path.exists(os.path.join(ROOT, ".groove", "index.md"))
    data = hook_input()
    sid = str(data.get("session_id") or "")
    w = worker(ROOT, sid)
    if w:
        note = worker_note(*w)
        print(note if "--text" in sys.argv else json.dumps(
            {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": note}}))
        return
    if groove_repo and not os.path.isfile(os.path.join(ROOT, ".git")):
        remember_hub(ROOT)  # so a task's worker in a code repo can find this groovespace (lib/groove.py known_hubs)
    if groove_repo:
        try:
            prune_compacted(ROOT)  # saved prompts are kept 7 days (#166)
            if sid and env_off_record():
                mark_off_record(ROOT, sid)  # off the record from its start, for anything that reads compacted/
        except Exception:
            pass
    text = build()
    if not text:
        if "--text" in sys.argv:
            print("groove: no .groove/index.md here. Run /groove:admin-install to set this repo up.")
        return
    if data.get("source") == "compact":
        try:
            text = "\n\n".join(p for p in (text, after_compaction(sid)) if p)
        except Exception:
            pass
    if "--text" in sys.argv:
        print(text)
    else:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass  # never block or break a session
