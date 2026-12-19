"""The 2.x → 3.0 migration script: the last cleanup of what groove 0.x and 1.x left behind."""
import json
import os
import stat
import subprocess
import sys
import unittest

from helpers import MIGRATIONS, make_repo

SCRIPT = MIGRATIONS / "scripts" / "to-3.0.0.py"
USER_HOOK = {"type": "command", "command": "bash my-own-hook.sh"}
# A 2.x repo that still carries keys 2.0 dropped, among keys it keeps.
INDEX_WITH_1X_KEYS = """---
groove-version: 2.9.1
tasks:
  list_limit: 15
memory:
  review_days: 5
git:
  memory: commit-all
  hooks: commit-all
herdr:
  enabled: on
  worktree_root: ../
worklog:
  gate: on                 # off | on | strict
graph:
  path: .groove/memory/graph
---

# notes below the frontmatter stay, even when they look like keys
tasks:
  storage: beans
"""


def leftovers_repo():
    """A 2.x repo with everything a 0.x setup could leave behind, next to things that aren't groove's."""
    repo = make_repo(INDEX_WITH_1X_KEYS, commit=False)
    agents, claude = repo / ".agents" / "skills", repo / ".claude" / "skills"
    agents.mkdir(parents=True)
    claude.mkdir(parents=True)
    lock = {"version": 1, "skills": {}}
    for name, source in [("groove-daily-start", "andreadellacorte/groove"), ("find-skills", "vercel-labs/skills"),
                         ("my-own-skill", "someone/else")]:
        (agents / name).mkdir()
        (agents / name / "SKILL.md").write_text("---\nname: {}\n---\n".format(name))
        os.symlink(os.path.join("..", "..", ".agents", "skills", name), str(claude / name), target_is_directory=True)
        lock["skills"][name] = {"source": source}
    (repo / "skills-lock.json").write_text(json.dumps(lock))
    hooks = repo / ".groove" / "hooks" / "claude"
    hooks.mkdir(parents=True)
    for name in ["session-capture.sh", "worklog-gate.sh"]:
        (hooks / name).write_text("#!/usr/bin/env bash\n")
    (repo / ".groove" / "hooks" / "end.md").write_text("# Hook: Session End\n")
    (repo / ".groove" / "memory" / "git").mkdir(parents=True)
    settings = {"model": "opus", "enabledPlugins": {"groove@groove": True}, "hooks": {
        "SessionStart": [{"matcher": "startup", "hooks": [
            {"type": "command", "command": "bash $CLAUDE_PROJECT_DIR/.agents/skills/groove-utilities-prime/scripts/prime.sh"}]}],
        "Stop": [{"hooks": [{"type": "command", "command": "bash $CLAUDE_PROJECT_DIR/.groove/hooks/claude/worklog-gate.sh"}]},
                 {"hooks": [USER_HOOK]}]}}
    (repo / ".claude" / "settings.json").write_text(json.dumps(settings))
    return repo


def migrate(repo, *args):
    return subprocess.run([sys.executable, str(SCRIPT), "--repo", str(repo), *args], capture_output=True, text=True)


def tree(repo):
    """Every path under the repo but .git, with each file's text: enough to see whether anything changed."""
    out = {}
    for d, dirs, files in os.walk(str(repo)):
        dirs[:] = [x for x in dirs if x != ".git"]
        for name in dirs + files:
            path = os.path.join(d, name)
            if os.path.isdir(path):
                out[os.path.relpath(path, str(repo))] = ""
                continue
            with open(path, errors="replace") as f:
                out[os.path.relpath(path, str(repo))] = f.read()
    return out


class Migration(unittest.TestCase):
    def setUp(self):
        self.repo = leftovers_repo()
        self.result = migrate(self.repo)
        self.assertEqual(self.result.returncode, 0, self.result.stdout + self.result.stderr)

    def test_groove_skills_go_and_others_stay(self):
        agents, claude = self.repo / ".agents" / "skills", self.repo / ".claude" / "skills"
        self.assertFalse((agents / "groove-daily-start").exists())
        self.assertFalse(os.path.lexists(str(claude / "groove-daily-start")))
        for kept in ["find-skills", "my-own-skill"]:
            self.assertTrue((agents / kept).exists(), kept)
            self.assertTrue((claude / kept).exists(), kept)
        lock = json.loads((self.repo / "skills-lock.json").read_text())["skills"]
        self.assertEqual(set(lock), {"find-skills", "my-own-skill"})

    def test_hook_scripts_and_their_commands_go(self):
        self.assertFalse((self.repo / ".groove" / "hooks" / "claude").exists())
        self.assertTrue((self.repo / ".groove" / "hooks" / "end.md").exists(), "markdown hooks stay")
        settings = json.loads((self.repo / ".claude" / "settings.json").read_text())
        self.assertEqual(settings["hooks"], {"Stop": [{"hooks": [USER_HOOK]}]})
        self.assertEqual(settings["model"], "opus")
        self.assertTrue(settings["enabledPlugins"]["groove@groove"])

    def test_keys_2_0_dropped_go_and_the_rest_stays(self):
        index = (self.repo / ".groove" / "index.md").read_text()
        front, body = index.split("\n---\n", 1)
        for gone in ("list_limit", "review_days", "git:", "worktree_root", "\ntasks:", "\nmemory:"):
            self.assertNotIn(gone, front)
        for kept in ("groove-version: 2.9.1", "herdr:\n  enabled: on", "worklog:\n  gate: on                 # off",
                     "graph:\n  path: .groove/memory/graph"):
            self.assertIn(kept, front)
        self.assertIn("tasks:\n  storage: beans", body, "only the frontmatter is config")

    def test_an_empty_memory_git_folder_goes(self):
        self.assertFalse((self.repo / ".groove" / "memory" / "git").exists())

    def test_it_reports_each_change(self):
        for line in ["✓ removed .agents/skills/groove-daily-start", "✓ removed .claude/skills/groove-daily-start",
                     "✓ dropped 1 groove entries from skills-lock.json",
                     "✓ removed 2 groove 0.x hook command(s) from .claude/settings.json",
                     "✓ removed .groove/hooks/claude/worklog-gate.sh",
                     "✓ removed settings groove 2.0 dropped from .groove/index.md: tasks.list_limit, "
                     "memory.review_days, git.memory, git.hooks, herdr.worktree_root",
                     "✓ removed the empty .groove/memory/git/"]:
            self.assertIn(line, self.result.stdout)

    def test_second_run_changes_nothing(self):
        before = tree(self.repo)
        self.assertEqual(migrate(self.repo).stdout.strip(), "✓ nothing to migrate")
        self.assertEqual(tree(self.repo), before)


class Edges(unittest.TestCase):
    def test_dry_run_changes_nothing(self):
        repo = leftovers_repo()
        before = tree(repo)
        result = migrate(repo, "--dry-run")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("would: removed .agents/skills/groove-daily-start", result.stdout)
        self.assertIn("would: removed the empty .groove/memory/git/", result.stdout)
        self.assertEqual(tree(repo), before)

    def test_a_clean_2x_repo_needs_nothing(self):
        repo = make_repo()
        before = tree(repo)
        result = migrate(repo)
        self.assertEqual((result.returncode, result.stdout.strip()), (0, "✓ nothing to migrate"))
        self.assertEqual(tree(repo), before)

    def test_beans_tasks_stop_it_before_any_change(self):
        for name, path, text in [("config", ".beans.yml", "beans:\n  path: .groove/tasks\n"),
                                 ("bean file", ".groove/tasks/grv-a1b2--one.md", "---\ntitle: One\n---\n")]:
            with self.subTest(name):
                repo = leftovers_repo()
                (repo / path).parent.mkdir(parents=True, exist_ok=True)
                (repo / path).write_text(text)
                before = tree(repo)
                result = migrate(repo)
                self.assertEqual(result.returncode, 2)
                self.assertIn("still has groove 1.x tasks in beans", result.stdout)
                self.assertIn("Nothing was changed.", result.stdout)
                self.assertEqual(tree(repo), before)

    def test_a_memory_git_folder_with_files_stays(self):
        repo = make_repo()
        (repo / ".groove" / "memory" / "git").mkdir(parents=True)
        (repo / ".groove" / "memory" / "git" / "notes.md").write_text("mine\n")
        self.assertEqual(migrate(repo).stdout.strip(), "✓ nothing to migrate")
        self.assertTrue((repo / ".groove" / "memory" / "git" / "notes.md").exists())

    def test_files_groove_didnt_write_keep_the_hooks_folder(self):
        repo = make_repo()
        hooks = repo / ".groove" / "hooks" / "claude"
        hooks.mkdir(parents=True)
        (hooks / "worklog-gate.sh").write_text("#!/bin/sh\n")
        (hooks / "mine.sh").write_text("#!/bin/sh\n")
        out = migrate(repo).stdout
        self.assertIn("✓ removed .groove/hooks/claude/worklog-gate.sh", out)
        self.assertIn("⚠ kept .groove/hooks/claude/: it holds files groove didn't write (mine.sh)", out)
        self.assertTrue((hooks / "mine.sh").exists())

    def test_settings_that_are_not_json_are_left_alone(self):
        repo = make_repo()
        (repo / ".claude").mkdir()
        (repo / ".claude" / "settings.json").write_text("{ nope")
        out = migrate(repo).stdout
        self.assertIn("⚠ left .claude/settings.json alone: it isn't valid JSON", out)
        self.assertEqual((repo / ".claude" / "settings.json").read_text(), "{ nope")

    def test_settings_without_groove_hooks_are_not_rewritten(self):
        repo = make_repo()
        (repo / ".claude").mkdir()
        text = '{"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "bash my-own-hook.sh"}]}]}}'
        (repo / ".claude" / "settings.json").write_text(text)
        self.assertEqual(migrate(repo).stdout.strip(), "✓ nothing to migrate")
        self.assertEqual((repo / ".claude" / "settings.json").read_text(), text)


class ReadOnlyAndJunctions(unittest.TestCase):
    """#96: on Windows a read-only file can't be deleted as it is, and a junction isn't a symlink to os.path.islink."""

    def test_read_only_leftovers_go(self):
        repo = make_repo("---\ngroove-version: 2.9.1\n---\n")
        skill = repo / ".agents" / "skills" / "groove-daily-start"
        hooks = repo / ".groove" / "hooks" / "claude"
        skill.mkdir(parents=True)
        hooks.mkdir(parents=True)
        for f in (skill / "SKILL.md", hooks / "session-capture.sh"):
            f.write_text("x\n")
            os.chmod(str(f), stat.S_IREAD)
        result = migrate(repo)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(skill.exists())
        self.assertFalse(hooks.exists())

    @unittest.skipUnless(sys.platform == "win32", "directory junctions are Windows's")
    def test_a_junction_goes_and_its_target_stays(self):
        repo = make_repo("---\ngroove-version: 2.9.1\n---\n")
        target = repo / "elsewhere" / "groove-daily-start"
        target.mkdir(parents=True)
        (target / "SKILL.md").write_text("x\n")
        link = repo / ".claude" / "skills" / "groove-daily-start"
        link.parent.mkdir(parents=True)
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)
        result = migrate(repo)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(os.path.lexists(str(link)))
        self.assertTrue((target / "SKILL.md").exists(), "the junction's target stays")


class LineEndings(unittest.TestCase):
    """#96: on Windows a rewrite turned an LF file into CRLF, so every line showed as changed in git."""

    def check(self, script, index, changed):
        for eol in ("\n", "\r\n"):
            repo = make_repo(None)
            (repo / ".groove").mkdir()
            (repo / ".groove" / "index.md").write_bytes(index.replace("\n", eol).encode("utf-8"))
            result = subprocess.run([sys.executable, str(MIGRATIONS / "scripts" / script), "--repo", str(repo)],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            data = (repo / ".groove" / "index.md").read_bytes().decode("utf-8")
            self.assertIn(changed, data, (script, eol))
            if eol == "\n":
                self.assertNotIn("\r", data, script)
            else:
                self.assertNotIn("\n", data.replace("\r\n", ""), script)

    def test_3_0_keeps_the_files_line_endings(self):
        self.check("to-3.0.0.py", "---\ngroove-version: 2.9.1\ntasks:\n  backend: backlog\n---\n", "groove-version: 2.9.1")

    def test_4_0_keeps_the_files_line_endings(self):
        self.check("to-4.0.0.py", "---\ngroove-version: 3.2.0\ngroovebook: andreadellacorte/groovebook\n---\n",
                   "groovehub:")


if __name__ == "__main__":
    unittest.main()
