"""Static checks: manifests, skills, command references, migrations and the changelog."""
import json
import re
import unittest

from helpers import MIGRATIONS, ROOT, SKILLS, frontmatter, plugin_version, skill_dirs

MODELS = {"haiku", "sonnet", "opus", "fable", "inherit"}
TABLE_ROW = re.compile(r"^\| `/groove:([a-z-]+)", re.M)
COMMAND = re.compile(r"/groove:([a-z][a-z-]*)(\*?)")


def version_key(v):
    return tuple(int(x) for x in v.split("."))


def docs():
    """Every text file that ships or documents groove, except the changelog's history."""
    paths = list(SKILLS.rglob("*.md")) + [p for p in (ROOT / "hooks").rglob("*") if p.is_file()] + list((ROOT / "instructions").glob("*.md"))
    paths += list(MIGRATIONS.rglob("*")) + [ROOT / "README.md", ROOT / "CONTRIBUTING.md", ROOT / "AGENTS.md"]
    return [p for p in paths if p.is_file()]


class Manifests(unittest.TestCase):
    def test_plugin_and_marketplace_agree(self):
        plugin = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())
        market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text())
        self.assertEqual(plugin["name"], "groove")
        self.assertRegex(plugin["version"], r"^\d+\.\d+\.\d+$")
        entry = [p for p in market["plugins"] if p["name"] == plugin["name"]]
        self.assertEqual(len(entry), 1, "the marketplace lists the plugin once, by the same name")
        self.assertEqual(entry[0]["source"], "./")


class SkillFrontmatter(unittest.TestCase):
    def test_every_skill_has_valid_frontmatter(self):
        for d in skill_dirs():
            with self.subTest(skill=d.name):
                fm = frontmatter(d / "SKILL.md")
                self.assertIsNotNone(fm, "missing frontmatter")
                self.assertEqual(fm.get("name"), d.name, "name must match the folder")
                self.assertFalse(d.name.startswith("groove-"), "the plugin already adds the groove: prefix")
                self.assertTrue(fm.get("description", "").strip('" '), "description is empty")
                self.assertIn(fm.get("context", "inline"), {"inline", "fork"})

    def test_forked_skills_are_complete(self):
        forked = [d for d in skill_dirs() if frontmatter(d / "SKILL.md").get("context") == "fork"]
        self.assertTrue(forked, "expected some forked skills")
        for d in forked:
            with self.subTest(skill=d.name):
                fm = frontmatter(d / "SKILL.md")
                self.assertTrue(fm.get("agent"), "fork needs agent:")
                model = fm.get("model", "")
                self.assertTrue(model in MODELS or model.startswith("claude-"), "bad model {!r}".format(model))
                self.assertEqual(fm.get("background"), "false", "callers need the result back")
                self.assertNotIn("AskUserQuestion", fm.get("allowed-tools", ""), "a fork can't ask the user")

    def test_bundled_files_are_referenced_through_plugin_variables(self):
        for p in SKILLS.rglob("SKILL.md"):
            text = p.read_text()
            with self.subTest(skill=p.parent.name):
                self.assertIsNone(re.search(r"\.agents/skills/[a-z-]+/(scripts|templates)/", text))
                self.assertIsNone(re.search(r"`skills/[a-z-]+/(scripts|templates)/", text),
                                  "use ${CLAUDE_SKILL_DIR} or ${CLAUDE_PLUGIN_ROOT}")


class CommandReferences(unittest.TestCase):
    def test_no_old_style_commands(self):
        for p in docs():
            if "migrations" in p.parts:
                continue  # migrations name the 0.x commands they replace
            with self.subTest(file=p.relative_to(ROOT).as_posix()):
                self.assertIsNone(re.search(r"/groove-[a-z]", p.read_text()), "use /groove:<name>")

    def test_no_router_style_commands(self):
        for p in docs():
            if "migrations" in p.parts:
                continue
            with self.subTest(file=p.relative_to(ROOT).as_posix()):
                self.assertIsNone(re.search(r"/groove [a-z]", p.read_text()), "the /groove router is gone; use /groove:<name>")

    def test_no_stale_agents_md_stubs(self):
        for p in docs():
            if "migrations" in p.parts:
                continue
            with self.subTest(file=p.relative_to(ROOT).as_posix()):
                self.assertIsNone(re.search(r"groove:(task|prime):start", p.read_text()), "groove stopped writing these AGENTS.md sections in 0.17")

    def test_every_command_resolves_to_a_skill(self):
        names = {d.name for d in skill_dirs()}
        for p in docs():
            for name, wildcard in COMMAND.findall(p.read_text()):
                if wildcard:
                    continue  # a family like /groove:task-*
                with self.subTest(file=p.relative_to(ROOT).as_posix(), command=name):
                    self.assertIn(name, names)

    def test_readme_lists_every_skill(self):
        names = {d.name for d in skill_dirs()}
        rows = set(TABLE_ROW.findall((ROOT / "README.md").read_text()))
        self.assertEqual(rows, names, "missing: {}, extra: {}".format(sorted(names - rows), sorted(rows - names)))

    def test_no_cursor_references(self):
        for p in docs():
            if "migrations" in p.parts:
                continue
            with self.subTest(file=p.relative_to(ROOT).as_posix()):
                self.assertNotIn("cursor", p.read_text().lower())


class TaskStore(unittest.TestCase):
    """groove 2.0 keeps tasks only in Backlog.md: nothing shipped may still use beans, Linear or gh."""

    def shipped(self):
        paths = [p for p in SKILLS.rglob("*") if p.is_file()] + [p for p in (ROOT / "hooks").rglob("*") if p.is_file()]
        paths += list((ROOT / "instructions").glob("*.md"))
        return [p for p in paths if not p.relative_to(SKILLS if SKILLS in p.parents else ROOT).parts[0].startswith("groovebook")]

    def test_no_beans_linear_or_gh(self):
        for p in self.shipped():
            if p.suffix == ".pyc":
                continue
            text = p.read_text()
            with self.subTest(file=p.relative_to(ROOT).as_posix()):
                self.assertIsNone(re.search(r"\bbeans\b", text, re.I), "beans was replaced by Backlog.md")
                self.assertIsNone(re.search(r"\blinear\b", text, re.I), "the linear task store is gone")
                self.assertIsNone(re.search(r"(^|[\s`(])gh\s", text, re.M), "only the groovebook skills use gh")

    def test_no_dropped_settings(self):
        dropped = r"\bgit\.(memory|tasks|hooks|\*)|list_limit|analyse_limit|review_days|worktree_root|git-activity-buffer"
        for p in self.shipped():
            if p.suffix == ".pyc" or p.name in ("admin-doctor", "SKILL.md") and p.parent.name in ("admin-doctor", "admin-config"):
                continue  # these two name the 1.x keys to flag or skip them
            with self.subTest(file=p.relative_to(ROOT).as_posix()):
                self.assertIsNone(re.search(dropped, p.read_text()), "groove 2.0 dropped this setting")

    def test_allowed_tools(self):
        for d in skill_dirs():
            tools = frontmatter(d / "SKILL.md").get("allowed-tools", "")
            with self.subTest(skill=d.name):
                for gone in ("Bash(beans:", "Bash(linear:"):
                    self.assertNotIn(gone, tools)
                if not d.name.startswith("groovebook"):
                    self.assertNotIn("Bash(gh:", tools)


class TaskProxy(unittest.TestCase):
    """#44: the task tool's name stays in the proxy and the few places where the tool itself matters."""

    ALLOWED = {"scripts/task.py", "scripts/task-adapter.md", "lib/groove.py",
               "skills/admin-install/SKILL.md", "skills/admin-install/scripts/install.py",
               "skills/admin-install/templates/backlog.config.yml",
               "skills/admin-doctor/SKILL.md", "skills/admin-doctor/scripts/doctor.py"}

    def test_the_tool_is_named_only_where_it_matters(self):
        paths = [p for p in SKILLS.rglob("*") if p.is_file() and p.suffix != ".pyc"]
        paths += [p for p in (ROOT / "hooks").rglob("*") if p.is_file()] + list((ROOT / "instructions").glob("*.md"))
        for p in paths:
            rel = p.relative_to(ROOT).as_posix()
            if rel in self.ALLOWED:
                continue
            # backlog.config.yml is the tool's config file: naming the file is fine, using the tool isn't
            text = p.read_text().replace("backlog.config.yml", "")
            with self.subTest(file=rel):
                self.assertIsNone(re.search(r"backlog", text, re.I),
                                  "use scripts/task.py (or /groove:task-create, /groove:task-list), not the tool")

    def test_skills_use_the_proxy(self):
        for d in skill_dirs():
            tools = frontmatter(d / "SKILL.md").get("allowed-tools", "")
            with self.subTest(skill=d.name):
                self.assertNotIn("Bash(backlog:", tools)


class Migrations(unittest.TestCase):
    def setUp(self):
        text = (MIGRATIONS / "index.md").read_text()
        self.rows = re.findall(r"^\| ([\d.]+) \| ([\d.]+) \| ([\w.-]+\.md) \|", text, re.M)

    def test_index_and_files_match(self):
        files = {p.name for p in MIGRATIONS.glob("*.md")} - {"index.md"}
        self.assertEqual({f for _, _, f in self.rows}, files)
        for frm, to, f in self.rows:
            self.assertEqual(f, "{}-to-{}.md".format(frm, to))

    def test_index_is_ordered_and_not_ahead_of_the_plugin(self):
        tos = [to for _, to, _ in self.rows]
        self.assertEqual(tos, sorted(tos, key=version_key))
        self.assertLessEqual(version_key(tos[-1]), version_key(plugin_version()))


class Changelog(unittest.TestCase):
    def test_current_version_is_released_or_pending(self):
        text = (ROOT / "CHANGELOG.md").read_text()
        self.assertIn("## [Unreleased]", text)
        if "## [{}]".format(plugin_version()) not in text:
            unreleased = text.split("## [Unreleased]", 1)[1].split("\n## [", 1)[0]
            self.assertTrue(unreleased.strip(), "plugin.json was bumped, so Unreleased needs the notes for it")


if __name__ == "__main__":
    unittest.main()
