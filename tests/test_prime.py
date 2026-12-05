"""The SessionStart hook (also /groove:prime --text) in fixture repos."""
import json
import os
import re
import unittest

from helpers import INDEX, SESSION_START, make_repo, run_hook, with_section

BUDGET = 3000  # groove's own text: rules plus status lines, identity excluded


def context(repo, env=None):
    r = run_hook(SESSION_START, {}, repo, env)
    if not r.stdout.strip():
        return ""
    return json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]


class SessionStart(unittest.TestCase):
    def test_json_output(self):
        r = run_hook(SESSION_START, {}, make_repo())
        data = json.loads(r.stdout)
        self.assertEqual(data["hookSpecificOutput"]["hookEventName"], "SessionStart")
        self.assertIn("# groove", data["hookSpecificOutput"]["additionalContext"])

    def test_text_mode(self):
        r = run_hook(SESSION_START, {}, make_repo(), args=["--text"])
        self.assertIn("# groove", r.stdout)

    def test_silent_outside_groove_repos(self):
        self.assertEqual(run_hook(SESSION_START, {}, make_repo(index_md=None)).stdout.strip(), "")

    def test_survives_any_missing_config_key(self):
        lines = INDEX.strip().splitlines()
        for i, line in enumerate(lines):
            if line == "---":
                continue
            with self.subTest(removed=line):
                repo = make_repo("\n".join(lines[:i] + lines[i + 1:]) + "\n")
                self.assertIn("# groove", context(repo))

    def test_keep_track_rule_only_when_the_gate_is_on(self):
        self.assertNotIn("Keep track as you go", context(make_repo()))
        for mode, phrase in [("on", "only uncommitted groove files"), ("strict", "any uncommitted file")]:
            with self.subTest(mode=mode):
                text = context(make_repo(with_section(INDEX, "worklog:\n  gate: " + mode)))
                self.assertIn("Keep track as you go", text)
                self.assertIn(phrase, text)

    def test_graph_line_sits_with_the_steps(self):
        index = with_section(with_section(INDEX, "worklog:\n  gate: on"), "graph:\n  path: graph/")
        text = context(make_repo(index))
        block = text.split("## Keep track as you go", 1)[1]
        self.assertLess(block.index("graph/"), block.index("Skip this only"))

    def test_identity_loads_once(self):
        repo = make_repo()
        (repo / ".groove" / "IDENTITY.md").write_text("# Identity\nI run the platform team.\n")
        self.assertIn("I run the platform team.", context(repo))
        (repo / "CLAUDE.md").write_text("# Rules\n\n@.groove/IDENTITY.md\n")
        self.assertNotIn("I run the platform team.", context(repo), "CLAUDE.md already imports it")

    def test_legacy_setup_is_flagged(self):
        repo = make_repo(INDEX.replace("groove-version: 1.0.0", "groove-version: 0.23.1"))
        self.assertIn("/groove:admin-update", context(repo))
        repo = make_repo()
        (repo / ".agents" / "skills" / "groove-daily-start").mkdir(parents=True)
        self.assertIn("/groove:admin-update", context(repo))

    def test_task_counts_come_from_the_files(self):
        repo = make_repo(INDEX.replace("storage: none", "storage: backlog"))
        tasks = repo / ".groove" / "tasks" / "tasks"
        tasks.mkdir(parents=True)
        for i, status in enumerate(["In Progress", "To Do", "To Do", "Done"]):
            (tasks / "grv-000{} - t.md".format(i)).write_text("---\nid: GRV-000{}\nstatus: {}\n---\n".format(i, status))
        self.assertIn("Tasks: 1 In Progress, 2 To Do", context(repo, {"PATH": "/usr/bin:/bin"}))

    def test_removed_task_stores_point_to_the_migration(self):
        for storage in ("beans", "linear", "github"):
            with self.subTest(storage=storage):
                repo = make_repo(INDEX.replace("storage: none", "storage: " + storage))
                self.assertIn("isn't supported since groove 2.0", context(repo))

    def test_groove_text_stays_within_budget(self):
        index = with_section(with_section(INDEX, "worklog:\n  gate: strict"), "graph:\n  path: graph/")
        repo = make_repo(index)
        (repo / ".groove" / ".cache").mkdir()
        (repo / ".groove" / ".cache" / "pending-capture.md").write_text("# Pending capture — 2026-12-04 10:00\n")
        text = context(repo)
        self.assertLess(len(text), BUDGET, "groove's session text is {} characters".format(len(text)))

    def test_no_network_calls(self):
        source = SESSION_START.read_text()
        for word in ("urllib", "http", "socket", "curl", "requests"):
            with self.subTest(word=word):
                self.assertIsNone(re.search(r"\b" + word + r"\b", source))


if __name__ == "__main__":
    unittest.main()
