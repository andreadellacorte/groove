"""The migration scripts: 0.x → 1.0 against a real 0.23.1 layout, 1.x → 2.0 against a beans store."""
import json
import os
import re
import subprocess
import sys
import unittest

from helpers import INDEX, MIGRATIONS, index_1x, make_repo

SCRIPT = MIGRATIONS / "scripts" / "to-1.0.0.py"
USER_HOOK = {"type": "command", "command": "bash my-own-hook.sh"}


def legacy_repo():
    repo = make_repo(index_1x("beans", "0.23.1").replace("storage:", "backend:"), commit=False)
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
        os.symlink(os.path.join("..", "..", ".agents", "skills", name), str(claude / name), target_is_directory=True)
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
    return subprocess.run([sys.executable, str(SCRIPT), "--repo", str(repo)], capture_output=True, text=True, check=True).stdout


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


def check(repo):
    return subprocess.run([sys.executable, str(SCRIPT), "--repo", str(repo), "--check"], capture_output=True, text=True)


def tree(repo):
    """Every path under the repo but .git, with each file's text: enough to see that nothing changed."""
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


class Check(unittest.TestCase):
    """--check, which /groove:admin-update's leftovers step runs instead of globbing in the shell (zsh fails the whole
    command on a glob that matches nothing)."""

    def test_lists_a_0x_setup_and_changes_nothing(self):
        repo = legacy_repo()
        before = tree(repo)
        result = check(repo)
        self.assertEqual(result.returncode, 1, result.stderr)
        for left in (".agents/skills/groove*", ".claude/skills/groove*", "hook commands in .claude/settings.json",
                     ".groove/hooks/claude/"):
            self.assertIn(left, result.stdout)
        self.assertEqual(tree(repo), before)

    def test_nothing_left_after_the_migration(self):
        repo = legacy_repo()
        migrate(repo)
        result = check(repo)
        self.assertEqual((result.returncode, result.stdout.strip()), (0, "✓ no groove 0.x leftovers"), result.stderr)

    def test_a_2x_repo_has_nothing_left(self):
        repo = make_repo()
        before = tree(repo)
        self.assertEqual(check(repo).returncode, 0)
        self.assertEqual(tree(repo), before, "no memory folders or project settings written")


PLUGIN_ON ={"enabledPlugins": {"groove@groove": True},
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


# ---- 1.x → 2.0: beans to Backlog.md ------------------------------------------------------------

SCRIPT_2 = MIGRATIONS / "scripts" / "to-2.0.0.py"
INDEX_1 = index_1x("beans").replace("git:", "graph:\n  path: graph/\ngit:")


def bean(repo, name, fm, body="", folder=".groove/tasks"):
    """A bean file the way beans' Render() writes it: an ID comment, then yaml.v3 front matter."""
    bean_id = name.split("--")[0]
    path = repo / folder / (name + ".md")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("---\n# {}\n{}---\n{}".format(bean_id, fm, "\n" + body if body else "\n"))
    return path


def beans_repo(prefix="GRV-", index=INDEX_1):
    repo = make_repo(index, commit=False)
    (repo / ".beans.yml").write_text(
        "beans:\n    path: .groove/tasks\n    prefix: {}\n    id_length: 4\n    default_status: todo\n".format(prefix))
    P = prefix
    # the Groove Memory tree: milestone → epics → a promise and an incident
    bean(repo, P + "m0m0--groove-memory", "title: Groove Memory\nstatus: todo\ntype: milestone\npriority: normal\n"
         "created_at: 2026-01-02T10:00:00Z\n")
    bean(repo, P + "pr0m--promises", "title: Promises\nstatus: todo\ntype: epic\nparent: {}m0m0\n"
         "created_at: 2026-01-02T10:00:00.123456789+02:00\n".format(P))
    bean(repo, P + "m1st--mistakes", "title: Mistakes\nstatus: todo\ntype: epic\nparent: {}m0m0\n".format(P))
    bean(repo, P + "a1b2--come-back-to-retries", "title: Come back to retries\nstatus: todo\ntype: task\n"
         "priority: deferred\nparent: {}pr0m\norder: V\n".format(P), "Said in standup.\n")
    bean(repo, P + "b2c3--wrong-branch", "title: 'Pushed to the wrong branch: main'\nstatus: in-progress\ntype: bug\n"
         "priority: critical\nparent: {}m1st\ntags:\n    - git\n    - ops\norder: a\n"
         "blocked_by:\n    - {}c3d4\n".format(P, P))
    bean(repo, P + "c3d4--add-guard", "title: Add a guard\nstatus: completed\ntype: feature\npriority: high\n"
         "blocking:\n    - {}d4e5\nupdated_at: 2026-02-03T04:05:06Z\n".format(P),
         "## Context\n\nThe hook let it through.\n\n## Acceptance Criteria\n\n- [x] guard exists\n- [ ] documented\n"
         "plain line\n\n## Progress\n\n- 2026-02-01: started\n\n## Summary of Changes\n\nAdded the guard, see {}b2c3.\n".format(P))
    bean(repo, P + "d4e5--drop-it", "title: Drop it\nstatus: scrapped\ntype: task\npriority: low\n",
         "## Reasons for Scrapping\n\nNot needed.\n")
    bean(repo, P + "e5f6--sketch", "title: \"Sketch \\\"quoted\\\" idea\"\nstatus: draft\n",
         "```\n## not a heading\n```\n")
    bean(repo, P + "f6g7--old-work", "title: Old work\nstatus: completed\ntype: task\npriority: normal\n",
         folder=".groove/tasks/archive")
    daily = repo / ".groove" / "memory" / "daily"
    daily.mkdir(parents=True)
    (daily / "2026-02-01.md").write_text("Worked on {}b2c3 and {}c3d4.\n".format(P, P))
    (repo / "graph").mkdir()
    (repo / "graph" / "ops.md").write_text("tasks: [{}b2c3]\n".format(P))
    return repo


def migrate_2(repo, apply=True):
    args = [sys.executable, str(SCRIPT_2), "--repo", str(repo)] + (["--apply"] if apply else [])
    return subprocess.run(args, capture_output=True, text=True, check=True).stdout


def task_files(repo, folder="tasks"):
    d = repo / ".groove" / "tasks" / folder
    return {p.name.split(" - ")[0].upper(): p.read_text() for p in d.glob("*.md")} if d.is_dir() else {}


def field(text, key):
    m = re.search(r"^" + key + r":[ \t]*(.*)$", text.split("\n---\n", 1)[0], re.M)
    return m.group(1) if m else None


class BeansToBacklog(unittest.TestCase):
    def setUp(self):
        self.repo = beans_repo()
        self.report = migrate_2(self.repo)
        self.tasks = task_files(self.repo)

    def test_every_bean_becomes_a_task_with_its_id(self):
        self.assertEqual(set(self.tasks), {"GRV-M0M0", "GRV-PR0M", "GRV-M1ST", "GRV-A1B2", "GRV-B2C3",
                                           "GRV-C3D4", "GRV-D4E5", "GRV-E5F6"})
        self.assertEqual(set(task_files(self.repo, "archive/tasks")), {"GRV-F6G7"})
        self.assertEqual(field(self.tasks["GRV-A1B2"], "id"), "GRV-a1b2", "the ID is kept as beans wrote it")

    def test_status_priority_type_and_labels(self):
        expect = {"GRV-A1B2": ("To Do", "deferred", "task"), "GRV-B2C3": ("In Progress", "critical", "bug"),
                  "GRV-C3D4": ("Done", "high", "feature"), "GRV-D4E5": ("Done", "low", "task"),
                  "GRV-M0M0": ("To Do", "normal", "milestone"), "GRV-E5F6": ("To Do", None, None)}
        for tid, (status, priority, kind) in expect.items():
            with self.subTest(task=tid):
                t = self.tasks[tid]
                self.assertEqual((field(t, "status"), field(t, "priority"), field(t, "type")), (status, priority, kind))
        self.assertIn("  - 'scrapped'", self.tasks["GRV-D4E5"])
        self.assertIn("  - 'draft'", self.tasks["GRV-E5F6"])
        self.assertIn("  - 'git'\n  - 'ops'", self.tasks["GRV-B2C3"])

    def test_tree_dependencies_order_and_dates(self):
        self.assertEqual(field(self.tasks["GRV-PR0M"], "parent_task_id"), "GRV-m0m0")
        self.assertEqual(field(self.tasks["GRV-A1B2"], "parent_task_id"), "GRV-pr0m")
        self.assertEqual(field(self.tasks["GRV-B2C3"], "parent_task_id"), "GRV-m1st")
        self.assertIn("dependencies:\n  - 'GRV-c3d4'", self.tasks["GRV-B2C3"], "blocked_by")
        self.assertIn("dependencies:\n  - 'GRV-c3d4'", self.tasks["GRV-D4E5"], "blocking on the other side")
        self.assertEqual(field(self.tasks["GRV-A1B2"], "ordinal"), "1000", "beans' order keys sort as ASCII")
        self.assertEqual(field(self.tasks["GRV-B2C3"], "ordinal"), "2000")
        self.assertIsNone(field(self.tasks["GRV-C3D4"], "ordinal"))
        self.assertEqual(field(self.tasks["GRV-PR0M"], "created_date"), "'2026-01-02T08:00:00Z'")
        self.assertEqual(field(self.tasks["GRV-C3D4"], "updated_date"), "'2026-02-03T04:05:06Z'")
        self.assertEqual(field(self.tasks["GRV-B2C3"], "title"), "'Pushed to the wrong branch: main'")
        self.assertEqual(field(self.tasks["GRV-E5F6"], "title"), "'Sketch \"quoted\" idea'")

    def test_body_sections(self):
        t = self.tasks["GRV-C3D4"]
        self.assertIn("<!-- SECTION:DESCRIPTION:BEGIN -->\n## Context\n\nThe hook let it through.\n<!-- SECTION:DESCRIPTION:END -->", t)
        self.assertIn("<!-- AC:BEGIN -->\n- [x] #1 guard exists\n- [ ] #2 documented\n- [ ] #3 plain line\n<!-- AC:END -->", t)
        self.assertIn("<!-- SECTION:NOTES:BEGIN -->\n- 2026-02-01: started\n<!-- SECTION:NOTES:END -->", t)
        self.assertIn("<!-- SECTION:FINAL_SUMMARY:BEGIN -->\nAdded the guard, see GRV-b2c3.\n", t)
        self.assertIn("**Reasons for Scrapping**\n\nNot needed.", self.tasks["GRV-D4E5"])
        self.assertIn("```\n## not a heading\n```", self.tasks["GRV-E5F6"], "headings in code fences stay put")
        self.assertNotIn("## ", self.tasks["GRV-M1ST"].split("---", 2)[2], "no empty sections")

    def test_config_and_cleanup(self):
        index = (self.repo / ".groove" / "index.md").read_text()
        for gone in ("storage:", "tasks:", "list_limit", "review_days", "memory:", "git:"):
            self.assertNotIn(gone, index)
        self.assertIn("graph:\n  path: graph/\n", index, "other settings stay")
        self.assertTrue((self.repo / ".groove" / "tasks" / "archive" / "tasks").is_dir())
        config = (self.repo / "backlog.config.yml").read_text()
        self.assertIn('backlog_directory: ".groove/tasks"', config)
        self.assertIn('task_prefix: "GRV"', config)
        self.assertNotIn("#", config)
        self.assertFalse((self.repo / ".beans.yml").exists())
        leftovers = [p for p in (self.repo / ".groove" / "tasks").rglob("*.md") if "--" in p.name]
        self.assertEqual(leftovers, [])
        self.assertEqual((self.repo / ".groove" / "memory" / "daily" / "2026-02-01.md").read_text(),
                         "Worked on GRV-b2c3 and GRV-c3d4.\n", "IDs were kept, so memory is untouched")
        self.assertFalse((self.repo / ".groove" / "memory" / "migrations").exists())

    def test_second_run_changes_nothing(self):
        self.assertIn("converted 9 beans", self.report)
        self.assertEqual(migrate_2(self.repo).strip(), "✓ nothing to migrate")


class BeansToBacklogEdges(unittest.TestCase):
    def test_dry_run_changes_nothing(self):
        repo = beans_repo()
        before = sorted(str(p) for p in repo.rglob("*") if ".git" not in p.parts)
        report = migrate_2(repo, apply=False)
        self.assertIn("Dry run", report)
        self.assertIn("would: converted 9 beans", report)
        self.assertEqual(sorted(str(p) for p in repo.rglob("*") if ".git" not in p.parts), before)

    def test_ids_without_a_letter_prefix_are_mapped_and_rewritten(self):
        repo = beans_repo(prefix="", index=INDEX_1)
        report = migrate_2(repo)
        self.assertIn("new IDs", report)
        tasks = task_files(repo)
        prefix = re.sub(r"[^A-Za-z]", "", repo.name).upper()
        self.assertIn(prefix + "-B2C3", tasks)
        self.assertEqual(field(tasks[prefix + "-B2C3"], "parent_task_id"), prefix + "-m1st")
        self.assertIn("| b2c3 | {}-b2c3 |".format(prefix),
                      (repo / ".groove" / "memory" / "migrations" / "beans-to-backlog.md").read_text())
        self.assertEqual((repo / ".groove" / "memory" / "daily" / "2026-02-01.md").read_text(),
                         "Worked on {0}-b2c3 and {0}-c3d4.\n".format(prefix))
        self.assertEqual((repo / "graph" / "ops.md").read_text(), "tasks: [{}-b2c3]\n".format(prefix))
        self.assertEqual(migrate_2(repo).strip(), "✓ nothing to migrate")

    def test_every_other_store_gets_an_empty_backlog(self):
        for storage, note in [("linear", "Nothing was imported from linear"), ("github", "Nothing was imported from github"),
                              ("none", "tasks were off in this repo"), ("backlog", None)]:
            with self.subTest(storage=storage):
                repo = make_repo(index_1x(storage))
                report = migrate_2(repo)
                if note:
                    self.assertIn("⚠ ", report)
                    self.assertIn(note, report)
                self.assertNotIn("storage:", (repo / ".groove" / "index.md").read_text())
                self.assertIn('backlog_directory: ".groove/tasks"', (repo / "backlog.config.yml").read_text())
                self.assertTrue((repo / ".groove" / "tasks" / "tasks").is_dir())
                self.assertEqual(migrate_2(repo).strip(), "✓ nothing to migrate")

    def test_gitignore_is_left_alone(self):
        repo = make_repo(index_1x("beans"))
        (repo / ".groove" / ".gitignore").write_text("memory/\ntasks/\n.cache/*\n")
        report = migrate_2(repo)
        self.assertIn("add handoffs/", report)
        self.assertEqual((repo / ".groove" / ".gitignore").read_text(), "memory/\ntasks/\n.cache/*\n")

    def test_drops_the_settings_2_0_removed(self):
        index = index_1x("beans").replace("---\n", "---\nherdr:\n  enabled: on\n  max_active: 2\n  worktree_root: ../\n", 1)
        index = index.replace("hooks: commit-all\n", "hooks: commit-all\nworklog:\n  gate: on\n")
        repo = make_repo(index)
        (repo / ".groove" / ".cache").mkdir()
        (repo / ".groove" / ".cache" / "git-activity-buffer.txt").write_text("x")
        report = migrate_2(repo)
        self.assertIn("git.memory", report)
        self.assertEqual((repo / ".groove" / "index.md").read_text(),
                         "---\nherdr:\n  enabled: on\n  max_active: 2\ngroove-version: 1.0.0\nworklog:\n  gate: on\n---\n")
        self.assertFalse((repo / ".groove" / ".cache" / "git-activity-buffer.txt").exists())
        self.assertEqual(migrate_2(repo).strip(), "✓ nothing to migrate")

    def test_a_2_0_repo_needs_nothing(self):
        repo = make_repo()
        (repo / "backlog.config.yml").write_text("x: 1\n")
        self.assertEqual(migrate_2(repo).strip(), "✓ nothing to migrate")


if __name__ == "__main__":
    unittest.main()
