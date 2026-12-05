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

# grooveherdr's scripts keep state (the registry, the board's seen marks, the watch) in a state folder: point every
# script these tests run at a throwaway one, so a local test run never writes into the real one.
os.environ["HERDR_PLUGIN_STATE_DIR"] = tempfile.mkdtemp(prefix="grooveherdr-state-")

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
        self.assertEqual([d.name for d in dirs], ["status", "upgrade", "watch"])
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
        # grooveherdr's scripts, and the groove × herdr check (tests/herdr/run.py, run by hand, never by CI)
        for f in sorted(SCRIPTS.glob("*.py")) + [ROOT / "tests" / "herdr" / "run.py"]:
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

    def test_line_for_the_tab_bar(self):
        t = self.tmp
        p = subprocess.run(self.base[:2] + ["--line", "--include-temp", "--claude-dir", str(t / "claude"),
                                            "--registry", str(t / "registry.json"), "--panes", str(t / "panes.json"),
                                            "--workspaces", str(t / "workspaces.json")], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.strip(), "groove · old behind")

    def test_registry_keeps_groovespaces_and_forget_drops_one(self):
        t = self.tmp
        self.report("--panes", str(t / "panes.json"), "--workspaces", str(t / "workspaces.json"),
                    "--session-file", str(t / "session.json"))
        later = self.report("--no-live", "--no-history")
        self.assertEqual(sorted(later), ["hub", "old", "seen"])
        after = self.report("--no-live", "--no-history", "--forget", str(t / "seen"))
        self.assertEqual(sorted(after), ["hub", "old"])

    def test_forget_is_for_good_until_unforget(self):
        """#49: --forget used to last until the next run that read history, which listed the groovespace again."""
        t = self.tmp
        full = ("--panes", str(t / "panes.json"), "--workspaces", str(t / "workspaces.json"),
                "--session-file", str(t / "session.json"))
        self.assertIn("seen", self.report(*full))
        self.assertNotIn("seen", self.report("--forget", str(t / "seen"), *full))
        self.assertNotIn("seen", self.report(*full), "history (seen's transcript) doesn't bring it back")
        registry = json.loads((t / "registry.json").read_text())
        self.assertEqual(registry["forgotten"], [str((t / "seen").resolve())])
        self.assertIn("seen", self.report("--unforget", str(t / "seen"), *full))
        self.assertEqual(json.loads((t / "registry.json").read_text())["forgotten"], [])

    def test_temp_folders_are_skipped_by_default(self):
        t = self.tmp
        cmd = [a for a in self.base if a != "--include-temp"] + ["--panes", str(t / "panes.json"),
                                                                  "--session-file", str(t / "session.json")]
        p = subprocess.run(cmd, capture_output=True, text=True)
        names = [g["name"] for g in json.loads(p.stdout)["groovespaces"]]
        if str(t.resolve()).startswith(("/tmp/", "/private/tmp/", "/var/folders/", "/private/var/folders/")) \
                or str(t.resolve()).startswith(os.path.realpath(os.environ.get("TMPDIR") or "/tmp")):
            self.assertEqual(names, [])


class ScratchFolders(unittest.TestCase):
    """#49: groovespaces in the cache folder (the groove × herdr check's fixture lives in ~/.cache) aren't listed."""

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        import groovespaces
        self.g = groovespaces
        self.saved = {k: os.environ.get(k) for k in ("XDG_CACHE_HOME", "TMPDIR")}
        os.environ["TMPDIR"] = "/nonexistent-tmp"

    def tearDown(self):
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def test_cache_folder_counts_as_scratch(self):
        os.environ["XDG_CACHE_HOME"] = "/home/someone/.cache"
        self.assertTrue(self.g.is_temp("/home/someone/.cache/groove-herdr-check/fixture"))
        self.assertFalse(self.g.is_temp("/home/someone/.cache-not/hub"), "a prefix of a name isn't the folder")
        self.assertFalse(self.g.is_temp("/home/someone/work/hub"))
        os.environ.pop("XDG_CACHE_HOME")
        self.assertTrue(self.g.is_temp(os.path.expanduser("~/.cache/groove-herdr-check/fixture")), "the default")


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
        self.assertIn("then start the grooveherdr board again", p.stdout, "herdr's restore doesn't re-run the board (#50)")
        self.assertFalse((t / "state" / "grooveherdr" / "last-restart.json").exists())
        p = subprocess.run([sys.executable, str(SCRIPTS / "restart_herdr.py"), "--dry-run", "--no-board"],
                           capture_output=True, text=True, env=env)
        self.assertNotIn("board", p.stdout.split("; log:")[0])


def report_with(states):
    """A minimal groovespaces report: one groovespace with one agent per state, in two spaces."""
    agents = [{"pane_id": "w1:p{}".format(i), "workspace": "Area {}".format(i % 2 + 1), "agent": "claude",
               "state": st, "title": "thread {}".format(i)} for i, st in enumerate(states)]
    return {"herdr": {"live": True}, "notes": [], "other_agents": [
        {"pane_id": "w9:p1", "workspace": "Elsewhere", "agent": "claude", "state": "working", "title": "outside"}],
        "groovespaces": [{"name": "hub", "groove_version": "2.1.1", "tasks": {"To Do": 2}, "daily_log_today": True,
                          "needs_upgrade": [], "uncommitted": 0, "agents_detail": agents}]}


class Board(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        import board
        self.board = board

    def test_needs_you_lists_blocked_then_done_and_selection_starts_there(self):
        model = self.board.build_model(report_with(["idle", "done", "working", "blocked", "idle"]))
        self.assertEqual([a["state"] for a in model["needs_you"]], ["blocked", "done"])
        self.assertEqual([a["title"] for a in model["order"][:2]], ["thread 3", "thread 1"])
        self.assertEqual(len(model["order"]), 6, "every agent once, including the one outside groovespaces")
        self.assertEqual([s["name"] for s in model["sections"]], ["hub", "outside groovespaces"])
        self.assertEqual([sp["space"] for sp in model["sections"][0]["spaces"]], ["Area 1", "Area 2"])

    def test_text_render_and_once_mode(self):
        model = self.board.build_model(report_with(["blocked", "idle"]))
        text = self.board.render_text(model)
        self.assertIn("NEEDS YOU", text)
        self.assertIn("? blocked", text)
        self.assertIn("hub  groove 2.1.1", text)
        t = Path(tempfile.mkdtemp())
        (t / "report.json").write_text(json.dumps(report_with(["done"])))
        p = subprocess.run([sys.executable, str(SCRIPTS / "board.py"), "--once", "--report", str(t / "report.json")],
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("✓ done", p.stdout)


class Space(unittest.TestCase):
    def test_layout_is_chat_beside_board(self):
        cfg = tempfile.mkdtemp()
        p = subprocess.run([sys.executable, str(SCRIPTS / "space.py"), "layout", "--home", "/tmp"],
                           capture_output=True, text=True, env=dict(os.environ, HERDR_PLUGIN_CONFIG_DIR=cfg))
        self.assertEqual(p.returncode, 0, p.stderr)
        root = json.loads(p.stdout)
        self.assertEqual(root["type"], "split")
        self.assertEqual(root["first"]["label"], "chat")
        self.assertNotIn("command", root["first"], "the chat pane is a shell the Claude session starts in")
        self.assertEqual(root["second"]["label"], "board")
        self.assertEqual(root["second"]["command"], [os.path.join(cfg, "run"), "board.py"],
                         "the board runs through the runner, not the plugin's install path")


FAKE_HERDR = """#!{python}
# A stand-in for herdr for space.py board: a grooveherdr space (w1) with chat and board panes. state.json says
# whether the space and the board pane exist yet (board_after: the board pane appears on that `pane list` call)
# and whether board.py runs. Every call is logged to calls.log.
import json, os, sys
here = os.path.dirname(os.path.abspath(__file__))
state_path = os.path.join(here, "state.json")
st = json.load(open(state_path))
args = sys.argv[1:]
with open(os.path.join(here, "calls.log"), "a") as f:
    f.write(" ".join(args) + "\\n")
def out(result):
    print(json.dumps({{"result": result}}))
if args[:2] == ["workspace", "list"]:
    out({{"workspaces": [{{"workspace_id": "w1", "label": "grooveherdr"}}] if st["space"] else []}})
elif args[:2] == ["pane", "list"]:
    st["pane_lists"] = st.get("pane_lists", 0) + 1
    panes = [{{"pane_id": "w1:p1", "label": "chat"}}]
    if st["pane_lists"] >= st.get("board_after", 1):
        panes.append({{"pane_id": "w1:p2", "label": "board"}})
    out({{"panes": panes}})
elif args[:2] == ["pane", "process-info"]:
    argv = ["python3", "/x/scripts/board.py"] if st["running"] else ["zsh"]
    out({{"process_info": {{"foreground_processes": [{{"argv": argv}}]}}}})
elif args[:2] == ["pane", "run"]:
    st["running"] = True
    out({{"type": "ok"}})
else:
    out({{"type": "ok"}})
json.dump(st, open(state_path, "w"))
"""


class SpaceBoard(unittest.TestCase):
    """space.py board starts only the board: never the chat's Claude session, never a space (#50)."""

    def board(self, state, *args):
        t = Path(tempfile.mkdtemp())
        (t / "bin").mkdir()
        stub = t / "bin" / "herdr"
        stub.write_text(FAKE_HERDR.format(python=sys.executable))
        stub.chmod(0o755)
        (t / "bin" / "state.json").write_text(json.dumps(state))
        env = dict(os.environ, PATH="{}:{}".format(stub.parent, os.environ["PATH"]),
                   HERDR_PLUGIN_CONFIG_DIR=str(t / "cfg"))
        p = subprocess.run([sys.executable, str(SCRIPTS / "space.py"), "board"] + list(args), capture_output=True,
                           text=True, env=env, timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr)
        calls = (t / "bin" / "calls.log").read_text().splitlines()
        for c in calls:
            self.assertFalse(c.startswith(("agent", "workspace create")), "board touched more than the board: " + c)
        return json.loads(p.stdout), calls

    def test_restarts_a_board_that_isnt_running(self):
        result, calls = self.board({"space": True, "running": False})
        self.assertEqual(result, {"space": "w1", "board": "restarted"})
        self.assertTrue(any(c.startswith("pane run w1:p2") and c.endswith("board.py") for c in calls), calls)

    def test_leaves_a_running_board_alone(self):
        result, calls = self.board({"space": True, "running": True})
        self.assertEqual(result["board"], "running")
        self.assertFalse(any(c.startswith("pane run") for c in calls))

    def test_no_space_creates_nothing(self):
        result, _ = self.board({"space": False, "running": False})
        self.assertEqual(result, {"space": None, "board": "no grooveherdr space"})

    def test_waits_for_the_board_pane_to_come_back(self):
        """Right after a restart herdr may not have restored the board pane yet."""
        result, _ = self.board({"space": True, "running": False, "board_after": 3}, "--wait", "10")
        self.assertEqual(result["board"], "restarted")
        result, _ = self.board({"space": True, "running": False, "board_after": 99})
        self.assertEqual(result["board"], "no board pane", "without --wait it answers at once")


def watch_report(agents, behind=None, other=()):
    """A groovespaces report for the watch: one groovespace `hub` with these agents (pane, state, seq[, name])."""
    return {"groovespaces": [{"name": "hub", "needs_upgrade": list(behind or []), "agents_detail": [
        {"pane_id": p, "workspace": "Area one", "agent": "claude", "state": st, "completion_seq": seq,
         "name": rest[0] if rest else "", "title": "thread " + p} for p, st, seq, *rest in agents]}],
        "other_agents": list(other)}


class Watch(unittest.TestCase):
    """watch.py: what changed since the last check (#53)."""

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        import watch
        self.w = watch
        self.cfg = {"follow": [], "repos": [], "enabled": True}

    def snap(self, *agents, behind=None, other=(), own=None, prs=None, board=""):
        return self.w.snapshot(watch_report(agents, behind, other), self.cfg, own, prs, board)

    def kinds(self, old, new):
        return [(e["kind"], e.get("pane") or e.get("groovespace") or e.get("number")) for e in self.w.diff(old, new)]

    def test_first_check_is_a_baseline(self):
        self.assertEqual(self.w.diff(None, self.snap(("w1:p1", "blocked", 3))), [])

    def test_a_turn_finished_while_idle_is_reported(self):
        """The bug: idle before and after, because the agent went idle → working → idle between two checks."""
        old = self.snap(("w1:p1", "idle", 4))
        new = self.snap(("w1:p1", "idle", 6))
        events = self.w.diff(old, new)
        self.assertEqual([(e["kind"], e["state"]) for e in events], [("finished", "idle")])
        self.assertIn("finished  hub · Area one · thread w1:p1 [w1:p1], now idle", self.w.describe(events[0]))
        self.assertEqual(self.w.diff(new, new), [], "the same turn isn't reported twice")

    def test_a_first_finished_turn_counts(self):
        """herdr leaves completion_seq out until the first finished turn: absent is 0."""
        self.assertEqual(self.kinds(self.snap(("w1:p1", "idle", 0)), self.snap(("w1:p1", "idle", 4))),
                         [("finished", "w1:p1")])

    def test_after_a_herdr_restart_numbers_start_again(self):
        self.assertEqual(self.w.diff(self.snap(("w1:p1", "idle", 12)), self.snap(("w1:p1", "idle", 0))), [])
        self.assertEqual(self.w.diff(self.snap(("w1:p1", "idle", 12)), self.snap(("w1:p1", "idle", 6))), [],
                         "a lower number is a new baseline, not a turn")

    def test_new_agents_are_a_baseline_unless_blocked(self):
        old = self.snap(("w1:p1", "idle", 1))
        new = self.snap(("w1:p1", "idle", 1), ("w1:p2", "idle", 9), ("w1:p3", "blocked", 2))
        self.assertEqual(self.kinds(old, new), [("blocked", "w1:p3")])

    def test_blocked_is_reported_once(self):
        old = self.snap(("w1:p1", "working", 1))
        new = self.snap(("w1:p1", "blocked", 1))
        self.assertEqual(self.kinds(old, new), [("blocked", "w1:p1")])
        self.assertEqual(self.w.diff(new, new), [])

    def test_never_reports_the_grooveherdr_or_its_own_pane(self):
        old = self.snap(("w1:p1", "idle", 1, "grooveherdr"), ("w1:p2", "idle", 1), own="w1:p2")
        new = self.snap(("w1:p1", "idle", 5, "grooveherdr"), ("w1:p2", "idle", 5), own="w1:p2")
        self.assertEqual(self.w.diff(old, new), [])
        self.assertEqual(new["agents"], {})

    def test_agents_outside_groovespaces_only_when_followed(self):
        t = Path(tempfile.mkdtemp())
        (t / "repo" / "sub").mkdir(parents=True)
        other = [{"pane_id": "w2:p1", "workspace": "Elsewhere", "state": "idle", "completion_seq": 2,
                  "cwd": str(t / "repo" / "sub"), "title": "release"},
                 {"pane_id": "w2:p2", "workspace": "Elsewhere", "state": "idle", "completion_seq": 2,
                  "cwd": str(t / "unrelated"), "title": "other"}]
        self.assertEqual(self.snap(other=other)["agents"], {})
        self.cfg["follow"] = [str(t / "repo")]
        agents = self.snap(other=other)["agents"]
        self.assertEqual(list(agents), ["w2:p1"])
        self.assertTrue(agents["w2:p1"]["followed"])

    def test_groovespace_newly_behind_and_gone_agents(self):
        old = self.snap(("w1:p1", "idle", 1), ("w1:p2", "idle", 1))
        new = self.snap(("w1:p1", "idle", 1), behind=["plugin 2.1.3 → 2.2.0"])
        self.assertEqual(self.kinds(old, new), [("behind", "hub"), ("gone", "w1:p2")])
        self.assertEqual(self.w.diff(new, new), [])

    def test_pull_requests(self):
        rows = self.w.pr_rows([
            {"number": 1, "title": "ready", "isDraft": False, "mergeable": "MERGEABLE",
             "statusCheckRollup": [{"conclusion": "SUCCESS"}, {"conclusion": "SKIPPED"}]},
            {"number": 2, "title": "running", "isDraft": False, "mergeable": "MERGEABLE",
             "statusCheckRollup": [{"status": "IN_PROGRESS", "conclusion": ""}]},
            {"number": 3, "title": "red", "isDraft": False, "mergeable": "MERGEABLE",
             "statusCheckRollup": [{"conclusion": "FAILURE"}]},
            {"number": 4, "title": "draft", "isDraft": True, "mergeable": "MERGEABLE", "statusCheckRollup": []}])
        self.assertEqual({n: r["verdict"] for n, r in rows.items()},
                         {"1": "ready", "2": "pending", "3": "failing", "4": "pending"})
        first = self.snap(prs={"o/r": {"2": {"title": "running", "verdict": "pending"}}})
        self.assertEqual(self.w.diff(self.snap(), first), [], "a newly followed repository is a baseline")
        then = self.snap(prs={"o/r": {"2": {"title": "running", "verdict": "ready"},
                                      "5": {"title": "new", "verdict": "pending"}}})
        self.assertEqual(self.kinds(first, then), [("pr-ready", "2"), ("pr-new", "5")])
        self.assertEqual(self.kinds(then, self.snap(prs={"o/r": {}})), [("pr-closed", "2"), ("pr-closed", "5")])

    def test_board_down_once(self):
        self.assertEqual(self.kinds(self.snap(board="running"), self.snap(board="down")), [("board", None)])
        self.assertEqual(self.w.diff(self.snap(board="down"), self.snap(board="down")), [])

    def test_check_saves_a_snapshot_and_a_heartbeat(self):
        state = Path(tempfile.mkdtemp())
        env = dict(os.environ, HERDR_PLUGIN_STATE_DIR=str(state), HERDR_PLUGIN_CONFIG_DIR=str(state / "cfg"))
        report = state / "report.json"

        def check(*agents):
            report.write_text(json.dumps(watch_report(agents)))
            p = subprocess.run([sys.executable, str(SCRIPTS / "watch.py"), "check", "--report", str(report)],
                               capture_output=True, text=True, env=env)
            self.assertEqual(p.returncode, 0, p.stderr)
            return p.stdout

        self.assertIn("baseline: 1 agents watched", check(("w1:p1", "idle", 4)))
        self.assertEqual(check(("w1:p1", "idle", 4)).strip(), "no change")
        out = check(("w1:p1", "idle", 6))
        self.assertIn("1 change since", out)
        self.assertIn("finished", out)
        self.assertIn("more than one watch loop", out, "three checks within a loop period")
        self.assertTrue((state / "watch.json").exists())
        self.assertEqual(len((state / "watch-heartbeat").read_text().split()), 3)


ENSURE_HERDR = """#!{python}
# A stand-in for herdr for watch.py ensure-loop: a grooveherdr space (w1) whose chat pane w1:p1 has an agent.
# state.json's "agents" is the agent's state on successive `agent get` calls (null: no agent yet; the last one
# repeats), "ready" whether it's interactive_ready. `agent prompt` calls are logged to prompts.log.
import json, os, sys
here = os.path.dirname(os.path.abspath(__file__))
path = os.path.join(here, "state.json")
st = json.load(open(path))
args = sys.argv[1:]
def out(result):
    print(json.dumps({{"result": result}}))
if args[:2] == ["workspace", "list"]:
    out({{"workspaces": [{{"workspace_id": "w1", "label": "grooveherdr"}}]}})
elif args[:2] == ["pane", "list"]:
    out({{"panes": [{{"pane_id": "w1:p1", "label": "chat"}}, {{"pane_id": "w1:p2", "label": "board"}}]}})
elif args[:2] == ["agent", "get"]:
    states = st["agents"]
    now = states[min(st.get("gets", 0), len(states) - 1)]
    st["gets"] = st.get("gets", 0) + 1
    json.dump(st, open(path, "w"))
    if now:
        out({{"agent": {{"pane_id": "w1:p1", "agent_status": now, "interactive_ready": st.get("ready", True)}}}})
    else:
        print(json.dumps({{"error": {{"code": "not_found"}}}}))
        sys.exit(1)
elif args[:2] == ["agent", "prompt"]:
    if st.get("refuse", 0) > 0:  # herdr lists a restored agent a moment before it takes prompts
        st["refuse"] -= 1
        json.dump(st, open(path, "w"))
        print(json.dumps({{"error": {{"code": "agent_not_found", "message": "agent target w1:p1 not found"}}}}))
        sys.exit(1)
    with open(os.path.join(here, "prompts.log"), "a") as f:
        f.write(" ".join(args[2:]) + "\\n")
    out({{"type": "ok"}})
else:
    out({{"type": "ok"}})
"""


class WatchLoop(unittest.TestCase):
    """watch.py ensure-loop sends `/grooveherdr:watch start` (safe to repeat: the session checks CronList) to a
    ready, idle grooveherdr session, waiting for one with --wait instead of giving up (#55)."""

    START = "w1:p1 /grooveherdr:watch start"

    def ensure(self, agents=("idle",), ready=True, ticks_ago=None, enabled=True, args=(), refuse=0):
        t = Path(tempfile.mkdtemp())
        (t / "bin").mkdir()
        self._last_bin = str(t / "bin")
        stub = t / "bin" / "herdr"
        stub.write_text(ENSURE_HERDR.format(python=sys.executable))
        stub.chmod(0o755)
        (t / "bin" / "state.json").write_text(json.dumps({"agents": list(agents), "ready": ready, "refuse": refuse}))
        state, cfg = t / "state", t / "cfg"
        state.mkdir()
        cfg.mkdir()
        if ticks_ago is not None:
            (state / "watch-heartbeat").write_text("{:.0f}\n".format(time.time() - ticks_ago))
        if not enabled:
            (cfg / "watch.json").write_text(json.dumps({"enabled": False}))
        env = dict(os.environ, PATH="{}:{}".format(stub.parent, os.environ["PATH"]),
                   HERDR_PLUGIN_STATE_DIR=str(state), HERDR_PLUGIN_CONFIG_DIR=str(cfg))
        p = subprocess.run([sys.executable, str(SCRIPTS / "watch.py"), "ensure-loop", "--poll", "0.05"] + list(args),
                           capture_output=True, text=True, env=env, timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr)
        log = t / "bin" / "prompts.log"
        return p.stdout.strip(), log.read_text().splitlines() if log.exists() else []

    def test_sends_the_start_to_a_stopped_loop_once(self):
        self.assertEqual(self.ensure(ticks_ago=900), ("start sent", [self.START]))

    def test_leaves_a_running_loop_alone(self):
        self.assertEqual(self.ensure(ticks_ago=30), ("running", []))

    def test_never_types_into_a_busy_or_unready_session(self):
        result, prompts = self.ensure(agents=("working",), ticks_ago=900)
        self.assertEqual((result, prompts), ("the grooveherdr session is working; not sent", []))
        self.assertEqual(self.ensure(ready=False, ticks_ago=900)[1], [])
        self.assertEqual(self.ensure(agents=(None,), ticks_ago=900), ("no agent in the grooveherdr chat pane", []))

    def test_waits_for_a_busy_session_to_go_idle(self):
        """#55: it used to give up for good when the session was busy at that moment."""
        result, prompts = self.ensure(agents=("working", "working", "blocked", "idle"), ticks_ago=900,
                                      args=["--wait", "10"])
        self.assertEqual((result, prompts), ("start sent", [self.START]))

    def test_waits_for_the_session_to_come_back_after_a_restart(self):
        """Right after a restart herdr may not have resumed the chat pane's agent yet."""
        since = str(time.time() - 5)
        result, prompts = self.ensure(agents=(None, None, "idle"), ticks_ago=900, args=["--since", since, "--wait", "10"])
        self.assertEqual((result, prompts), ("start sent", [self.START]))

    def test_retries_when_a_restored_agent_doesnt_take_prompts_yet(self):
        """Seen in a real restart: one second in, `agent get` listed the chat pane's agent as ready and idle, but
        `agent prompt` answered agent_not_found."""
        since = str(time.time() - 1)
        result, prompts = self.ensure(ticks_ago=900, refuse=2, args=["--since", since, "--wait", "10"])
        self.assertEqual((result, prompts), ("start sent", [self.START]))
        result, prompts = self.ensure(ticks_ago=900, refuse=99, args=["--since", since, "--wait", "0.2"])
        self.assertTrue(result.startswith("couldn't send the start"), result)

    def test_after_a_restart_it_sends_without_waiting_for_a_check(self):
        """#55: it used to wait up to 300 s for a check before starting anything. A check from just before the
        restart doesn't prove a loop survived, and the start is safe to repeat, so it's sent at once."""
        since = str(time.time() - 10)
        started = time.time()
        result, prompts = self.ensure(ticks_ago=30, args=["--since", since, "--wait", "1800"])
        self.assertEqual((result, prompts), ("start sent", [self.START]))
        self.assertLess(time.time() - started, 10)

    def test_later_returns_at_once_and_sends_from_the_background(self):
        """space.py open runs from a key binding: a busy session hands the wait to a background ensure-loop."""
        started = time.time()
        result, _ = self.ensure(agents=("working", "working", "idle"), ticks_ago=900, args=["--later", "--wait", "20"])
        self.assertEqual(result, "busy; the watch starts when the grooveherdr session is idle")
        self.assertLess(time.time() - started, 5)
        log = Path(self._last_bin) / "prompts.log"
        for _ in range(100):
            if log.exists():
                break
            time.sleep(0.1)
        self.assertEqual(log.read_text().splitlines(), [self.START])

    def test_does_nothing_for_a_watch_never_used_or_turned_off(self):
        self.assertEqual(self.ensure(), ("not in use", []))
        self.assertEqual(self.ensure(ticks_ago=900, enabled=False), ("off", []))


class BoardFinished(unittest.TestCase):
    """The board marks an agent that finished a turn since you last looked, even when herdr says idle (#53)."""

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        import board
        self.board = board

    def test_marked_until_you_look(self):
        seen = self.board.Seen(path=os.path.join(tempfile.mkdtemp(), "seen.json"))
        report = watch_report([("w1:p1", "idle", 4), ("w1:p2", "idle", 4, "grooveherdr")])
        model = self.board.build_model(report, seen.update(report))
        self.assertEqual(model["needs_you"], [], "first sight is a baseline")
        report = watch_report([("w1:p1", "idle", 6), ("w1:p2", "idle", 9, "grooveherdr")])
        model = self.board.build_model(report, seen.update(report))
        self.assertEqual([(a["pane_id"], a["state"]) for a in model["needs_you"]], [("w1:p1", "finished")],
                         "a turn finished while idle; the grooveherdr itself is never marked")
        self.assertIn("finished", self.board.render_text(model))
        seen.look(model["needs_you"][0])
        self.assertEqual(self.board.Seen(path=seen.path).seqs["w1:p1"], 6, "kept for the next board")
        self.assertEqual(self.board.build_model(report, seen.update(report))["needs_you"], [])
        report = watch_report([("w1:p1", "idle", 2)])
        self.assertEqual(self.board.build_model(report, seen.update(report))["needs_you"], [],
                         "after a herdr restart the number starts again: a new baseline")


class Setup(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp())
        stub = self.t / "bin" / "herdr"
        stub.parent.mkdir()
        stub.write_text("#!/bin/sh\necho 'config: ok'\n")
        stub.chmod(0o755)
        self.cfg = self.t / "plugin-config"
        self.env = dict(os.environ, PATH="{}:{}".format(stub.parent, os.environ["PATH"]),
                        HERDR_PLUGIN_CONFIG_DIR=str(self.cfg))

    def setup(self, *args):
        p = subprocess.run([sys.executable, str(SCRIPTS / "setup.py")] + list(args), capture_output=True, text=True,
                           env=self.env)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout

    def test_install_is_idempotent_and_remove_restores_the_file(self):
        cfg = self.t / "config.toml"
        original = 'onboarding = false\n\n[ui.toast]\ndelivery = "system"\n'
        cfg.write_text(original)
        self.setup("install", "--config", str(cfg))
        text = cfg.read_text()
        self.assertIn('command = "grooveherdr.open"', text)
        self.assertIn('agent_panel_sort = "priority"', text)
        self.assertIn('command = "{}/run groovespaces.py --line"'.format(self.cfg), text,
                      "the tab-bar entry calls the runner in the plugin's config folder")
        self.assertTrue(os.access(str(self.cfg / "run"), os.X_OK))
        self.assertIn("already set up", self.setup("install", "--config", str(cfg)))
        self.setup("remove", "--config", str(cfg))
        self.assertEqual(cfg.read_text(), original)

    def test_an_existing_ui_table_is_left_alone(self):
        cfg = self.t / "config.toml"
        cfg.write_text('[ui]\nsidebar_width = 30\n')
        self.setup("install", "--config", str(cfg))
        text = cfg.read_text()
        self.assertEqual(text.count("[ui]"), 1, "a second [ui] table would be invalid TOML")
        self.assertNotIn("agent_panel_sort", text)


class Runner(unittest.TestCase):
    """runner.py: a script in grooveherdr's config folder that finds the plugin's current install folder."""

    def setUp(self):
        self.t = Path(tempfile.mkdtemp())
        self.cfg = self.t / "plugin-config"
        self.bin = self.t / "bin"
        self.bin.mkdir()
        self.env = dict(os.environ, HERDR_PLUGIN_CONFIG_DIR=str(self.cfg),
                        PATH="{}:{}".format(self.bin, os.environ["PATH"]))
        p = subprocess.run([sys.executable, str(SCRIPTS / "runner.py")], capture_output=True, text=True, env=self.env)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.run_path = p.stdout.strip()

    def herdr_stub(self, body):
        stub = self.bin / "herdr"
        stub.write_text("#!/bin/sh\n" + body + "\n")
        stub.chmod(0o755)

    def test_it_runs_scripts_from_the_folder_herdr_reports(self):
        self.assertEqual(self.run_path, str(self.cfg / "run"))
        root = self.t / "installed" / "grooveherdr"
        (root / "scripts").mkdir(parents=True)
        (root / "scripts" / "hello.py").write_text("import sys; print('hello from', sys.argv[1:])\n")
        listing = {"result": {"plugins": [{"plugin_id": "other", "plugin_root": "/nope"},
                                          {"plugin_id": "grooveherdr", "plugin_root": str(root)}]}}
        self.herdr_stub("echo '{}'".format(json.dumps(listing)))
        p = subprocess.run([self.run_path, "hello.py", "a", "b"], capture_output=True, text=True, env=self.env)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.strip(), "hello from ['a', 'b']")

    def test_it_falls_back_to_the_folder_it_was_written_from(self):
        self.herdr_stub("exit 1")
        report = self.t / "report.json"
        report.write_text(json.dumps(report_with(["blocked"])))
        p = subprocess.run([self.run_path, "board.py", "--once", "--report", str(report)], capture_output=True,
                           text=True, env=self.env)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("NEEDS YOU", p.stdout)


if __name__ == "__main__":
    unittest.main()
