"""Run the plugin's hook files against fixture repos, the way Claude Code calls them."""
import json
import os
import py_compile
import shutil
import subprocess
import tempfile
import time
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

from helpers import GIT_ENV, HOOKS, INDEX, NO_IDENTITY, ROOT, SESSION_START, git, make_repo, run_hook, with_section

HOOK_FILES = sorted(p for p in HOOKS.iterdir() if p.suffix in {".sh", ".py"})


class HooksJson(unittest.TestCase):
    def setUp(self):
        self.config = json.loads((HOOKS / "hooks.json").read_text())["hooks"]

    def test_every_command_points_at_a_file(self):
        for event, entries in self.config.items():
            for e in entries:
                for h in e["hooks"]:
                    with self.subTest(event=event, command=h["command"]):
                        rel = h["command"].split("${CLAUDE_PLUGIN_ROOT}/", 1)[1].split('"', 1)[0]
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
        run_hook(HOOKS / "session-capture.sh", {}, repo)
        self.assertIn("new.md", (repo / ".groove" / ".cache" / "pending-capture.md").read_text())


def transcript(started_ago_s=3600, tool_calls=6):
    p = Path(tempfile.mkdtemp(prefix="groove-tx-")) / "t.jsonl"
    ts = datetime.fromtimestamp(time.time() - started_ago_s, timezone.utc).isoformat().replace("+00:00", "Z")
    lines = ['{"type":"mode","mode":"normal"}', json.dumps({"type": "user", "timestamp": ts})]
    lines += ['{"type":"assistant","message":{"content":[{"type":"tool_use","name":"Bash"}]}}'] * tool_calls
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
        self.assertIn(".groove/memory/daily/", self.gate({"transcript_path": self.tx}))

    def test_logged_and_committed_passes(self):
        self.log.write_text("## Work log\n")
        self.commit_all()
        self.assertIsNone(self.gate({"transcript_path": self.tx}))

    def test_code_files_only_count_in_strict_mode(self):
        self.log.write_text("## Work log\n")
        self.commit_all()
        (self.repo / "src.py").write_text("x")
        self.assertIsNone(self.gate({"transcript_path": self.tx}))
        self.set_gate("strict")
        (self.repo / "src.py").write_text("y")
        self.assertIn("src.py", self.gate({"transcript_path": self.tx}))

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
        self.assertIn("uncommitted", self.gate({"transcript_path": self.tx}))
        self.assertIsNone(self.gate({"transcript_path": self.tx}, env=NO_IDENTITY))
        os.utime(self.log, (time.time() - 7200,) * 2)
        reason = self.gate({"transcript_path": self.tx}, env=NO_IDENTITY)
        self.assertIn("no entry from this session", reason, "the log still counts")
        self.assertNotIn("commit locally", reason)
        self.assertIn("no git identity", reason)
        self.set_gate("strict")
        (self.repo / "src.py").write_text("x")
        self.assertIsNone(self.gate({}, env=NO_IDENTITY), "strict too")
        git(self.repo, "config", "user.email", "me@example.com")
        self.assertIn("src.py", self.gate({}, env=NO_IDENTITY), "an identity in the repo's own config counts")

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
                if f.suffix == ".py":
                    py_compile.compile(str(f), cfile=os.path.join(tempfile.mkdtemp(), "x.pyc"), doraise=True)
                else:
                    self.assertEqual(subprocess.run(["bash", "-n", str(f)]).returncode, 0)
                    if shutil.which("shellcheck"):
                        r = subprocess.run(["shellcheck", "-S", "error", str(f)], capture_output=True, text=True)
                        self.assertEqual(r.returncode, 0, r.stdout)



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
        run_hook(HOOKS / "session-capture.sh", {}, self.wt)
        (self.wt / "x.txt").write_text("x")
        run_hook(HOOKS / "session-capture.sh", {}, self.wt)
        self.assertFalse((self.wt / ".groove" / ".cache" / "pending-capture.md").exists())

    def test_the_hub_and_other_worktrees_keep_groove(self):
        self.assertIn("/groove:daily-start", run_hook(SESSION_START, {}, self.hub).stdout)
        other = self.hub.parent / (self.hub.name + "-scratch")
        git(self.hub, "worktree", "add", "-q", "-b", "scratch", str(other))
        self.assertNotIn("worker for", run_hook(SESSION_START, {}, other).stdout, "not a task's worktree")

    def test_the_env_marks_a_worker_directly(self):
        out = run_hook(SESSION_START, {}, self.hub, extra_env={"GROOVE_WORKER": "GT-0009", "GROOVE_HUB": "/h"}).stdout
        self.assertIn("worker for GT-0009", out)


if __name__ == "__main__":
    unittest.main()
