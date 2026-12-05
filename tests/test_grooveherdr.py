"""grooveherdr, the second plugin in this repo (grooveherdr/): manifests, skills and the scripts it ships."""
import json
import os
import py_compile
import re
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path

from helpers import ROOT, frontmatter

HERDR = ROOT / "grooveherdr"
SCRIPTS = HERDR / "scripts"
FIXTURES = ROOT / "tests" / "fixtures" / "herdr-0.9.5"


def git(cwd, *args):
    subprocess.run(["git", "-C", str(cwd)] + list(args), check=True, capture_output=True, text=True)


def make_repo(path, index, extra=None):
    path.mkdir(parents=True)
    git(path, "init", "-q", "-b", "main")
    git(path, "config", "user.email", "t@example.com")
    git(path, "config", "user.name", "t")
    (path / ".groove").mkdir()
    (path / ".groove" / "index.md").write_text(index)
    for rel, text in (extra or {}).items():
        (path / rel).parent.mkdir(parents=True, exist_ok=True)
        (path / rel).write_text(text)
    git(path, "add", "-A")
    git(path, "commit", "-qm", "init")


def fixture(name, mapping):
    text = (FIXTURES / name).read_text()
    for key, value in mapping.items():
        text = text.replace("{" + key + "}", str(value))
    return text


class Manifests(unittest.TestCase):
    def test_plugin_marketplace_and_herdr_manifest_agree(self):
        plugin = json.loads((HERDR / ".claude-plugin" / "plugin.json").read_text())
        market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text())
        self.assertEqual(plugin["name"], "grooveherdr")
        self.assertRegex(plugin["version"], r"^\d+\.\d+\.\d+$")
        entry = [p for p in market["plugins"] if p["name"] == "grooveherdr"]
        self.assertEqual(len(entry), 1)
        self.assertEqual(entry[0]["source"], "./grooveherdr")
        toml = (HERDR / "herdr-plugin.toml").read_text()
        self.assertRegex(toml, r'(?m)^id = "grooveherdr"$')
        self.assertIn('version = "{}"'.format(plugin["version"]), toml, "herdr-plugin.toml and plugin.json versions differ")
        for script in re.findall(r'"(scripts/[\w.-]+)"', toml):
            self.assertTrue((HERDR / script).is_file(), script)

    def test_groove_itself_is_unchanged_at_the_root(self):
        market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text())
        self.assertEqual([p["source"] for p in market["plugins"] if p["name"] == "groove"], ["./"])


class Skills(unittest.TestCase):
    def test_skills_have_frontmatter_and_use_plugin_paths(self):
        dirs = sorted(p for p in (HERDR / "skills").iterdir() if (p / "SKILL.md").exists())
        self.assertEqual([d.name for d in dirs], ["status", "upgrade"])
        for d in dirs:
            with self.subTest(skill=d.name):
                fm = frontmatter(d / "SKILL.md")
                self.assertEqual(fm.get("name"), d.name)
                self.assertTrue(fm.get("description"))
                text = (d / "SKILL.md").read_text()
                for script in re.findall(r"\$\{CLAUDE_PLUGIN_ROOT\}/(scripts/[\w.-]+)", text):
                    self.assertTrue((HERDR / script).is_file(), script)
                for name in re.findall(r"/groove:([a-z][a-z-]*)", text):
                    self.assertTrue((ROOT / "skills" / name / "SKILL.md").is_file(), "/groove:" + name)

    def test_scripts_parse_on_python_39(self):
        for f in sorted(SCRIPTS.glob("*.py")):
            with self.subTest(script=f.name):
                py_compile.compile(str(f), doraise=True)
                if sys.version_info >= (3, 8):
                    import ast
                    ast.parse(f.read_text(), feature_version=(3, 9))


class Groovespaces(unittest.TestCase):
    """groovespaces.py against real herdr 0.9.5 output (tests/fixtures/herdr-0.9.5), with fixture repos."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        t = self.tmp
        make_repo(t / "hub", "---\ngroove-version: 2.1.0\nherdr:\n  enabled: on\n---\n", {
            "backlog.config.yml": 'task_prefix: "HB"\n',
            ".groove/tasks/tasks/hb-1 - One.md": "---\nid: HB-1\nstatus: To Do\n---\n",
            ".groove/tasks/tasks/hb-2 - Two.md": "---\nid: HB-2\nstatus: In Progress\n---\n",
        })
        git(t / "hub", "worktree", "add", "-q", "-b", "hb-1-one", str(t / "hub-wt"))
        make_repo(t / "old", "---\ngroove-version: 1.0.1\n---\n", {
            ".beans.yml": "beans:\n    path: .groove/tasks\n    prefix: OL-\n",
            ".groove/tasks/ol-a1b2--one.md": "---\ntitle: One\nstatus: todo\n---\n",
        })
        make_repo(t / "seen", "---\ngroove-version: 2.1.0\n---\n")
        (t / "plain").mkdir()
        mapping = {"HUB": t / "hub", "WORKTREE": t / "hub-wt", "OTHER": t / "old", "PLAIN": t / "plain"}
        (t / "panes.json").write_text(fixture("pane-list.json", mapping))
        (t / "workspaces.json").write_text(fixture("workspace-list.json", mapping))
        (t / "session.json").write_text(json.dumps({"workspaces": [{"tabs": [{"panes": {"1": {"cwd": str(t / "old")}}}]}]}))
        proj = t / "claude" / "projects" / "-seen"
        proj.mkdir(parents=True)
        (proj / "s1.jsonl").write_text(json.dumps({"type": "user", "cwd": str(t / "seen")}) + "\n")
        plugins = t / "claude" / "plugins"
        for v in ("1.0.2", "2.1.0"):
            (plugins / "cache" / "groove" / "groove" / v).mkdir(parents=True)
        (plugins / "installed_plugins.json").write_text(json.dumps({"version": 2, "plugins": {"groove@groove": [
            {"scope": "project", "projectPath": str((t / "hub").resolve()), "version": "2.1.0"},
            {"scope": "project", "projectPath": str((t / "old").resolve()), "version": "1.0.2"},
        ]}}))
        self.base = [sys.executable, str(SCRIPTS / "groovespaces.py"), "--json", "--include-temp",
                     "--claude-dir", str(t / "claude"), "--registry", str(t / "registry.json")]

    def report(self, *extra):
        p = subprocess.run(self.base + list(extra), capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        return {g["name"]: g for g in json.loads(p.stdout)["groovespaces"]}

    def test_finds_groovespaces_from_live_panes_saved_session_and_history(self):
        t = self.tmp
        gs = self.report("--panes", str(t / "panes.json"), "--workspaces", str(t / "workspaces.json"),
                         "--session-file", str(t / "session.json"))
        self.assertEqual(sorted(gs), ["hub", "old", "seen"])
        hub, old = gs["hub"], gs["old"]
        self.assertEqual(hub["panes"], 2, "the worktree's pane belongs to the hub")
        self.assertEqual(hub["spaces"], ["Area two"])
        self.assertEqual(hub["tasks"], {"To Do": 1, "In Progress": 1})
        self.assertEqual(hub["needs_upgrade"], [])
        self.assertEqual(old["agents"]["idle"], 1)
        self.assertEqual(old["task_store"], "beans")
        self.assertIn("plugin 1.0.2 → 2.1.0", old["needs_upgrade"])
        self.assertTrue(any("beans" in n for n in old["needs_upgrade"]))
        self.assertTrue(old["plugin_available_path"].endswith("2.1.0"))

    def test_registry_keeps_groovespaces_and_forget_drops_one(self):
        t = self.tmp
        self.report("--panes", str(t / "panes.json"), "--workspaces", str(t / "workspaces.json"),
                    "--session-file", str(t / "session.json"))
        later = self.report("--no-live", "--no-history")
        self.assertEqual(sorted(later), ["hub", "old", "seen"])
        after = self.report("--no-live", "--no-history", "--forget", str(t / "seen"))
        self.assertEqual(sorted(after), ["hub", "old"])

    def test_temp_folders_are_skipped_by_default(self):
        t = self.tmp
        cmd = [a for a in self.base if a != "--include-temp"] + ["--panes", str(t / "panes.json"),
                                                                  "--session-file", str(t / "session.json")]
        p = subprocess.run(cmd, capture_output=True, text=True)
        names = [g["name"] for g in json.loads(p.stdout)["groovespaces"]]
        if str(t.resolve()).startswith(("/tmp/", "/private/tmp/", "/var/folders/", "/private/var/folders/")) \
                or str(t.resolve()).startswith(os.path.realpath(os.environ.get("TMPDIR") or "/tmp")):
            self.assertEqual(names, [])


class CheckResume(unittest.TestCase):
    def test_counts_agents_with_groove_context_after_the_restart(self):
        t = Path(tempfile.mkdtemp())
        make_repo(t / "hub", "---\ngroove-version: 2.1.0\n---\n")
        since = time.time()
        stamp = datetime.fromtimestamp(since + 5, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        old = datetime.fromtimestamp(since - 600, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        proj = t / "claude" / "projects" / "-hub"
        proj.mkdir(parents=True)
        entry = {"type": "attachment", "attachment": {"hookName": "SessionStart:resume",
                 "content": "This repo uses groove"}, "timestamp": stamp}
        (proj / "a1.jsonl").write_text(json.dumps(entry) + "\n")
        before = dict(entry, timestamp=old)
        (proj / "a2.jsonl").write_text(json.dumps(before) + "\n")
        turn = {"type": "user", "message": {"content": "hi"}, "timestamp": stamp}
        (proj / "a3.jsonl").write_text(json.dumps(before) + "\n" + json.dumps(turn) + "\n")
        agents = {"result": {"agents": [
            {"agent": "claude", "name": "fresh", "cwd": str(t / "hub"), "agent_session": {"value": "a1"}},
            {"agent": "claude", "name": "waiting", "cwd": str(t / "hub"), "agent_session": {"value": "a2"}},
            {"agent": "claude", "name": "stale", "cwd": str(t / "hub"), "agent_session": {"value": "a3"}},
        ]}}
        (t / "agents.json").write_text(json.dumps(agents))
        p = subprocess.run([sys.executable, str(SCRIPTS / "check_resume.py"), "--json", "--since", str(since),
                            "--agents", str(t / "agents.json"), "--claude-dir", str(t / "claude")],
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        result = json.loads(p.stdout)["groovespaces"][str((t / "hub").resolve())]
        self.assertEqual(result["fresh"], 1)
        self.assertEqual(result["no_turn_yet"], ["waiting"], "no entry since the restart: not known yet")
        self.assertEqual(result["stale"], ["stale"], "a turn since the restart without groove's context")


class RestartHerdr(unittest.TestCase):
    def test_dry_run_names_the_session_and_changes_nothing(self):
        t = Path(tempfile.mkdtemp())
        stub = t / "bin" / "herdr"
        stub.parent.mkdir()
        stub.write_text("#!/bin/sh\necho '{\"sessions\":[{\"default\":false,\"name\":\"work\",\"running\":true,"
                        "\"socket_path\":\"/x/work.sock\"}]}'\n")
        stub.chmod(0o755)
        env = dict(os.environ, PATH="{}:{}".format(stub.parent, os.environ["PATH"]), HERDR_SOCKET_PATH="/x/work.sock",
                   XDG_STATE_HOME=str(t / "state"))
        p = subprocess.run([sys.executable, str(SCRIPTS / "restart_herdr.py"), "--dry-run"], capture_output=True,
                           text=True, env=env)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("session work", p.stdout)
        self.assertIn("herdr --session work server", p.stdout)
        self.assertFalse((t / "state" / "grooveherdr" / "last-restart.json").exists())


if __name__ == "__main__":
    unittest.main()
