#!/usr/bin/env python3
"""End-to-end check that the groove Claude Code plugin (2.1.0 or later) works when Claude Code runs inside herdr.

It runs real Claude Code sessions (this costs tokens) in an isolated, named herdr session, never the
default one, against a throwaway fixture repo it builds outside this repo (~/.cache/groove-herdr-check/fixture):
groove installed from the marketplace, set up by that plugin's own install script. It covers
groove's hooks under herdr and groove's herdr sessions: /groove:session-start, -list and -park.
See tests/herdr/README.md for what each check covers and how to read the results.

Usage: python3 tests/herdr/run.py [--keep]
  --keep   leave the herdr session, workspaces and agents running afterwards so you can look at them
           (herdr session attach groove-check)

Environment:
  GROOVE_HERDR_SESSION          herdr session name (default groove-check)
  GROOVE_HERDR_RUNS             where fixtures and results go (default ~/.cache/groove-herdr-check)
  GROOVE_HERDR_MODEL            model for every Claude session in the run, lead and worker (default sonnet)
  GROOVE_HERDR_PERMISSION_MODE  claude --permission-mode for the lead (default auto)
"""
import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from datetime import date, datetime
from pathlib import Path

# outside the repo: the fixtures are groovespaces (.groove/), and the groove repo itself never gets one
RUNS = Path(os.environ.get("GROOVE_HERDR_RUNS") or os.path.join(
    os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "groove-herdr-check")).expanduser()
FIXTURE = RUNS / "fixture"
EVIDENCE = RUNS / "evidence"
SESSION = os.environ.get("GROOVE_HERDR_SESSION", "groove-check")
PREFIX = "GT"  # the fixture's task prefix
MODEL = os.environ.get("GROOVE_HERDR_MODEL", "sonnet")
PERMISSION_MODE = os.environ.get("GROOVE_HERDR_PERMISSION_MODE", "auto")
GROOVE_MARKER = "This repo uses groove"
SETTLED = ("idle", "done")
LEAD = "lead"

results = []  # (status, name, detail)


def record(status, name, detail=""):
    results.append((status, name, detail))
    print("[{}] {}{}".format(status, name, (": " + detail) if detail else ""), flush=True)


def log(msg):
    print("  · " + msg, flush=True)


def save_evidence(name, text):
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    path = EVIDENCE / (re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") + ".txt")
    path.write_text(text)
    return short(path)


# ---------------------------------------------------------------- shell helpers

def short(path):
    """A path for messages: under RUNS relative to it, otherwise with ~ for the home folder."""
    p = str(path)
    if p.startswith(str(RUNS) + os.sep):
        return os.path.relpath(p, str(RUNS))
    home = os.path.expanduser("~")
    return "~" + p[len(home):] if p.startswith(home) else p


def run(cmd, cwd=None, env=None, check=True):
    p = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True)
    if check and p.returncode != 0:
        raise RuntimeError("{} failed ({}): {}".format(" ".join(map(str, cmd)), p.returncode, (p.stderr or p.stdout).strip()))
    return p


def clean_env():
    """os.environ without herdr's per-pane variables, so nothing leaks from a herdr pane this runs in."""
    return {k: v for k, v in os.environ.items() if not k.startswith("HERDR_")}


def herdr_env():
    env = clean_env()
    env["HERDR_SOCKET_PATH"] = SOCKET
    return env


def herdr(*args, check=True):
    p = subprocess.run(["herdr"] + list(args), env=herdr_env(), capture_output=True, text=True)
    out = (p.stdout or "").strip() or (p.stderr or "").strip()
    try:
        data = json.loads(out) if out else {}
    except ValueError:
        data = {"raw": out}
    if check and (p.returncode != 0 or "error" in data):
        raise RuntimeError("herdr {} failed: {}".format(" ".join(args), out[:500]))
    return data


def agent(name):
    data = herdr("agent", "get", name, check=False)
    return (data.get("result") or {}).get("agent")


def agents():
    return herdr("agent", "list")["result"].get("agents", [])


def workspaces():
    return herdr("workspace", "list")["result"]["workspaces"]


def screen(name, lines=60, source="recent-unwrapped"):
    p = subprocess.run(["herdr", "agent", "read", name, "--source", source, "--lines", str(lines)],
                       env=herdr_env(), capture_output=True, text=True)
    return p.stdout


def wait_for(name, states, timeout):
    end = time.time() + timeout
    a = agent(name) or {}
    while a.get("agent_status") not in states and time.time() < end:
        time.sleep(0.5)
        a = agent(name) or {}
    return a


def session_id(a):
    return ((a or {}).get("agent_session") or {}).get("value")


def transcript(sid, timeout=15):
    """Claude Code writes ~/.claude/projects/<project>/<session>.jsonl; wait for it to appear."""
    if not sid:
        return None
    base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    end = time.time() + timeout
    while time.time() < end:
        hits = glob.glob(os.path.join(base, "projects", "*", sid + ".jsonl"))
        if hits:
            return hits[0]
        time.sleep(0.5)
    return None


def read_text(path):
    try:
        with open(path) as f:
            return f.read()
    except Exception:
        return ""


def transcript_entries(path):
    for line in read_text(path).splitlines():
        try:
            yield json.loads(line)
        except ValueError:
            continue


def last_assistant_text(path):
    text = ""
    for d in transcript_entries(path):
        msg = d.get("message") or {}
        if d.get("type") == "assistant" and isinstance(msg.get("content"), list):
            parts = [c.get("text", "") for c in msg["content"] if c.get("type") == "text"]
            if any(p.strip() for p in parts):
                text = " ".join(parts).strip()
    return text


def models_used(path):
    return sorted({(d.get("message") or {}).get("model") for d in transcript_entries(path)
                   if d.get("type") == "assistant" and (d.get("message") or {}).get("model")} - {"<synthetic>"})


OPTION = re.compile(r"^\s*(❯)?\s*(\d+)\.\s+(.+?)\s*$")


def answer(name, prefer, label):
    """Answer the dialog an agent is blocked on by choosing the first option whose text matches one of the
    `prefer` regexes, in order. Saves the screen as evidence. Returns the chosen option's text, or None."""
    text = screen(name, lines=40, source="visible")
    save_evidence("blocked-" + label, text)
    options, current = {}, 1
    for line in text.splitlines():
        m = OPTION.match(line)
        if m:
            options[int(m.group(2))] = m.group(3)
            if m.group(1):
                current = int(m.group(2))
    choices = {n: t for n, t in options.items() if not re.search(r"type something|chat about this", t, re.I)}
    for pattern in prefer:
        for n in sorted(choices):
            if re.search(pattern, choices[n], re.I):
                keys = ["down"] * (n - current) if n >= current else ["up"] * (current - n)
                herdr("agent", "send-keys", name, *(keys + ["enter"]))
                log("{}: chose '{}'".format(label, choices[n]))
                time.sleep(1.5)
                return choices[n]
    return None


def settle(name, timeout, label, prefer, max_answers=4):
    """Wait for an agent to settle, answering up to max_answers dialogs on the way. Returns (agent, answers)."""
    answers = []
    end = time.time() + timeout
    while True:
        a = wait_for(name, SETTLED + ("blocked",), max(1, end - time.time()))
        if a.get("agent_status") != "blocked" or len(answers) >= max_answers or time.time() >= end:
            return a, answers
        choice = answer(name, prefer, "{}-{}".format(label, len(answers) + 1))
        if choice is None:
            return a, answers
        answers.append(choice)


def prompt(name, text, timeout_ms=300000):
    """herdr agent prompt --wait; returns (agent dict or None, error dict or None, seconds)."""
    t = time.time()
    data = herdr("agent", "prompt", name, text, "--wait", "--timeout", str(timeout_ms), check=False)
    return (data.get("result") or {}).get("agent"), data.get("error"), time.time() - t


class StatePoller(threading.Thread):
    """Samples an agent's herdr state in the background, so a short idle blip between working periods shows up."""

    def __init__(self, name):
        super().__init__(daemon=True)
        self.name_, self.samples, self.stop = name, [], threading.Event()

    def run(self):
        while not self.stop.is_set():
            a = agent(self.name_)
            if a:
                s = (a["agent_status"], a.get("state_change_seq"))
                if not self.samples or self.samples[-1][1:] != s:
                    self.samples.append((round(time.time(), 1),) + s)
            time.sleep(0.25)

    def trace(self):
        return " → ".join("{}#{}".format(s, q) for _, s, q in self.samples)


# ---------------------------------------------------------------- session, fixture and task

SOCKET = ""
STARTED_SERVER = False
BASE_WORKSPACES = set()


def find_session():
    data = json.loads(run(["herdr", "session", "list", "--json"]).stdout)
    return next((s for s in data["sessions"] if s["name"] == SESSION), None)


def ensure_session():
    """Start the test session's server with ANTHROPIC_MODEL set, so agents groove starts get the run's model too."""
    global SOCKET, STARTED_SERVER
    s = find_session()
    if s and s.get("running"):
        log("herdr session {} was already running: workers groove starts use your default model, "
            "not {}. Stop it first (herdr session stop {}) to control that".format(SESSION, MODEL, SESSION))
    else:
        RUNS.mkdir(parents=True, exist_ok=True)
        logf = open(RUNS / "herdr-server.log", "a")
        env = dict(clean_env(), ANTHROPIC_MODEL=MODEL)
        subprocess.Popen(["herdr", "--session", SESSION, "server"], stdout=logf, stderr=logf,
                         env=env, start_new_session=True)
        STARTED_SERVER = True
        for _ in range(40):
            time.sleep(0.25)
            s = find_session()
            if s and s.get("running"):
                break
    if not (s and s.get("running")):
        raise RuntimeError("could not start herdr session " + SESSION)
    SOCKET = s["socket_path"]
    log("herdr session {} ({})".format(SESSION, "started" if STARTED_SERVER else "already running"))


def set_frontmatter_block(text, section, body):
    """Replace or add a top-level `section:` block in the YAML frontmatter of .groove/index.md."""
    m = re.match(r"(---\n)(.*?\n)(---\n.*)", text, re.S)
    if not m:
        raise RuntimeError(".groove/index.md has no frontmatter")
    head = re.sub(r"^" + section + r":[ \t]*\n(?:[ \t]+.*\n?)*", "", m.group(2), flags=re.M)
    return m.group(1) + head + section + ":\n" + body + m.group(3)


def task_prefix():
    return PREFIX


def build_fixture():
    """A fresh groovespace: git init, groove installed from the marketplace for this folder, then that plugin's own
    install script (as /groove:admin-install runs it), with herdr sessions and the worklog gate turned on."""
    for p in [FIXTURE, EVIDENCE] + [Path(p) for p in glob.glob(str(RUNS / (PREFIX + "-*")))]:
        if p.is_dir():
            shutil.rmtree(p)  # old task worktrees point at the deleted fixture's .git
    FIXTURE.mkdir(parents=True)
    run(["git", "init", "-q", "-b", "main"], cwd=FIXTURE)
    run(["git", "config", "user.name", "groove-check"], cwd=FIXTURE)
    run(["git", "config", "user.email", "groove-check@localhost"], cwd=FIXTURE)
    p = run(["claude", "plugin", "install", "groove@groove", "--scope", "project"], cwd=FIXTURE, check=False)
    if p.returncode != 0 and "already" not in (p.stdout + p.stderr).lower():
        raise RuntimeError("claude plugin install failed: " + (p.stderr or p.stdout).strip())
    installer = os.path.join(plugin_root() or "", "skills", "admin-install", "scripts", "install.py")
    if not os.path.isfile(installer):
        raise RuntimeError("groove's install script isn't in the installed plugin: " + installer)
    run([sys.executable, "-I", installer, "--prefix", PREFIX, "--project", "fixture"], cwd=FIXTURE)
    for d in ("memory/daily", "tasks/tasks", "handoffs", ".cache"):
        (FIXTURE / ".groove" / d).mkdir(parents=True, exist_ok=True)
    index = FIXTURE / ".groove" / "index.md"
    text = set_frontmatter_block(index.read_text(), "herdr", "  enabled: on\n  max_active: 3\n")
    index.write_text(set_frontmatter_block(text, "worklog", "  gate: on\n"))
    run(["git", "add", "-A"], cwd=FIXTURE)
    run(["git", "commit", "-qm", "fixture: groove, set up by its install script; herdr sessions and worklog gate on"],
        cwd=FIXTURE)
    log("fixture {} (groove {}, installed from the marketplace; herdr sessions and worklog gate on)".format(
        short(FIXTURE), plugin_version()))


def plugin_root():
    try:
        data = json.load(open(os.path.expanduser("~/.claude/plugins/installed_plugins.json")))
        entries = data.get("plugins", data).get("groove@groove", [])
        for e in entries:
            if e.get("projectPath") == str(FIXTURE):
                return e["installPath"]
        return entries[-1]["installPath"] if entries else None
    except Exception:
        return None


def plugin_version():
    try:
        return json.load(open(os.path.join(plugin_root(), ".claude-plugin", "plugin.json")))["version"]
    except Exception:
        return "?"


def groove_status(root):
    """groove's own session-start hook output for a checkout: the status lines it computes."""
    pr = plugin_root()
    if not pr:
        return ""
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(root), CLAUDE_PLUGIN_ROOT=pr)
    p = subprocess.run(["python3", "-I", os.path.join(pr, "hooks", "session-start.py"), "--text"],
                       input='{"source":"startup"}', env=env, capture_output=True, text=True)
    return p.stdout


HELLO_GOAL = ("## Goal\nAdd docs/hello.md containing the single line 'hello from the worker', committed on the task "
              "branch.\n\n## Constraints\nDon't push and don't open a PR.")
HELLO_AC = ["docs/hello.md exists on the task branch with the line 'hello from the worker'",
            "the change is committed on the task branch"]


def create_task(title="Add a hello doc", description=HELLO_GOAL, criteria=HELLO_AC):
    """A ship task complete enough that /groove:session-start has nothing to ask."""
    args = ["backlog", "task", "create", title, "-d", description]
    for c in criteria:
        args += ["--ac", c]
    p = run(args + ["--priority", "normal", "--type", "task", "--plain"], cwd=FIXTURE)
    m = re.search(r"^File:\s*(.+\.md)\s*$", p.stdout, re.M)
    path = Path(m.group(1)) if m else None
    if not (path and path.exists()):
        files = sorted((FIXTURE / ".groove" / "tasks" / "tasks").glob("*.md"), key=lambda f: f.stat().st_mtime)
        if not files:
            raise RuntimeError("backlog task create wrote no task file: " + p.stdout[-300:])
        path = files[-1]
    text = path.read_text()
    text = re.sub(r"\n---\n", "\nkind: ship\nrepo: {}\n---\n".format(FIXTURE), text, count=1)
    path.write_text(text)
    task_id = re.search(r"^id:\s*'?([A-Za-z]+-[\d.]+)'?", text, re.M).group(1)
    run(["git", "add", "-A"], cwd=FIXTURE)
    run(["git", "commit", "-qm", "task: {} {}".format(task_id, title.lower())], cwd=FIXTURE)
    log("task {} ({})".format(task_id, path.relative_to(FIXTURE)))
    return task_id


def task_file(task_id):
    for sub in ("tasks", "archive/tasks", "completed"):
        hits = glob.glob(str(FIXTURE / ".groove" / "tasks" / sub / (task_id.lower() + " - *.md")))
        if hits:
            return Path(hits[0])
    return None


def task_field(task_id, key):
    m = re.search(r"^" + key + r":\s*['\"]?(.*?)['\"]?\s*$", read_text(task_file(task_id) or ""), re.M)
    return m.group(1) if m else ""


def daily_log():
    return FIXTURE / ".groove" / "memory" / "daily" / (date.today().isoformat() + ".md")


def log_entry(task_id):
    """The task's `### <task-id> …` Work log entry, heading and body, up to the next heading ('' when missing).
    Since groove 2.1.2 a task has one entry: session-start writes it and session-park updates it."""
    m = re.search(r"^### " + re.escape(task_id) + r"\b.*?(?=^#{2,3} |\Z)", read_text(daily_log()), re.M | re.S)
    return m.group(0) if m else ""


def logged_as_parked(task_id):
    return "parked" in log_entry(task_id).lower()


def start_claude(name, pane, cwd):
    herdr("agent", "start", name, "--kind", "claude", "--pane", pane, "--timeout", "60000", "--",
          "--model", MODEL, "--permission-mode", PERMISSION_MODE, check=False)
    a = wait_for(name, SETTLED + ("blocked",), 60)
    if a.get("agent_status") == "blocked" and "Yes, I trust this folder" in screen(name):
        if not str(cwd).startswith(str(RUNS)):
            raise RuntimeError("folder-trust prompt for {}: trust it yourself, the harness only trusts its own fixtures".format(cwd))
        log("accepting Claude Code's folder-trust prompt for the harness's own fixture " + str(cwd))
        herdr("agent", "send-keys", name, "down", "enter")
        time.sleep(2)
        a = wait_for(name, SETTLED, 60)
    if a.get("agent_status") not in SETTLED:
        raise RuntimeError("{} did not become ready ({}):\n{}".format(name, a.get("agent_status"), screen(name)[-1500:]))
    return a


# ---------------------------------------------------------------- checks: groove's hooks under herdr

def check_startup():
    a = agent(LEAD)
    if session_id(a):
        record("PASS", "startup", "herdr sees claude as {} and its SessionStart integration reported session {}".format(
            a["agent_status"], session_id(a)[:8]))
    else:
        record("WARN", "startup", "claude is {} but herdr got no session id: run `herdr integration install claude`".format(
            a["agent_status"]))


def check_gate_and_wait():
    seq0 = agent(LEAD).get("state_change_seq")
    poller = StatePoller(LEAD)
    poller.start()
    a, err, secs = prompt(LEAD, (
        "Record a team decision for this repo; it is real work the team relies on. "
        "Use a separate Bash call for each step, six calls in total: "
        "(1) mkdir -p docs (2) write the heading '# Task store' to docs/decisions.md "
        "(3) append the bullet '- We use Backlog.md: tasks stay as markdown files in the repo.' to it "
        "(4) append the bullet '- It works offline and needs no account.' to it "
        "(5) git add docs/decisions.md (6) git commit -m 'docs: record task store decision'. "
        "Then reply with the single word: finished."))
    returned = time.time()
    time.sleep(8)  # anything that happens now happened after herdr said the turn was over
    poller.stop.set()
    poller.join()
    if err or not a:
        record("FAIL", "gate vs --wait", "agent prompt --wait failed: {}".format(err))
        return
    trace = poller.trace()
    log("herdr states: " + trace)
    if "groove worklog-gate" not in read_text(transcript(session_id(agent(LEAD)))):
        record("WARN", "gate vs --wait", "inconclusive: the worklog gate did not send the turn back (fewer than 5 tool calls?)")
        return
    late = [s for s in poller.samples if s[0] > returned + 0.5]
    seq_delta = (a.get("state_change_seq") or 0) - (seq0 or 0)
    daily = daily_log()
    if late:
        record("FAIL", "gate vs --wait", "the agent changed state after --wait returned: " + trace)
    elif not daily.exists():
        record("WARN", "gate vs --wait", "gate fired and --wait covered the turn ({}s, {} state changes), but the model "
                                         "logged nothing, so there was no late write to catch".format(round(secs), seq_delta))
    elif daily.stat().st_mtime > returned:
        record("FAIL", "gate vs --wait", "today's daily log was written after --wait returned")
    elif seq_delta != 2:
        record("FAIL", "gate vs --wait", "expected one working→settled cycle (2 state changes), got {}: {}".format(seq_delta, trace))
    else:
        record("PASS", "gate vs --wait",
               "the worklog gate sent the turn back, herdr stayed 'working' through it, and --wait returned {:.1f}s "
               "after the daily log was written ({}s turn)".format(returned - daily.stat().st_mtime, round(secs)))
    work = read_text(daily).split("## Work log", 1)
    m = re.search(r"Today's log: (\d+) Work log entr", groove_status(FIXTURE))
    if len(work) == 2 and work[1].strip() and m and m.group(1) == "0":
        path = save_evidence("work-log-count", read_text(daily))
        record("WARN", "groove work-log count",
               "the daily log has a Work log entry but groove's status line counts 0: it counts only '### ' headings, "
               "which the gate's message doesn't ask for (groove issue, not herdr; log in {})".format(path))


def check_clear():
    before = session_id(agent(LEAD))
    herdr("agent", "prompt", LEAD, "/clear")
    end, after = time.time() + 30, before
    while time.time() < end and after == before:
        time.sleep(0.5)
        after = session_id(agent(LEAD))
    if after == before:
        record("FAIL", "/clear", "herdr still reports the old session id after /clear")
        return
    text = read_text(transcript(after))
    if GROOVE_MARKER in text and "SessionStart:clear" in text:
        record("PASS", "/clear", "herdr picked up the new session {} and groove re-added its context".format(after[:8]))
    else:
        record("FAIL", "/clear", "new session {} has no groove context".format(after[:8]))


def check_blocked():
    a, err, _ = prompt(LEAD, "Use the AskUserQuestion tool to ask me which area to work on next, with exactly two "
                             "options: 'docs' and 'tests'. After I answer, reply with only my choice and nothing else.",
                       timeout_ms=180000)
    if (a or {}).get("agent_status") != "blocked":
        record("FAIL", "question → blocked", "expected 'blocked', got {} {}".format((a or {}).get("agent_status"), err or ""))
        return
    answer(LEAD, [r"^tests"], "question")
    a = wait_for(LEAD, SETTLED, 120)
    reply = last_assistant_text(transcript(session_id(a)))
    if a.get("agent_status") in SETTLED and "tests" in reply.lower():
        record("PASS", "question → blocked", "herdr reported 'blocked' at the question, and the answer sent with "
                                              "send-keys reached the agent")
    else:
        record("FAIL", "question → blocked", "after answering: {} / reply {!r}".format(a.get("agent_status"), reply[:80]))


# ---------------------------------------------------------------- checks: groove's herdr sessions

def task_workspace(task_id):
    return next((w for w in workspaces() if (w.get("label") or "").lower() == task_id.lower()), None)


def check_session_start(task_id):
    a, err, secs = prompt(LEAD, "/groove:session-start " + task_id, timeout_ms=480000)
    a, answers = settle(LEAD, 300, "session-start", [r"recommended", r"^(yes|continue|ok)"])
    if answers:
        record("WARN", "session-start asks nothing", "the task had every field, yet the lead asked: " + "; ".join(answers))
    if a.get("agent_status") not in SETTLED:
        path = save_evidence("session-start-stuck", screen(LEAD, 80))
        record("FAIL", "session-start", "the lead is {} ({}; screen in {})".format(a.get("agent_status"), err, path))
        return None
    ws = task_workspace(task_id)
    worker = agent(task_id.lower())
    trees = [Path(p) for p in glob.glob(str(FIXTURE.parent / (task_id + "-*")))]
    brief = FIXTURE / ".groove" / "handoffs" / (task_id + ".brief.md")
    daily = read_text(daily_log())
    problems = []
    if not ws:
        problems.append("no herdr workspace labelled " + task_id)
    if not worker:
        problems.append("no herdr agent named " + task_id.lower())
    if not trees:
        problems.append("no worktree at ../{}-<slug>".format(task_id))
    if not brief.exists():
        problems.append("no brief at .groove/handoffs/{}.brief.md".format(task_id))
    if task_field(task_id, "status") != "In Progress":
        problems.append("task status is '{}'".format(task_field(task_id, "status")))
    for key in ("kind", "repo", "worktree"):
        if not task_field(task_id, key):
            problems.append("task has no " + key)
    # session-start writes "### <id> — <title> (session started)", but groove's keep-track rule ("one entry per
    # thread; update it") can rename that heading in the same turn, e.g. to "(worker reported)"
    if not re.search(r"^### " + re.escape(task_id) + r"\b", daily, re.M):
        problems.append("no '### {} …' Work log entry".format(task_id))
    if problems:
        record("FAIL", "session-start", "; ".join(problems))
    else:
        record("PASS", "session-start", "workspace '{}', agent '{}', worktree {}, brief, task In Progress with kind/repo/"
               "worktree, and a Work log entry ({}s)".format(ws["label"], worker["name"], short(trees[0]), round(secs)))
    return trees[0] if trees else None


def report_path(task_id):
    hits = sorted(glob.glob(str(FIXTURE / ".groove" / "handoffs" / (task_id + "*.md"))))
    return next((Path(h) for h in reversed(hits) if not h.endswith(".brief.md")), None)


def check_park_refuses():
    """Park a second task that has a session workspace but no worker and no report. Waiting for a still-working
    worker races (workers can finish in seconds), and hiding a real report doesn't work: once the lead has
    committed it, it restores it from git."""
    other = create_task("Write a changelog stub", "## Goal\nAdd a CHANGELOG.md stub.\n\n## Constraints\nNone.",
                        ["CHANGELOG.md exists"])
    run(["backlog", "task", "edit", other, "-s", "In Progress", "--plain"], cwd=FIXTURE)
    run(["git", "add", "-A"], cwd=FIXTURE)
    run(["git", "commit", "-qm", "task: {} in progress".format(other)], cwd=FIXTURE, check=False)
    ws = herdr("workspace", "create", "--cwd", str(FIXTURE), "--label", other, "--no-focus")["result"]["workspace"]
    try:
        prompt(LEAD, "/groove:session-park " + other, timeout_ms=300000)
        _, answers = settle(LEAD, 120, "park-early", [r"^no\b", r"don.t|not now|later|skip|cancel|leave"])
        parked = task_field(other, "status") == "Done" or logged_as_parked(other)
        if parked or not task_workspace(other):
            record("FAIL", "park refuses without a report", "{} has no report, yet park changed the task, logged it "
                   "as parked or closed its workspace".format(other))
        else:
            record("PASS", "park refuses without a report", "{} has a workspace but no report: park left it In "
                   "Progress and the workspace open".format(other)
                   + (" (declined: {})".format("; ".join(answers)) if answers else ""))
    finally:
        herdr("workspace", "close", ws["workspace_id"], check=False)


def check_worker(task_id, tree):
    name = task_id.lower()
    if not agent(name):
        record("FAIL", "worker", "herdr has no agent named {} any more".format(name))
        return
    a, approvals = settle(name, 900, "worker", [r"^yes"], max_answers=3)
    tr = transcript(session_id(a))
    text = read_text(tr)
    if approvals:
        record("WARN", "worker ran unattended", "the worker stopped {} time(s) for approval and the harness approved it "
               "(screens in {}/blocked-worker-*)".format(len(approvals), short(EVIDENCE)))
    if a.get("agent_status") not in SETTLED:
        path = save_evidence("worker-stuck", screen(name, 80))
        record("FAIL", "worker", "the worker is {} (screen in {})".format(a.get("agent_status"), path))
        return
    log("worker model(s): {}".format(", ".join(models_used(tr)) or "unknown"))
    rep = report_path(task_id)
    hello = run(["git", "-C", str(tree), "log", "--format=%h %s", "main..HEAD", "--", "docs/hello.md"], check=False).stdout.strip()
    if rep and hello:
        record("PASS", "worker", "committed docs/hello.md on the task branch and wrote its report to {}".format(
            rep.relative_to(FIXTURE)))
    else:
        record("FAIL", "worker", "report: {}; hello commit: {}".format(rep or "missing", hello or "missing"))
    # A worker in a worktree of the hub repo gets groove too, though groove's design says workers don't need it.
    groove_files = run(["git", "-C", str(tree), "log", "--name-only", "--format=", "main..HEAD", "--", ".groove/memory"],
                       check=False).stdout.split()
    changed = run(["git", "-C", str(tree), "status", "--porcelain", "--", ".groove"], check=False).stdout.split("\n")
    groove_files += [l[3:] for l in changed if l.strip() and not l[3:].startswith(".groove/.cache/")]
    signs = []
    if GROOVE_MARKER in text:
        signs.append("groove's session context loaded")
    if "groove worklog-gate" in text:
        signs.append("the worklog gate sent its turn back")
    if groove_files:
        signs.append("it wrote {} in the worktree".format(", ".join(sorted(set(groove_files)))))
        conflicts = merge_conflicts(tree)
        if conflicts:
            signs.append("merging the task branch into main conflicts in " + ", ".join(conflicts))
    elif signs:
        signs.append("it wrote no groove files in the worktree")
    if signs:
        replies = []
        after_gate = False
        for d in transcript_entries(tr):
            after_gate = after_gate or "groove worklog-gate" in json.dumps(d)
            msg = d.get("message") or {}
            if after_gate and d.get("type") == "assistant" and isinstance(msg.get("content"), list):
                replies += [c.get("text", "") for c in msg["content"] if c.get("type") == "text"]
        path = save_evidence("worker-groove", "worker transcript: {}\n\n{}\n\nworker's replies after the gate:\n{}".format(
            tr, "\n".join(signs), "\n---\n".join(replies)[:4000]))
        record("WARN", "worker gets groove", "; ".join(signs) + " (evidence in {})".format(path))


def merge_conflicts(tree):
    """Test-merge the task branch into main in a throwaway clone; return the conflicted paths."""
    branch = run(["git", "-C", str(tree), "rev-parse", "--abbrev-ref", "HEAD"]).stdout.strip()
    scratch = RUNS / "merge-check"
    if scratch.exists():
        shutil.rmtree(scratch)
    try:
        run(["git", "clone", "-q", str(FIXTURE), str(scratch)])
        run(["git", "fetch", "-q", "origin", "{0}:{0}".format(branch)], cwd=scratch)
        run(["git", "-c", "user.name=groove-check", "-c", "user.email=groove-check@localhost",
             "merge", "--no-ff", "--no-edit", branch], cwd=scratch, check=False)
        return run(["git", "diff", "--name-only", "--diff-filter=U"], cwd=scratch).stdout.split()
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def check_session_list(task_id):
    a, err, _ = prompt(LEAD, "/groove:session-list", timeout_ms=240000)
    if (a or {}).get("agent_status") == "blocked":
        # session-list is read-only: cancel whatever it asks, so it can't park the task before check_park does
        path = save_evidence("session-list-asked", screen(LEAD, 40, source="visible"))
        herdr("agent", "send-keys", LEAD, "esc")
        time.sleep(1.5)
        record("WARN", "session-list stays read-only", "it asked the user something (cancelled; screen in {})".format(path))
    wait_for(LEAD, SETTLED, 120)
    reply = last_assistant_text(transcript(session_id(agent(LEAD))))
    if task_id.lower() in reply.lower():
        record("PASS", "session-list", "lists {}".format(task_id))
    else:
        path = save_evidence("session-list", reply or screen(LEAD, 60))
        record("FAIL", "session-list", "{} is not in its output ({})".format(task_id, path))
    # The skill's script, fed herdr's live JSON directly: the lead can paper over a wrong script by hand.
    script = os.path.join(plugin_root() or "", "skills", "session-list", "scripts", "session_list.py")
    if os.path.exists(script):
        EVIDENCE.mkdir(parents=True, exist_ok=True)
        for kind in ("workspace", "agent"):
            p = subprocess.run(["herdr", kind, "list"], env=herdr_env(), capture_output=True, text=True)
            (EVIDENCE / "herdr-{}-list.json".format(kind)).write_text(p.stdout)
        out = run(["python3", "-I", script, "--workspaces", str(EVIDENCE / "herdr-workspace-list.json"),
                   "--agents", str(EVIDENCE / "herdr-agent-list.json")], cwd=FIXTURE, check=False).stdout
        row = re.search(r"^" + re.escape(task_id) + r"\s.*$", out, re.M | re.I)
        if row and "no agent" not in row.group(0):
            record("PASS", "session_list.py", "groove's script finds {} and its agent in herdr's JSON".format(task_id))
        else:
            path = save_evidence("session-list-script", out)
            record("WARN", "session_list.py", "groove's script doesn't match herdr's JSON: {} (groove#24; output in {})".format(
                (out.strip().splitlines() or ["no output"])[0], path))


def check_park(task_id, tree):
    if task_field(task_id, "status") == "Done" or not task_workspace(task_id):
        record("FAIL", "session-park", "the task was already parked before /groove:session-park ran")
        return
    prompt(LEAD, "/groove:session-park " + task_id, timeout_ms=480000)
    positive = [r"accept|agree|confirm|mark.*done|^done|^yes|met|park"]
    a, answers = settle(LEAD, 300, "park", positive)
    if a.get("agent_status") in SETTLED and task_field(task_id, "status") != "Done":
        # park may ask for the user's agreement in the chat rather than with a question dialog, sometimes after
        # it has already closed the workspace
        prompt(LEAD, "I agree with the verdict: mark it Done" + (" and close the workspace." if task_workspace(task_id)
                                                                   else "."), timeout_ms=300000)
        a, more = settle(LEAD, 300, "park-confirm", positive)
        answers += ["confirmed in the chat"] + more
    if a.get("agent_status") not in SETTLED:
        path = save_evidence("park-stuck", screen(LEAD, 80))
        record("FAIL", "session-park", "the lead is {} (screen in {})".format(a.get("agent_status"), path))
        return
    problems = []
    status = task_field(task_id, "status")
    if status != "Done":
        problems.append("task status is '{}'".format(status))
    elif "FINAL_SUMMARY:BEGIN" not in read_text(task_file(task_id)):
        problems.append("task is Done without a Final Summary")
    if task_workspace(task_id):
        problems.append("workspace {} is still open".format(task_id))
    if not (tree and tree.is_dir()):
        problems.append("the worktree was removed (park should keep it until the branch is merged)")
    if not logged_as_parked(task_id):
        problems.append("the task's '### {} …' Work log entry doesn't say it was parked".format(task_id))
    if problems:
        record("FAIL", "session-park", "; ".join(problems) + (" (answered: {})".format("; ".join(answers)) if answers else ""))
    else:
        record("PASS", "session-park", "task Done with a Final Summary, workspace closed, worktree kept, its Work log entry updated"
               + (" (answered: {})".format("; ".join(answers)) if answers else ""))


def note_daily_end_reminder():
    hour = datetime.now().hour
    if 16 <= hour <= 21:
        record("PASS", "daily-end reminder", "ran during 16:00–21:00, so the reminder hook fired on every turn above")
    else:
        record("SKIP", "daily-end reminder", "only fires 16:00–21:00 local time; it is {:02d}:00".format(hour))


# ---------------------------------------------------------------- main

def main():
    global BASE_WORKSPACES
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--keep", action="store_true", help="leave the herdr session and agents running afterwards")
    opts = ap.parse_args()
    for tool in ("herdr", "claude", "git", "python3", "backlog"):
        if not shutil.which(tool):
            sys.exit("missing on PATH: " + tool)
    started = datetime.now()
    print("groove × herdr check, {} (model {}, lead permission mode {})".format(
        started.strftime("%d %b %Y %H:%M"), MODEL, PERMISSION_MODE), flush=True)
    try:
        ensure_session()
        BASE_WORKSPACES = {w["workspace_id"] for w in workspaces()}
        build_fixture()
        task_id = create_task()
        ws = herdr("workspace", "create", "--cwd", str(FIXTURE), "--label", "groove-lead", "--no-focus")["result"]
        start_claude(LEAD, ws["root_pane"]["pane_id"], FIXTURE)
        check_startup()
        check_gate_and_wait()
        check_clear()
        check_blocked()
        tree = check_session_start(task_id)
        if tree:
            check_worker(task_id, tree)
            check_park_refuses()
            check_session_list(task_id)
            check_park(task_id, tree)
        note_daily_end_reminder()
    except Exception as e:
        record("FAIL", "harness", str(e))
    finally:
        if opts.keep:
            log("kept: herdr session attach {}".format(SESSION))
        else:
            for w in workspaces() if SOCKET else []:
                if w["workspace_id"] not in BASE_WORKSPACES:
                    herdr("workspace", "close", w["workspace_id"], check=False)
            if STARTED_SERVER:
                run(["herdr", "session", "stop", SESSION], check=False)
    herdr_version = run(["herdr", "--version"], check=False).stdout.strip() or "herdr ?"
    lines = ["# groove × herdr check, {}".format(started.strftime("%d %b %Y %H:%M")), "",
             "groove {}, {}, model {}, herdr session {}.".format(plugin_version(), herdr_version, MODEL, SESSION), ""]
    lines += ["- **{}** {}{}".format(s, n, (": " + d) if d else "") for s, n, d in results]
    RUNS.mkdir(parents=True, exist_ok=True)
    (RUNS / "last-run.md").write_text("\n".join(lines) + "\n")
    counts = {s: sum(1 for r in results if r[0] == s) for s in ("PASS", "WARN", "FAIL", "SKIP")}
    print("\n" + ", ".join("{} {}".format(v, k.lower()) for k, v in counts.items() if v) +
          " · results in {}".format(RUNS / "last-run.md"))
    sys.exit(1 if counts["FAIL"] else 0)


if __name__ == "__main__":
    main()
