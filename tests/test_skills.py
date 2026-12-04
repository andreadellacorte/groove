"""Static checks on skills, command tables, migrations and the changelog."""
import json
import re
import unittest

from helpers import ROOT, SKILLS, frontmatter

MODELS = {"haiku", "sonnet", "opus", "fable", "inherit"}
TABLE_ROW = re.compile(r"^\| `(/groove-[a-z-]+)", re.M)


def skill_dirs():
    return sorted(p for p in SKILLS.iterdir() if (p / "SKILL.md").exists())


def version_key(v):
    return tuple(int(x) for x in v.split("."))


class SkillFrontmatter(unittest.TestCase):
    def test_every_skill_has_valid_frontmatter(self):
        for d in skill_dirs():
            with self.subTest(skill=d.name):
                fm = frontmatter(d / "SKILL.md")
                self.assertIsNotNone(fm, "missing frontmatter")
                self.assertEqual(fm.get("name"), d.name, "name must match the folder")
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
                self.assertTrue(model in MODELS or model.startswith("claude-"), f"bad model {model!r}")
                self.assertEqual(fm.get("background"), "false", "callers need the result back")
                self.assertNotIn("AskUserQuestion", fm.get("allowed-tools", ""), "a fork can't ask the user")

    def test_no_cursor_references_in_skills(self):
        for p in SKILLS.rglob("*"):
            if p.is_file() and "migrations" not in p.parts and p.suffix in {".md", ".sh"}:
                with self.subTest(file=str(p.relative_to(ROOT))):
                    self.assertNotIn("cursor", p.read_text().lower())


class CommandTables(unittest.TestCase):
    def test_tables_list_every_skill(self):
        dirs = {"/" + d.name for d in skill_dirs() if d.name != "groove"}
        for rel in ["README.md", "skills/groove/SKILL.md", "skills/groove-admin-help/SKILL.md"]:
            with self.subTest(table=rel):
                rows = set(TABLE_ROW.findall((ROOT / rel).read_text()))
                self.assertEqual(rows, dirs, f"missing: {sorted(dirs - rows)}, extra: {sorted(rows - dirs)}")


class Migrations(unittest.TestCase):
    def setUp(self):
        self.mdir = SKILLS / "groove" / "migrations"
        text = (self.mdir / "index.md").read_text()
        self.rows = re.findall(r"^\| ([\d.]+) \| ([\d.]+) \| ([\w.-]+\.md) \|", text, re.M)

    def test_index_and_files_match(self):
        files = {p.name for p in self.mdir.glob("*.md")} - {"index.md"}
        listed = {f for _, _, f in self.rows}
        self.assertEqual(listed, files)
        for frm, to, f in self.rows:
            self.assertEqual(f, f"{frm}-to-{to}.md")

    def test_index_is_ordered_and_not_ahead_of_the_skill_version(self):
        tos = [to for _, to, _ in self.rows]
        self.assertEqual(tos, sorted(tos, key=version_key))
        version = frontmatter(SKILLS / "groove" / "SKILL.md")
        meta = re.search(r'version:\s*"([\d.]+)"', (SKILLS / "groove" / "SKILL.md").read_text()).group(1)
        self.assertLessEqual(version_key(tos[-1]), version_key(meta))


class Changelog(unittest.TestCase):
    def test_unreleased_and_current_version_headings(self):
        text = (ROOT / "CHANGELOG.md").read_text()
        self.assertIn("## [Unreleased]", text)
        meta = re.search(r'version:\s*"([\d.]+)"', (SKILLS / "groove" / "SKILL.md").read_text()).group(1)
        self.assertIn(f"## [{meta}]", text, "the released version needs a changelog section")


class LockFile(unittest.TestCase):
    def test_skills_lock_parses(self):
        json.loads((ROOT / "skills-lock.json").read_text())


if __name__ == "__main__":
    unittest.main()
