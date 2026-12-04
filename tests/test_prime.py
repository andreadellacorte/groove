"""Run the prime script in fixture repos."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from helpers import INDEX_COMMIT_ALL, PRIME, make_repo


def prime(repo, *args):
    r = subprocess.run(["bash", str(PRIME), *args], cwd=str(repo), capture_output=True, text=True)
    return r.returncode, r.stdout


class Prime(unittest.TestCase):
    def test_plain_output(self):
        rc, out = prime(make_repo(INDEX_COMMIT_ALL))
        self.assertEqual(rc, 0)
        self.assertIn("# Groove Workflow Context", out)
        self.assertNotIn("## Keep track as you go", out)

    def test_json_mode(self):
        rc, out = prime(make_repo(INDEX_COMMIT_ALL), "--json")
        self.assertEqual(rc, 0)
        self.assertIn("Groove Workflow Context", json.loads(out)["additional_context"])

    def test_keep_track_rule_when_the_gate_is_installed(self):
        repo = make_repo(INDEX_COMMIT_ALL.replace("---\n", "---\ngraph:\n  path: graph/\n", 1))
        hooks = repo / ".groove" / "hooks" / "claude"
        hooks.mkdir(parents=True)
        (hooks / "worklog-gate.sh").write_text("#!/usr/bin/env bash\n")
        _, out = prime(repo)
        block = out.split("## Keep track as you go", 1)[1].split("\n## ", 1)[0]
        self.assertIn("graph/", block)
        self.assertLess(block.index("graph/"), block.index("Skip this only"), "the graph line belongs with the steps")

    def test_without_index(self):
        rc, out = prime(Path(tempfile.mkdtemp()))
        self.assertEqual(rc, 0)
        self.assertIn("not found", out)


if __name__ == "__main__":
    unittest.main()
