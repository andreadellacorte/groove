"""Run the plugin's hook files against fixture repos, the way Claude Code calls them."""
import json
import os
import py_compile
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

from helpers import GIT_ENV, HOOKS, INDEX, NO_IDENTITY, ROOT, SESSION_START, git, make_repo, run_hook, with_section

HOOK_FILES = sorted(p for p in HOOKS.iterdir() if p.suffix == ".py")
LAUNCHER = HOOKS / "py"
HOOKS_JSON = [HOOKS / "hooks.json", ROOT / "grooveherdr" / "hooks" / "hooks.json"]
WINDOWS = os.name == "nt"
# Python code with no quotes in it: Git Bash's sh, started from Windows, re-parses its command line and drops them.
ECHO = "import sys; print(sys.argv[1])"


def hook_commands():
    """(plugin root, command) for every hook command in groove's and grooveherdr's hooks.json."""
    for path in HOOKS_JSON:
        for entries in json.loads(path.read_text())["hooks"].values():
            for e in entries:
                for h in e["hooks"]:
                    yield path.parent.parent, h["command"]



class HooksJson(unittest.TestCase):
    def setUp(self):
        self.config = json.loads((HOOKS / "hooks.json").read_text())["hooks"]

    def test_every_command_points_at_a_file(self):
        for event, entries in self.config.items():
            for e in entries:
                for h in e["hooks"]:
                    with self.subTest(event=event, command=h["command"]):
                        for rel in re.findall(r'\$\{CLAUDE_PLUGIN_ROOT\}/([^"]+)"', h["command"]):
                            self.assertTrue((ROOT / rel).is_file(), rel)

    def test_session_start_runs_on_start_resume_clear_compact_and_fork(self):
        # resume and fork matter: a resumed session (herdr restores panes with claude --resume) would
        # otherwise keep the context of the groove version it started with
        self.assertEqual(self.config["SessionStart"][0]["matcher"], "startup|resume|clear|compact|fork")

    def test_every_hook_file_is_registered(self):
        commands = json.dumps(self.config)
        for f in HOOK_FILES:
            with self.subTest(hook=f.name):
                self.assertIn("hooks/" + f.name, commands)


class OutsideGrooveRepos(unittest.TestCase):
    def test_every_hook_is_silent_without_groove(self):
        repo = make_repo(index_md=None)
        payload = {"tool_input": {"command": 'git commit -m "x"'}, "transcript_path": transcript()}
        for f in HOOK_FILES:
            with self.subTest(hook=f.name):
                r = run_hook(f, payload, repo)
                self.assertEqual((r.returncode, r.stdout.strip()), (0, ""))
                self.assertFalse((repo / ".groove").exists(), "must not create .groove/")


class SessionCapture(unittest.TestCase):
    def test_drafts_when_there_is_activity(self):
        repo = make_repo()
        (repo / "new.md").write_text("x")
        run_hook(HOOKS / "session-capture.py", {}, repo)
        text = (repo / ".groove" / ".cache" / "pending-capture.md").read_text(encoding="utf-8")
        self.assertRegex(text, r"^# Pending capture — \d{4}-\d\d-\d\d \d\d:\d\d\n\n## Commits since midnight\n")
        self.assertIn("## Working changes\n?? new.md\n", text, "status --short, so new files show")
        self.assertIn(" init", text, "the fixture's commit is today's")

    def test_no_activity_clears_a_stale_draft(self):
        repo = make_repo(commit=False)
        (repo / ".groove" / ".gitignore").write_text(".cache/\n")  # as admin-install writes it
        git(repo, "add", "-A")
        env = dict(GIT_ENV, GIT_AUTHOR_DATE="2001-01-01T10:00:00", GIT_COMMITTER_DATE="2001-01-01T10:00:00")
        subprocess.run(["git", "-C", str(repo), "commit", "-qm", "old"], check=True, env=dict(os.environ, **env))
        (repo / ".groove" / ".cache").mkdir()
        (repo / ".groove" / ".cache" / "pending-capture.md").write_text("stale")
        r = run_hook(HOOKS / "session-capture.py", {}, repo)
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        self.assertFalse((repo / ".groove" / ".cache" / "pending-capture.md").exists())

    def test_outside_git_does_nothing(self):
        d = Path(tempfile.mkdtemp())
        (d / ".groove").mkdir()
        (d / ".groove" / "index.md").write_text(INDEX)
        (d / "x.md").write_text("x")
        self.assertEqual(run_hook(HOOKS / "session-capture.py", {}, d, extra_env={"GIT_CEILING_DIRECTORIES": str(d.parent)}).returncode, 0)
        self.assertFalse((d / ".groove" / ".cache").exists())


def prompt(text, at="2026-12-19T19:26:00.000Z", **extra):
    return dict({"type": "user", "timestamp": at, "message": {"role": "user", "content": text}}, **extra)


def jsonl(entries):
    p = Path(tempfile.mkdtemp(prefix="groove-tx-")) / "sess-1.jsonl"
    p.write_text("\n".join(json.dumps(e) for e in entries) + "\n", encoding="utf-8")
    return str(p)


class PreCompact(unittest.TestCase):
    """#164: before a compaction, the session's prompts are saved verbatim and the summary is told what to keep."""
    HOOK = HOOKS / "pre-compact.py"
    WORDS = "We decided: the review stays on Fridays — «keep it»\nsecond line ✓"

    def setUp(self):
        self.repo = make_repo()
        (self.repo / ".groove" / ".gitignore").write_text(".cache/\n")  # as admin-install writes it
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "ignore the cache")
        self.tx = jsonl([
            prompt(self.WORDS),
            {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t1", "name": "Bash",
                                                           "input": {"command": "ls"}}]}},
            prompt([{"type": "tool_result", "tool_use_id": "t1", "content": "TOOL-OUTPUT"}]),
            {"type": "system", "subtype": "compact_boundary"},
            prompt("SUMMARY-TEXT", isCompactSummary=True),
            prompt("META-TEXT", isMeta=True),
            prompt("<command-message>decision</command-message>\n<command-name>/groove:decision</command-name>\n"
                   "<command-args>record the Friday review</command-args>", at="2026-12-19T19:30:00.000Z"),
            prompt("<local-command-stdout>Session renamed</local-command-stdout>"),
            prompt([{"type": "text", "text": '<cross-session-message from="peer">lock free</cross-session-message>'},
                    {"type": "text", "text": "<system-reminder>REMINDER</system-reminder>"}], at="2026-12-19T19:31:00.000Z"),
        ])
        self.payload = {"session_id": "sess-1", "transcript_path": self.tx, "trigger": "auto",
                        "hook_event_name": "PreCompact", "custom_instructions": None}
        self.saved = self.repo / ".groove" / ".cache" / "compacted" / "sess-1.md"

    def run_it(self, payload=None, where=None, env=None):
        r = run_hook(self.HOOK, self.payload if payload is None else payload, where or self.repo, extra_env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_saves_the_prompts_verbatim(self):
        self.run_it()
        text = self.saved.read_text(encoding="utf-8")
        self.assertIn(self.WORDS, text, "the user's words, as they are")
        self.assertIn("/groove:decision record the Friday review", text, "a slash command as its name and arguments")
        self.assertIn("· from another session (not the user's words)", text)
        self.assertLess(text.index(self.WORDS), text.index("---- compacted here ----"))
        self.assertLess(text.index("---- compacted here ----"), text.index("/groove:decision record"))
        for left_out in ("TOOL-OUTPUT", "SUMMARY-TEXT", "META-TEXT", "Session renamed", "REMINDER"):
            self.assertNotIn(left_out, text)
        git(self.repo, "check-ignore", "-q", self.saved.relative_to(self.repo).as_posix())  # fails unless git-ignored

    def test_the_newest_prompts_are_kept_when_there_are_too_many(self):
        tx = jsonl([prompt("prompt {:03d} ".format(i) + "x" * 9000) for i in range(40)])
        self.run_it(dict(self.payload, transcript_path=tx))
        text = self.saved.read_text(encoding="utf-8")
        self.assertIn("prompt 039", text)
        self.assertNotIn("prompt 000", text)
        self.assertRegex(text, r"\d+ earlier prompts left out here")
        self.assertIn("characters left out here", text, "a long prompt keeps its start and its end")
        self.assertLess(len(text), 220000)

    def test_tells_the_summary_what_to_keep(self):
        folder = self.repo / ".groove" / "tasks" / "tasks"
        folder.mkdir(parents=True)
        (folder / "gt-0007 - x.md").write_text("---\nid: GT-0007\ntitle: 'Ship the thing'\nstatus: In Progress\n---\n")
        (folder / "gt-0008 - y.md").write_text("---\nid: GT-0008\ntitle: 'Not started'\nstatus: To Do\n---\n")
        memory = self.repo / ".groove" / "memory"
        (memory / "daily").mkdir(parents=True)
        (memory / "decisions.md").write_text("# Decisions\n\n## D-0001 — a\n- date: 2026-12-01 10:00 · by: the user · "
                                             "status: active\n\n> a\n\n## D-0002 — b\n- date: 2026-12-02 10:00 · by: "
                                             "the user · status: active\n\n> b\n")
        (memory / "daily" / (date.today().isoformat() + ".md")).write_text("## Work log\n\n### Release prep\n- x\n")
        out = self.run_it()
        self.assertFalse(out.lstrip().startswith("{"), "plain text: Claude Code reads a PreCompact hook's stdout as "
                                                       "instructions for the summary")
        for expected in ("`.groove/.cache/compacted/sess-1.md`", 'GT-0007 "Ship the thing"', "D-0001 to D-0002",
                         "verbatim", 'titled "Not yet recorded in groove"', "Release prep"):
            self.assertIn(expected, out)
        self.assertNotIn("GT-0008", out, "only tasks in flight")
        self.assertLess(len(out), 3000, "well under Claude Code's 10,000 characters")

    def test_stages_the_capture_and_commits_nothing(self):
        (self.repo / "new.md").write_text("x")
        head = git(self.repo, "rev-parse", "HEAD")
        self.run_it()
        self.assertTrue((self.repo / ".groove" / ".cache" / "pending-capture.md").exists())
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), head)
        self.assertIn("?? new.md", git(self.repo, "status", "--short"), "nothing staged or committed")

    def test_no_transcript_still_tells_the_summary(self):
        out = self.run_it({"trigger": "manual"})
        self.assertIn("Not yet recorded in groove", out)
        self.assertNotIn(".groove/.cache/compacted", out)
        self.assertFalse(self.saved.parent.exists())

    def test_after_the_compaction_session_start_names_the_saved_prompts(self):
        self.run_it()
        after = json.loads(run_hook(SESSION_START, {"session_id": "sess-1", "source": "compact"}, self.repo).stdout)
        note = after["hookSpecificOutput"]["additionalContext"].split("## After compaction", 1)
        self.assertEqual(len(note), 2, "the note is there")
        self.assertIn("`.groove/.cache/compacted/sess-1.md`", note[1])
        self.assertLess(len("## After compaction" + note[1]), 500)
        for payload in ({"session_id": "sess-1", "source": "startup"}, {"session_id": "other", "source": "compact"}):
            with self.subTest(payload=payload):
                self.assertNotIn("## After compaction", run_hook(SESSION_START, payload, self.repo).stdout)

    def off_record(self, *args, env=None):
        e = {k: v for k, v in os.environ.items() if k != "CLAUDE_CODE_SESSION_ID"}  # not the session running tests
        e.update(CLAUDE_PROJECT_DIR=str(self.repo), CLAUDE_PLUGIN_ROOT=str(ROOT), **(env or {}))
        return subprocess.run([sys.executable, str(ROOT / "lib" / "groove.py"), "off-record"] + list(args),
                              capture_output=True, text=True, env=e, cwd=str(self.repo))

    def test_a_session_off_the_record_keeps_no_words(self):
        """#166: some sessions are promised that nothing they hear is written down."""
        self.run_it()
        self.assertTrue(self.saved.exists())
        r = self.off_record(env={"CLAUDE_CODE_SESSION_ID": "sess-1"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("off the record", r.stdout)
        marker = self.saved.with_suffix(".off-record")
        self.assertTrue(marker.exists(), "the marker readers of compacted/ skip it by")
        self.assertFalse(self.saved.exists(), "what was saved for it is gone")
        out = self.run_it()
        self.assertFalse(self.saved.exists(), "nothing saved at the next compaction")
        self.assertIn("Not yet recorded in groove", out, "its summary is still told what to keep")
        self.assertNotIn(".groove/.cache/compacted", out)
        self.assertNotIn("## After compaction",
                          run_hook(SESSION_START, {"session_id": "sess-1", "source": "compact"}, self.repo).stdout)
        self.assertEqual(self.off_record("--undo", "--session", "sess-1").returncode, 0)
        self.assertFalse(marker.exists())
        self.run_it()
        self.assertTrue(self.saved.exists(), "on the record again")
        self.assertIn("no session id", self.off_record().stderr, "outside a session, it needs --session")

    def test_the_env_puts_a_session_off_the_record(self):
        env = {"GROOVE_OFF_RECORD": "1"}
        run_hook(SESSION_START, {"session_id": "sess-2", "source": "startup"}, self.repo, extra_env=env)
        self.assertTrue((self.saved.parent / "sess-2.off-record").exists(), "marked from its start")
        self.run_it(env=env)
        self.assertFalse(self.saved.exists())
        self.assertTrue(self.saved.with_suffix(".off-record").exists())

    def test_saved_prompts_are_kept_seven_days(self):
        folder = self.saved.parent
        folder.mkdir(parents=True)
        old, recent, marker = folder / "old.md", folder / "recent.md", folder / "old.off-record"
        for f in (old, recent, marker):
            f.write_text("x")
        eight_days = time.time() - 8 * 86400
        for f in (old, marker):
            os.utime(f, (eight_days, eight_days))
        run_hook(SESSION_START, {"session_id": "x", "source": "startup"}, self.repo)
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["old.off-record", "recent.md"],
                         "old prompts go; a marker stays, however old")
        os.utime(recent, (eight_days, eight_days))
        self.run_it()
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["old.off-record", "sess-1.md"])

    def test_registered_for_every_trigger(self):
        entries = json.loads((HOOKS / "hooks.json").read_text())["hooks"]["PreCompact"]
        self.assertEqual([e.get("matcher") for e in entries], [None], "manual, auto and idle compaction alike")


class DailyEndReminder(unittest.TestCase):
    def test_reminds_only_in_work_hours(self):
        repo = make_repo()
        out = run_hook(HOOKS / "daily-end-reminder.py", {}, repo).stdout
        expected = "groove: end of work hours — consider running /groove:daily-end\n" \
            if 16 <= datetime.now().hour <= 21 else ""
        self.assertEqual(out, expected)


class Launcher(unittest.TestCase):
    """hooks/py, which every hook command goes through: it finds a real Python 3.9 or later (#66)."""

    def launch(self, *args, path=None, env=None):
        e = dict(os.environ, **(env or {}))
        if path is not None:
            e["PATH"] = path
        if "GROOVE_PYTHON" not in (env or {}):
            e.pop("GROOVE_PYTHON", None)
        return subprocess.run([shutil.which("sh") or "sh", str(LAUNCHER), *args], capture_output=True, text=True,
                              env=e)

    def shims(self, **scripts):
        """A folder of executable sh scripts named after the keys, for PATH."""
        d = Path(tempfile.mkdtemp(prefix="groove-shims-"))  # Git Bash runs them on Windows too
        for name, body in scripts.items():
            (d / name).write_text("#!/bin/sh\n" + body + "\n")
            (d / name).chmod(0o755)
        return str(d)

    def test_grooveherdr_ships_the_same_launcher(self):
        self.assertEqual((ROOT / "grooveherdr" / "hooks" / "py").read_bytes(), LAUNCHER.read_bytes())

    def test_every_hook_command_goes_through_it(self):
        for root, command in hook_commands():
            with self.subTest(command=command):
                self.assertRegex(command, r'^sh "\$\{CLAUDE_PLUGIN_ROOT\}/hooks/py" "\$\{CLAUDE_PLUGIN_ROOT\}/hooks/[\w-]+\.py"$')
                self.assertTrue((root / "hooks" / "py").is_file())

    def test_runs_a_script_with_its_arguments_in_utf8_mode(self):
        r = self.launch("-c", "import sys; print(sys.argv[1:], sys.flags.utf8_mode)", "a b", "c",
                        env={"PYTHONUTF8": ""})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "['a b', 'c'] 1")

    def test_keeps_a_pythonutf8_already_set(self):
        r = self.launch("-c", "import sys; print(sys.flags.utf8_mode)", env={"PYTHONUTF8": "0"})
        self.assertEqual(r.stdout.strip(), "0")

    def test_skips_the_store_placeholder_and_falls_back(self):
        real = sys.executable.replace("\\", "/")
        placeholder = 'echo "Python was not found; run without arguments to install from the Microsoft Store" >&2; exit 9009'
        d = self.shims(python3=placeholder, python='exec "{}" "$@"'.format(real))
        r = self.launch("-c", ECHO, "real", path=d)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "real"), r.stderr)
        d = self.shims(python3=placeholder, python=placeholder,
                       py='[ "$1" = -3 ] || exit 2; shift; exec "{}" "$@"'.format(real))
        r = self.launch("-c", ECHO, "py -3", path=d)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "py -3"), r.stderr)

    def test_skips_a_python_older_than_3_9(self):
        old = 'case "$*" in *version_info*) exit 1;; esac; echo old'
        d = self.shims(python3=old, python='exec "{}" "$@"'.format(sys.executable.replace("\\", "/")))
        self.assertEqual(self.launch("-c", ECHO, "new", path=d).stdout.strip(), "new")

    def test_groove_python_comes_first(self):
        d = self.shims(python3='exec "{}" "$@"'.format(sys.executable.replace("\\", "/")),
                       mypy='[ "$1" = --flag ] || exit 2; shift; exec "{}" "$@"'.format(sys.executable.replace("\\", "/")))
        r = self.launch("-c", ECHO, "chosen", path=d, env={"GROOVE_PYTHON": "mypy --flag"})
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "chosen"), r.stderr)

    def test_groove_python_runs_with_no_version_check(self):
        """#91: the one you chose isn't asked its version first: one Python fewer for every hook."""
        real = sys.executable.replace("\\", "/")
        d = self.shims(counted='echo x >> "$(dirname "$0")/runs"; exec "{}" "$@"'.format(real))
        r = self.launch("-c", ECHO, "once", path=d + os.pathsep + os.environ["PATH"], env={"GROOVE_PYTHON": "counted"})
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "once"), r.stderr)
        self.assertEqual((Path(d) / "runs").read_text().split(), ["x"])

    def test_the_python3_shim_hands_over_without_finding_itself(self):
        """hooks/bin/python3, first on the Bash tool's PATH on Windows (#91): it takes its own folder off PATH, so
        hooks/py finds the next python3 or python, never the shim again."""
        shim_dir = str(HOOKS / "bin")
        path = os.pathsep.join([shim_dir, os.path.dirname(shutil.which("sh")), os.path.dirname(sys.executable)]
                               + os.environ["PATH"].split(os.pathsep))
        e = dict(os.environ, PATH=path)
        e.pop("GROOVE_PYTHON", None)
        r = subprocess.run([shutil.which("sh"), str(HOOKS / "bin" / "python3"), "-c", ECHO, "through the shim"],
                           capture_output=True, text=True, encoding="utf-8", env=e, timeout=30)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "through the shim"), r.stderr)

    def test_no_python_says_so_and_exits_1(self):
        r = self.launch("-c", "print(1)", path=self.shims())
        self.assertEqual(r.returncode, 1)
        self.assertIn("no Python 3.9 or later found", r.stderr)


class HookCommands(unittest.TestCase):
    """Each command in hooks.json, run the way Claude Code runs it: through `sh -c` on Linux and macOS and Git Bash on
    Windows, with ${CLAUDE_PLUGIN_ROOT} replaced by the plugin's path (forward slashes on Windows)."""

    def run_command(self, root, command, repo, payload):
        plugin = str(root).replace("\\", "/")
        shell = [shutil.which("bash") or "bash", "-c"] if WINDOWS else ["sh", "-c"]
        env = dict(os.environ, CLAUDE_PROJECT_DIR=str(repo), CLAUDE_PLUGIN_ROOT=plugin,
                   HERDR_PLUGIN_STATE_DIR=tempfile.mkdtemp(), HERDR_PLUGIN_CONFIG_DIR=tempfile.mkdtemp())
        # nothing from this machine's grooveherdr: its pending items made coordination.py speak up
        return subprocess.run(shell + [command.replace("${CLAUDE_PLUGIN_ROOT}", plugin)], input=json.dumps(payload),
                              capture_output=True, text=True, encoding="utf-8", env=env, cwd=str(repo), timeout=60)

    def test_silent_outside_groove_repos(self):
        repo = make_repo(index_md=None)
        for root, command in hook_commands():
            with self.subTest(command=command):
                r = self.run_command(root, command, repo, {"transcript_path": transcript()})
                self.assertEqual((r.returncode, r.stdout.strip(), r.stderr.strip()), (0, "", ""))

    def test_run_in_a_groove_repo(self):
        repo = make_repo()
        (repo / "new.md").write_text("x")
        (repo / ".groove" / "IDENTITY.md").write_text("Café ✓ — ok\n", encoding="utf-8")
        for root, command in hook_commands():
            with self.subTest(command=command):
                r = self.run_command(root, command, repo, {"transcript_path": transcript(tool_calls=1)})
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertNotIn("Traceback", r.stderr)
                if command.endswith('session-start.py"'):
                    text = json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]
                    self.assertIn("/groove:daily-start", text)
                    self.assertIn("Café ✓ — ok", text, "UTF-8 survives the console")
        self.assertTrue((repo / ".groove" / ".cache" / "pending-capture.md").exists(), "session-capture ran")


def transcript(started_ago_s=3600, tool_calls=6, writes=(), commands=(), reads=()):
    """A session transcript as Claude Code writes it (compact JSON lines): `writes` are files an Edit named, `reads`
    files a Read named, `commands` (command, output) pairs run with Bash."""
    p = Path(tempfile.mkdtemp(prefix="groove-tx-")) / "t.jsonl"
    ts = datetime.fromtimestamp(time.time() - started_ago_s, timezone.utc).isoformat().replace("+00:00", "Z")
    dump = lambda o: json.dumps(o, separators=(",", ":"))  # noqa: E731
    lines = ['{"type":"mode","mode":"normal"}', json.dumps({"type": "user", "timestamp": ts})]
    lines += ['{"type":"assistant","message":{"content":[{"type":"tool_use","name":"Bash"}]}}'] * tool_calls
    for path in writes:
        lines.append(dump({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": "w" + str(len(lines)), "name": "Edit", "input": {"file_path": str(path)}}]}}))
    for path in reads:
        lines.append(dump({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": "r" + str(len(lines)), "name": "Read", "input": {"file_path": str(path)}}]}}))
    for command, output in commands:
        tid = "b" + str(len(lines))
        lines.append(dump({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": tid, "name": "Bash", "input": {"command": command}}]}}))
        lines.append(dump({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": tid, "content": [{"type": "text", "text": output}]}]}}))
    p.write_text("\n".join(lines) + "\n")
    return str(p)


class WorklogGate(unittest.TestCase):
    def setUp(self):
        self.repo = make_repo(with_section(INDEX, "worklog:\n  gate: on"))
        (self.repo / ".groove" / "memory" / "daily").mkdir(parents=True)
        self.log = self.repo / ".groove" / "memory" / "daily" / "{}.md".format(date.today().isoformat())
        self.tx = transcript()

    def set_gate(self, mode, extra=""):
        index = with_section(INDEX, "worklog:\n  gate: {}".format(mode))
        if extra:
            index = with_section(index, extra)
        (self.repo / ".groove" / "index.md").write_text(index)
        self.commit_all()

    def gate(self, payload, env=GIT_ENV):
        out = run_hook(HOOKS / "worklog-gate.py", payload, self.repo, extra_env=env).stdout.strip()
        return json.loads(out)["reason"] if out else None

    def commit_all(self):
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "work")

    def test_off_by_default(self):
        (self.repo / ".groove" / "index.md").write_text(INDEX)
        self.commit_all()
        self.assertIsNone(self.gate({"transcript_path": self.tx}))

    def test_long_session_without_a_log_is_sent_back(self):
        reason = self.gate({"transcript_path": self.tx})
        self.assertIn("no daily log", reason)
        self.assertIn("`### <thread>` entry", reason, "the close-out asks for the heading the status line counts")

    def test_a_session_can_turn_it_off_or_on(self):
        off = run_hook(HOOKS / "worklog-gate.py", {"transcript_path": self.tx}, self.repo,
                       extra_env={"GROOVE_WORKLOG_GATE": "off"})
        self.assertEqual(off.stdout.strip(), "", "GROOVE_WORKLOG_GATE=off wins over the config")
        self.set_gate("off")
        on = run_hook(HOOKS / "worklog-gate.py", {"transcript_path": self.tx}, self.repo,
                      extra_env={"GROOVE_WORKLOG_GATE": "on"})
        self.assertIn("no daily log", on.stdout)

    def test_loop_guard(self):
        self.assertIsNone(self.gate({"stop_hook_active": True, "transcript_path": self.tx}))

    def test_uncommitted_log_is_listed_file_by_file(self):
        self.log.write_text("## Work log\n")
        self.assertIn(".groove/memory/daily/", self.gate({"transcript_path": transcript(writes=[self.log])}))

    def test_only_this_sessions_files_count(self):
        """Other sessions share the checkout: their uncommitted files aren't this session's to commit (#5)."""
        self.log.write_text("## Work log\n")
        self.commit_all()
        theirs = self.repo / ".groove" / "memory" / "learned" / "theirs.md"
        theirs.parent.mkdir(parents=True)
        theirs.write_text("another session's\n")
        self.assertIsNone(self.gate({"transcript_path": self.tx}))
        self.assertIsNone(self.gate({"transcript_path": transcript(reads=[theirs])}), "reading it isn't changing it")
        mine = self.repo / ".groove" / "memory" / "learned" / "mine.md"
        mine.write_text("this session's\n")
        reason = self.gate({"transcript_path": transcript(writes=[mine])})
        self.assertIn("1 uncommitted path(s) this session changed: .groove/memory/learned/mine.md", reason)
        self.assertNotIn("theirs.md", reason)
        self.assertIsNone(self.gate({}), "no transcript: nothing to tie a file to this session")

    def test_task_files_count_by_id_and_names_with_spaces_are_kept(self):
        """Every task file has spaces in its name: git used to quote them, and the gate dropped them."""
        self.log.write_text("## Work log\n")
        self.commit_all()
        tasks = self.repo / ".groove" / "tasks" / "tasks"
        tasks.mkdir(parents=True)
        (tasks / "grv-0007 - Fix the export.md").write_text("---\nid: GRV-0007\n---\n")
        (tasks / "grv-0071 - Something else.md").write_text("---\nid: GRV-0071\n---\n")
        reason = self.gate({"transcript_path": transcript(commands=[
            ("python3 scripts/task.py update GRV-0007 --status 'In Progress'", "GRV-0007")])})
        self.assertIn(".groove/tasks/tasks/grv-0007 - Fix the export.md", reason)
        self.assertNotIn("grv-0071", reason, "GRV-0007 isn't GRV-0071")
        (tasks / "grv-0008 - New one.md").write_text("---\nid: GRV-0008\n---\n")
        reason = self.gate({"transcript_path": transcript(commands=[
            ("python3 \"$CLAUDE_PLUGIN_ROOT/scripts/task.py\" create \"New one\"", "GRV-0008")])})
        self.assertIn("grv-0008 - New one.md", reason, "the ID task.py create printed")
        self.assertNotIn("grv-0007", reason)

    def test_decisions_and_renames(self):
        self.log.write_text("## Work log\n")
        (self.repo / ".groove" / "memory" / "old.md").write_text("x\n")
        self.commit_all()
        git(self.repo, "mv", ".groove/memory/old.md", ".groove/memory/new.md")
        (self.repo / ".groove" / "memory" / "decisions.md").write_text("# Decisions\n")
        reason = self.gate({"transcript_path": transcript(commands=[
            ("python3 scripts/decisions.py add --title T --said 'words'", "D-0001"),
            ("git mv .groove/memory/old.md .groove/memory/new.md", "")])})
        self.assertIn(".groove/memory/decisions.md", reason)
        self.assertIn(".groove/memory/new.md", reason, "a rename's old path is read as its own field, not a new entry")
        self.assertNotIn("old.md,", reason)

    def test_logged_and_committed_passes(self):
        self.log.write_text("## Work log\n")
        self.commit_all()
        self.assertIsNone(self.gate({"transcript_path": self.tx}))

    def test_code_files_only_count_in_strict_mode(self):
        self.log.write_text("## Work log\n")
        self.commit_all()
        (self.repo / "src.py").write_text("x")
        tx = transcript(writes=[self.repo / "src.py"])
        self.assertIsNone(self.gate({"transcript_path": tx}))
        self.set_gate("strict")
        (self.repo / "src.py").write_text("y")
        (self.repo / "other.py").write_text("another session's")
        reason = self.gate({"transcript_path": tx})
        self.assertIn("src.py", reason)
        self.assertNotIn("other.py", reason, "strict counts this session's files too, not everyone's")

    def test_log_older_than_the_session_is_sent_back(self):
        self.log.write_text("## Work log\n")
        self.commit_all()
        old = time.time() - 7200
        os.utime(self.log, (old, old))
        self.assertIn("no entry from this session", self.gate({"transcript_path": self.tx}))

    def test_gitignore_decides_what_counts(self):
        (self.repo / ".groove" / ".gitignore").write_text("memory/\n.cache/\n")
        self.commit_all()
        self.log.write_text("## Work log\n")
        self.assertIsNone(self.gate({"transcript_path": self.tx}), "an ignored log is logged, not uncommitted")
        (self.repo / ".groove" / ".cache").mkdir()
        (self.repo / ".groove" / ".cache" / "pending-capture.md").write_text("x")
        self.assertIsNone(self.gate({"transcript_path": self.tx}))

    def test_no_commit_step_when_logs_are_ignored(self):
        (self.repo / ".groove" / ".gitignore").write_text("memory/\n")
        self.commit_all()
        self.assertNotIn("commit locally", self.gate({"transcript_path": self.tx}))
        (self.repo / ".groove" / ".gitignore").write_text("")
        self.commit_all()
        self.assertIn("commit locally", self.gate({"transcript_path": self.tx}))

    def test_no_git_identity_means_no_commit_asked(self):
        """A repo that can't commit (no identity) isn't sent back for uncommitted files: the session couldn't fix it."""
        self.log.write_text("## Work log\n")
        tx = transcript(writes=[self.log])
        self.assertIn("uncommitted", self.gate({"transcript_path": tx}))
        self.assertIsNone(self.gate({"transcript_path": tx}, env=NO_IDENTITY))
        os.utime(self.log, (time.time() - 7200,) * 2)
        reason = self.gate({"transcript_path": tx}, env=NO_IDENTITY)
        self.assertIn("no entry from this session", reason, "the log still counts")
        self.assertNotIn("commit locally", reason)
        self.assertIn("no git identity", reason)
        self.set_gate("strict")
        (self.repo / "src.py").write_text("x")
        wrote = {"transcript_path": transcript(tool_calls=0, writes=[self.repo / "src.py"])}
        self.assertIsNone(self.gate(wrote, env=NO_IDENTITY), "strict too")
        git(self.repo, "config", "user.email", "me@example.com")
        self.assertIn("src.py", self.gate(wrote, env=NO_IDENTITY), "an identity in the repo's own config counts")

    def test_only_the_current_turn_counts(self):
        """A session that has run for days is past MIN_TOOL_CALLS over its whole transcript; its first turn after
        midnight was sent back for "no daily log" however little it did (#98)."""
        dump = lambda o: json.dumps(o, separators=(",", ":"))  # noqa: E731
        call = dump({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "x", "name": "Bash"}]}})
        result = dump({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "x",
                                                                "content": "ok"}]}})
        prompt = lambda text: dump({"type": "user", "message": {"role": "user", "content": text}})  # noqa: E731
        meta = dump({"type": "user", "isMeta": True, "message": {"content": "<local-command-stdout>"}})
        old = transcript(tool_calls=0)

        def session(*turn):
            p = Path(tempfile.mkdtemp(prefix="groove-tx-")) / "t.jsonl"
            p.write_text(Path(old).read_text() + "\n".join([prompt("yesterday's work")] + [call, result] * 40 +
                                                              list(turn)) + "\n")
            return {"transcript_path": str(p)}

        self.assertIsNone(self.gate(session(prompt("refresh the heartbeat"), call, result, call, result)),
                          "a two-call turn after midnight passes")
        self.assertIn("no daily log", self.gate(session(prompt("do the night run"), *[call, result] * 5)),
                      "a turn that does real work still needs today's log")
        self.assertIn("no daily log", self.gate(session(meta, *[call, result] * 3)),
                      "what Claude Code adds itself isn't a new turn: the earlier calls still count")
        typed = dump({"type": "user", "message": {"content": [{"type": "text", "text": "a pasted prompt"}]}})
        self.assertIsNone(self.gate(session(typed, call, result)), "a prompt given as a text block starts a turn too")

    def test_the_commit_step_names_the_convention(self):
        self.set_gate("on", 'commits:\n  template: "{subject} (NOTES-1)"')
        self.assertIn("(3) commit locally in logical chunks, each message as `{subject} (NOTES-1)`",
                      self.gate({"transcript_path": self.tx}))

    def test_short_or_unknown_sessions_pass(self):
        self.assertIsNone(self.gate({}))
        self.assertIsNone(self.gate({"transcript_path": transcript(tool_calls=2)}))

    def test_graph_step_when_graph_is_on(self):
        self.set_gate("on", "graph:\n  path: graph/")
        self.assertIn("/groove:graph-node", self.gate({"transcript_path": self.tx}))


class Syntax(unittest.TestCase):
    def test_hook_files_parse(self):
        for f in HOOK_FILES + sorted((ROOT / "migrations" / "scripts").glob("*.py")):
            with self.subTest(file=f.name):
                py_compile.compile(str(f), cfile=os.path.join(tempfile.mkdtemp(), "x.pyc"), doraise=True)

    def test_launcher_is_posix_sh(self):
        self.assertEqual(subprocess.run(["sh", "-n", str(LAUNCHER)]).returncode, 0)
        if shutil.which("shellcheck"):
            r = subprocess.run(["shellcheck", "-s", "sh", "-S", "warning", str(LAUNCHER)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout)
        if shutil.which("dash") and not WINDOWS:  # MSYS dash re-parses a Windows command line's quotes
            r = subprocess.run(["dash", str(LAUNCHER), "-c", "print('dash')"], capture_output=True, text=True)
            self.assertEqual(r.stdout.strip(), "dash", r.stderr)

    def test_no_bash_hooks(self):
        self.assertEqual(sorted(p.name for p in HOOKS.iterdir() if p.suffix == ".sh"), [], "hooks need Python only")



class WorkerWorktree(unittest.TestCase):
    """#22: a herdr worker in a task's worktree gets a worker note instead of groove, and no gate."""

    def setUp(self):
        self.hub = make_repo(with_section(INDEX, "worklog:\n  gate: on"))
        self.wt = self.hub.parent / (self.hub.name + "-GT-0001-x")
        git(self.hub, "worktree", "add", "-q", "-b", "GT-0001-x", str(self.wt))
        folder = self.hub / ".groove" / "tasks" / "tasks"
        folder.mkdir(parents=True)
        (folder / "gt-0001 - x.md").write_text(
            "---\nid: GT-0001\ntitle: 'x'\nstatus: In Progress\nworktree: {}\n---\n".format(self.wt))
        self.tx = transcript()

    def test_the_worker_gets_a_note_not_groove(self):
        out = run_hook(SESSION_START, {}, self.wt).stdout
        text = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("worker for GT-0001", text)
        self.assertIn("{}/.groove/handoffs/GT-0001.brief.md".format(os.path.realpath(str(self.hub))), text)
        self.assertNotIn("/groove:daily-start", text)

    def test_no_gate_and_no_capture_in_the_worker(self):
        self.assertEqual(run_hook(HOOKS / "worklog-gate.py", {"transcript_path": self.tx}, self.wt).stdout.strip(), "")
        run_hook(HOOKS / "session-capture.py", {}, self.wt)
        (self.wt / "x.txt").write_text("x")
        run_hook(HOOKS / "session-capture.py", {}, self.wt)
        self.assertFalse((self.wt / ".groove" / ".cache" / "pending-capture.md").exists())

    def test_before_a_compaction_the_worker_keeps_its_task_and_writes_nothing(self):
        tx = jsonl([prompt("do the thing")])
        r = run_hook(HOOKS / "pre-compact.py", {"session_id": "w1", "transcript_path": tx, "trigger": "auto"}, self.wt)
        self.assertIn("worker for task GT-0001", r.stdout)
        self.assertIn("GT-0001.brief.md", r.stdout)
        self.assertFalse((self.wt / ".groove" / ".cache").exists())
        self.assertFalse((self.hub / ".groove" / ".cache" / "compacted").exists())

    def test_the_hub_and_other_worktrees_keep_groove(self):
        self.assertIn("/groove:daily-start", run_hook(SESSION_START, {}, self.hub).stdout)
        other = self.hub.parent / (self.hub.name + "-scratch")
        git(self.hub, "worktree", "add", "-q", "-b", "scratch", str(other))
        self.assertNotIn("worker for", run_hook(SESSION_START, {}, other).stdout, "not a task's worktree")

    def test_the_env_marks_a_worker_directly(self):
        out = run_hook(SESSION_START, {}, self.hub, extra_env={"GROOVE_WORKER": "GT-0009", "GROOVE_HUB": "/h"}).stdout
        self.assertIn("worker for GT-0009", out)


class WorkerInCodeRepo(unittest.TestCase):
    """A task's worker in a code repo with no .groove/ (GM-0004 in the monorepo) gets the worker note, naming its
    coordinator: from $GROOVE_WORKER, or by its session id matching the task's `session:` in a known groovespace."""

    def setUp(self):
        self.state = Path(tempfile.mkdtemp(prefix="groove-state-")) / "groove"
        self.env = {"GROOVE_STATE_DIR": str(self.state)}
        self.hub = make_repo(with_section(INDEX, "roles:\n  coordinator: gs-lead"))
        self.code = make_repo(None)
        folder = self.hub / ".groove" / "tasks" / "tasks"
        folder.mkdir(parents=True)
        (folder / "gt-0004 - x.md").write_text("---\nid: GT-0004\ntitle: 'x'\nstatus: In Progress\nrepo: {}\n"
                                               "worktree: ''\nsession: sess-4\n---\n".format(self.code))

    def note(self, stdin, env=None):
        out = run_hook(SESSION_START, stdin, self.code, extra_env=dict(self.env, **(env or {}))).stdout
        return json.loads(out)["hookSpecificOutput"]["additionalContext"] if out.strip() else ""

    def test_the_hub_is_remembered_and_the_adopted_session_gets_its_note(self):
        self.assertEqual(self.note({"session_id": "sess-4"}), "", "no known groovespace yet")
        run_hook(SESSION_START, {}, self.hub, extra_env=self.env)
        self.assertIn(os.path.realpath(str(self.hub)), json.loads((self.state / "hubs.json").read_text())["hubs"])
        text = self.note({"session_id": "sess-4"})
        self.assertIn("worker for GT-0004", text)
        self.assertIn("Your coordinator is the session `gs-lead`", text)
        self.assertIn("SendMessage", text)
        self.assertIn("{}/.groove/handoffs/GT-0004.brief.md".format(os.path.realpath(str(self.hub))), text)
        self.assertNotIn("/groove:daily-start", text)

    def test_grooveherdrs_registry_counts_and_other_sessions_stay_silent(self):
        reg = self.state.parent / "grooveherdr"
        reg.mkdir(parents=True)
        (reg / "groovespaces.json").write_text(json.dumps({"groovespaces": [str(self.hub)]}))
        self.assertIn("`gs-lead`", self.note({"session_id": "sess-4"}))
        self.assertEqual(self.note({"session_id": "someone-else"}), "")
        self.assertEqual(self.note({}), "")

    def test_the_env_marks_a_worker_without_groove(self):
        text = self.note({}, {"GROOVE_WORKER": "GT-0004", "GROOVE_HUB": str(self.hub)})
        self.assertIn("worker for GT-0004", text)
        self.assertIn("`gs-lead`", text)

    def test_no_coordinator_names_the_grooveherdr(self):
        (self.hub / ".groove" / "index.md").write_text(INDEX)
        text = self.note({}, {"GROOVE_WORKER": "GT-0004", "GROOVE_HUB": str(self.hub)})
        self.assertIn("names no coordinator", text)
        self.assertIn("`grooveherdr`", text)

    def test_the_hub_names_its_coordinator_in_status(self):
        out = run_hook(SESSION_START, {"session_id": "sess-4"}, self.hub, extra_env=self.env).stdout
        self.assertIn("Coordinator: the session `gs-lead`", out)
        self.assertNotIn("worker for", out, "a task's session in the hub itself is an ordinary groove session")


if __name__ == "__main__":
    unittest.main()
