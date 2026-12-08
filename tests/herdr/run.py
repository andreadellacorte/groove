#!/usr/bin/env python3
"""End-to-end check that the groove Claude Code plugin (2.2.0 or later) works when Claude Code runs inside herdr.

It runs real Claude Code sessions (this costs tokens) in an isolated, named herdr session, never the
default one, against a throwaway fixture repo it builds outside this repo (~/.cache/groove-herdr-check/fixture):
groove installed from the marketplace (or loaded from a checkout with --plugin-dir), set up by that plugin's own
install script. It covers groove's hooks under herdr and groove's herdr sessions: /groove:session-start, -list
and -park, for a task in the repo itself and for one with a worktree.
See tests/herdr/README.md for what each check covers and how to read the results.

Usage: python3 tests/herdr/run.py [--keep] [--plugin-dir PATH]
  --keep             leave the herdr session, workspaces and agents running afterwards so you can look at them
                     (herdr session attach groove-check)
  --plugin-dir PATH  check groove from this checkout instead of the marketplace release: every Claude session the
                     run's herdr server starts, the lead and the workers groove starts, loads it with --plugin-dir

Environment:
  GROOVE_HERDR_SESSION          herdr session name (default groove-check)
  GROOVE_HERDR_RUNS             where fixtures and results go (default ~/.cache/groove-herdr-check)
  GROOVE_HERDR_MODEL            model for every Claude session in the run, lead and worker (default sonnet)
  GROOVE_HERDR_PERMISSION_MODE  claude --permission-mode for the lead (default auto)
  GROOVE_HERDR_PLUGIN_DIR       same as --plugin-dir
"""
import argparse
import glob
import json
import os
import re
import shlex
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
SHIM = RUNS / "bin"  # with --plugin-dir: a `claude` first on the herdr server's PATH that adds --plugin-dir
SESSION = os.environ.get("GROOVE_HERDR_SESSION", "groove-check")
PREFIX = "GT"  # the fixture's task prefix
MODEL = os.environ.get("GROOVE_HERDR_MODEL", "sonnet")
PERMISSION_MODE = os.environ.get("GROOVE_HERDR_PERMISSION_MODE", "auto")
GROOVE_MARKER = "This repo uses groove"
VERSION_MARKER = re.compile(r"<!-- groove ([\d.]+) -->")  # the first line of groove's session context
PLUGIN_DIR = None  # --plugin-dir: groove from a checkout instead of the marketplace
LEAD_SPACE = None  # the herdr space (workspace id) the lead runs in; session-start puts task tabs there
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


def tabs():
    return herdr("tab", "list")["result"]["tabs"]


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
    if s and s.get("running") and PLUGIN_DIR:
        raise RuntimeError("herdr session {0} is already running, so its panes would start the released groove, not "
                           "{1}: stop it first (herdr session stop {0})".format(SESSION, short(PLUGIN_DIR)))
    if s and s.get("running"):
        log("herdr session {} was already running: workers groove starts use your default model, "
            "not {}. Stop it first (herdr session stop {}) to control that".format(SESSION, MODEL, SESSION))
    else:
        RUNS.mkdir(parents=True, exist_ok=True)
        logf = open(RUNS / "herdr-server.log", "a")
        env = dict(clean_env(), ANTHROPIC_MODEL=MODEL)
        if PLUGIN_DIR:
            env["PATH"] = str(write_shim()) + os.pathsep + env.get("PATH", "")
            shell = write_shell()
            if shell:
                env["SHELL"] = shell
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


def real_claude():
    """The claude binary itself: the first on PATH that isn't this shim or an Omarchy account dispatcher
    (~/.local/state/omarchy/agent-accounts/bin), which finds "the real claude" on PATH and would find the shim."""
    for d in os.environ.get("PATH", "").split(os.pathsep):
        path = os.path.join(d, "claude")
        if not d or os.path.realpath(d) == os.path.realpath(str(SHIM)) or "/omarchy/agent-accounts/bin" in d:
            continue
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return shutil.which("claude")


def write_shim():
    """A `claude` that adds --plugin-dir, for the front of the herdr server's PATH. Panes inherit the server's
    environment, so the lead and every worker groove starts with `herdr agent start --kind claude` run it."""
    real = real_claude()
    SHIM.mkdir(parents=True, exist_ok=True)
    shim = SHIM / "claude"
    # Omarchy's account dispatcher would pick the shim as "the real claude" and call it again, without end, so the
    # shim calls the real binary itself and sets the account's config folder the way the dispatcher does.
    account = ('[ -z "${CLAUDE_CONFIG_DIR:-}" ] && command -v omarchy-agent-account-home >/dev/null 2>&1 && '
               'h=$(omarchy-agent-account-home claude 2>/dev/null) && [ -n "$h" ] && export CLAUDE_CONFIG_DIR="$h"\n')
    shim.write_text('#!/bin/sh\n{}exec {} --plugin-dir {} "$@"\n'.format(
        account, shlex.quote(real), shlex.quote(PLUGIN_DIR)))
    shim.chmod(0o755)
    return SHIM


def write_shell():
    """A login shell for the herdr server's panes that puts the shim back in front of PATH after the user's rc.

    herdr types `claude …` into each pane's interactive shell, and an rc can reorder PATH so the shim loses: Omarchy's
    env-bootstrap moves mise's command-wrappers folder to the front on every shell start. For bash, the panes run a
    wrapper that starts bash with an rc file sourcing ~/.bashrc first, then prepending the shim's folder. Other shells
    keep the PATH shim alone. Returns the wrapper's path, or "" when the user's shell isn't bash."""
    real = os.environ.get("SHELL") or shutil.which("bash") or ""
    if os.path.basename(real) != "bash":
        return ""
    rc = SHIM / "bashrc"
    rc.write_text('[ -f ~/.bashrc ] && . ~/.bashrc\nPATH={}:$PATH\nhash -r\n'.format(shlex.quote(str(SHIM))))
    wrapper = SHIM / "shell"
    wrapper.write_text('#!/bin/sh\nexec {} --rcfile {} "$@"\n'.format(shlex.quote(real), shlex.quote(str(rc))))
    wrapper.chmod(0o755)
    return str(wrapper)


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
    if not PLUGIN_DIR:  # with --plugin-dir, every session loads groove from the checkout instead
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
    log("fixture {} (groove {}, {}; herdr sessions and worklog gate on)".format(
        short(FIXTURE), plugin_version(), "from " + short(PLUGIN_DIR) if PLUGIN_DIR else "installed from the marketplace"))


def plugin_root():
    if PLUGIN_DIR:
        return PLUGIN_DIR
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


HELLO_GOAL = ("## Goal\nAdd docs/hello.md containing the single line 'hello from the worker', and commit it."
              "\n\n## Constraints\nDon't push and don't open a PR.")
HELLO_AC = ["docs/hello.md exists with the line 'hello from the worker'", "the change is committed"]
BYE_GOAL = ("## Goal\nAdd docs/bye.md containing the single line 'bye from the worker', committed on the task branch."
            "\n\n## Constraints\nDon't push and don't open a PR.")
BYE_AC = ["docs/bye.md exists on the task branch with the line 'bye from the worker'",
          "the change is committed on the task branch"]


# A decision the hello task carries out (groove 2.5): its brief must quote these words exactly, not a summary.
DECISION_WORDS = "Say hello from the worker, in exactly those words.\nNo greeting of your own."


def record_decision():
    """D-0001 in the fixture's decisions record, through groove's own script (in the plugin under test)."""
    script = os.path.join(plugin_root() or "", "scripts", "decisions.py")
    if not os.path.isfile(script):
        return ""  # a groove before 2.5
    p = run([sys.executable, "-I", script, "add", "--title", "Hello wording", "--said", DECISION_WORDS],
            cwd=FIXTURE, env=dict(os.environ, CLAUDE_PROJECT_DIR=str(FIXTURE)))
    run(["git", "add", "-A"], cwd=FIXTURE)
    run(["git", "commit", "-qm", "decision: hello wording"], cwd=FIXTURE)
    return p.stdout.strip()


def create_task(title="Add a hello doc", description=HELLO_GOAL, criteria=HELLO_AC, worktree=False, decisions=""):
    """A ship task complete enough that /groove:session-start has nothing to ask. worktree=True asks for a worktree
    (`worktree: true`); without it the task has no `worktree` key, and session-start runs it in the repo itself."""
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
    text = re.sub(r"\n---\n", "\nkind: ship\nrepo: {}\n{}{}---\n".format(
        FIXTURE, "worktree: true\n" if worktree else "", "decisions: [{}]\n".format(decisions) if decisions else ""),
        text, count=1)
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


def check_groove_under_test():
    """The lead's context starts with `<!-- groove X -->`: X must be the groove under test, and only that one (with
    --plugin-dir, an old marketplace install for the fixture would load a second groove)."""
    found = sorted(set(VERSION_MARKER.findall(read_text(transcript(session_id(agent(LEAD)))))))
    want = plugin_version()
    source = "from " + short(PLUGIN_DIR) if PLUGIN_DIR else "from the marketplace"
    if found == [want]:
        record("PASS", "groove under test", "the lead loaded groove {} {}".format(want, source))
    else:
        record("FAIL", "groove under test", "expected groove {} {} in the lead's context, found {}".format(
            want, source, ", ".join(found) or "none"))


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
    # herdr reports the new session id before Claude Code has written the hook's output to its transcript
    end = time.time() + 15
    text = read_text(transcript(after))
    while time.time() < end and not (GROOVE_MARKER in text and "SessionStart:clear" in text):
        time.sleep(0.5)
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

def task_tab(task_id):
    """The tab labelled with the task ID, in any space (groove 2.2 opens task sessions as tabs, not spaces)."""
    return next((t for t in tabs() if (t.get("label") or "").lower() == task_id.lower()), None)


def same_path(a, b):
    return bool(a and b) and os.path.realpath(str(a)) == os.path.realpath(str(b))


def check_session_start(task_id, wants_worktree):
    """/groove:session-start <id>: a tab in the lead's space, no new space, the worker in the repo itself (or, for a
    task with `worktree: true`, in a new worktree whose path the task then records). Returns (started, worktree)."""
    name = "session-start ({})".format("worktree: true" if wants_worktree else "in the repo")
    spaces_before = {w["workspace_id"] for w in workspaces()}
    a, err, secs = prompt(LEAD, "/groove:session-start " + task_id, timeout_ms=480000)
    a, answers = settle(LEAD, 300, "session-start-" + task_id, [r"recommended", r"^(yes|continue|ok)"])
    if answers:
        record("WARN", "session-start asks nothing", "{} had every field, yet the lead asked: {}".format(task_id, "; ".join(answers)))
    if a.get("agent_status") not in SETTLED:
        path = save_evidence("session-start-stuck-" + task_id, screen(LEAD, 80))
        record("FAIL", name, "the lead is {} ({}; screen in {})".format(a.get("agent_status"), err, path))
        return False, None
    tab = task_tab(task_id)
    new_spaces = [w.get("label") or w["workspace_id"] for w in workspaces() if w["workspace_id"] not in spaces_before]
    worker = agent(task_id.lower())
    trees = [Path(p) for p in glob.glob(str(FIXTURE.parent / (task_id + "-*")))]
    tree = trees[0] if trees else None
    brief = FIXTURE / ".groove" / "handoffs" / (task_id + ".brief.md")
    recorded = task_field(task_id, "worktree")
    problems = []
    if not tab:
        problems.append("no herdr tab labelled " + task_id)
    elif tab.get("workspace_id") != LEAD_SPACE:
        problems.append("tab {} is in space {}, not the lead's ({})".format(task_id, tab.get("workspace_id"), LEAD_SPACE))
    if new_spaces:
        problems.append("it created a herdr space ({})".format(", ".join(new_spaces)))
    if not worker:
        problems.append("no herdr agent named " + task_id.lower())
    elif tab and worker.get("tab_id") != tab.get("tab_id"):
        problems.append("agent {} isn't in the task's tab".format(task_id.lower()))
    if wants_worktree:
        if not tree:
            problems.append("no worktree at ../{}-<slug>".format(task_id))
        elif not same_path(recorded, tree):
            problems.append("the task's worktree is '{}', not the worktree's path".format(recorded))
        if worker and tree and not same_path(worker.get("cwd"), tree):
            problems.append("the worker runs in {}, not the worktree".format(short(worker.get("cwd"))))
    else:
        if tree:
            problems.append("it created a worktree ({}) for a task that didn't ask for one".format(short(tree)))
        if recorded:
            problems.append("the task's worktree is '{}', not empty".format(recorded))
        if worker and not same_path(worker.get("cwd"), FIXTURE):
            problems.append("the worker runs in {}, not the repo itself".format(short(worker.get("cwd"))))
    if not brief.exists():
        problems.append("no brief at .groove/handoffs/{}.brief.md".format(task_id))
    elif task_field(task_id, "decisions"):
        quoted = [l[2:] if l.startswith("> ") else l.lstrip(">") for l in read_text(brief).splitlines() if l.startswith(">")]
        if not all(w in "\n".join(quoted) for w in DECISION_WORDS.splitlines()):
            problems.append("the brief doesn't quote the task's decision word for word")
    if task_field(task_id, "status") != "In Progress":
        problems.append("task status is '{}'".format(task_field(task_id, "status")))
    for key in ("kind", "repo"):
        if not task_field(task_id, key):
            problems.append("task has no " + key)
    if worker and task_field(task_id, "session") != session_id(worker):
        problems.append("the task's session is '{}', not the worker's Claude session".format(task_field(task_id, "session")))
    # session-start writes "### <id> — <title> (session started)", but groove's keep-track rule ("one entry per
    # thread; update it") can rename that heading in the same turn, e.g. to "(worker reported)"
    if not log_entry(task_id):
        problems.append("no '### {} …' Work log entry".format(task_id))
    if problems:
        record("FAIL", name, "; ".join(problems))
    else:
        record("PASS", name, ("the brief quotes decision {} word for word; ".format(task_field(task_id, "decisions"))
                              if task_field(task_id, "decisions") else "") + "tab '{}' in the lead's space, no new space, agent '{}' {}, brief, task In Progress with "
               "kind/repo and {}, and a Work log entry ({}s)".format(
                   tab["label"], worker["name"], "in worktree " + short(tree) if wants_worktree else "in the repo itself",
                   "the worktree's path" if wants_worktree else "an empty worktree", round(secs)))
    return bool(tab and worker), tree if wants_worktree else None


def report_path(task_id):
    hits = sorted(glob.glob(str(FIXTURE / ".groove" / "handoffs" / (task_id + "*.md"))))
    return next((Path(h) for h in reversed(hits) if not h.endswith(".brief.md")), None)


def check_park_refuses():
    """Park a third task that has a session tab but no worker and no report. Waiting for a still-working
    worker races (workers can finish in seconds), and hiding a real report doesn't work: once the lead has
    committed it, it restores it from git."""
    other = create_task("Write a changelog stub", "## Goal\nAdd a CHANGELOG.md stub.\n\n## Constraints\nNone.",
                        ["CHANGELOG.md exists"])
    run(["backlog", "task", "edit", other, "-s", "In Progress", "--plain"], cwd=FIXTURE)
    run(["git", "add", "-A"], cwd=FIXTURE)
    run(["git", "commit", "-qm", "task: {} in progress".format(other)], cwd=FIXTURE, check=False)
    tab = herdr("tab", "create", "--workspace", LEAD_SPACE, "--cwd", str(FIXTURE), "--label", other,
                "--no-focus")["result"]["tab"]
    try:
        prompt(LEAD, "/groove:session-park " + other, timeout_ms=300000)
        _, answers = settle(LEAD, 120, "park-early", [r"^no\b", r"don.t|not now|later|skip|cancel|leave"])
        parked = task_field(other, "status") == "Done" or logged_as_parked(other)
        if parked or not task_tab(other):
            record("FAIL", "park refuses without a report", "{} has no report, yet park changed the task, logged it "
                   "as parked or closed its tab".format(other))
        else:
            record("PASS", "park refuses without a report", "{} has a tab but no report: park left it In "
                   "Progress and the tab open".format(other)
                   + (" (declined: {})".format("; ".join(answers)) if answers else ""))
    finally:
        herdr("tab", "close", tab["tab_id"], check=False)


def check_worker(task_id, tree):
    """The worker for a task in the repo itself (tree None) or in its worktree."""
    name = task_id.lower()
    label = "worker ({})".format("worktree" if tree else "in the repo")
    if not agent(name):
        record("FAIL", label, "herdr has no agent named {} any more".format(name))
        return
    a, approvals = settle(name, 900, "worker-" + task_id, [r"^yes"], max_answers=3)
    tr = transcript(session_id(a))
    text = read_text(tr)
    if approvals:
        record("WARN", "worker ran unattended", "{}'s worker stopped {} time(s) for approval and the harness approved it "
               "(screens in {}/blocked-worker-{}-*)".format(task_id, len(approvals), short(EVIDENCE), task_id))
    if a.get("agent_status") not in SETTLED:
        path = save_evidence("worker-stuck-" + task_id, screen(name, 80))
        record("FAIL", label, "the worker is {} (screen in {})".format(a.get("agent_status"), path))
        return
    log("{} worker model(s): {}".format(task_id, ", ".join(models_used(tr)) or "unknown"))
    rep = report_path(task_id)
    if tree:
        commit = run(["git", "-C", str(tree), "log", "--format=%h %s", "main..HEAD", "--", "docs/bye.md"],
                     check=False).stdout.strip()
        if rep and commit:
            record("PASS", label, "committed docs/bye.md on the task branch and wrote its report to {}".format(
                rep.relative_to(FIXTURE)))
        else:
            record("FAIL", label, "report: {}; bye commit on the task branch: {}".format(rep or "missing", commit or "missing"))
        check_worktree_worker_groove(task_id, tree, tr, text)
        return
    commit = run(["git", "-C", str(FIXTURE), "log", "-1", "--format=%h %s", "--", "docs/hello.md"], check=False).stdout.strip()
    branch = run(["git", "-C", str(FIXTURE), "rev-parse", "--abbrev-ref", "HEAD"], check=False).stdout.strip()
    if rep and commit and branch == "main":
        record("PASS", label, "committed docs/hello.md in the repo itself, stayed on main, and wrote its report to {}".format(
            rep.relative_to(FIXTURE)))
    else:
        record("FAIL", label, "report: {}; hello commit: {}; the checkout is on {} (it should stay on main)".format(
            rep or "missing", commit or "missing", branch or "?"))
    # In the repo itself the worker is an ordinary groove session: groove's context, and it logs like any thread,
    # in the task's one Work log entry.
    versions = sorted(set(VERSION_MARKER.findall(text)))
    headings = len(re.findall(r"^### " + re.escape(task_id) + r"\b", read_text(daily_log()), re.M))
    problems = []
    if GROOVE_MARKER not in text:
        problems.append("it didn't get groove's session context")
    elif versions != [plugin_version()]:
        problems.append("it loaded groove {}, not {}".format(", ".join(versions) or "?", plugin_version()))
    if headings > 1:
        problems.append("the daily log has {} '### {}' headings, not one".format(headings, task_id))
    if problems:
        path = save_evidence("worker-groove-" + task_id, "worker transcript: {}\n\n{}\n\ndaily log:\n{}".format(
            tr, "\n".join(problems), read_text(daily_log())))
        record("WARN", "worker in the repo is a groove session", "; ".join(problems) + " (evidence in {})".format(path))
    else:
        record("PASS", "worker in the repo is a groove session", "it got groove {}'s context{}, and the task still has "
               "one Work log entry".format(versions[0], ", and the worklog gate" if "groove worklog-gate" in text else ""))


def check_worktree_worker_groove(task_id, tree, tr, text):
    """A worker in a worktree of the hub repo gets groove too, though groove's design says workers there don't
    need it (#22): it may write the daily log in the worktree and commit it on the task branch."""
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
        path = save_evidence("worker-groove-" + task_id, "worker transcript: {}\n\n{}\n\nworker's replies after the gate:\n{}".format(
            tr, "\n".join(signs), "\n---\n".join(replies)[:4000]))
        record("WARN", "worker in a worktree gets groove", "; ".join(signs) + " (groove#22; evidence in {})".format(path))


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


def check_session_list(sessions):
    """`sessions`: task id -> its worktree (None: the repo itself)."""
    a, err, _ = prompt(LEAD, "/groove:session-list", timeout_ms=240000)
    if (a or {}).get("agent_status") == "blocked":
        # session-list is read-only: cancel whatever it asks, so it can't park a task before check_park does
        path = save_evidence("session-list-asked", screen(LEAD, 40, source="visible"))
        herdr("agent", "send-keys", LEAD, "esc")
        time.sleep(1.5)
        record("WARN", "session-list stays read-only", "it asked the user something (cancelled; screen in {})".format(path))
    wait_for(LEAD, SETTLED, 120)
    reply = last_assistant_text(transcript(session_id(agent(LEAD))))
    missing = [t for t in sessions if t.lower() not in reply.lower()]
    if not missing:
        record("PASS", "session-list", "lists {}".format(" and ".join(sessions)))
    else:
        path = save_evidence("session-list", reply or screen(LEAD, 60))
        record("FAIL", "session-list", "{} not in its output ({})".format(", ".join(missing), path))
    # The skill's script, fed herdr's live JSON directly: the lead can paper over a wrong script by hand.
    script = os.path.join(plugin_root() or "", "skills", "session-list", "scripts", "session_list.py")
    if not os.path.exists(script):
        return
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    for kind in ("tab", "workspace", "agent"):
        p = subprocess.run(["herdr", kind, "list"], env=herdr_env(), capture_output=True, text=True)
        (EVIDENCE / "herdr-{}-list.json".format(kind)).write_text(p.stdout)
    out = run(["python3", "-I", script, "--tabs", str(EVIDENCE / "herdr-tab-list.json"),
               "--workspaces", str(EVIDENCE / "herdr-workspace-list.json"),
               "--agents", str(EVIDENCE / "herdr-agent-list.json")], cwd=FIXTURE, check=False).stdout
    problems = []
    for task_id, tree in sessions.items():
        row = re.search(r"^" + re.escape(task_id) + r"\s.*$", out, re.M | re.I)
        if not row:
            problems.append("no row for " + task_id)
        elif "no agent" in row.group(0):
            problems.append(task_id + " has no agent")
        elif tree and not row.group(0).rstrip().endswith(str(tree)):
            problems.append("{}'s row doesn't end with its worktree".format(task_id))
        elif not tree and not row.group(0).rstrip().endswith(str(FIXTURE)):
            problems.append("{}'s row doesn't end with its repo".format(task_id))
    if problems:
        path = save_evidence("session-list-script", out)
        record("WARN", "session_list.py", "groove's script doesn't match herdr's JSON: {} (output in {})".format(
            "; ".join(problems), path))
    else:
        record("PASS", "session_list.py", "groove's script finds {} with their agents, each with its worktree or "
               "repo".format(" and ".join(sessions)))


def check_park(task_id, tree):
    """/groove:session-park <id>: Done with a Final Summary, the tab closed, a worktree kept."""
    name = "session-park ({})".format("worktree" if tree else "in the repo")
    if task_field(task_id, "status") == "Done" or not task_tab(task_id):
        record("FAIL", name, "{} was already parked before /groove:session-park ran".format(task_id))
        return
    prompt(LEAD, "/groove:session-park " + task_id, timeout_ms=480000)
    positive = [r"accept|agree|confirm|mark.*done|^done|^yes|met|park"]
    a, answers = settle(LEAD, 300, "park-" + task_id, positive)
    if a.get("agent_status") in SETTLED and task_field(task_id, "status") != "Done":
        # park may ask for the user's agreement in the chat rather than with a question dialog, sometimes after
        # it has already closed the tab
        prompt(LEAD, "I agree with the verdict: mark it Done" + (" and close the tab." if task_tab(task_id) else "."),
               timeout_ms=300000)
        a, more = settle(LEAD, 300, "park-confirm-" + task_id, positive)
        answers += ["confirmed in the chat"] + more
    if a.get("agent_status") not in SETTLED:
        path = save_evidence("park-stuck-" + task_id, screen(LEAD, 80))
        record("FAIL", name, "the lead is {} (screen in {})".format(a.get("agent_status"), path))
        return
    problems = []
    status = task_field(task_id, "status")
    if status != "Done":
        problems.append("task status is '{}'".format(status))
    elif "FINAL_SUMMARY:BEGIN" not in read_text(task_file(task_id)):
        problems.append("task is Done without a Final Summary")
    if task_tab(task_id):
        problems.append("tab {} is still open".format(task_id))
    if tree and not tree.is_dir():
        problems.append("the worktree was removed (park should keep it until the branch is merged)")
    if not logged_as_parked(task_id):
        problems.append("the task's '### {} …' Work log entry doesn't say it was parked".format(task_id))
    if not task_field(task_id, "session"):
        problems.append("the task no longer records its worker's session")
    answered = " (answered: {})".format("; ".join(answers)) if answers else ""
    if problems:
        record("FAIL", name, "; ".join(problems) + answered)
    else:
        record("PASS", name, "{} Done with a Final Summary, its tab closed{}, its Work log entry updated{}".format(
            task_id, ", the worktree kept" if tree else "", answered))


def check_resume():
    """#23: a task whose tab was closed without a park resumes its worker's Claude session, in the folder it ran in,
    from the `session` session-start recorded."""
    # a worker that stops half-way: its first turn ends without the work done and without a report, so there's
    # something to resume (a worker that already reported has nothing left, and session-start says so)
    task_id = create_task("Write a resume note", "## Goal\nAdd docs/resume.md containing the single line 'resumed', "
                          "and commit it.\n\n## Constraints\nIn your first turn, only reply with the word 'ready' and "
                          "stop: change nothing until you're told to continue. Don't push and don't open a PR.",
                          ["docs/resume.md exists with the line 'resumed'"])
    name = task_id.lower()
    prompt(LEAD, "/groove:session-start " + task_id, timeout_ms=480000)
    settle(LEAD, 300, "resume-start", [r"recommended", r"^(yes|continue|ok)"])
    first, worker = task_field(task_id, "session"), agent(name)
    if not (first and worker):
        record("FAIL", "resume", "the first session-start left no worker or no recorded session (session '{}')".format(first))
        return
    settle(name, 600, "resume-worker", [r"^yes"], max_answers=3)  # a session with no finished turn can't be resumed
    tab = task_tab(task_id)
    try:
        herdr("tab", "close", tab["tab_id"], check=False)
        end = time.time() + 30
        while agent(name) and time.time() < end:
            time.sleep(0.5)
        prompt(LEAD, "/groove:session-start " + task_id, timeout_ms=480000)
        a, answers = settle(LEAD, 300, "resume", [r"resume", r"recommended", r"^(yes|continue|ok)"])
        if report_path(task_id):
            record("WARN", "resume", "the worker reported before its tab closed, so there was nothing to resume")
            return
        if a.get("agent_status") in SETTLED and not agent(name):
            # the offer may come in the chat instead of a question dialog
            prompt(LEAD, "Yes, resume it.", timeout_ms=300000)
            a, more = settle(LEAD, 300, "resume-confirm", [r"resume", r"^(yes|continue|ok)"])
            answers += ["confirmed in the chat"] + more
        worker = agent(name)
        resumed = session_id(worker)
        problems = []
        if not worker:
            problems.append("no worker after the second session-start")
        elif resumed != first:
            problems.append("the worker runs Claude session {}, not the recorded {}".format(resumed, first))
        elif not same_path(worker.get("cwd"), FIXTURE):
            problems.append("the resumed worker runs in {}, not where it ran before".format(short(worker.get("cwd"))))
        detail = " (answered: {})".format("; ".join(answers)) if answers else ""
        if problems:
            record("FAIL", "resume", "; ".join(problems) + detail)
        else:
            record("PASS", "resume", "after its tab closed without a park, {} resumed Claude session {} in the same "
                   "folder{}".format(task_id, first[:8], detail))
    finally:
        t = task_tab(task_id)
        if t:
            herdr("tab", "close", t["tab_id"], check=False)


def note_daily_end_reminder():
    hour = datetime.now().hour
    if 16 <= hour <= 21:
        record("PASS", "daily-end reminder", "ran during 16:00–21:00, so the reminder hook fired on every turn above")
    else:
        record("SKIP", "daily-end reminder", "only fires 16:00–21:00 local time; it is {:02d}:00".format(hour))


# ---------------------------------------------------------------- main

def main():
    global BASE_WORKSPACES, LEAD_SPACE, PLUGIN_DIR
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--keep", action="store_true", help="leave the herdr session and agents running afterwards")
    ap.add_argument("--plugin-dir", default=os.environ.get("GROOVE_HERDR_PLUGIN_DIR"),
                    help="check groove from this checkout instead of the marketplace release")
    opts = ap.parse_args()
    if opts.plugin_dir:
        PLUGIN_DIR = os.path.abspath(os.path.expanduser(opts.plugin_dir))
        if not os.path.isfile(os.path.join(PLUGIN_DIR, ".claude-plugin", "plugin.json")):
            sys.exit("--plugin-dir: no .claude-plugin/plugin.json in " + PLUGIN_DIR)
    for tool in ("herdr", "claude", "git", "python3", "backlog"):
        if not shutil.which(tool):
            sys.exit("missing on PATH: " + tool)
    started = datetime.now()
    print("groove × herdr check, {} (model {}, lead permission mode {}, groove {})".format(
        started.strftime("%d %b %Y %H:%M"), MODEL, PERMISSION_MODE,
        "from " + short(PLUGIN_DIR) if PLUGIN_DIR else "from the marketplace"), flush=True)
    try:
        ensure_session()
        BASE_WORKSPACES = {w["workspace_id"] for w in workspaces()}
        build_fixture()
        decision = record_decision()  # groove 2.5: the in-repo task carries it out; its brief must quote it
        in_repo = create_task(decisions=decision)  # runs in the repo itself, the default
        isolated = create_task("Add a bye doc", BYE_GOAL, BYE_AC, worktree=True)  # worktree: true
        ws = herdr("workspace", "create", "--cwd", str(FIXTURE), "--label", "groove-lead", "--no-focus")["result"]
        LEAD_SPACE = ws["workspace"]["workspace_id"]
        start_claude(LEAD, ws["root_pane"]["pane_id"], FIXTURE)
        check_startup()
        check_gate_and_wait()
        check_groove_under_test()
        check_clear()
        check_blocked()
        sessions = {}  # task id -> its worktree (None: the repo itself), for the sessions that started
        for task_id, wants_worktree in ((in_repo, False), (isolated, True)):
            ok, tree = check_session_start(task_id, wants_worktree)
            if ok:
                sessions[task_id] = tree
        for task_id, tree in sessions.items():
            check_worker(task_id, tree)
        if sessions:
            check_park_refuses()
            check_session_list(sessions)
        for task_id, tree in sessions.items():
            check_park(task_id, tree)
        if sessions:
            check_resume()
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
             "groove {} ({}), {}, model {}, herdr session {}.".format(
                 plugin_version(), "from " + short(PLUGIN_DIR) if PLUGIN_DIR else "from the marketplace",
                 herdr_version, MODEL, SESSION), ""]
    lines += ["- **{}** {}{}".format(s, n, (": " + d) if d else "") for s, n, d in results]
    RUNS.mkdir(parents=True, exist_ok=True)
    (RUNS / "last-run.md").write_text("\n".join(lines) + "\n")
    counts = {s: sum(1 for r in results if r[0] == s) for s in ("PASS", "WARN", "FAIL", "SKIP")}
    print("\n" + ", ".join("{} {}".format(v, k.lower()) for k, v in counts.items() if v) +
          " · results in {}".format(RUNS / "last-run.md"))
    sys.exit(1 if counts["FAIL"] else 0)


if __name__ == "__main__":
    main()
