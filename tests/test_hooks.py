"""Run the hook script templates from groove-admin-claude-hooks against fixtures."""
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

from helpers import INDEX_COMMIT_ALL, SKILLS, git, hook_template, make_repo, run_hook, settings_template


class SettingsTemplate(unittest.TestCase):
    def test_every_command_has_a_script(self):
        settings = settings_template()
        for event, entries in settings["hooks"].items():
            for e in entries:
                for h in e["hooks"]:
                    cmd = h["command"]
                    with self.subTest(event=event, command=cmd):
                        if ".groove/hooks/claude/" in cmd:
                            hook_template(cmd.rsplit("/", 1)[1][:-3])
                        else:
                            rel = cmd.split("$CLAUDE_PROJECT_DIR/.agents/skills/", 1)[1]
                            self.assertTrue((SKILLS / rel).exists(), rel)

    def test_block_managed_paths_covers_write_edit_and_bash(self):
        pre = settings_template()["hooks"]["PreToolUse"]
        matchers = {e["matcher"] for e in pre if any("block-managed-paths" in h["command"] for h in e["hooks"])}
        self.assertEqual(matchers, {"Write", "Edit", "Bash"})

    def test_prime_reruns_after_clear(self):
        starts = settings_template()["hooks"]["SessionStart"]
        self.assertTrue(any(e.get("matcher") == "startup|clear|compact" for e in starts))


class BlockManagedPaths(unittest.TestCase):
    ROOT = "/repo"
    BLOCK = [
        "sed -i '' 's/a/b/' .agents/skills/groove-x/SKILL.md",
        "cat > .agents/skills/groove-x/SKILL.md <<EOF\nnew text\nEOF",
        "echo x >> .claude/skills/groove-x/SKILL.md",
        "tee $CLAUDE_PROJECT_DIR/.agents/skills/groove-x/a.md",
        "perl -pi -e 's/a/b/' .agents/skills/groove-x/SKILL.md",
        "echo hi > /repo/.agents/skills/groove-y/x",
        "cat > notes.md <<EOF\nok\nEOF\necho x > .agents/skills/groove-x/SKILL.md",
    ]
    PASS = [
        "npx skills add andreadellacorte/groove --yes",
        'ln -sfn "../../.agents/skills/$name" ".claude/skills/$name"',
        "rm -rf .agents/skills/groove-admin-cursor-hooks",
        "ls .agents/skills/groove* 2>/dev/null",
        "cat .agents/skills/groove-x/SKILL.md > /tmp/x",
        "sed -n 1,5p .agents/skills/groove-x/SKILL.md",
        "grep -rn foo .agents/skills/groove-x > out.txt",
        # Heredoc bodies are data, not commands: writing a test file that mentions managed paths is fine.
        "cat > tests/test_x.py <<'EOF'\ncases = ['echo x >> .claude/skills/groove-x/SKILL.md']\nEOF",
        "git commit -F - <<EOF\nfix: stop sed -i on .agents/skills/groove-x\nEOF",
        "cat <<< \"x\" > out.txt",
    ]

    def run_case(self, tool_input):
        return run_hook(hook_template("block-managed-paths"), {"tool_input": tool_input}, tempfile.gettempdir(),
                        {"CLAUDE_PROJECT_DIR": self.ROOT})

    def test_bash_commands(self):
        for cmd in self.BLOCK:
            with self.subTest(block=cmd):
                self.assertEqual(self.run_case({"command": cmd}).returncode, 2)
        for cmd in self.PASS:
            with self.subTest(allow=cmd):
                self.assertEqual(self.run_case({"command": cmd}).returncode, 0)

    def test_write_and_edit_paths(self):
        for p, rc in [("/repo/.agents/skills/groove-daily-end/SKILL.md", 2),
                      ("/repo/.claude/skills/groove-daily-end/SKILL.md", 2),
                      ("/repo/skills/groove-daily-end/SKILL.md", 0),
                      ("/repo/.groove/memory/daily/x.md", 0)]:
            with self.subTest(path=p):
                self.assertEqual(self.run_case({"file_path": p}).returncode, rc)


class GitActivityBuffer(unittest.TestCase):
    def setUp(self):
        self.repo = make_repo(INDEX_COMMIT_ALL)
        self.buf = self.repo / ".groove" / ".cache" / "git-activity-buffer.txt"

    def run_case(self, command, stdout=""):
        return run_hook(hook_template("git-activity-buffer"),
                        {"tool_input": {"command": command}, "tool_response": {"stdout": stdout}}, self.repo)

    def test_inline_message(self):
        self.run_case('git add -A && git commit -m "feat: inline subject"')
        self.assertIn("feat: inline subject", self.buf.read_text())

    def test_heredoc_message_from_git_output(self):
        self.run_case("git commit -F - <<EOF\nsubject\nEOF", "[main abc1234] subject from git\n 1 file changed")
        self.assertIn("subject from git", self.buf.read_text())

    def test_other_commands_are_ignored(self):
        self.run_case("git status")
        self.assertFalse(self.buf.exists())


class SessionCapture(unittest.TestCase):
    def test_drafts_when_there_is_activity(self):
        repo = make_repo(INDEX_COMMIT_ALL)
        (repo / "new.md").write_text("x")
        run_hook(hook_template("session-capture"), {}, repo)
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
        self.repo = make_repo(INDEX_COMMIT_ALL)
        (self.repo / ".groove" / "memory" / "daily").mkdir(parents=True)
        self.log = self.repo / ".groove" / "memory" / "daily" / f"{date.today().isoformat()}.md"
        self.tx = transcript()

    def gate(self, payload, strict=False):
        script = hook_template("worklog-gate")
        if strict:
            script = script.replace("STRICT=0 ", "STRICT=1 ", 1)
        out = run_hook(script, payload, self.repo).stdout.strip()
        return json.loads(out)["reason"] if out else None

    def commit_all(self):
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "work")

    def test_long_session_without_a_log_is_sent_back(self):
        self.assertIn("no daily log", self.gate({"transcript_path": self.tx}))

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
        self.assertIn("src.py", self.gate({"transcript_path": self.tx}, strict=True))

    def test_log_older_than_the_session_is_sent_back(self):
        self.log.write_text("## Work log\n")
        self.commit_all()
        old = time.time() - 7200
        os.utime(self.log, (old, old))
        self.assertIn("no entry from this session", self.gate({"transcript_path": self.tx}))

    def test_no_commit_step_when_strategy_ignores_everything(self):
        (self.repo / ".groove" / "index.md").write_text(INDEX_COMMIT_ALL.replace("commit-all", "ignore-all"))
        self.commit_all()
        self.assertNotIn("commit locally", self.gate({"transcript_path": self.tx}))

    def test_short_or_unknown_sessions_pass(self):
        self.assertIsNone(self.gate({}))
        self.assertIsNone(self.gate({"transcript_path": transcript(tool_calls=2)}))

    def test_graph_step_when_graph_is_on(self):
        (self.repo / ".groove" / "index.md").write_text(INDEX_COMMIT_ALL.replace("---\n", "---\ngraph:\n  path: graph/\n", 1))
        self.commit_all()
        self.assertIn("graph-node", self.gate({"transcript_path": self.tx}))


class ShellSyntax(unittest.TestCase):
    def test_templates_parse(self):
        for name in ["daily-end-reminder", "git-activity-buffer", "block-managed-paths", "version-check",
                     "session-capture", "worklog-gate"]:
            with self.subTest(hook=name):
                p = Path(tempfile.mkdtemp()) / f"{name}.sh"
                p.write_text(hook_template(name))
                self.assertEqual(subprocess.run(["bash", "-n", str(p)]).returncode, 0)
                if shutil.which("shellcheck"):
                    r = subprocess.run(["shellcheck", "-S", "error", str(p)], capture_output=True, text=True)
                    self.assertEqual(r.returncode, 0, r.stdout)


if __name__ == "__main__":
    unittest.main()
