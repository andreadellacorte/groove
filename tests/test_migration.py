"""The 0.x to 1.0 migration script against a real 0.23.1 layout."""
import json
import os
import subprocess
import unittest

from helpers import INDEX, MIGRATIONS, make_repo

SCRIPT = MIGRATIONS / "scripts" / "to-1.0.0.py"
USER_HOOK = {"type": "command", "command": "bash my-own-hook.sh"}


def legacy_repo():
    repo = make_repo(INDEX.replace("groove-version: 1.0.0", "groove-version: 0.23.1")
                     .replace("storage: none", "backend: beans"), commit=False)
    agents, claude = repo / ".agents" / "skills", repo / ".claude" / "skills"
    agents.mkdir(parents=True)
    claude.mkdir(parents=True)
    lock = {"version": 1, "skills": {}}
    # 0.x skills, a 1.0 skill an old update pulled in, and a companion
    for name, source in [("groove-daily-start", "andreadellacorte/groove"),
                         ("daily-start", "andreadellacorte/groove"),
                         ("pdf-to-markdown", "andreadellacorte/groove"),
                         ("find-skills", "vercel-labs/skills"),
                         ("my-own-skill", "someone/else")]:
        (agents / name).mkdir()
        (agents / name / "SKILL.md").write_text("---\nname: {}\n---\n".format(name))
        os.symlink("../../.agents/skills/" + name, str(claude / name))
        lock["skills"][name] = {"source": source}
    (repo / "skills-lock.json").write_text(json.dumps(lock))
    hooks = repo / ".groove" / "hooks" / "claude"
    hooks.mkdir(parents=True)
    for name in ["session-capture.sh", "block-managed-paths.sh", "worklog-gate.sh"]:
        (hooks / name).write_text("#!/usr/bin/env bash\n")
    (hooks / "worklog-gate.sh").write_text("#!/usr/bin/env bash\nMIN_TOOL_CALLS=5\nSTRICT=1           # notes repo\n")
    (repo / ".groove" / "hooks" / "end.md").write_text("# Hook: Session End\n")
    (repo / ".groove" / "IDENTITY.md").write_text("# Me\n")
    settings = {"model": "opus", "hooks": {
        "SessionStart": [{"matcher": "startup|clear|compact", "hooks": [
            {"type": "command", "command": "bash $CLAUDE_PROJECT_DIR/.agents/skills/groove-utilities-prime/scripts/groove-utilities-prime.sh"}]}],
        "Stop": [{"hooks": [{"type": "command", "command": "bash $CLAUDE_PROJECT_DIR/.groove/hooks/claude/worklog-gate.sh"}]},
                 {"hooks": [USER_HOOK]}]}}
    (repo / ".claude" / "settings.json").write_text(json.dumps(settings))
    return repo


def migrate(repo):
    return subprocess.run(["python3", str(SCRIPT), "--repo", str(repo)], capture_output=True, text=True, check=True).stdout


class Migration(unittest.TestCase):
    def setUp(self):
        self.repo = legacy_repo()
        self.report = migrate(self.repo)

    def test_copied_skills_go_and_others_stay(self):
        agents, claude = self.repo / ".agents" / "skills", self.repo / ".claude" / "skills"
        for gone in ["groove-daily-start", "daily-start"]:
            self.assertFalse((agents / gone).exists(), gone)
            self.assertFalse(os.path.lexists(str(claude / gone)), gone)
        for kept in ["pdf-to-markdown", "find-skills", "my-own-skill"]:
            self.assertTrue((agents / kept).exists(), kept)
            self.assertTrue((claude / kept).exists(), kept)
        lock = json.loads((self.repo / "skills-lock.json").read_text())["skills"]
        self.assertEqual(set(lock), {"pdf-to-markdown", "find-skills", "my-own-skill"})

    def test_hook_scripts_and_their_settings_go(self):
        self.assertFalse((self.repo / ".groove" / "hooks" / "claude").exists())
        self.assertTrue((self.repo / ".groove" / "hooks" / "end.md").exists(), "markdown hooks stay")
        settings = json.loads((self.repo / ".claude" / "settings.json").read_text())
        self.assertEqual(settings["model"], "opus")
        self.assertEqual(settings["hooks"], {"Stop": [{"hooks": [USER_HOOK]}]})
        self.assertTrue(settings["enabledPlugins"]["groove@groove"])
        self.assertEqual(settings["extraKnownMarketplaces"]["groove"]["source"]["repo"], "andreadellacorte/groove")

    def test_config_and_state(self):
        index = (self.repo / ".groove" / "index.md").read_text()
        self.assertIn("worklog:\n  gate: strict", index)
        self.assertIn("storage: beans", index)
        self.assertNotIn("backend:", index)
        for d in ["daily", "weekly", "monthly", "git", "specs", "learned", "docs"]:
            self.assertTrue((self.repo / ".groove" / "memory" / d).is_dir(), d)
        self.assertTrue((self.repo / ".groove" / "IDENTITY.md").exists())

    def test_second_run_changes_nothing(self):
        self.assertIn("removed", self.report)
        self.assertEqual(migrate(self.repo).strip(), "✓ nothing to migrate")


PLUGIN_ON = {"enabledPlugins": {"groove@groove": True},
             "extraKnownMarketplaces": {"groove": {"source": {"source": "github", "repo": "andreadellacorte/groove"},
                                                   "autoUpdate": True}}}


class ProjectSettings(unittest.TestCase):
    def settings_path(self, repo):
        return repo / ".claude" / "settings.json"

    def test_hook_entries_go_when_the_plugin_is_already_on(self):
        # `claude plugin install --scope project` can write both plugin keys before the migration runs.
        repo = legacy_repo()
        settings = json.loads(self.settings_path(repo).read_text())
        settings.update(PLUGIN_ON)
        self.settings_path(repo).write_text(json.dumps(settings))
        self.assertIn("removed 2 groove 0.x hook entries", migrate(repo))
        saved = json.loads(self.settings_path(repo).read_text())
        self.assertEqual(saved["hooks"], {"Stop": [{"hooks": [USER_HOOK]}]})
        self.assertEqual(saved["enabledPlugins"], PLUGIN_ON["enabledPlugins"])
        self.assertEqual(migrate(repo).strip(), "✓ nothing to migrate")

    def test_settings_that_are_not_json_are_left_alone(self):
        repo = legacy_repo()
        broken = '{"model": "opus", "hooks": {},}\n'
        self.settings_path(repo).write_text(broken)
        report = migrate(repo)
        self.assertIn("⚠ left .claude/settings.json alone", report)
        self.assertEqual(self.settings_path(repo).read_text(), broken)

    def test_an_empty_settings_file_is_filled_in(self):
        repo = legacy_repo()
        self.settings_path(repo).write_text("\n")
        self.assertNotIn("⚠", migrate(repo))
        self.assertEqual(json.loads(self.settings_path(repo).read_text()), PLUGIN_ON)

    def test_settings_without_groove_entries_are_not_rewritten(self):
        repo = legacy_repo()
        mine = json.dumps(dict(PLUGIN_ON, hooks={}), indent=4)
        self.settings_path(repo).write_text(mine)
        self.assertNotIn("settings", migrate(repo))
        self.assertEqual(self.settings_path(repo).read_text(), mine)


if __name__ == "__main__":
    unittest.main()
