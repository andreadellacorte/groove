"""grooveherdr, the second plugin in this repo (grooveherdr/): manifests, skills and the scripts it ships."""
import json
import os
import py_compile
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import unittest
from unittest import mock
from datetime import datetime, timedelta, timezone
from pathlib import Path

from helpers import ROOT, SYSTEM_PATH, frontmatter, locale_encoded

# Never the real herdr. These tests fake it with stand-ins named `herdr` put first on PATH (make_stub). Before they
# were Python with an .exe launcher on Windows, the sh ones couldn't run there, the real herdr ran instead, and in a
# herdr pane it reached the live server and typed into its panes (#91). And a stand-in on PATH doesn't stop what talks
# to herdr's socket directly: `setup.py sidebar off` cleared the live grooveboard's order on every local run from a
# herdr pane (#180). So on every OS herdr's variables point at a server that isn't there (with no socket path, the
# scripts would ask the real herdr for the live one), and on Windows the real herdr is also taken off PATH.
if os.name == "nt":
    # %TEMP% can be a short 8.3 path (C:\Users\RUNNER~1\...), and the scripts resolve folders to their long names:
    # temp folders made here start from the long name, so a folder a test made and one a script reports compare equal
    tempfile.tempdir = os.path.realpath(tempfile.gettempdir())
for _k in [k for k in os.environ if k.startswith("HERDR_")]:
    del os.environ[_k]
os.environ["HERDR_SOCKET_PATH"] = os.path.join(tempfile.mkdtemp(prefix="grooveherdr-no-server-"), "herdr.sock")
if os.name == "nt":
    while shutil.which("herdr"):
        _dir = os.path.normcase(os.path.dirname(os.path.abspath(shutil.which("herdr"))))
        os.environ["PATH"] = os.pathsep.join(d for d in os.environ["PATH"].split(os.pathsep)
                                             if d and os.path.normcase(os.path.abspath(d)) != _dir)

# grooveherdr's scripts keep state (the registry, the board's seen marks, the watch) in a state folder: point every
# script these tests run at a throwaway one, so a local test run never writes into the real one.
os.environ["HERDR_PLUGIN_STATE_DIR"] = tempfile.mkdtemp(prefix="grooveherdr-state-")
# and at a herdr config.toml that doesn't exist yet: shape.py's "Recommended setup" reads it for the grooveboard
os.environ["HERDR_CONFIG_PATH"] = os.path.join(tempfile.mkdtemp(prefix="grooveherdr-config-"), "config.toml")
# and at no groove: the dreams and groovehub parts run groove's own scripts, found through Claude Code's installed
# plugins. A test that wants them points this at a stand-in groove (fake_groove).
os.environ["GROOVEHERDR_GROOVE_ROOT"] = "-"

HERDR = ROOT / "grooveherdr"
# The oldest herdr app grooveherdr supports, and so herdr-plugin.toml's min_herdr_version: 0.9.4 added
# `herdr plugin update` (/grooveherdr:upgrade's herdr side). Raise it only when grooveherdr needs a newer herdr command.
OLDEST_HERDR = "0.9.4"
SCRIPTS = HERDR / "scripts"
FIXTURES = ROOT / "tests" / "fixtures" / "herdr-0.9.5"


def bin_path(*dirs, rest=None):
    """A PATH with these folders first, joined with os.pathsep (";" on Windows)."""
    return os.pathsep.join([str(d) for d in dirs] + [os.environ["PATH"] if rest is None else rest])


def system_path():
    """A PATH with the system's own commands but no herdr or claude: /usr/bin:/bin, or on Windows the folders git and
    this Python are in."""
    if os.name != "nt":
        return SYSTEM_PATH  # /usr/bin:/bin, without herdr, claude and the like where they're installed there
    return os.pathsep.join(sorted({os.path.dirname(shutil.which("git") or "git"), os.path.dirname(sys.executable)}))


# grooveherdr's runner in its config folder (runner.py): `run`, or on Windows `run.py`, started with Python (#66)
RUN = "run.py" if os.name == "nt" else "run"


def run_argv(path):
    """The command that runs the runner at `path`, as runner.runner_argv() gives it."""
    return [sys.executable, str(path)] if os.name == "nt" else [str(path)]


# The .exe launcher's script. Its first line is only a marker: distlib makes a launcher only for a script whose
# shebang names python (`#!C:\...\python.exe` doesn't match its pattern, and the script was copied as it was, with no
# .exe), and puts maker.executable in its place.
SHIM = """#!python
import os, runpy, sys
script = os.path.splitext(os.path.abspath(sys.argv[0]))[0] + ".py"
sys.argv[0] = script
runpy.run_path(script, run_name="__main__")
"""


def make_stub(path, source):
    """A stand-in command at `path` (a fake herdr, claude or gh) running the Python `source`. On Linux and macOS it's
    the file itself, made executable. Windows runs only .exe files by bare name, and a .cmd wrapper lets cmd.exe
    mangle arguments with quotes, % or &: there it's <name>.py and a <name>.exe launcher made with pip's distlib, the
    way pip makes console scripts, which runs the .py beside it (so the stub finds its world.json there)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        path.write_text(source, encoding="utf-8")
        path.chmod(0o755)
        return path
    path.with_suffix(".py").write_text(source, encoding="utf-8")
    from pip._vendor.distlib.scripts import ScriptMaker
    shim = Path(tempfile.mkdtemp())
    (shim / path.name).write_text(SHIM, encoding="utf-8")
    maker = ScriptMaker(str(shim), str(path.parent), add_launchers=True)
    maker.executable = sys.executable
    made = maker.make(path.name)
    if [os.path.normcase(f) for f in made] != [os.path.normcase(str(path.with_suffix(".exe")))]:
        raise RuntimeError("no launcher made for {}: {}".format(path, made))
    return path


def py_stub(path, code):
    """make_stub with Python code: this Python on the first line, json, os, subprocess, sys and time imported."""
    return make_stub(path, "#!{}\nimport json, os, subprocess, sys, time\n{}\n".format(sys.executable, code))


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
    for key, value in mapping.items():  # as a JSON string's contents: a Windows path's backslashes escaped
        text = text.replace("{" + key + "}", json.dumps(str(value))[1:-1])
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
        self.assertRegex(toml, r'(?m)^version = "{}"$'.format(re.escape(plugin["version"])),
                         "herdr-plugin.toml and plugin.json versions differ")
        for script in re.findall(r'"(scripts/[\w.-]+)"', toml):
            self.assertTrue((HERDR / script).is_file(), script)

    def test_min_herdr_version_is_the_oldest_herdr_not_our_version(self):
        """min_herdr_version is the herdr app's version: herdr refuses the plugin below it. Copying grooveherdr's own
        version into it (as 0.10.0 and 0.11.0 did) locked out every herdr older than that number."""
        toml = (HERDR / "herdr-plugin.toml").read_text()
        ours = re.search(r'(?m)^version = "([\d.]+)"$', toml).group(1)
        floor = re.search(r'(?m)^min_herdr_version = "([\d.]+)"$', toml).group(1)
        self.assertNotEqual(floor, ours, "min_herdr_version copies grooveherdr's version")
        as_tuple = lambda v: tuple(int(x) for x in v.split("."))  # noqa: E731
        self.assertLessEqual(as_tuple(floor), as_tuple(OLDEST_HERDR),
                             "min_herdr_version is above the oldest herdr grooveherdr supports")
        self.assertEqual(floor, OLDEST_HERDR, "raise OLDEST_HERDR with the reason when a newer herdr is needed")
        self.assertIn("herdr {} or later".format(OLDEST_HERDR), (HERDR / "README.md").read_text())

    def test_groove_itself_is_unchanged_at_the_root(self):
        market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text())
        self.assertEqual([p["source"] for p in market["plugins"] if p["name"] == "groove"], ["./"])


class Skills(unittest.TestCase):
    def test_skills_have_frontmatter_and_use_plugin_paths(self):
        dirs = sorted(p for p in (HERDR / "skills").iterdir() if (p / "SKILL.md").exists())
        self.assertEqual([d.name for d in dirs], ["arrange", "daily", "new", "roles", "status", "upgrade", "watch"])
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
        make_repo(t / "old", "---\ngroove-version: 1.0.1\n---\n")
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
        self.assertEqual(old["task_store"], "none")
        self.assertIn("plugin 1.0.2 → 2.1.0", old["needs_upgrade"])
        self.assertTrue(old["plugin_available_path"].endswith("2.1.0"))

    def test_every_space_with_its_tabs_and_tab_labels(self):
        """#58: the board lists every space in herdr's order (empty ones too) and names sessions by their tab."""
        t = self.tmp
        tabs = json.loads((FIXTURES / "tab-list.json").read_text())
        for tab in tabs["result"]["tabs"]:
            if tab["tab_id"] == "w2:t1":
                tab["label"] = "release"
        (t / "tabs.json").write_text(json.dumps(tabs))
        p = subprocess.run(self.base + ["--panes", str(t / "panes.json"), "--workspaces", str(t / "workspaces.json"),
                                        "--tabs", str(t / "tabs.json"), "--no-history"], capture_output=True, text=True)
        report = json.loads(p.stdout)
        self.assertEqual([(sp["label"], [x["label"] for x in sp["tabs"]]) for sp in report["spaces"]],
                         [("Area one", ["1", "notes"]), ("Area two", ["release"])])
        agents = {a["pane_id"]: a for g in report["groovespaces"] for a in g["agents_detail"]}
        agents.update({a["pane_id"]: a for a in report["other_agents"]})
        self.assertTrue(agents, "the fixture has agents")
        for a in agents.values():
            self.assertEqual(a["tab"], "release" if a["tab_id"] == "w2:t1" else "", "a numbered tab has no name")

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

    def test_add_lists_a_new_groovespace_before_anything_ran_in_it(self):
        t = self.tmp
        make_repo(t / "fresh", "---\ngroove-version: 2.5.0\n---\n")
        self.assertNotIn("fresh", self.report("--no-live", "--no-history"))
        self.assertIn("fresh", self.report("--no-live", "--no-history", "--add", str(t / "fresh")))
        self.assertIn("fresh", self.report("--no-live", "--no-history"), "kept in the registry")
        (t / "not-groove").mkdir()
        p = subprocess.run(self.base + ["--no-live", "--no-history", "--add", str(t / "not-groove")], capture_output=True,
                           text=True)
        self.assertTrue(any("isn't a groovespace" in n for n in json.loads(p.stdout)["notes"]))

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


class OwnVersions(unittest.TestCase):
    """grooveherdr knows when it's behind itself, on its Claude Code side and its herdr side."""

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        import groovespaces
        self.g = groovespaces
        self.plugins = Path(tempfile.mkdtemp())
        for v in ("0.2.2", "0.3.0"):
            (self.plugins / "cache" / "groove" / "grooveherdr" / v).mkdir(parents=True)
        market = self.plugins / "marketplaces" / "groove" / "grooveherdr"
        (market / ".claude-plugin").mkdir(parents=True)
        (market / ".claude-plugin" / "plugin.json").write_text(json.dumps({"version": "0.3.1"}))
        (market / "herdr-plugin.toml").write_text('id = "grooveherdr"\nversion = "0.3.1"\n')

    def installed(self, *versions):
        (self.plugins / "installed_plugins.json").write_text(json.dumps({"version": 2, "plugins": {"grooveherdr@groove": [
            {"scope": "project", "projectPath": "/home/x/hub{}".format(i), "version": v} for i, v in enumerate(versions)]}}))

    def test_behind_on_both_sides(self):
        self.installed("0.3.0", "0.2.2")
        own = self.g.own_versions(str(self.plugins), [{"plugin_id": "grooveherdr", "version": "0.3.0"}])
        self.assertEqual(own["claude"], {"installed": "0.2.2", "available": "0.3.1"}, "the lowest installed counts")
        self.assertEqual(own["behind"], ["Claude Code side 0.2.2 → 0.3.1", "herdr side 0.3.0 → 0.3.1"])
        self.assertEqual(own["projects"], ["/home/x/hub0", "/home/x/hub1"])
        report = {"groovespaces": [], "other_agents": [], "grooveherdr": own}
        self.assertEqual(self.g.line(report), "groove · grooveherdr behind")
        self.assertIn("grooveherdr ⚠ herdr side 0.3.0 → 0.3.1", self.g.text(dict(report, herdr={"live": False, "spaces": 0, "agents": 0}, notes=[])))

    def test_up_to_date_and_not_installed(self):
        self.installed("0.3.1")
        own = self.g.own_versions(str(self.plugins), [{"plugin_id": "grooveherdr", "version": "0.3.1"}])
        self.assertEqual(own["behind"], [])
        (self.plugins / "installed_plugins.json").write_text(json.dumps({"version": 2, "plugins": {}}))
        self.assertEqual(self.g.own_versions(str(self.plugins), []), {}, "groove without grooveherdr: nothing to say")

    def test_the_watch_and_the_board_report_it(self):
        sys.path.insert(0, str(SCRIPTS))
        import watch
        import board
        cfg = {"follow": [], "repos": [], "enabled": True}
        before = watch.snapshot({"groovespaces": [], "other_agents": [], "grooveherdr": {"behind": []}}, cfg)
        report = {"groovespaces": [], "other_agents": [], "grooveherdr": {"behind": ["herdr side 0.3.0 → 0.3.1"]}}
        events = watch.diff(before, watch.snapshot(report, cfg))
        self.assertEqual([watch.describe(e) for e in events], ["behind    grooveherdr: herdr side 0.3.0 → 0.3.1"])
        model = board.build_model(report)
        self.assertEqual([(g["name"], g["flags"]) for g in model["groovespaces"]],
                         [("grooveherdr", ["herdr side 0.3.0 → 0.3.1"])])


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
        import dirs  # ~/.cache on Linux and macOS (PlatformDirs pins it), %LOCALAPPDATA% on Windows
        self.assertTrue(self.g.is_temp(os.path.join(dirs.cache_home(), "groove-herdr-check", "fixture")), "the default")



class PlatformDirs(unittest.TestCase):
    """#66: scripts/dirs.py, the one place grooveherdr works out its config, state, cache and temp folders."""
    VARS = ("XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME", "APPDATA", "LOCALAPPDATA", "TMPDIR", "TEMP", "TMP",
            "HERDR_PLUGIN_CONFIG_DIR", "HERDR_PLUGIN_STATE_DIR")

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        import dirs
        self.d = dirs
        self.saved = {k: os.environ.pop(k, None) for k in self.VARS}
        self.windows = dirs.WINDOWS

    def tearDown(self):
        self.d.WINDOWS = self.windows
        for k, v in self.saved.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v

    def test_linux_and_macos_paths_dont_move(self):
        self.d.WINDOWS = False
        home = os.path.expanduser("~")
        self.assertEqual(self.d.config_home(), os.path.join(home, ".config"))
        self.assertEqual(self.d.state_home(), os.path.join(home, ".local", "state"))
        self.assertEqual(self.d.cache_home(), os.path.join(home, ".cache"))
        self.assertEqual(self.d.herdr("config.toml"), os.path.join(home, ".config", "herdr", "config.toml"))
        self.assertEqual(self.d.plugin_config_dir(), os.path.join(home, ".config", "herdr", "plugins", "config", "grooveherdr"))
        self.assertEqual(self.d.state_dir(), os.path.join(home, ".local", "state", "grooveherdr"))

    def test_windows_uses_appdata(self):
        self.d.WINDOWS = True
        os.environ.update(APPDATA="C:/Users/u/AppData/Roaming", LOCALAPPDATA="C:/Users/u/AppData/Local")
        self.assertEqual(self.d.config_home(), "C:/Users/u/AppData/Roaming")
        self.assertEqual(self.d.state_home(), "C:/Users/u/AppData/Local")
        self.assertEqual(self.d.cache_home(), "C:/Users/u/AppData/Local")
        os.environ.pop("APPDATA")
        self.assertEqual(self.d.config_home(), os.path.join(os.path.expanduser("~"), "AppData", "Roaming"))

    def test_windows_moves_the_old_state_folder_once(self):
        """#91: 0.15.1 moved the Windows state folder to %LOCALAPPDATA%; the state still in ~/.local/state moves
        there the first time, and never over a folder that exists."""
        self.d.WINDOWS = True
        home = Path(tempfile.mkdtemp())
        for k in ("HOME", "USERPROFILE"):  # a throwaway home: never the real ~/.local/state
            self.addCleanup(os.environ.__setitem__ if k in os.environ else os.environ.pop, k, *(
                [os.environ[k]] if k in os.environ else [None]))
        os.environ.update(HOME=str(home), USERPROFILE=str(home), LOCALAPPDATA=str(home / "AppData" / "Local"))
        old = home / ".local" / "state" / "grooveherdr"
        old.mkdir(parents=True)
        (old / "watch.json").write_text('{"daily_woken": "2026-12-15"}')
        new = Path(self.d.state_dir())
        self.assertEqual(new, home / "AppData" / "Local" / "grooveherdr")
        self.assertEqual((new / "watch.json").read_text(), '{"daily_woken": "2026-12-15"}')
        self.assertFalse(old.exists())
        old.mkdir(parents=True)  # an old folder back again doesn't overwrite the new one (#95: it's merged in)
        (old / "watch.json").write_text("{}")
        self.d.state_dir()
        self.assertEqual(json.loads((new / "watch.json").read_text()), {"daily_woken": "2026-12-15"})
        self.assertFalse(old.exists())
        self.assertTrue((old.parent / "grooveherdr.moved" / "watch.json").exists(), "kept, renamed, so it's done once")
        self.d.WINDOWS = False  # and Linux and macOS never move it
        os.environ["XDG_STATE_HOME"] = str(home / "xdg")
        self.d.state_dir()
        self.assertFalse((home / "xdg" / "grooveherdr").exists())

    def test_windows_merges_an_old_folder_into_a_new_one(self):
        """#95: when a newer board had already made the new state folder, the old one's snapshot, snoozes and pending
        items stayed behind. Now what the new folder lacks is brought over, never overwriting, and the old folder is
        renamed so it happens once. The config fallback does the same."""
        self.d.WINDOWS = True
        home = Path(tempfile.mkdtemp())
        for k in ("HOME", "USERPROFILE"):
            self.addCleanup(os.environ.__setitem__ if k in os.environ else os.environ.pop, k, *(
                [os.environ[k]] if k in os.environ else [None]))
        os.environ.update(HOME=str(home), USERPROFILE=str(home), LOCALAPPDATA=str(home / "Local"),
                          APPDATA=str(home / "Roaming"))
        old, new = home / ".local" / "state" / "grooveherdr", home / "Local" / "grooveherdr"
        old.mkdir(parents=True)
        new.mkdir(parents=True)
        (old / "watch.json").write_text(json.dumps({
            "snoozed": {"notes": {"until": None}, "api": {"until": 1}},
            "pending": [{"id": "p1", "what": "old window"}, {"id": "p2", "what": "only in the old one"}],
            "daily_woken": {"start": "2026-12-14"}}))
        (old / "groovespaces.json").write_text('{"groovespaces": ["/old"]}')
        (old / "board-seen.json").write_text("{}")
        (new / "watch.json").write_text(json.dumps({"snoozed": {"api": {"until": 2}},
                                                    "pending": [{"id": "p1", "what": "new window"}]}))
        (new / "groovespaces.json").write_text('{"groovespaces": ["/new"]}')
        self.assertEqual(Path(self.d.state_dir()), new)
        merged = json.loads((new / "watch.json").read_text())
        self.assertEqual(merged["snoozed"], {"api": {"until": 2}, "notes": {"until": None}}, "the new one wins")
        self.assertEqual([p["what"] for p in merged["pending"]], ["new window", "only in the old one"])
        self.assertEqual(merged["daily_woken"], {"start": "2026-12-14"})
        self.assertEqual((new / "board-seen.json").read_text(), "{}", "a file only the old one had")
        self.assertEqual(json.loads((new / "groovespaces.json").read_text()), {"groovespaces": ["/new"]},
                         "a list with no ids: the new one's stays")
        self.assertFalse(old.exists())
        self.assertTrue((old.parent / "grooveherdr.moved").is_dir())
        old_cfg = home / ".config" / "herdr" / "plugins" / "config" / "grooveherdr"
        old_cfg.mkdir(parents=True)
        (old_cfg / "watch.json").write_text(json.dumps({"timed": [{"id": "t1", "at": "09:00"}],
                                                        "keep_alive": [{"target": "loop"}]}))
        new_cfg = Path(self.d.plugin_config_dir())
        self.assertEqual(new_cfg, home / "Roaming" / "herdr" / "plugins" / "config" / "grooveherdr")
        self.assertEqual(json.loads((new_cfg / "watch.json").read_text())["keep_alive"], [{"target": "loop"}],
                         "the config fallback brings old settings in too")

    def test_xdg_and_herdr_variables_win(self):
        for windows in (False, True):
            self.d.WINDOWS = windows
            os.environ.update(XDG_CONFIG_HOME="/x/config", XDG_STATE_HOME="/x/state", XDG_CACHE_HOME="/x/cache",
                              APPDATA="/appdata", LOCALAPPDATA="/local")
            self.assertEqual((self.d.config_home(), self.d.state_home(), self.d.cache_home()),
                             ("/x/config", "/x/state", "/x/cache"))
            os.environ.update(HERDR_PLUGIN_CONFIG_DIR="/h/config", HERDR_PLUGIN_STATE_DIR="/h/state")
            self.assertEqual((self.d.plugin_config_dir(), self.d.state_dir()), ("/h/config", "/h/state"))
            for k in self.VARS:
                os.environ.pop(k, None)

    def test_temp_dir_reads_the_variables_each_time(self):
        os.environ["TMPDIR"] = "/one"
        self.assertEqual(self.d.temp_dir(), "/one")
        os.environ["TMPDIR"] = "/two"
        self.assertEqual(self.d.temp_dir(), "/two")
        os.environ.pop("TMPDIR")
        os.environ["TEMP"] = "C:/Temp"
        self.assertEqual(self.d.temp_dir(), "C:/Temp")
        os.environ.pop("TEMP")
        self.assertTrue(os.path.isdir(self.d.temp_dir()))

    def test_no_script_hard_codes_a_folder(self):
        for f in sorted(list(SCRIPTS.glob("*.py")) + list((HERDR / "hooks").glob("*.py"))):
            if f.name == "dirs.py":
                continue
            with self.subTest(file=f.name):
                self.assertNotRegex(f.read_text(encoding="utf-8"),
                                    r'XDG_(CONFIG|STATE|CACHE)_HOME|"~/\.config|"~/\.local|"~/\.cache|"/tmp"')


class Common(unittest.TestCase):
    """scripts/common.py: the helpers grooveherdr's scripts used to copy, each in one place."""
    SHARED = ("read", "load_json", "load_file", "load_dict", "version_tuple", "run", "run_all", "herdr_text", "herdr",
              "herdr_call", "herdr_json")
    # different functions that happen to share a name: a path in herdr's folder, a check over keep-alive or timed entries
    SAME_NAME_ONLY = {("dirs.py", "herdr"), ("keepalive.py", "run"), ("timed.py", "run")}

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        import common
        self.c = common

    def test_no_script_copies_them_again(self):
        for f in sorted(list(SCRIPTS.glob("*.py")) + list((HERDR / "hooks").glob("*.py"))):
            if f.name == "common.py":
                continue
            with self.subTest(file=f.name):
                defined = re.findall(r"(?m)^def (\w+)\(", f.read_text(encoding="utf-8"))
                copies = [d for d in defined if d in self.SHARED and (f.name, d) not in self.SAME_NAME_ONLY]
                self.assertEqual(copies, [], "import it from common.py")

    def test_files_and_json(self):
        t = Path(tempfile.mkdtemp())
        (t / "a.json").write_text('{"x": 1}')
        (t / "list.json").write_text("[1]")
        (t / "bad.json").write_text("{")
        self.assertEqual(self.c.read(str(t / "a.json")), '{"x": 1}')
        self.assertEqual(self.c.read(str(t / "none"), "dflt"), "dflt")
        self.assertEqual(self.c.load_json("[1, 2]"), [1, 2])
        self.assertIsNone(self.c.load_json("{"))
        self.assertEqual(self.c.load_file(str(t / "bad.json"), "dflt"), "dflt")
        self.assertEqual(self.c.load_dict(str(t / "a.json")), {"x": 1})
        self.assertEqual(self.c.load_dict(str(t / "list.json")), {}, "not an object")
        self.assertEqual(self.c.version_tuple("0.9.4"), (0, 9, 4))
        self.assertEqual(self.c.version_tuple("x"), (0, 0, 0))

    def test_commands(self):
        say = [sys.executable, "-c", "import sys; print('out'); print('err', file=sys.stderr); sys.exit(3)"]
        self.assertEqual(self.c.run(say), (3, "out\n"))
        self.assertEqual(self.c.run_all(say), (3, "out\nerr"))
        self.assertEqual(self.c.run(["no-such-command-xyz"]), (1, ""))
        self.assertEqual(self.c.run_all(["no-such-command-xyz"])[0], 127)

    def test_herdr_answers(self):
        bindir = Path(tempfile.mkdtemp())
        py_stub(bindir / "herdr", """arg = sys.argv[1] if len(sys.argv) > 1 else ""
if arg == "ok":
    print('{"result": {"agents": [1]}}')
elif arg == "err":
    print('{"error": {"code": "nope"}}')
    sys.exit(1)
elif arg == "text":
    print("plain words")
elif arg == "stderr":
    print('{"error": {"code": "x"}}', file=sys.stderr)
    sys.exit(2)""")
        saved = os.environ["PATH"]
        os.environ["PATH"] = "{}{}{}".format(bindir, os.pathsep, saved)
        try:
            self.assertEqual(self.c.herdr("ok"), (0, {"result": {"agents": [1]}}))
            self.assertEqual(self.c.herdr("text"), (0, {"raw": "plain words"}))
            self.assertEqual(self.c.herdr("stderr"), (2, {"error": {"code": "x"}}), "stderr when stdout is empty")
            self.assertEqual(self.c.herdr_call("ok"), (True, {"agents": [1]}))
            self.assertEqual(self.c.herdr_call("err"), (False, {}))
            self.assertEqual(self.c.herdr_json("text"), {})
            self.assertEqual(self.c.herdr_text("text"), (0, "plain words\n"))
        finally:
            os.environ["PATH"] = saved
        os.environ["PATH"] = str(Path(tempfile.mkdtemp()))
        try:
            self.assertEqual(self.c.herdr_call("ok"), (False, {}), "no herdr at all")
        finally:
            os.environ["PATH"] = saved


class ConsoleEncoding(unittest.TestCase):
    """#244: newspace.py and others crashed printing → or ✓ through a pipe on Windows, whose code page can't encode
    them. PYTHONIOENCODING=cp1252 is that code page on any OS."""

    def test_scripts_that_import_common_print_any_character(self):
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONUTF8", "PYTHONIOENCODING")}
        env["PYTHONIOENCODING"] = "cp1252"
        line = "→ ✓ ✗"
        bare = subprocess.run([sys.executable, "-c", "print({!r})".format(line)], capture_output=True, env=env)
        self.assertNotEqual(bare.returncode, 0, "cp1252 can't print them: the test stands for Windows")
        p = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, {!r}); import common; print({!r})"
                            .format(str(SCRIPTS), line)], capture_output=True, env=env)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.decode("utf-8").strip(), line)
        for name in ("newspace.py", "groovetools.py", "upgrade.py"):  # the ones printing arrows and ticks
            self.assertRegex((SCRIPTS / name).read_text(encoding="utf-8"), r"(?m)^(from common |import common)", name)


class Procs(unittest.TestCase):
    """#66: scripts/procs.py, what differs between POSIX and Windows for processes and command lines."""

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        import procs
        self.p = procs

    def test_command_line_per_shell(self):
        argv = ["C:/Program Files/Python/python.exe", "it's run.py", "board.py"]
        self.assertEqual(self.p.command_line(argv, "powershell"),
                         "& 'C:/Program Files/Python/python.exe' 'it''s run.py' 'board.py'")
        self.assertEqual(self.p.command_line(argv, "cmd"), '"C:/Program Files/Python/python.exe" "it\'s run.py" board.py')
        self.assertEqual(self.p.command_line(argv, "sh"), "'C:/Program Files/Python/python.exe' 'it'\"'\"'s run.py' board.py")

    def test_pane_shell(self):
        self.assertEqual(self.p.pane_shell({"pwsh"}), "powershell")
        self.assertEqual(self.p.pane_shell({"powershell"}), "powershell")
        self.assertEqual(self.p.pane_shell({"cmd"}), "cmd")
        self.assertEqual(self.p.pane_shell({"bash"}), "sh")
        self.assertEqual(self.p.pane_shell(set()), "powershell" if os.name == "nt" else "sh", "nothing to go on")
        windows = self.p.WINDOWS
        try:  # #91: a name that's no shell (python, herdr's own) is no reason for sh quoting, which PowerShell ignores
            self.p.WINDOWS = True
            self.assertEqual(self.p.pane_shell({"python"}), "powershell")
            self.assertEqual(self.p.pane_shell({"bash", "python"}), "sh", "Git Bash")
            self.p.WINDOWS = False
            self.assertEqual(self.p.pane_shell({"python"}), "sh")
        finally:
            self.p.WINDOWS = windows

    def test_resolve_finds_cmd_shims_on_windows(self):
        """#91: subprocess finds only .exe files on PATH, so npm's backlog.cmd or claude.cmd raised FileNotFoundError.
        Its full path goes in argv[0], unless an argument holds something cmd.exe would read: a .cmd that isn't an npm
        shim then can't be run with it, and says why (#244)."""
        t = Path(tempfile.mkdtemp())
        (t / "shim.cmd").write_text("@echo %*\r\n")
        saved = os.environ["PATH"]
        os.environ["PATH"] = "{}{}{}".format(t, os.pathsep, saved)
        try:
            if sys.platform == "win32":
                argv = self.p.resolve(["shim", "task", "list"])
                self.assertEqual(os.path.normcase(argv[0]), os.path.normcase(str(t / "shim.cmd")))
                self.assertEqual(argv[1:], ["task", "list"])
                self.assertEqual(subprocess.run(argv, capture_output=True, text=True).stdout.strip(), "task list")
                for risky in ("a & del x", "100%", "say \"hi\"", "x | y", "line\nbreak"):
                    with self.assertRaisesRegex(FileNotFoundError, "cmd.exe", msg=risky):
                        self.p.resolve(["shim", risky])
                self.assertEqual(self.p.resolve(["git", "--version"])[0], "git", ".exe files are left as they are")
            else:
                self.assertEqual(self.p.resolve(["shim", "task"]), ["shim", "task"])
            self.assertEqual(self.p.resolve([]), [])
        finally:
            os.environ["PATH"] = saved

    def test_npm_shims_run_without_cmd_exe_when_the_text_has_its_characters(self):
        """#244: a Final Summary with ( or % made task.py's backlog fail with WinError 2 on Windows: what npm's
        backlog.cmd runs now runs without cmd.exe, and gets the text exactly. Each npm and pnpm shim layout."""
        t = Path(tempfile.mkdtemp())
        (t / "node_modules" / "pkg").mkdir(parents=True)
        (t / "node_modules" / "pkg" / "cli.js").write_text("process.stdout.write(JSON.stringify(process.argv.slice(2)))")
        (t / "pnpm" / "node_modules" / ".bin").mkdir(parents=True)
        (t / "tool").mkdir()
        (t / "tool" / "node_modules" / "bin").mkdir(parents=True)
        (t / "tool" / "node_modules" / "bin" / "tool.exe").write_bytes(b"")
        shims = {  # npm 7+ (cmd-shim 4+), npm before 7, pnpm (one folder down), a program, not a shim
            t / "npm.cmd": '@ECHO off\r\nGOTO start\r\n:find_dp0\r\nSET dp0=%~dp0\r\nEXIT /b\r\n:start\r\nSETLOCAL\r\n'
                           'CALL :find_dp0\r\n\r\nIF EXIST "%dp0%\\node.exe" (\r\n  SET "_prog=%dp0%\\node.exe"\r\n) ELSE '
                           '(\r\n  SET "_prog=node"\r\n  SET PATHEXT=%PATHEXT:;.JS;=;%\r\n)\r\n\r\nendLocal & goto '
                           '#_undefined_# 2>NUL || title %COMSPEC% & "%_prog%"  "%dp0%\\node_modules\\pkg\\cli.js" %*\r\n',
            t / "old.cmd": '@IF EXIST "%~dp0\\node.exe" (\r\n  "%~dp0\\node.exe"  "%~dp0\\node_modules\\pkg\\cli.js" %*\r\n'
                           ') ELSE (\r\n  @SETLOCAL\r\n  @SET PATHEXT=%PATHEXT:;.JS;=;%\r\n  node  '
                           '"%~dp0\\node_modules\\pkg\\cli.js" %*\r\n)\r\n',
            t / "pnpm" / "node_modules" / ".bin" / "pkg.cmd":
                '@SETLOCAL\r\n@IF EXIST "%~dp0\\node.exe" (\r\n  "%~dp0\\node.exe"  "%~dp0\\..\\..\\..\\node_modules\\pkg\\cli.js" '
                '%*\r\n) ELSE (\r\n  @SET PATHEXT=%PATHEXT:;.JS;=;%\r\n  node  "%~dp0\\..\\..\\..\\node_modules\\pkg\\cli.js" %*\r\n)\r\n',
            t / "tool" / "tool.cmd": '@ECHO off\r\n"%dp0%\\node_modules\\bin\\tool.exe"   %*\r\n',
            t / "echo.cmd": "@echo %*\r\n",
        }
        for path, text in shims.items():
            path.write_bytes(text.encode())
        script = str(t / "node_modules" / "pkg" / "cli.js")
        node = shutil.which("node")
        for name in ("npm.cmd", "old.cmd", "pnpm/node_modules/.bin/pkg.cmd"):
            with self.subTest(shim=name):
                self.assertEqual(self.p.shim_target(str(t / name)), [node, script] if node else [])
        (t / "node.exe").write_bytes(b"")
        self.assertEqual(self.p.shim_target(str(t / "npm.cmd")), [str(t / "node.exe"), script], "npm's own node.exe")
        self.assertEqual(self.p.shim_target(str(t / "tool" / "tool.cmd")),
                         [str(t / "tool" / "node_modules" / "bin" / "tool.exe")])
        self.assertEqual(self.p.shim_target(str(t / "echo.cmd")), [])
        self.assertEqual(self.p.shim_target(str(t / "missing.cmd")), [])
        (t / "node.exe").unlink()
        if sys.platform != "win32" or not node:
            return
        sys.path.insert(0, str(ROOT / "lib"))
        import groove
        saved = os.environ["PATH"]
        os.environ["PATH"] = "{}{}{}".format(t, os.pathsep, saved)
        try:
            text = ["done", "x (y)", "100%!", "a & b", 'say "hi"', "x | y", "^up", "<in> >out", "two\nlines", "end\\",
                    "%PATH%"]
            for twin in (self.p, groove):
                with self.subTest(twin=twin.__name__):
                    argv = twin.resolve(["npm"] + text)
                    self.assertEqual(argv[:2], [node, script])
                    p = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8")
                    self.assertEqual(json.loads(p.stdout), text, "each argument arrives as it was")
        finally:
            os.environ["PATH"] = saved

    def test_split_line_keeps_windows_backslashes(self):
        windows = self.p.WINDOWS
        try:
            self.p.WINDOWS = True
            self.assertEqual(self.p.split_line(r'--add-dir C:\Users\me "C:\Program Files\x" --x=\\srv\share'),
                             ["--add-dir", r"C:\Users\me", r"C:\Program Files\x", r"--x=\\srv\share"])
            self.p.WINDOWS = False
            self.assertEqual(self.p.split_line(r'--model opus "a b" c\ d'), ["--model", "opus", "a b", "c d"])
            self.assertEqual(self.p.split_line(""), [])
            self.assertEqual(self.p.split_line("--x #y"), ["--x", "#y"], "no comments, as shlex.split")
        finally:
            self.p.WINDOWS = windows

    def test_start_detached(self):
        p = self.p.start_detached([sys.executable, "-c", "print(1)"], stdout=subprocess.PIPE)
        self.assertEqual(p.communicate(timeout=30)[0].strip(), b"1")

    def test_kill_tree_takes_the_children_too(self):
        """#91: on a timeout, a command started with detached() goes with everything it started; on Windows,
        killpg didn't exist and git under claude or gh was left running."""
        t = Path(tempfile.mkdtemp())
        child = "import time; time.sleep(60)"
        parent = ("import subprocess, sys, time; c = subprocess.Popen([sys.executable, '-c', {!r}]); "
                  "open({!r}, 'w').write(str(c.pid)); time.sleep(60)").format(child, str(t / "child.pid"))
        p = subprocess.Popen([sys.executable, "-c", parent], **self.p.detached())
        try:
            for _ in range(100):
                if (t / "child.pid").exists() and (t / "child.pid").read_text():
                    break
                time.sleep(0.1)
            grandchild = int((t / "child.pid").read_text())
            self.assertTrue(self.p.pid_alive(grandchild))
            self.assertTrue(self.p.kill_tree(p.pid))
            p.wait(timeout=15)
            for _ in range(50):
                if not self.p.pid_alive(grandchild):
                    break
                time.sleep(0.1)
            self.assertFalse(self.p.pid_alive(grandchild), "the child it started went too")
        finally:
            p.kill()

    def test_pid_alive_never_kills(self):
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        try:
            self.assertTrue(self.p.pid_alive(child.pid))
            self.assertTrue(self.p.pid_alive(child.pid), "still alive after being asked about")
            self.assertIsNone(child.poll())
        finally:
            child.kill()
            child.wait()
        self.assertFalse(self.p.pid_alive(child.pid))
        self.assertFalse(self.p.pid_alive("x"))
        self.assertFalse(self.p.pid_alive(0))

    def test_detached(self):
        if os.name == "nt":
            # #91: a hidden console, not DETACHED_PROCESS (0x8), whose children each open a visible console window
            flags = self.p.detached()["creationflags"]
            self.assertEqual(flags, subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW)
            self.assertFalse(flags & 0x00000008)
        else:
            self.assertEqual(self.p.detached(), {"start_new_session": True})
        p = subprocess.Popen([sys.executable, "-c", "print(1)"], stdout=subprocess.PIPE, **self.p.detached())
        self.assertEqual(p.communicate()[0].strip(), b"1")


class NeverTheRealHerdr(unittest.TestCase):
    """#91: on Windows, where the fake herdr can't run, the real one is out of reach. #180: on every OS, herdr's
    socket is: a run from a herdr pane cleared the live grooveboard's order through it."""

    def test_no_real_herdr(self):
        if os.name != "nt":
            self.skipTest("the fake herdr runs here, first on PATH")
        self.assertIsNone(shutil.which("herdr"))

    def test_no_live_server(self):
        self.assertFalse(os.path.exists(os.environ["HERDR_SOCKET_PATH"]))
        self.assertEqual([k for k in os.environ if k.startswith("HERDR_")],
                         [k for k in ("HERDR_SOCKET_PATH", "HERDR_PLUGIN_STATE_DIR", "HERDR_CONFIG_PATH")
                          if k in os.environ],
                         "only what the tests set themselves")
        self.assertTrue(os.environ["HERDR_CONFIG_PATH"].startswith(tempfile.gettempdir()), "a throwaway config.toml")
        sys.path.insert(0, str(SCRIPTS))
        import space
        self.assertEqual(space.socket_path(), os.environ["HERDR_SOCKET_PATH"])


class NoConsoleWindows(unittest.TestCase):
    """#91: on Windows no command grooveherdr or groove runs opens a console window of its own."""

    def test_no_window_flag(self):
        sys.path.insert(0, str(SCRIPTS))
        import procs
        self.assertEqual(procs.NO_WINDOW, 0x08000000 if sys.platform == "win32" else 0)
        self.assertIn('NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0',
                      (ROOT / "lib" / "groove.py").read_text(encoding="utf-8"), "lib/groove.py's twin")

    def test_every_subprocess_call_hides_its_window(self):
        for f in [ROOT / "lib" / "groove.py", SCRIPTS / "common.py", SCRIPTS / "runner.py",
                  SCRIPTS / "restart_herdr.py"]:
            text = f.read_text(encoding="utf-8")
            for call in re.findall(r"subprocess\.(?:run|Popen)\((?:[^()]|\([^()]*\))*\)", text):
                self.assertRegex(call, r"creationflags|procs\.detached\(\)", "{}: {}".format(f.name, call))

    def test_utf8_not_the_locale(self):
        """#91: command output and text files are UTF-8, not the Windows code page."""
        for f in sorted(SCRIPTS.glob("*.py")) + sorted((HERDR / "hooks").glob("*.py")):
            with self.subTest(file=f.name):
                self.assertEqual(locale_encoded(f.read_text(encoding="utf-8")), [])

    def test_config_dir_asks_herdr_once(self):
        sys.path.insert(0, str(SCRIPTS))
        import runner
        calls = []

        class Done:
            stdout = "/from/herdr\n"

        saved_run, saved_env, saved_cache = runner.subprocess.run, os.environ.pop("HERDR_PLUGIN_CONFIG_DIR", None), \
            runner._reported
        runner.subprocess.run, runner._reported = (lambda *a, **k: calls.append(a) or Done()), None
        try:
            self.assertEqual([runner.config_dir() for _ in range(5)], ["/from/herdr"] * 5)
            self.assertEqual(len(calls), 1)
        finally:
            runner.subprocess.run, runner._reported = saved_run, saved_cache
            if saved_env is not None:
                os.environ["HERDR_PLUGIN_CONFIG_DIR"] = saved_env


class WindowsRunner(unittest.TestCase):
    """#66: on Windows the runner is run.py, started with Python, and everything that records a command uses
    runner_argv() quoted for the shell that runs it."""

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        import procs
        import runner
        self.procs, self.runner = procs, runner
        self.windows = procs.WINDOWS
        self.saved = os.environ.get("HERDR_PLUGIN_CONFIG_DIR")
        self.cfg = tempfile.mkdtemp(prefix="grooveherdr-cfg-")
        os.environ["HERDR_PLUGIN_CONFIG_DIR"] = self.cfg
        procs.WINDOWS = True

    def tearDown(self):
        self.procs.WINDOWS = self.windows
        if self.saved is None:
            os.environ.pop("HERDR_PLUGIN_CONFIG_DIR", None)
        else:
            os.environ["HERDR_PLUGIN_CONFIG_DIR"] = self.saved

    def test_run_py_runs_a_script_from_the_plugin(self):
        path = self.runner.ensure_runner()
        self.assertEqual(os.path.basename(path), "run.py")
        self.assertEqual(self.runner.runner_argv(path), [sys.executable, path])
        empty = tempfile.mkdtemp()  # no herdr on PATH: the folder it was written from
        p = subprocess.run([sys.executable, path, "groovespaces.py", "--help"], capture_output=True, text=True,
                           env=dict(os.environ, PATH=empty))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("usage: groovespaces.py", p.stdout)
        p = subprocess.run([sys.executable, path, "groovespaces.py", "--no-such-flag"], capture_output=True,
                           text=True, env=dict(os.environ, PATH=empty))
        self.assertEqual(p.returncode, 2, "the script's exit code comes back")

    def test_run_py_starts_a_reloading_script_again(self):
        """#91: the board reloads by exiting with RELOAD under run.py, which starts it again, instead of running the
        next board as its child (one more pair of Pythons per reload)."""
        plugin = Path(tempfile.mkdtemp())
        (plugin / "scripts").mkdir()
        (plugin / "scripts" / "flaky.py").write_text(
            "import os, sys\n"
            "log = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'runs.log')\n"
            "open(log, 'a').write(os.environ.get('GROOVEHERDR_RELOAD', '-') + ' ' + ' '.join(sys.argv[1:]) + '\\n')\n"
            "sys.exit({} if len(open(log).read().splitlines()) < 3 else 4)\n".format(self.runner.RELOAD))
        here = self.runner.HERE
        self.runner.HERE = str(plugin / "scripts")  # run.py falls back to the folder it was written from
        try:
            path = self.runner.ensure_runner()
        finally:
            self.runner.HERE = here
        p = subprocess.run([sys.executable, path, "flaky.py", "a"], capture_output=True, text=True,
                           env=dict(os.environ, PATH=tempfile.mkdtemp()), timeout=60)
        self.assertEqual(p.returncode, 4, p.stderr)
        self.assertEqual((plugin / "scripts" / "runs.log").read_text().splitlines(), ["75 a"] * 3)

    def test_tab_bar_and_keys(self):
        import setup
        block = setup.block(run=os.path.join(self.cfg, "run.py"))
        line = subprocess.list2cmdline([sys.executable, os.path.join(self.cfg, "run.py"), "groovespaces.py", "--line"])
        self.assertIn("command = {}".format(setup.toml_string(line)), block, "cmd.exe /d /c runs it on Windows")
        self.assertIn('command = "grooveherdr.open-windows"', block)
        self.assertIn('command = "grooveherdr.board-windows"', block)
        self.procs.WINDOWS = False
        self.assertIn('command = "grooveherdr.open"\n', setup.block(run="/cfg/run"))

    def test_reply_command(self):
        import relay
        path = self.runner.ensure_runner()
        self.assertEqual(relay.reply_command(), '"{}" "{}" relay.py reply "<your answer>"'.format(sys.executable, path))

    def test_open_builds_the_space_with_the_cli(self):
        import space
        calls = []

        def herdr(*args, timeout=30):
            calls.append(list(args))
            if args[:2] == ("pane", "split"):
                return 0, {"result": {"type": "pane_info", "pane": {"pane_id": "w9:p2"}}}
            return 0, {"result": {}}
        saved = space.herdr, space.time.sleep
        space.herdr, space.time.sleep = herdr, lambda s: None
        try:
            chat = space.build_space_cli({"root_pane": {"pane_id": "w9:p1"}, "tab": {"tab_id": "w9:t1"},
                                          "workspace": {"workspace_id": "w9"}}, "C:/work/home", "grooveherdr")
        finally:
            space.herdr, space.time.sleep = saved
        self.assertEqual(chat, "w9:p1")
        self.assertIn(["pane", "split", "w9:p1", "--direction", "right", "--ratio", "0.5", "--cwd", "C:/work/home",
                       "--no-focus"], calls)
        self.assertIn(["pane", "rename", "w9:p1", "chat"], calls)
        self.assertIn(["pane", "rename", "w9:p2", "board"], calls)
        self.assertIn(["tab", "rename", "w9:t1", "grooveherdr"], calls)
        run = [c for c in calls if c[:2] == ["pane", "run"]]
        self.assertEqual(run, [["pane", "run", "w9:p2", "& '{}' '{}' 'board.py'".format(
            sys.executable, os.path.join(self.cfg, "run.py"))]], "PowerShell, herdr's default shell on Windows")


class Manifest(unittest.TestCase):
    """#66: herdr-plugin.toml runs on Windows: every action and pane says where it runs, and each POSIX one has a
    Windows twin that starts Python through scripts/py.cmd (no sh there, python3 may be the Store placeholder)."""

    def items(self):
        text = (HERDR / "herdr-plugin.toml").read_text(encoding="utf-8")
        blocks = re.split(r"(?m)^\[\[(actions|panes)\]\]$", text)
        out = []
        for kind, body in zip(blocks[1::2], blocks[2::2]):
            item = {k: v for k, v in re.findall(r'(?m)^(\w+) = (.*)$', body)}
            out.append((kind, json.loads(item["id"]), item))
        return text, out

    def test_windows_is_a_platform_and_every_item_says_where(self):
        text, items = self.items()
        self.assertRegex(text, r'(?m)^platforms = \["linux", "macos", "windows"\]$')
        ids = {i for _, i, _ in items}
        for kind, id_, item in items:
            with self.subTest(item=id_):
                platforms = json.loads(item["platforms"])
                command = json.loads(item["command"])
                if id_.endswith("-windows"):
                    self.assertEqual(platforms, ["windows"])
                    self.assertTrue(command[:4] == ["cmd.exe", "/d", "/c", "scripts\\py.cmd"] or command[0] == "herdr",
                                    command)
                    self.assertNotIn("sh", command)
                else:
                    self.assertEqual(platforms, ["linux", "macos"])
                    self.assertIn(id_ + "-windows", ids, "no Windows twin")

    def test_py_cmd_keeps_crlf(self):
        self.assertTrue((SCRIPTS / "py.cmd").is_file())
        self.assertIn("*.cmd text eol=crlf", (ROOT / ".gitattributes").read_text())

    @unittest.skipUnless(os.name == "nt", "cmd.exe")
    def test_py_cmd_finds_python(self):
        p = subprocess.run(["cmd.exe", "/d", "/c", str(SCRIPTS / "py.cmd"), "-c",
                            "import sys; print(sys.argv[1], sys.flags.utf8_mode)", "found"],
                           capture_output=True, text=True, env=dict(os.environ, PYTHONUTF8=""))
        self.assertEqual((p.returncode, p.stdout.strip()), (0, "found 1"), p.stderr)


class BoardWithoutCurses(unittest.TestCase):
    def test_plain_text_board(self):
        sys.path.insert(0, str(SCRIPTS))
        import io
        import board
        model = board.build_model(report_with(["blocked", "idle"]))
        out, saved = io.StringIO(), sys.stdout
        sys.stdout = out
        try:
            board.run_text(lambda full: model, 0, rounds=1)
        finally:
            sys.stdout = saved
        self.assertIn("grooveherdr board", out.getvalue())
        self.assertIn("pip install windows-curses", out.getvalue())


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


    def test_an_old_groove_after_an_upgrade_without_a_restart_is_stale(self):
        """#91: the grooveherdr found sessions on groove 2.4.0 reported fresh after an upgrade to 2.7.0 with no restart:
        only the restart time was compared. Now the last groove context's version is, and with no restart recorded,
        when the server started or the version alone (#85)."""
        t = Path(tempfile.mkdtemp())
        make_repo(t / "hub", "---\ngroove-version: 2.7.0\n---\n")
        hub = str((t / "hub").resolve())
        (t / "claude" / "plugins").mkdir(parents=True)
        (t / "claude" / "plugins" / "installed_plugins.json").write_text(json.dumps(
            {"plugins": {"groove@groove": [{"scope": "user", "version": "2.7.0"}]}}))
        proj = t / "claude" / "projects" / "-hub"
        proj.mkdir(parents=True)
        long_ago = datetime.fromtimestamp(time.time() - 86400, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        recent = datetime.fromtimestamp(time.time() - 60, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")

        def context(version, ts):
            return json.dumps({"type": "attachment", "timestamp": ts, "attachment": {
                "hookName": "SessionStart:startup", "content": "<!-- groove {} -->\nThis repo uses groove".format(version)}})
        (proj / "old.jsonl").write_text(context("2.4.0", long_ago) + "\n")
        (proj / "new.jsonl").write_text(context("2.7.0", recent) + "\n")
        (proj / "none.jsonl").write_text(json.dumps({"type": "user", "timestamp": long_ago}) + "\n")
        agents = {"result": {"agents": [
            {"agent": "claude", "name": n, "cwd": hub, "agent_session": {"value": n}} for n in ("old", "new", "none")]}}
        (t / "agents.json").write_text(json.dumps(agents))
        env = dict(os.environ, PATH=tempfile.mkdtemp(), HERDR_PLUGIN_STATE_DIR=tempfile.mkdtemp())  # no restart known
        p = subprocess.run([sys.executable, str(SCRIPTS / "check_resume.py"), "--json", "--agents", str(t / "agents.json"),
                            "--claude-dir", str(t / "claude")], capture_output=True, text=True, encoding="utf-8", env=env)
        self.assertEqual(p.returncode, 0, p.stderr)
        result = json.loads(p.stdout)["groovespaces"][hub]
        self.assertIsNone(json.loads(p.stdout)["since"], "no restart recorded and no herdr: by version alone")
        self.assertEqual(result["stale"], ["old (groove 2.4.0)"])
        self.assertEqual(result["fresh"], 1, "the session on 2.7.0")
        self.assertEqual(result["no_turn_yet"], ["none"], "no groove context to go on")
        restart = time.time() - 3600
        p = subprocess.run([sys.executable, str(SCRIPTS / "check_resume.py"), "--json", "--since", str(restart),
                            "--agents", str(t / "agents.json"), "--claude-dir", str(t / "claude")],
                           capture_output=True, text=True, encoding="utf-8", env=env)
        result = json.loads(p.stdout)["groovespaces"][hub]
        self.assertEqual(sorted(result["no_turn_yet"]), ["none", "old"],
                         "after a restart, an old context with no turn since is the resumed session's: not known yet")
        self.assertEqual(result["fresh"], 1)

    def test_no_groove_to_compare_with_is_reloaded_once_at_most(self):
        """#163: --reload sent /reload-plugins on every run to sessions shown as `groove 3.0.0 → `: outside any
        groovespace there's no installed groove, and a reload with none known was never counted as done."""
        sys.path.insert(0, str(SCRIPTS))
        import check_resume
        t = Path(tempfile.mkdtemp())
        make_repo(t / "hub", "---\ngroove-version: 2.7.0\n---\n")
        (t / "loose").mkdir()
        since = time.time() - 600
        turn = json.dumps({"type": "user", "message": {"content": "hi"}, "timestamp": datetime.fromtimestamp(
            since + 5, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")})
        proj = t / "claude" / "projects" / "-x"
        proj.mkdir(parents=True)
        for sid in ("s-loose", "s-bare"):
            (proj / (sid + ".jsonl")).write_text(turn + "\n")
        data = {"result": {"agents": [
            {"agent": "claude", "name": n, "cwd": str(t / d), "agent_session": {"value": sid}, "pane_id": "w1:p" + n,
             "agent_status": "idle", "interactive_ready": True}
            for n, d, sid in (("loose", "loose", "s-loose"), ("bare", "hub", "s-bare"))]}}
        hub = str((t / "hub").resolve())
        with mock.patch.dict(os.environ, {"HERDR_PLUGIN_STATE_DIR": tempfile.mkdtemp()}):
            first = check_resume.collect(since, str(t / "claude"), data)
            self.assertEqual(first["(no groovespace)"]["stale"], [], "outside a groovespace: no groove to be on")
            self.assertEqual(first[hub]["installed"], "", "no groove installed for the hub")
            self.assertEqual(first[hub]["stale"], ["bare"])
            with mock.patch("relay.herdr_call", return_value=(True, {})), mock.patch("relay.screen_of", return_value=""):
                self.assertEqual(check_resume.reload_stale(first), ["reloaded bare (groove ? → ?)"])
            again = check_resume.collect(since, str(t / "claude"), data)
        self.assertEqual(again[hub]["stale"], [], "reloaded already: not sent again")
        self.assertEqual(again[hub]["reloaded"], ["bare"])

    def test_reload_sends_reload_plugins_to_idle_stale_sessions_only(self):
        """Sessions kept a week-old groove: nothing acted on check_resume's stale list. /reload-plugins costs no turn
        and moves hooks and skills to the installed version."""
        t = Path(tempfile.mkdtemp())
        make_repo(t / "hub", "---\ngroove-version: 2.7.1\n---\n")
        hub = str((t / "hub").resolve())
        (t / "claude" / "plugins").mkdir(parents=True)
        (t / "claude" / "plugins" / "installed_plugins.json").write_text(json.dumps(
            {"plugins": {"groove@groove": [{"scope": "user", "version": "2.7.1"}]}}))
        proj = t / "claude" / "projects" / "-hub"
        proj.mkdir(parents=True)
        ts = datetime.fromtimestamp(time.time() - 86400, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        for name in ("idle", "busy", "typing"):
            (proj / (name + ".jsonl")).write_text(json.dumps({"type": "attachment", "timestamp": ts, "attachment": {
                "hookName": "SessionStart:startup", "content": "<!-- groove 2.6.0 -->\nThis repo uses groove"}}) + "\n")
        status = {"idle": "idle", "busy": "working", "typing": "idle"}
        data = {"result": {"agents": [{"agent": "claude", "name": n, "pane_id": "p-" + n, "cwd": hub,
                                       "agent_status": status[n], "interactive_ready": True,
                                       "agent_session": {"value": n}} for n in status]}}
        sys.path.insert(0, str(SCRIPTS))
        import check_resume
        import relay
        state = Path(tempfile.mkdtemp())
        saved = (relay.herdr_call, relay.screen_of, os.environ.get("HERDR_PLUGIN_STATE_DIR"))
        sent = []
        try:
            os.environ["HERDR_PLUGIN_STATE_DIR"] = str(state)
            relay.herdr_call = lambda *a: (sent.append(a), (True, {}))[1]
            relay.screen_of = lambda pane: "\u276f\xa0half typed" if pane == "p-typing" else "\u276f\xa0"
            found = check_resume.collect(None, str(t / "claude"), data)[hub]
            self.assertEqual(sorted(found["stale"]), ["busy (groove 2.6.0)", "idle (groove 2.6.0)", "typing (groove 2.6.0)"])
            settled = []
            with mock.patch("reloadturns.settle", lambda before: settled.append(before)):
                lines = check_resume.reload_stale({hub: found})
            self.assertEqual(sent, [("agent", "prompt", "p-idle", "/reload-plugins")], "only the idle one, with no draft")
            self.assertIn("reloaded idle (groove 2.6.0 → 2.7.1)", lines)
            self.assertIn("left busy: it's working", lines)
            self.assertIn("left typing: it has text typed and not sent yet", lines)
            self.assertEqual(settled, [{"p-idle": 0}], "#189: waits for the read session's reload, by its last turn")
            after = check_resume.collect(None, str(t / "claude"), data)[hub]
            self.assertEqual(after["reloaded"], ["idle"], "listed as reloaded, not stale, until the next upgrade")
            self.assertEqual(sorted(after["stale"]), ["busy (groove 2.6.0)", "typing (groove 2.6.0)"])
        finally:
            relay.herdr_call, relay.screen_of = saved[0], saved[1]
            if saved[2] is None:
                os.environ.pop("HERDR_PLUGIN_STATE_DIR", None)
            else:
                os.environ["HERDR_PLUGIN_STATE_DIR"] = saved[2]


class RegistrySpellings(unittest.TestCase):
    """#95: on Windows groovespace_of() gave git's C:/Users/... until it used realpath, and the registry kept that
    beside realpath's spelling. A folder is read as its real path, once: listed once, and forgotten in any spelling."""

    def test_each_groovespace_once_whatever_its_spelling(self):
        t = Path(tempfile.mkdtemp())
        for name in ("hub", "gone"):
            make_repo(t / name, "---\ngroove-version: 2.1.0\n---\n")

        def other(p):  # the same folder spelled another way: git's forward slashes on Windows, a "." elsewhere
            return p.as_posix() if os.name == "nt" else os.path.join(str(p.parent), ".", p.name)
        registry = t / "registry.json"
        registry.write_text(json.dumps({"groovespaces": [str(t / "hub"), other(t / "hub"), str(t / "gone")],
                                        "forgotten": [other(t / "gone")]}))
        p = subprocess.run([sys.executable, str(SCRIPTS / "groovespaces.py"), "--json", "--include-temp", "--no-live",
                            "--no-history", "--claude-dir", str(t / "claude"), "--registry", str(registry)],
                           capture_output=True, text=True, env=dict(os.environ, HERDR_PLUGIN_CONFIG_DIR=str(t / "cfg")))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual([g["name"] for g in json.loads(p.stdout)["groovespaces"]], ["hub"])
        saved = json.loads(registry.read_text())
        self.assertEqual((saved["groovespaces"], saved["forgotten"]),
                         ([os.path.realpath(t / "hub")], [os.path.realpath(t / "gone")]), "written back once, as real paths")


class UpgradePane(unittest.TestCase):
    """#85: herdr's `pane split --cwd <repo>` opened the home folder on Windows, so step 6's admin-update ran in the
    wrong place. upgrade.py pane checks the folder, changes to it in the pane's shell, and says when it couldn't."""

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        import space
        import upgrade
        self.u, self.space = upgrade, space
        self.saved = upgrade.herdr_call, space.foreground_names, upgrade.procs.WINDOWS
        self.calls, self.cwd = [], "/home/me"
        self.repo = tempfile.mkdtemp()

        def herdr_call(*args, **kw):
            self.calls.append(list(args))
            if args[:2] == ("pane", "split"):
                return True, {"pane": {"pane_id": "w1:p9"}}
            if args[:2] == ("pane", "get"):
                return True, {"pane": {"foreground_cwd": self.cwd}}
            if args[:2] == ("pane", "run") and self.fixable:
                self.cwd = self.repo
            return True, {}
        upgrade.herdr_call = herdr_call
        space.foreground_names = lambda pane: {"powershell"}
        self.fixable = True

    def tearDown(self):
        self.u.herdr_call, self.space.foreground_names, self.u.procs.WINDOWS = self.saved

    def test_already_there(self):
        self.cwd = self.repo
        self.assertEqual(self.u.pane_in(self.repo), ("w1:p9", True))
        self.assertFalse([c for c in self.calls if c[:2] == ["pane", "run"]], "nothing typed when it's right")

    def test_changes_folder_in_the_panes_shell(self):
        self.assertEqual(self.u.pane_in(self.repo, wait=1), ("w1:p9", True))
        run = [c for c in self.calls if c[:2] == ["pane", "run"]]
        self.assertEqual(run, [["pane", "run", "w1:p9", "Set-Location -LiteralPath '{}'".format(self.repo)]])

    def test_the_pane_runs_with_the_worklog_gate_off(self):
        """#97: admin-update's turn makes 5 or more tool calls and writes no Work log entry, so with the gate on it was
        sent back to log and commit in the groovespace."""
        self.cwd = self.repo
        self.u.pane_in(self.repo)
        split = next(c for c in self.calls if c[:2] == ["pane", "split"])
        self.assertEqual(split[split.index("--env") + 1], "GROOVE_WORKLOG_GATE=off")

    def test_migrate_runs_claude_with_the_worklog_gate_off(self):
        """#97: `claude -p` prints only the last message, and with the gate on that was Claude's answer to the gate."""
        t = Path(tempfile.mkdtemp())
        make_repo(t / "space", "---\ngroove-version: 2.7.0\n---\n")
        (t / "bin").mkdir()
        py_stub(t / "bin" / "claude", 'print("gate={} args={}".format(os.environ.get("GROOVE_WORKLOG_GATE", ""), '
                                     '" ".join(sys.argv[1:])))')
        env = dict(os.environ, PATH=bin_path(t / "bin"), GROOVE_WORKLOG_GATE="on")
        r = subprocess.run([sys.executable, str(SCRIPTS / "upgrade.py"), "migrate", str(t / "space")],
                           capture_output=True, text=True, env=env)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "gate=off args=-p /groove:admin-update"), r.stderr)

    def test_says_when_it_cant(self):
        self.fixable = False
        self.assertEqual(self.u.pane_in(self.repo, wait=0.6), ("w1:p9", False))

    def test_cd_lines(self):
        self.assertEqual(self.u.cd_line("C:\\Users\\it's", "powershell"), "Set-Location -LiteralPath 'C:\\Users\\it''s'")
        self.assertEqual(self.u.cd_line("C:\\x y", "cmd"), 'cd /d "C:\\x y"')
        self.assertEqual(self.u.cd_line("/home/x y", "sh"), "cd '/home/x y'")


class RestartHerdr(unittest.TestCase):
    def test_dry_run_names_the_session_and_changes_nothing(self):
        t = Path(tempfile.mkdtemp())
        fake = py_stub(t / "bin" / "herdr", 'print(\'{"sessions":[{"default":false,"name":"work","running":true,'
                                            '"socket_path":"/x/work.sock"}]}\')')
        env = dict(os.environ, PATH=bin_path(fake.parent), HERDR_SOCKET_PATH="/x/work.sock",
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

    def test_a_click_goes_to_the_session_on_that_line(self):
        """Clicking a session in the board goes to it, as enter does; the wheel moves the selection."""
        class Curses:  # what draw() and mouse() use of the curses module, without a terminal
            A_BOLD, A_DIM, BUTTON1_PRESSED, BUTTON4_PRESSED, BUTTON5_PRESSED = 1, 2, 4, 8, 16
            error = Exception

        class Screen:
            def __init__(self):
                self.lines = {}

            def getmaxyx(self):
                return 40, 120

            def erase(self):
                self.lines = {}

            def addnstr(self, y, x, text, n, attr=0):
                self.lines[y] = self.lines.get(y, "") + text

            def refresh(self):
                pass
        model = self.board.build_model(report_with(["idle", "blocked", "working"]))
        scr = Screen()
        hits = self.board.draw(scr, Curses, model, 0, {}, "")
        self.assertTrue(hits, "draw says which line shows which selection")
        for y, n in hits.items():
            self.assertIn(model["order"][n]["name"], scr.lines[y], "line {} shows the session it selects".format(y))
        y = next(y for y, n in hits.items() if model["order"][n]["name"] == "thread 2")
        sel, go = self.board.mouse((0, 5, y, 0, Curses.BUTTON1_PRESSED), hits, 0, Curses)
        self.assertEqual((model["order"][sel]["name"], go), ("thread 2", True))
        self.assertEqual(self.board.mouse((0, 5, 0, 0, Curses.BUTTON1_PRESSED), hits, 3, Curses), (3, False),
                         "a click on the header goes nowhere")
        self.assertEqual(self.board.mouse((0, 5, y, 0, Curses.BUTTON5_PRESSED), hits, 3, Curses), (4, False))
        self.assertEqual(self.board.mouse((0, 5, y, 0, Curses.BUTTON4_PRESSED), hits, 3, Curses), (2, False))

    def test_windows_asks_for_the_wheel_bit_too(self):
        """#96: without PDCurses' own wheel bit, windows-curses reports a turn of the wheel with no button."""
        class Curses:  # windows-curses 2.4.2's values
            BUTTON1_PRESSED, BUTTON4_PRESSED, BUTTON5_PRESSED = 0x2, 0x10000, 0x200000
        self.assertEqual(self.board.mouse_mask(Curses, windows=True), 0x2210002)
        self.assertEqual(self.board.mouse_mask(Curses, windows=False), 0x210002, "ncurses: as it was")
        self.assertEqual(self.board.mouse((0, 9, 4, 0, 0x200000), {}, 1, Curses), (2, False), "wheel down")
        self.assertEqual(self.board.mouse((0, 9, 4, 0, 0x10000), {}, 1, Curses), (0, False), "wheel up")

    def test_one_stray_key_doesnt_end_the_board(self):
        """#190: the board quit on Esc or q, with the sidebar and the watch in it. Esc does nothing now, and drops the
        key an Alt or Option combination sends after it; q quits only when pressed again within QUIT_AGAIN."""
        q, step = ord("q"), self.board.quit_step
        self.assertEqual(step(q, 0.0, 100.0), (False, 100.0), "the first q only arms")
        self.assertEqual(step(q, 100.0, 101.0), (True, 0.0), "a second q soon after quits")
        self.assertEqual(step(q, 100.0, 100.0 + self.board.QUIT_AGAIN + 1), (False, 100.0 + self.board.QUIT_AGAIN + 1),
                         "too late: it arms again")
        self.assertEqual(step(ord("j"), 100.0, 101.0), (False, 0.0), "any other key disarms")
        self.assertEqual(step(27, 0.0, 100.0), (False, 0.0), "Esc doesn't quit")

        class Screen:
            def __init__(self):
                self.calls, self.keys = [], [ord("R")]

            def timeout(self, t):
                self.calls.append(("timeout", t))

            def getch(self):
                self.calls.append("getch")
                return self.keys.pop(0) if self.keys else -1
        scr = Screen()
        self.board.drop_alt(scr)
        self.assertEqual(scr.calls, [("timeout", 0), "getch", ("timeout", 250)], "Alt+R: the R is read and dropped")
        self.assertEqual(scr.keys, [])

    def test_the_wheel_goes_down_with_either_mouse_interface(self):
        """#186: macOS's own Python has ncurses' older mouse interface, with no button 5: its wheel-down comes as
        REPORT_MOUSE_POSITION. The board didn't ask for it, and the wheel only went up. The values are each
        interface's own."""
        class Old:  # ncurses mouse version 1 (macOS's Python 3.9)
            BUTTON1_PRESSED, BUTTON4_PRESSED, REPORT_MOUSE_POSITION = 0x2, 0x80000, 0x8000000

        class New:  # mouse version 2
            BUTTON1_PRESSED, BUTTON4_PRESSED, BUTTON5_PRESSED, REPORT_MOUSE_POSITION = 0x4, 0x10000, 0x200000, 0x10000000
        for c, down in ((Old, 0x8000000), (New, 0x200000)):
            self.assertEqual(self.board.wheel(c), (c.BUTTON4_PRESSED, down))
            self.assertEqual(self.board.mouse_mask(c, windows=False), c.BUTTON1_PRESSED | c.BUTTON4_PRESSED | down,
                             "asked for")
            self.assertEqual(self.board.mouse((0, 5, 9, 0, down), {}, 3, c), (4, False), "down")
            self.assertEqual(self.board.mouse((0, 5, 9, 0, c.BUTTON4_PRESSED), {}, 3, c), (2, False), "up")
        self.assertEqual(self.board.mouse((0, 5, 9, 0, 0x200000), {}, 3, Old), (3, False),
                         "0x200000 is button 4's double click in the older interface, not the wheel")
        self.assertEqual(self.board.mouse((0, 5, 9, 0, New.REPORT_MOUSE_POSITION), {}, 3, New), (3, False),
                         "with button 5 named, a position report is only that")

    def test_a_trackpads_sideways_drift_doesnt_turn_the_wheel(self):
        """A trackpad's scroll up drifts sideways too, and herdr passes that on as wheel buttons 6 and 7. The older
        mouse interface reports them as REPORT_MOUSE_POSITION, its wheel-down (#186): at the top of the list the
        selection flickered between the first two rows. There, a step against the last one within WHEEL_TURN is
        dropped."""
        class Old:  # ncurses mouse version 1 (macOS's Python 3.9): no button 5
            BUTTON1_PRESSED, BUTTON4_PRESSED, REPORT_MOUSE_POSITION = 0x2, 0x80000, 0x8000000

        class New:  # mouse version 2: the sideways buttons aren't its wheel-down
            BUTTON1_PRESSED, BUTTON4_PRESSED, BUTTON5_PRESSED, REPORT_MOUSE_POSITION = 0x4, 0x10000, 0x200000, 0x10000000

        def scroll(c, events, sel, rows=10):
            """The selection after each (time, bstate), as the board's loop does it."""
            seen, last = [], None
            for now, state in events:
                moved, _ = self.board.mouse((0, 5, 9, 0, state), {}, sel, c)
                sel, last = self.board.wheel_turn(sel, moved, last, now, c)
                sel = max(0, min(sel, rows - 1))
                seen.append(sel)
            return seen
        up, drift = Old.BUTTON4_PRESSED, Old.REPORT_MOUSE_POSITION
        swipe = [(0.00, up), (0.02, up), (0.03, drift), (0.04, up), (0.05, drift), (0.06, up), (0.08, up)]
        self.assertEqual(scroll(Old, swipe, 0), [0] * 7, "at the top: no flicker to the second row")
        self.assertEqual(scroll(Old, swipe, 6), [5, 4, 4, 3, 3, 2, 1], "mid-list: up all the way, no step back")
        turn = swipe + [(0.08 + self.board.WHEEL_TURN + 0.05, drift), (0.40, drift), (0.41, up), (0.42, drift)]
        self.assertEqual(scroll(Old, turn, 6)[-4:], [2, 3, 3, 4], "after a pause the wheel turns, and stays turned")
        self.assertEqual(scroll(Old, [(0.0, drift), (0.01, drift), (0.02, drift)], 0), [1, 2, 3], "down is down")
        new = [(0.00, New.BUTTON4_PRESSED), (0.01, New.BUTTON5_PRESSED), (0.02, New.BUTTON4_PRESSED)]
        self.assertEqual(scroll(New, new, 3), [2, 3, 2], "with button 5 named, every step counts")

    def test_a_narrow_board_keeps_the_groovehub_part_of_its_header(self):
        """#96: beside the chat the board is about 64 columns wide, and `groovehub off in N — h` was cut off."""
        class Curses:
            A_BOLD, A_DIM = 1, 2
            error = Exception

        class Screen:
            def __init__(self, w):
                self.w, self.lines = w, {}

            def getmaxyx(self):
                return 40, self.w

            def erase(self):
                self.lines = {}

            def addnstr(self, y, x, text, n, attr=0):
                self.lines[y] = (self.lines.get(y, "") + text)[:self.w - 1]

            def refresh(self):
                pass
        model = self.board.build_model(report_with(["idle"]))
        model["hub"] = {"line": "", "off": [{"name": "notes", "path": "x"}]}
        for w, line in ((64, 2), (200, 1)):  # line 0: the view bar
            scr = Screen(w)
            self.board.draw(scr, Curses, model, 0, {}, "")
            self.assertIn("groovehub off in 1 — h", scr.lines[line], (w, scr.lines))
        self.assertTrue(scr.lines[0].startswith("[board]"), "the view bar on top")
        self.assertTrue(scr.lines[1].startswith("grooveherdr board ·"), "a wide board keeps it on one line")
        model["hub"] = {}
        scr = Screen(40)
        self.board.draw(scr, Curses, model, 0, {}, "")
        self.assertTrue(scr.lines[2].strip(), "no groovehub part: no empty line under a cut header")

    def test_needs_you_lists_asking_then_unread_and_selection_starts_there(self):
        model = self.board.build_model(report_with(["idle", "done", "working", "blocked", "idle"]))
        self.assertEqual([a["mark"] for a in model["needs_you"]], ["asking", "unread"],
                         "herdr's blocked is asking, its done is unread")
        self.assertEqual([a["name"] for a in model["order"][:2]], ["thread 3", "thread 1"])
        self.assertEqual(len(model["order"]), 8, "NEEDS YOU's two, then every session in its space, the one outside "
                                                 "groovespaces included")
        done = model["needs_you"][1]
        where = [i for i, x in enumerate(model["order"]) if x is done]
        self.assertEqual(len(where), 2, "a done session can be selected under NEEDS YOU and in its space")
        self.assertGreaterEqual(where[1], 2, "the second time is in its space's list, after NEEDS YOU")
        # #58 lists spaces first (they replace the groovespace sections); groovespaces keep a line each with their flags
        self.assertEqual([g["name"] for g in model["groovespaces"]], ["hub"])
        self.assertEqual([sp["space"] for sp in model["spaces"]], ["Area 1", "Area 2", "Elsewhere"],
                         "a report without herdr's space list: grouped by the space's label")

    def test_text_render_and_once_mode(self):
        model = self.board.build_model(report_with(["blocked", "idle"]))
        text = self.board.render_text(model)
        self.assertIn("NEEDS YOU", text)
        self.assertIn("? asking", text)
        self.assertIn(self.board.LEGEND, text)
        self.assertIn("hub  groove 2.1.1", text)
        t = Path(tempfile.mkdtemp())
        (t / "report.json").write_text(json.dumps(report_with(["done"])))
        p = subprocess.run([sys.executable, str(SCRIPTS / "board.py"), "--once", "--report", str(t / "report.json")],
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("◆ unread", p.stdout)
        self.assertNotIn("done", p.stdout.replace("groovespaces", ""), "`done` is for tasks, never a session")


def spaces_report():
    """Three spaces in herdr's order: one with a named tab and a tab with herdr's default label, one with no Claude
    session, one tab shared by two sessions."""
    def agent(pane, ws, tab, state, title, seq=0, name=""):
        return {"pane_id": pane, "workspace_id": ws, "workspace": {"w1": "Area one", "w2": "Area two",
                "w3": "Area three"}[ws], "tab_id": tab, "tab": {"w1:t1": "assessments", "w3:t1": "release"}.get(tab, ""),
                "agent": "claude", "name": name, "state": state, "title": title, "completion_seq": seq, "cwd": "/x"}
    return {"notes": [], "groovespaces": [], "other_agents": [
        agent("w3:p1", "w3", "w3:t1", "working", "Cut the release"),
        agent("w1:p2", "w1", "w1:t2", "idle", "Second thread"),
        agent("w1:p1", "w1", "w1:t1", "done", "Commit frequency question"),
        agent("w3:p2", "w3", "w3:t1", "idle", "Check the notes")],
        "spaces": [
            {"workspace_id": "w1", "label": "Area one", "number": 1,
             "tabs": [{"tab_id": "w1:t1", "label": "assessments", "number": 1}, {"tab_id": "w1:t2", "label": "2", "number": 2}]},
            {"workspace_id": "w2", "label": "Area two", "number": 2, "tabs": [{"tab_id": "w2:t1", "label": "1", "number": 1}]},
            {"workspace_id": "w3", "label": "Area three", "number": 3,
             "tabs": [{"tab_id": "w3:t1", "label": "release", "number": 1}]}]}


class BoardSessions(unittest.TestCase):
    """#58: sessions by tab label, a one-line recap, a clear mark, every space."""

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        import board
        self.board = board

    def test_recap_line_or_last_line_of_the_last_reply(self):
        pane = "\n".join([
            "⏺ Bash(git status)", "  ⎿  clean",
            "⏺ I opened the PR.", "", "  CI is still running.",
            "✻ Cooked for 3s · done 21:00",
            "※ recap: Waiting on CI for the release PR. (turn off recaps in /config)",
            "❯ "])
        self.assertEqual(self.board.recap_of(pane), "Waiting on CI for the release PR.")
        no_recap = pane.replace("※ recap: Waiting on CI for the release PR. (turn off recaps in /config)", "")
        self.assertEqual(self.board.recap_of(no_recap), "CI is still running.", "tool calls and status lines skipped")
        self.assertEqual(self.board.recap_of("⏺ CronList\n  ⎿  No scheduled jobs\n⏺ Skill(loop)\n"), "")
        self.assertEqual(self.board.recap_of("⏺ Done\n"), "Done", "a one-word reply isn't a tool call")
        self.assertEqual(self.board.recap_of(""), "")

    def test_marks(self):
        """The agreed words: working, asking, unread, idle (done is for tasks)."""
        mark = self.board.mark
        self.assertEqual(mark("blocked"), "asking")
        self.assertEqual(mark("working"), "working")
        self.assertEqual(mark("done"), "unread", "herdr's done: finished, not looked at")
        self.assertEqual(mark("done", recap="Shall I push it?"), "asking", "unread, and it asks you something")
        self.assertEqual(mark("idle", recap="Merge it now?"), "idle", "you've read it: it waits for your next message")
        self.assertEqual(mark("unknown"), "idle")
        self.assertEqual(set(self.board.LABEL.values()), {"working", "asking", "unread", "idle"})

    def test_every_space_in_order_with_sessions_named_by_their_tab(self):
        model = self.board.build_model(spaces_report(), recaps={"w1:p1": "Shall I commit the summary?"})
        self.assertEqual([sp["space"] for sp in model["spaces"]], ["Area one", "Area two", "Area three"])
        one, two, three = model["spaces"]
        self.assertEqual([(s["name"], s["detail"]) for s in one["sessions"]],
                         [("assessments", ""), ("Second thread", "")], "the tab's label; Claude's title for a numbered tab")
        self.assertEqual(two["sessions"], [], "a space with no Claude session still shows")
        self.assertEqual([(s["name"], s["detail"]) for s in three["sessions"]],
                         [("release", "Cut the release"), ("release", "Check the notes")],
                         "a shared tab: Claude's title tells its sessions apart")
        self.assertEqual([(s["name"], s["mark"]) for s in model["needs_you"]], [("assessments", "asking")])
        self.assertIn(two, model["order"], "an empty space can be selected, to close it")
        text = self.board.render_text(model)
        self.assertIn("? asking   assessments · Area one — Shall I commit the summary?", text)
        self.assertIn("Area two\n  (no Claude sessions)", text)
        self.assertIn("● working  release · Cut the release", text)


    def test_a_named_tab_with_no_claude_session_is_listed_and_a_spare_shell_isnt(self):
        """A task's tab running something else (a setup wizard): a `terminal` row, in tab order, that enter goes to.
        A tab with herdr's default label (its number) is a spare shell and stays out."""
        report = spaces_report()
        report["spaces"][0]["tabs"].insert(1, {"tab_id": "w1:t3", "label": "PDM-0038", "number": 3})
        model = self.board.build_model(report)
        one, two, _ = model["spaces"]
        self.assertEqual([(r["kind"], r["name"]) for r in one["rows"]],
                         [("session", "assessments"), ("tab", "PDM-0038"), ("session", "Second thread")])
        self.assertEqual([s["name"] for s in one["sessions"]], ["assessments", "Second thread"], "sessions stay sessions")
        self.assertEqual(model["counts"]["sessions"], 4)
        self.assertEqual(two["rows"], [], "tab 1, herdr's default label: a spare shell")
        self.assertIn(one["terminals"][0], model["order"], "selectable")
        text = self.board.render_text(model)
        self.assertIn("Area one\n  ◆ unread   assessments\n  ▫ terminal PDM-0038\n  ○ idle     Second thread", text)
        self.assertIn("Area two\n  (no Claude sessions)", text)


BOARD_HERDR = """#!{python}
# A stand-in for herdr for the board's close keys. world.json: workspaces, tabs, panes, agents (by pane:
# agent_status, session, workspace_id, exits: whether /exit ends it). Calls are logged to calls.log.
import json, os, sys
here = os.path.dirname(os.path.abspath(__file__))
path = os.path.join(here, "world.json")
w = json.load(open(path))
args = sys.argv[1:]
with open(os.path.join(here, "calls.log"), "a") as f:
    f.write(" ".join(args) + "\\n")
def out(result):
    print(json.dumps({{"result": result}}))
def opt(name):
    return args[args.index(name) + 1] if name in args else None
if args[:2] == ["workspace", "list"]:
    out({{"workspaces": w["workspaces"]}})
elif args[:2] == ["tab", "list"]:
    out({{"tabs": [t for t in w["tabs"] if t["workspace_id"] == opt("--workspace")]}})
elif args[:2] == ["pane", "list"]:
    out({{"panes": [p for p in w["panes"] if p["workspace_id"] == opt("--workspace")]}})
elif args[:2] == ["agent", "get"]:
    a = w["agents"].get(args[2]) or next((x for x in w["agents"].values() if x.get("name") == args[2]), None)
    if a:
        out({{"agent": dict(a, agent_session={{"value": a.get("session", "")}})}})
    else:
        print(json.dumps({{"error": {{"code": "agent_not_found"}}}})); sys.exit(1)
elif args[:2] == ["agent", "prompt"] and args[3] == "/exit":
    if w["agents"].get(args[2], {{}}).get("exits", True):
        w["agents"].pop(args[2], None)
    out({{"type": "ok"}})
else:
    out({{"type": "ok"}})
json.dump(w, open(path, "w"))
"""


class BoardClose(unittest.TestCase):
    """#58: closing a session or a space from the board, after a confirmation that names what closes."""

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        import board
        self.board = board
        self.t = Path(tempfile.mkdtemp())
        (self.t / "bin").mkdir()
        stub = self.t / "bin" / "herdr"
        make_stub(stub, BOARD_HERDR.format(python=sys.executable))
        (self.t / "cfg").mkdir()
        (self.t / "cfg" / "space.json").write_text(json.dumps({"label": "grooveherdr"}))
        world = {
            "workspaces": [{"workspace_id": "wG", "label": "grooveherdr"}, {"workspace_id": "w1", "label": "Area one"}],
            "tabs": [{"tab_id": "w1:t1", "workspace_id": "w1", "label": "GRV-0042", "number": 1},
                     {"tab_id": "w1:t2", "workspace_id": "w1", "label": "notes", "number": 2}],
            "panes": [{"pane_id": "w1:p1", "workspace_id": "w1", "tab_id": "w1:t1", "agent": "claude"},
                      {"pane_id": "w1:p2", "workspace_id": "w1", "tab_id": "w1:t2"}],
            "agents": {"w1:p1": {"agent_status": "idle", "session": "sess-42", "workspace_id": "w1"},
                       "wG:p2": {"agent_status": "idle", "session": "sess-g", "workspace_id": "wG", "name": "grooveherdr"}}}
        (self.t / "bin" / "world.json").write_text(json.dumps(world))
        self.saved = dict(os.environ)
        os.environ.update(PATH=bin_path(self.t / "bin"), HERDR_PLUGIN_CONFIG_DIR=str(self.t / "cfg"),
                          HERDR_PLUGIN_STATE_DIR=str(self.t / "state"))
        for k in ("HERDR_PANE_ID", "HERDR_WORKSPACE_ID"):
            os.environ.pop(k, None)
        self.session = {"kind": "session", "pane_id": "w1:p1", "workspace_id": "w1", "space": "Area one",
                        "name": "GRV-0042", "tab": "GRV-0042", "mark": "idle", "state": "idle", "cwd": "/repo"}

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self.saved)

    def calls(self):
        log = self.t / "bin" / "calls.log"
        return log.read_text().splitlines() if log.exists() else []

    def test_session_confirmation_names_what_closes(self):
        protected = self.board.protected_spaces()
        self.assertEqual(protected, {"wG"}, "the grooveherdr space, by its label and by its agent")
        plan = self.board.session_plan(self.session, protected)
        text = "\n".join(plan["lines"])
        self.assertIn("Close GRV-0042 in Area one?", text)
        self.assertIn("claude --resume sess-42` in /repo", text)
        self.assertIn("skips /groove:session-park", text, "a task's tab")
        self.assertIsNone(plan["word"], "idle: one key confirms")
        self.assertNotIn("last tab", text, "the space has another tab")
        busy = dict(self.session, mark="working", state="working")
        self.assertEqual(self.board.session_plan(busy, protected)["word"], "close", "working: type close")
        asking = dict(self.session, mark="asking", state="blocked")
        self.assertEqual(self.board.session_plan(asking, protected)["word"], "close")

    def test_never_the_grooveherdrs_own(self):
        protected = self.board.protected_spaces()
        own = dict(self.session, pane_id="wG:p2", workspace_id="wG", agent_name="grooveherdr")
        self.assertIn("refuse", self.board.session_plan(own, protected))
        self.assertIn("refuse", self.board.space_plan({"workspace_id": "wG", "space": "grooveherdr"}, {}, protected))

    def test_closing_an_idle_session_exits_it_first_and_logs_the_resume(self):
        message = self.board.close_session(self.session, "sess-42", sleep=lambda s: None)
        self.assertEqual(message, "closed GRV-0042; resume: claude --resume sess-42")
        calls = self.calls()
        self.assertIn("agent prompt w1:p1 /exit", calls)
        self.assertLess(calls.index("agent prompt w1:p1 /exit"), calls.index("pane close w1:p1"))
        log = (self.t / "state" / "closed-sessions.log").read_text()
        self.assertIn("Area one · GRV-0042 · claude --resume sess-42 · /repo", log)

    def test_the_last_tab_in_a_space_leaves_the_space_standing(self):
        """herdr closes a space with its last tab (seen in a real run): an empty shell tab takes the session's place."""
        world = json.loads((self.t / "bin" / "world.json").read_text())
        world["panes"] = [p for p in world["panes"] if p["pane_id"] == "w1:p1"]
        (self.t / "bin" / "world.json").write_text(json.dumps(world))
        plan = self.board.session_plan(self.session, self.board.protected_spaces())
        self.assertIn("It's the last tab in Area one: an empty shell tab takes its place, so the space stays.", plan["lines"])
        self.board.close_session(self.session, "sess-42", sleep=lambda s: None)
        calls = self.calls()
        made = next(i for i, c in enumerate(calls) if c.startswith("tab create --workspace w1"))
        self.assertLess(made, calls.index("pane close w1:p1"))

    def test_a_working_session_gets_no_exit(self):
        """/exit would go into its turn (or a blocked session's dialog): close the pane; Claude keeps the session."""
        self.board.close_session(dict(self.session, state="working", mark="working"), "sess-42", sleep=lambda s: None)
        self.assertNotIn("agent prompt w1:p1 /exit", self.calls())
        self.assertIn("pane close w1:p1", self.calls())

    def test_closing_a_space_lists_every_tab_then_closes_it(self):
        model = {"spaces": [], "order": [self.session], "needs_you": []}
        plan = self.board.space_plan({"workspace_id": "w1", "space": "Area one"}, model, self.board.protected_spaces())
        text = "\n".join(plan["lines"])
        self.assertIn("Close the space Area one and everything in it?", text)
        self.assertIn("tab GRV-0042: GRV-0042 (idle, claude --resume sess-42, skips /groove:session-park)", text)
        self.assertIn("tab notes: shell", text)
        self.assertIsNone(plan["word"])
        message = self.board.close_space({"workspace_id": "w1", "space": "Area one"}, plan["sessions"], sleep=lambda s: None)
        self.assertTrue(message.startswith("closed Area one"), message)
        calls = self.calls()
        self.assertLess(calls.index("agent prompt w1:p1 /exit"), calls.index("workspace close w1"))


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
        self.assertEqual(root["second"]["command"], run_argv(os.path.join(cfg, RUN)) + ["board.py"],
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
    out({{"process_info": {{"foreground_processes": [] if st.get("no_argv") else [{{"argv": argv}}]}}}})
elif args[:2] == ["pane", "read"]:
    print("grooveherdr board · 1 spaces · 2 sessions · 0 need you" if st["running"] else "PS C:\\> ")
elif args[:2] == ["pane", "run"]:
    st["running"] = True
    st["starts"] = st.get("starts", 0) + 1
    out({{"type": "ok"}})
elif args[:2] == ["pane", "send-keys"] and args[-1] == "R":
    st["reloads"] = st.get("reloads", 0) + 1  # the board execs itself: still running, in the same pane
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
        make_stub(stub, FAKE_HERDR.format(python=sys.executable))
        (t / "bin" / "state.json").write_text(json.dumps(state))
        env = dict(os.environ, PATH=bin_path(stub.parent),
                   HERDR_PLUGIN_CONFIG_DIR=str(t / "cfg"), HERDR_PLUGIN_STATE_DIR=str(t / "state"))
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

    def test_a_board_herdr_shows_no_process_for_is_known_by_its_screen(self):
        """#91: on Windows process-info can come back empty; the launch command typed into a live board went to a
        session as a message. The board's header on screen says it runs."""
        result, calls = self.board({"space": True, "running": True, "no_argv": True})
        self.assertEqual(result["board"], "running")
        self.assertFalse(any(c.startswith("pane run") for c in calls), calls)
        result, calls = self.board({"space": True, "running": False, "no_argv": True})
        self.assertEqual(result["board"], "restarted", "no header: a bare shell gets the board")
        result, calls = self.board({"space": True, "running": False})
        if sys.platform == "win32":  # herdr lists only the shell over a live board there: the screen decides (#96)
            self.assertTrue(any(c.startswith("pane read") for c in calls), calls)
        else:
            self.assertFalse(any(c.startswith("pane read") for c in calls), "a shell in the foreground needs no screen")

    def test_no_space_creates_nothing(self):
        result, _ = self.board({"space": False, "running": False})
        self.assertEqual(result, {"space": None, "board": "no grooveherdr space"})

    def test_restart_reloads_the_running_board_in_its_pane(self):
        """After `herdr plugin update`, --restart loads the new board without a herdr restart. It sends `R`: quitting
        with `q` would close the pane, since herdr closes a pane when its command ends."""
        result, calls = self.board({"space": True, "running": True}, "--restart")
        self.assertEqual(result["board"], "reloaded")
        self.assertIn("pane send-keys w1:p2 R", calls)
        self.assertNotIn("pane send-keys w1:p2 q", calls)
        self.assertFalse(any(c.startswith("pane run") for c in calls), "no new board typed into the pane")

    def test_a_second_start_right_after_the_first_types_nothing(self):
        """#162: after a restart both restart_herdr.py and herdr's startup command start the board. A second command
        typed into a board already starting would land in it as keys."""
        sys.path.insert(0, str(SCRIPTS))
        import space
        with mock.patch.dict(os.environ, {"HERDR_PLUGIN_STATE_DIR": tempfile.mkdtemp()}):
            self.assertTrue(space.claim_start())
            self.assertFalse(space.claim_start(), "the other one just typed it")
            self.assertTrue(space.claim_start(now=time.time() + space.STARTING_FOR + 1), "it had its time to come up")

    def test_herdrs_startup_command_starts_the_board_with_grooveherdrs_own_state(self):
        """#162: after a reboot herdr was started without restart_herdr.py, and its restore doesn't re-run the board:
        the board and the watch stayed down for two days. herdr runs scripts/startup.py whenever its server starts,
        with a state folder of its own and, from a login item, a PATH without herdr on it."""
        t = Path(tempfile.mkdtemp())
        stub = t / "bin" / "herdr"
        make_stub(stub, FAKE_HERDR.format(python=sys.executable))
        (t / "bin" / "state.json").write_text(json.dumps({"space": True, "running": False}))
        env = dict(os.environ, PATH=system_path(), HERDR_BIN_PATH=str(stub), HERDR_PLUGIN_CONFIG_DIR=str(t / "cfg"),
                   HERDR_PLUGIN_STATE_DIR=str(t / "herdr-state"), XDG_STATE_HOME=str(t / "xdg-state"))
        p = subprocess.run([sys.executable, str(SCRIPTS / "startup.py")], capture_output=True, text=True, env=env,
                           encoding="utf-8", timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn('"board": "restarted"', p.stdout)
        calls = (t / "bin" / "calls.log").read_text().splitlines()
        self.assertTrue(any(c.startswith("pane run w1:p2") and c.endswith("board.py") for c in calls), calls)
        self.assertTrue((t / "xdg-state" / "grooveherdr" / "board-starting").exists(), "grooveherdr's own state")
        self.assertFalse((t / "herdr-state").exists(), "not the folder herdr gives its startup command")

    def test_the_startup_command_drops_board_records_from_before_the_server(self):
        """After #160, on Windows board.pid decides whether a board runs. One left from before a reboot names a pid
        Windows may have given another process since, and the board wouldn't be started again."""
        sys.path.insert(0, str(SCRIPTS))
        import startup
        self.assertTrue(os.environ.get("HERDR_PLUGIN_STATE_DIR"), "importing it leaves this process's state alone")
        state = Path(tempfile.mkdtemp())
        with mock.patch.dict(os.environ, {"HERDR_PLUGIN_STATE_DIR": str(state)}):
            for name in ("board.pid", "board-modal"):
                (state / name).write_text("{}")
                os.utime(state / name, (time.time() - 3600,) * 2)
            startup.drop_old_records(started=time.time() - 60)
            self.assertEqual(sorted(p.name for p in state.iterdir()), [], "an earlier server's")
            (state / "board.pid").write_text('{"w1:p2": 42}')
            startup.drop_old_records(started=time.time() - 60)
            self.assertTrue((state / "board.pid").exists(), "a board of this server's")

    def test_the_manifest_runs_the_startup_command_on_every_platform(self):
        toml = (HERDR / "herdr-plugin.toml").read_text()
        entries = re.findall(r'(?ms)^\[\[startup\]\]\n(.*?)(?=^\[|\Z)', toml)
        self.assertEqual(len(entries), 2, entries)
        self.assertTrue(all("startup.py" in e for e in entries))
        self.assertEqual(sorted(re.search(r'platforms = (\[.*\])', e).group(1) for e in entries),
                         ['["linux", "macos"]', '["windows"]'])

    def test_waits_for_the_board_pane_to_come_back(self):
        """Right after a restart herdr may not have restored the board pane yet."""
        result, _ = self.board({"space": True, "running": False, "board_after": 3}, "--wait", "10")
        self.assertEqual(result["board"], "restarted")
        result, calls = self.board({"space": True, "running": False, "board_after": 99})
        self.assertEqual(result["board"], "no board pane", "without --wait it answers at once")
        self.assertFalse(any(c.startswith("pane split") for c in calls), "board never makes a pane")

    def test_open_makes_a_closed_board_pane_again(self):
        """#96: with the board's pane closed, `space.py board` said `no board pane`, and nothing made one again, not
        even `open`, which the upgrade skill suggests for it. `open` now puts one beside the chat; `board` still
        doesn't, since right after a restart the pane may only be missing until herdr restores it."""
        sys.path.insert(0, str(SCRIPTS))
        import space
        calls = []

        def herdr(*args, **kwargs):
            calls.append(" ".join(args))
            return 0, {"result": {"pane": {"pane_id": "w1:p3"}}} if args[:2] == ("pane", "split") else {"result": {}}
        with mock.patch.object(space, "herdr", herdr), \
                mock.patch.object(space, "panes_of", lambda ws: [{"pane_id": "w1:p1", "label": "chat"}]), \
                mock.patch.object(space, "run_board", lambda pane: calls.append("run_board " + pane)), \
                mock.patch.object(space, "claim_start", lambda: True), mock.patch.object(space.time, "sleep"):
            self.assertEqual(space.ensure_board("w1"), "no board pane")
            self.assertEqual(calls, [], "without make, nothing is made")
            self.assertEqual(space.ensure_board("w1", "/home/me", make=True), "made")
        self.assertEqual(calls, ["pane split w1:p1 --direction right --ratio 0.5 --cwd /home/me --no-focus",
                                 "pane rename w1:p3 board", "run_board w1:p3"])

    def test_a_starting_board_drops_records_of_boards_that_are_gone(self):
        """#96: a board whose pane was closed never removed its own entry from board.pid."""
        sys.path.insert(0, str(SCRIPTS))
        import board
        gone = subprocess.Popen([sys.executable, "-c", "pass"])
        gone.wait()
        state = Path(tempfile.mkdtemp())
        (state / "board.pid").write_text(json.dumps({"w1:p2": gone.pid, "w2:p1": os.getpid()}))
        with mock.patch.dict(os.environ, {"HERDR_PLUGIN_STATE_DIR": str(state), "HERDR_PANE_ID": "w1:p3"}):
            board.record_pid(True)
        self.assertEqual(json.loads((state / "board.pid").read_text()), {"w2:p1": os.getpid(), "w1:p3": os.getpid()})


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
        self.assertEqual(self.kinds(old, new), [("asking", "w1:p3")])

    def test_blocked_is_reported_once(self):
        old = self.snap(("w1:p1", "working", 1))
        new = self.snap(("w1:p1", "blocked", 1))
        self.assertEqual(self.kinds(old, new), [("asking", "w1:p1")])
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
        steps, self.w.ran_steps = self.w.ran_steps, lambda c: {"never": 0, "ran": 3}.get(c.get("detailsUrl"))
        try:
            rows = self.w.pr_rows([{"number": n, "title": n, "isDraft": False, "mergeable": "MERGEABLE",
                                    "statusCheckRollup": [{"conclusion": "SUCCESS"},
                                                          {"conclusion": "CANCELLED", "detailsUrl": n}]}
                                   for n in ("never", "ran", "unknown")])
        finally:
            self.w.ran_steps = steps
        self.assertEqual({n: r["verdict"] for n, r in rows.items()},
                         {"never": "pending", "ran": "failing", "unknown": "failing"},
                         "cancelled before a step ran (no runner came): nothing was tested (#156)")
        self.assertIsNone(self.w.ran_steps({"detailsUrl": "https://example.com/x"}), "not a GitHub job link")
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

        self.assertIn("baseline: 1 agents watched, 1 groovespaces", check(("w1:p1", "idle", 4)),
                      "grooveherdr's own version entry is not a groovespace")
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


FAKE_CLAUDE = """#!{python}
import os, sys
here = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(here, "claude.log"), "a") as f:
    f.write(" ".join(sys.argv[1:]) + "\\n")
sys.exit(1 if os.path.exists(os.path.join(here, "fail")) else 0)
"""


class Freshness(unittest.TestCase):
    """New releases show as `behind` without a hand refresh: Claude Code's copy of the marketplace is refreshed when
    it's over an hour old (its own lastUpdated says when)."""

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        import groovespaces
        self.g = groovespaces
        self.t = Path(tempfile.mkdtemp())
        (self.t / "bin").mkdir()
        make_stub(self.t / "bin" / "claude", FAKE_CLAUDE.format(python=sys.executable))
        self.plugins = self.t / "plugins"
        self.plugins.mkdir()
        self.saved = os.environ["PATH"]
        os.environ["PATH"] = bin_path(self.t / "bin", rest=self.saved)
        os.environ["GROOVEHERDR_NO_REMOTE"] = "1"

    def tearDown(self):
        os.environ["PATH"] = self.saved
        os.environ.pop("GROOVEHERDR_NO_REMOTE", None)

    def known(self, ago):
        stamp = datetime.fromtimestamp(time.time() - ago, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        (self.plugins / "known_marketplaces.json").write_text(json.dumps(
            {"groove": {"source": {"source": "github", "repo": "andreadellacorte/groove"}, "lastUpdated": stamp}}))

    def calls(self):
        log = self.t / "bin" / "claude.log"
        return log.read_text().splitlines() if log.exists() else []

    def test_refreshes_only_when_over_an_hour_old(self):
        self.known(600)
        self.assertEqual(self.g.refresh_marketplace(str(self.plugins)), "fresh")
        self.assertEqual(self.calls(), [])
        self.known(7200)
        self.assertEqual(self.g.refresh_marketplace(str(self.plugins)), "refreshed")
        self.assertEqual(self.calls(), ["plugin marketplace update groove"])

    def test_a_newer_release_refreshes_at_once(self):
        self.known(600)
        copy = self.plugins / "marketplaces" / "groove" / ".claude-plugin"
        copy.mkdir(parents=True)
        (copy / "plugin.json").write_text(json.dumps({"version": "2.3.1"}))
        self.assertEqual(self.g.refresh_marketplace(str(self.plugins), latest=lambda: "2.3.1"), "fresh")
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.g.refresh_marketplace(str(self.plugins), latest=lambda: "2.4.0"), "refreshed",
                         "a release the copy doesn't have yet doesn't wait for the hour")
        self.assertEqual(self.g.refresh_marketplace(str(self.plugins), latest=lambda: ""), "fresh", "offline: as before")

    def test_failures_and_no_marketplace_never_raise(self):
        self.known(7200)
        (self.t / "bin" / "fail").write_text("")
        self.assertTrue(self.g.refresh_marketplace(str(self.plugins)).startswith("failed"))
        (self.plugins / "known_marketplaces.json").write_text("{}")
        self.assertEqual(self.g.refresh_marketplace(str(self.plugins)), "no marketplace")


SLOW_GH = """#!{python}
# A stand-in for gh: fast/repo answers, slow/repo hangs and leaves a child holding its output, bad/repo fails. The
# hanging one waits on a marked sleep, as the sh version did, so a leftover is easy to find. (Not os.execv: on Windows
# that starts a new process and ends this one, and the stand-in would answer at once.)
import os, subprocess, sys
args = " ".join(sys.argv[1:])
if "fast/repo" in args:
    print('[{"number": 7, "title": "ready", "isDraft": false, "mergeable": "MERGEABLE", "statusCheckRollup": []}]')
elif "slow/repo" in args:
    subprocess.Popen([sys.executable, "-c", "import time; time.sleep(41)", "sleep-41.{mark}"])
    subprocess.call([sys.executable, "-c", "import time; time.sleep(42)", "sleep-42.{mark}"])
else:
    sys.exit(1)
"""


class SlowGitHub(unittest.TestCase):
    """A slow network or GitHub never holds a check up: the gh calls share one deadline, and a repository that
    doesn't answer keeps its last known state."""

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        import watch
        import groovespaces
        self.w, self.g = watch, groovespaces
        self.t = Path(tempfile.mkdtemp())
        (self.t / "bin").mkdir()
        # a marker unique to this run: another run of this suite at the same time has its own sleeps
        self.mark = "{:06d}".format(os.getpid() % 1000000)
        for name in ("gh", "claude"):
            make_stub(self.t / "bin" / name, SLOW_GH.replace("{mark}", self.mark).replace("{python}", sys.executable))
        self.saved = os.environ["PATH"]
        os.environ["PATH"] = bin_path(self.t / "bin", rest=self.saved)

    def tearDown(self):
        os.environ["PATH"] = self.saved

    def test_one_deadline_and_nothing_left_running(self):
        started = time.time()
        out, unknown = self.w.pull_requests(["fast/repo", "slow/repo", "bad/repo"], timeout=1)
        self.assertLess(time.time() - started, 5, "the slow repository costs the deadline, not minutes")
        self.assertEqual(list(out), ["fast/repo"])
        self.assertEqual(out["fast/repo"]["7"]["verdict"], "ready")
        self.assertEqual(unknown["slow/repo"], "gh didn't answer in 1s")
        self.assertIn("exited", unknown["bad/repo"])
        if os.name == "nt":
            return  # no pgrep: procs.kill_tree's own tests cover Windows
        for _ in range(20):  # the kill is immediate; reaping can take a moment
            left = subprocess.run(["pgrep", "-f", r"sleep-4[12]\." + self.mark], capture_output=True,
                                  text=True).stdout.split()
            if not left:
                break
            time.sleep(0.2)
        self.assertEqual(left, [], "gh and the child it started were killed together")

    def test_no_answer_keeps_the_last_state(self):
        cfg = {"follow": [], "repos": ["o/r", "o/s"], "enabled": True}
        last = {"o/r": {"7": {"title": "ready", "verdict": "ready"}}, "o/s": {"1": {"title": "x", "verdict": "pending"}}}
        old = self.w.snapshot({"groovespaces": [], "other_agents": []}, cfg, prs=last)
        prs = self.w.with_last_known({"o/s": {}}, {"o/r": "gh didn't answer in 20s"}, old)
        new = self.w.snapshot({"groovespaces": [], "other_agents": []}, cfg, prs=prs)
        self.assertEqual([(e["kind"], e["repo"]) for e in self.w.diff(old, new)], [("pr-closed", "o/s")],
                         "o/r kept its state (no pr-closed for #7); o/s answered and #1 is gone")

    def test_a_slow_refresh_is_abandoned(self):
        self.assertEqual(self.g.run_bounded([sys.executable, "-c", "import time; time.sleep(43)"], 0.5), (None, ""))
        plugins = self.t / "plugins"
        plugins.mkdir()
        (plugins / "known_marketplaces.json").write_text(json.dumps({"groove": {"lastUpdated": "2026-01-01T00:00:00.000Z"}}))
        py_stub(self.t / "bin" / "claude", "time.sleep(44)")
        saved, self.g.REFRESH_TIMEOUT = self.g.REFRESH_TIMEOUT, 0.5
        try:
            started = time.time()
            self.assertEqual(self.g.refresh_marketplace(str(plugins)), "failed: no answer in 0.5s")
            self.assertLess(time.time() - started, 4)
        finally:
            self.g.REFRESH_TIMEOUT = saved


class AutoUpgrade(unittest.TestCase):
    """With auto-upgrade on, what's behind is due for `/grooveherdr:upgrade <target> --auto`, at most once an hour."""

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        import watch
        self.w = watch
        self.report = {"groovespaces": [{"name": "hub", "needs_upgrade": ["plugin 2.2.1 → 2.2.2"], "agents_detail": []},
                                        {"name": "notes", "needs_upgrade": [], "agents_detail": []}],
                       "other_agents": [], "grooveherdr": {"behind": ["herdr side 0.4.0 → 0.4.1"]}}

    def test_off_unless_turned_on(self):
        self.assertEqual(self.w.upgrades_due(self.report, {"auto_upgrade": False}, {}, 1000.0), [])
        self.assertEqual(self.w.upgrades_due(self.report, {"auto_upgrade": True}, {}, 10000.0), ["hub", "grooveherdr"])

    def test_at_most_once_an_hour_each(self):
        now = 100000.0
        tried = {"hub": now - 600}
        self.assertEqual(self.w.upgrades_due(self.report, {"auto_upgrade": True}, tried, now), ["grooveherdr"])
        self.assertEqual(self.w.upgrades_due(self.report, {"auto_upgrade": True}, {"hub": now - 3700}, now),
                         ["hub", "grooveherdr"])

    def test_on_by_default_and_off_when_asked(self):
        state = Path(tempfile.mkdtemp())
        env = dict(os.environ, HERDR_PLUGIN_CONFIG_DIR=str(state))
        settings = lambda: json.loads(subprocess.run(  # noqa: E731
            [sys.executable, str(SCRIPTS / "watch.py"), "config"] + args, capture_output=True, text=True, env=env).stdout)
        args = []
        self.assertTrue(settings()["auto_upgrade"])
        args = ["--auto-upgrade", "off"]
        self.assertFalse(settings()["auto_upgrade"])
        args = []
        self.assertFalse(settings()["auto_upgrade"], "off stays off")

    def test_check_prints_it_and_remembers_the_attempt(self):
        state = Path(tempfile.mkdtemp())
        (state / "cfg").mkdir()
        env = dict(os.environ, HERDR_PLUGIN_STATE_DIR=str(state), HERDR_PLUGIN_CONFIG_DIR=str(state / "cfg"))
        report = state / "report.json"
        report.write_text(json.dumps(self.report))
        check = [sys.executable, str(SCRIPTS / "watch.py"), "check", "--report", str(report)]
        config = [sys.executable, str(SCRIPTS / "watch.py"), "config", "--auto-upgrade"]
        subprocess.run(config + ["off"], capture_output=True, text=True, env=env)
        subprocess.run(check, capture_output=True, text=True, env=env)  # the baseline
        self.assertEqual(subprocess.run(check, capture_output=True, text=True, env=env).stdout.strip(), "no change",
                         "turned off: nothing is due")
        (state / "cfg" / "watch.json").unlink()
        out = subprocess.run(check, capture_output=True, text=True, env=env).stdout
        self.assertIn("upgrade due: hub (run /grooveherdr:upgrade hub --auto)", out, "on by default")
        self.assertIn("upgrade due: grooveherdr (run /grooveherdr:upgrade grooveherdr --auto)", out)
        self.assertNotIn("change", out, "nothing else changed")
        again = subprocess.run(check, capture_output=True, text=True, env=env).stdout
        self.assertEqual(again.strip().splitlines()[0], "no change", "tried a moment ago: not due again yet")


class NoRealHerdr(unittest.TestCase):
    """A test's "system" PATH holds none of the user's CLIs, even where herdr is installed in /usr/bin: one test found
    the real herdr there and opened a real space, and doctor's tests checked the machine's herdr."""

    def test_the_system_path_has_no_herdr_or_claude(self):
        for name in ("herdr", "claude", "backlog"):
            self.assertIsNone(shutil.which(name, path=system_path()), name)
        self.assertIsNotNone(shutil.which("git", path=system_path()))

    def test_no_test_reaches_a_herdr_server(self):
        self.assertFalse(os.path.exists(os.environ["HERDR_SOCKET_PATH"]), "the module's socket has no server")


class HeldUpgrades(unittest.TestCase):
    """A due upgrade that can't go ahead (the tree not clean, a migration pending) starts no turn: the script finds out,
    the user is told once per hold, `status` lists it, and the upgrade is due as soon as the hold clears. One untracked
    file used to wake the grooveherdr every hour for nothing."""

    MIGRATIONS = "| From | To | File | Description |\n|---|---|---|---|\n| 0.1.0 | 1.0.0 | a.md | x |\n{extra}"

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        import watch
        self.w = watch
        self.t = Path(tempfile.mkdtemp())
        self.repo = self.t / "space"
        make_repo(self.repo, "---\ngroove-version: 2.5.0\n---\n")
        plugins = self.t / "claude" / "plugins"
        self.cache = plugins / "cache" / "groove" / "groove" / "2.6.0"
        (self.cache / "migrations").mkdir(parents=True)
        self.migrations("")
        (plugins / "installed_plugins.json").write_text(json.dumps({"version": 2, "plugins": {"groove@groove": [
            {"scope": "project", "projectPath": str(self.repo.resolve()), "version": "2.5.0"}]}}))
        (self.t / "cfg").mkdir()
        env = mock.patch.dict(os.environ, {"HERDR_PLUGIN_STATE_DIR": str(self.t / "state"),
                                           "HERDR_PLUGIN_CONFIG_DIR": str(self.t / "cfg"),
                                           "CLAUDE_CONFIG_DIR": str(self.t / "claude")})
        env.start()
        self.addCleanup(env.stop)
        self.report_file = self.t / "report.json"
        self.report_file.write_text(json.dumps({
            "groovespaces": [{"name": "space", "path": str(self.repo.resolve()), "agents_detail": [],
                              "needs_upgrade": ["plugin 2.5.0 → 2.6.0"]}], "other_agents": []}))

    def migrations(self, extra):
        (self.cache / "migrations" / "index.md").write_text(self.MIGRATIONS.format(extra=extra))

    def check(self):
        """One check as the tick runs it (with --notify), returning it and the notifications it sent."""
        with mock.patch.object(self.w, "herdr", return_value=(0, {})) as herdr:
            r = self.w.run_check(str(self.report_file), notify=True)
        return r, [c[0][4] for c in herdr.call_args_list if c[0][:2] == ("notification", "show")]

    def state(self):
        return json.loads((self.t / "state" / "watch.json").read_text())

    def test_the_script_says_whether_it_can_go_ahead(self):
        root = str(self.repo.resolve())
        self.assertIsNone(self.w.hold_of(root), "clean, no migration: it goes ahead")
        (self.repo / "notes.txt").write_text("x")
        h = self.w.hold_of(root)
        self.assertEqual((h["reasons"], h["target"], h["dirty"], h["key"]), (["dirty"], "2.6.0", ["?? notes.txt"],
                                                                             "dirty@2.6.0"))
        self.migrations("| 2.5.0 | 2.6.0 | b.md | y |\n")
        h = self.w.hold_of(root)
        self.assertEqual((h["reasons"], h["migrations"]), (["migration", "dirty"], ["2.6.0"]))
        self.assertIn("a migration is pending (2.6.0)", self.w.describe_hold("space", h))
        self.assertIn("the tree isn't clean (?? notes.txt)", self.w.describe_hold("space", h))
        with self.assertRaises(ValueError):
            self.w.hold_of(str(self.t / "nowhere"))

    def test_a_held_upgrade_wakes_nothing_and_is_told_once(self):
        (self.repo / "notes.txt").write_text("x")
        r, told = self.check()
        self.assertEqual(r["due"], [], "held: no turn")
        self.assertEqual(len(told), 1, told)
        self.assertIn("upgrade held: space → groove 2.6.0: the tree isn't clean (?? notes.txt)", told[0])
        self.assertIn(str(self.repo.resolve()), told[0], "and where")
        (self.repo / "more.txt").write_text("y")
        r, told = self.check()
        self.assertEqual((r["due"], told), ([], []), "its files changed: the same hold, told already")
        self.migrations("| 2.5.0 | 2.6.0 | b.md | y |\n")
        r, told = self.check()
        self.assertEqual(r["due"], [])
        self.assertEqual(len(told), 1, "a new reason is a new hold")
        self.assertIn("a migration is pending", told[0])
        self.assertEqual(self.state()["held"]["space"]["key"], "migration+dirty@2.6.0")

    def test_a_cleared_hold_is_due_straight_away(self):
        (self.repo / "notes.txt").write_text("x")
        self.check()
        state = self.state()
        state["upgrades"]["space"] = time.time() - 60  # tried a minute ago: the hour would say not yet
        (self.t / "state" / "watch.json").write_text(json.dumps(state))
        (self.repo / "notes.txt").unlink()
        r, told = self.check()
        self.assertEqual((r["due"], told), (["space"], []))
        self.assertNotIn("space", self.state()["held"])
        r, _ = self.check()
        self.assertEqual(r["due"], [], "woken for once: then hourly, as before")

    def test_status_shows_what_is_held_and_why(self):
        (self.repo / "notes.txt").write_text("x")
        self.check()
        out = subprocess.run([sys.executable, str(SCRIPTS / "watch.py"), "status"], capture_output=True, text=True,
                             env=os.environ).stdout
        self.assertRegex(out, r"upgrade held since \d{4}-\d\d-\d\d \d\d:\d\d: space → groove 2.6.0: the tree isn't clean")
        data = json.loads(subprocess.run([sys.executable, str(SCRIPTS / "watch.py"), "status", "--json"],
                                         capture_output=True, text=True, env=os.environ).stdout)
        self.assertEqual(data["held"]["space"]["reasons"], ["dirty"])

    def test_a_failed_check_wakes_as_before(self):
        report = {"groovespaces": [{"name": "a", "path": "/x", "needs_upgrade": ["x"]}]}
        boom = mock.Mock(side_effect=RuntimeError("git status failed"))
        due, held, fresh = self.w.upgrades_sorted(report, {"auto_upgrade": True}, {}, {}, 10000.0, check=boom)
        self.assertEqual((due, held, fresh), (["a"], {}, []))
        due, _, _ = self.w.upgrades_sorted(report, {"auto_upgrade": True}, {}, {"a": {"key": "dirty@2"}}, 10000.0,
                                           check=boom)
        self.assertEqual(due, ["a"], "a held one too")

    def test_snoozes_auto_upgrade_off_and_grooveherdr_still_work(self):
        report = {"groovespaces": [{"name": "a", "path": "/a", "needs_upgrade": ["x"]},
                                   {"name": "b", "path": "/b", "needs_upgrade": ["x"]}],
                  "grooveherdr": {"behind": ["herdr side 0.4.0 → 0.4.1"]}}
        hold = {"reasons": ["dirty"], "target": "2", "key": "dirty@2"}
        asked = []
        check = lambda root: asked.append(root) or dict(hold)  # noqa: E731
        now = 100000.0
        due, held, fresh = self.w.upgrades_sorted(report, {"auto_upgrade": True}, {}, {}, now,
                                                  {"a": {"until": None}}, check=check)
        self.assertEqual((due, sorted(held), fresh, asked), (["grooveherdr"], ["b"], ["b"], ["/b"]),
                         "a snoozed target isn't checked; grooveherdr goes ahead unchecked")
        held["a"] = dict(hold, notified="dirty@2")
        asked.clear()
        due, held2, fresh = self.w.upgrades_sorted(report, {"auto_upgrade": True}, {}, held, now,
                                                   {"a": {"until": None}}, check=check)
        self.assertEqual((fresh, held2["a"]["notified"], asked), ([], "dirty@2", ["/b"]),
                         "snoozed, its hold is kept and not told again")
        self.assertEqual(self.w.upgrades_sorted(report, {"auto_upgrade": False}, {}, held, now, check=check),
                         ([], {}, []), "auto-upgrade off: nothing due, nothing held")
        gone = {"groovespaces": [{"name": "b", "path": "/b", "needs_upgrade": []}]}
        self.assertEqual(self.w.upgrades_sorted(gone, {"auto_upgrade": True}, {}, held, now, check=check)[1], {},
                         "no longer behind: no longer held")

    def test_a_new_target_version_is_a_new_hold(self):
        report = {"groovespaces": [{"name": "a", "path": "/a", "needs_upgrade": ["x"]}]}
        before = {"a": {"reasons": ["dirty"], "target": "2", "key": "dirty@2", "since": 5.0, "notified": "dirty@2"}}
        h3 = {"reasons": ["dirty"], "target": "3", "key": "dirty@3"}
        _, held, fresh = self.w.upgrades_sorted(report, {"auto_upgrade": True}, {}, before, 900.0, check=lambda r: h3)
        self.assertEqual((fresh, held["a"]["since"], held["a"]["notified"]), (["a"], 900.0, None))
        _, held, fresh = self.w.upgrades_sorted(report, {"auto_upgrade": True}, {}, before, 900.0,
                                                check=lambda r: dict(before["a"], dirty=["?? other"]))
        self.assertEqual((fresh, held["a"]["since"]), ([], 5.0), "same reason and version: the same hold")

    def test_nothing_to_upgrade_from_here_is_asked_hourly(self):
        report = {"groovespaces": [{"name": "a", "path": "/a", "needs_upgrade": ["x"]}]}
        tried = {}
        due, held, _ = self.w.upgrades_sorted(report, {"auto_upgrade": True}, tried, {}, 9000.0,
                                              check=lambda r: "current")
        self.assertEqual((due, held, tried), ([], {}, {"a": 9000.0}))


class TicksWhateverTheInput(unittest.TestCase):
    """A board waited for days in a terminal read and made no tick. curses blocks in getch() past its timeout while
    it waits for the rest of a cut-off mouse report; the watch now ticks on a thread of its own."""

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        import board
        self.b = board

    def test_the_ticker_goes_on_while_the_reading_thread_waits_and_a_failure_doesnt_stop_it(self):
        calls = []

        def tick():
            calls.append(time.time())
            if len(calls) == 2:
                raise RuntimeError("a tick that failed")
        t = self.b.Ticker(tick, every=0.05).start()
        threading.Event().wait(0.6)  # the main thread blocked, as in a stuck getch() or an open prompt
        t.stop()
        self.assertGreaterEqual(len(calls), 5, "it ticked on, past the failed one")
        n = len(calls)
        time.sleep(0.2)
        self.assertLessEqual(len(calls), n + 1, "stopped")

    def test_the_ui_loop_no_longer_ticks_itself(self):
        import inspect
        src = inspect.getsource(self.b.run_ui)
        self.assertNotIn("tick()", src, "ticks come from the Ticker, never from the loop that reads keys")
        self.assertIn("ticking(tick)", src)
        self.assertIn("ticking(tick)", inspect.getsource(self.b.run_text))

    def test_each_tick_makes_sure_the_sentinel_runs(self):
        import sentinel
        with mock.patch.object(self.b.subprocess, "Popen"), mock.patch.object(sentinel, "ensure") as ensure:
            self.b.start_tick()
        ensure.assert_called_once_with()

    @unittest.skipIf(os.name == "nt", "a pty: Linux and macOS")
    def test_a_cut_off_mouse_report_blocks_getch_but_not_the_ticks(self):
        import pty
        import select
        t = Path(tempfile.mkdtemp())
        app = t / "app.py"
        app.write_text(textwrap.dedent("""\
            import curses, sys, time
            sys.path.insert(0, {scripts!r})
            import board
            log = open({log!r}, "a", buffering=1)
            board.Ticker(lambda: log.write("tick\\n"), every=0.2).start()
            def main(scr):
                scr.timeout(250)
                curses.mousemask(curses.ALL_MOUSE_EVENTS | curses.REPORT_MOUSE_POSITION)
                curses.mouseinterval(0)
                log.write("ready\\n")
                while True:
                    k = scr.getch()
                    if k != -1:
                        log.write("key %d\\n" % k)
                    if k == ord("q"):
                        return
            curses.wrapper(main)
            """).format(scripts=str(SCRIPTS), log=str(t / "log")))
        master, slave = pty.openpty()
        p = subprocess.Popen([sys.executable, str(app)], stdin=slave, stdout=slave, stderr=slave,
                             env=dict(os.environ, TERM="xterm-256color"))
        self.addCleanup(lambda: (p.kill(), p.wait(), os.close(master), os.close(slave)))

        def drain(seconds):
            end = time.time() + seconds
            while time.time() < end:
                if select.select([master], [], [], 0.1)[0]:
                    try:
                        os.read(master, 65536)
                    except OSError:
                        return

        for _ in range(50):
            drain(0.1)
            if (t / "log").exists() and "ready" in (t / "log").read_text():
                break
        os.write(master, b"\x1b[<0;10;")  # an SGR mouse report missing its final byte
        drain(0.5)
        before = (t / "log").read_text().count("tick")
        drain(2.0)
        text = (t / "log").read_text()
        self.assertGreaterEqual(text.count("tick") - before, 5, "the ticks went on")
        if "key " not in text:  # this curses waits for the rest of the report, as ncurses 6.6 does
            os.write(master, b"5M")
            drain(0.5)
            self.assertIn("key ", (t / "log").read_text(), "and was freed by the next bytes")


class Sentinel(unittest.TestCase):
    """Something other than the board notices when the ticks stop: tells the user once per outage, restarts the board
    when that's safe, and costs no Claude turn while all is well."""

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        import sentinel
        self.s = sentinel
        self.t = Path(tempfile.mkdtemp())
        env = mock.patch.dict(os.environ, {"HERDR_PLUGIN_STATE_DIR": str(self.t / "state")})
        env.start()
        self.addCleanup(env.stop)
        self.now = 1_800_000_000.0
        self.told, self.restarts = [], []

    def look(self, alarm=None, last_round=None, ticks=None, board="running", modal=None, enabled=True):
        return self.s.round_(self.now, self.now - 120 if last_round is None else last_round, alarm, enabled=enabled,
                             ticks=[self.now - 60] if ticks is None else ticks, board=board, modal=modal,
                             restart=lambda *a: self.restarts.append(a) or "reloaded", tell=self.told.append)

    def test_quiet_while_the_ticks_come(self):
        self.assertEqual(self.look(), (None, ""))
        self.assertEqual((self.told, self.restarts), ([], []))

    def test_stopped_ticks_are_told_once_and_the_board_reloaded(self):
        stale = [self.now - 3600]
        alarm, line = self.look(ticks=stale)
        self.assertEqual(self.restarts, [("board", "--restart", "--wait", "30")])
        self.assertEqual(len(self.told), 1)
        self.assertIn("the watch hasn't ticked since", self.told[0])
        self.assertIn("(60 min): reloaded the board", self.told[0])
        self.now += 120
        self.assertEqual(self.look(alarm=alarm, ticks=stale), (alarm, ""), "the same outage: told already")
        self.assertEqual((len(self.told), len(self.restarts)), (1, 1), "and restarted once")
        alarm2, line = self.look(alarm=alarm, ticks=[self.now - 30])
        self.assertEqual((alarm2, line.startswith("ticks back since")), (None, True))
        self.look(alarm=alarm2, ticks=[self.now - 3000])
        self.assertEqual(len(self.told), 2, "a new outage is told again")

    def test_a_board_that_is_down_is_started(self):
        self.look(ticks=[self.now - 3600], board="down")
        self.assertEqual(self.restarts, [("board", "--wait", "30")])

    def test_a_board_with_a_prompt_open_is_left_alone(self):
        alarm, _ = self.look(ticks=[self.now - 3600], modal=4242)
        self.assertEqual(self.restarts, [])
        self.assertIn("has a prompt open", self.told[0])

    def test_nothing_while_the_watch_is_off_after_a_sleep_or_with_no_space(self):
        stale = [self.now - 3600]
        self.assertEqual(self.look(ticks=stale, enabled=False), (None, ""))
        self.assertEqual(self.look(ticks=stale, last_round=self.now - 3600)[1], "slept: looking again next round")
        self.assertEqual(self.look(ticks=stale, board="")[1], "no grooveherdr space")
        self.assertEqual(self.look(ticks=[]), (None, ""), "no watch has run here")
        self.assertEqual((self.told, self.restarts), ([], []))

    def test_ensure_starts_one_only(self):
        popen = mock.Mock(return_value=mock.Mock(pid=777))
        self.assertEqual(self.s.ensure(popen=popen), 777)
        self.s.save({"pid": os.getppid()})  # a live process that isn't this one
        self.assertEqual(self.s.ensure(popen=popen), os.getppid())
        self.assertEqual(popen.call_count, 1)
        self.assertEqual(popen.call_args[0][0][-1], "run")

    def test_run_records_itself_and_ends_when_another_takes_over_or_the_space_is_gone(self):
        with mock.patch.object(self.s, "round_", return_value=(None, "no grooveherdr space")), \
                mock.patch.object(self.s, "moved", return_value=""):
            self.assertIn("ended", self.s.watch_over(sleep=lambda s: None, rounds=5))
        self.assertEqual(json.loads((self.t / "state" / "sentinel.json").read_text())["pid"], os.getpid())

        def other(_):
            self.s.save({"pid": 1})
        self.assertEqual(self.s.watch_over(sleep=other, rounds=2), "another sentinel took over")

    def test_an_update_hands_over_to_the_new_code(self):
        new = self.t / "new" / "scripts" / "sentinel.py"
        new.parent.mkdir(parents=True)
        new.write_text("")
        with mock.patch.object(self.s, "round_", return_value=(None, "")), \
                mock.patch.object(self.s, "plugin_root", return_value=str(self.t / "new")), \
                mock.patch.object(self.s, "start") as start:
            out = self.s.watch_over(sleep=lambda s: None, rounds=3)
        self.assertIn("handed over", out)
        start.assert_called_once_with(str(new))
        self.assertIsNone(json.loads((self.t / "state" / "sentinel.json").read_text())["pid"], "let go first")


class StaleMarketplaceCopy(unittest.TestCase):
    """Versions come from Claude Code's copy of the marketplace: one that stopped refreshing read as up to date."""

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        import groovespaces
        self.g = groovespaces
        self.plugins = Path(tempfile.mkdtemp()) / "plugins"
        self.plugins.mkdir()

    def stamp(self, seconds_ago):
        when = datetime.fromtimestamp(time.time() - seconds_ago, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        (self.plugins / "known_marketplaces.json").write_text(json.dumps({"groove": {"lastUpdated": when}}))

    def test_said_when_over_a_day_old(self):
        self.assertEqual(self.g.marketplace_note(str(self.plugins)), "", "no copy to date")
        self.stamp(3600)
        self.assertEqual(self.g.marketplace_note(str(self.plugins)), "")
        self.stamp(9 * 86400)
        note = self.g.marketplace_note(str(self.plugins))
        self.assertIn("last refreshed", note)
        self.assertIn("(9 days ago)", note)
        report = self.g.collect(live=False, history=False, plugins_dir=str(self.plugins),
                                registry=str(self.plugins / "reg.json"), home="")
        self.assertIn(note, report["notes"])
        self.assertIn("note: the groove marketplace copy was last refreshed", self.g.text(report))

    def test_upgrade_check_says_it_too(self):
        repo = Path(tempfile.mkdtemp()) / "space"
        make_repo(repo, "---\ngroove-version: 2.6.0\n---\n")
        (self.plugins / "cache" / "groove" / "groove" / "2.6.0").mkdir(parents=True)
        (self.plugins / "installed_plugins.json").write_text(json.dumps({"version": 2, "plugins": {"groove@groove": [
            {"scope": "project", "projectPath": str(repo.resolve()), "version": "2.6.0"}]}}))
        self.stamp(9 * 86400)
        env = dict(os.environ, CLAUDE_CONFIG_DIR=str(self.plugins.parent), PATH=system_path())
        out = subprocess.run([sys.executable, str(SCRIPTS / "upgrade.py"), "check", str(repo)], capture_output=True,
                             text=True, env=env).stdout
        self.assertIn("up to date (groove 2.6.0)", out)
        self.assertIn("last refreshed", out)
        c = json.loads(subprocess.run([sys.executable, str(SCRIPTS / "upgrade.py"), "check", "--json", str(repo)],
                                      capture_output=True, text=True, env=env).stdout)
        self.assertGreater(c["marketplace_age"], 8 * 86400)


class AfterAGap(unittest.TestCase):
    """#162: herdr wasn't started for two days after a reboot. The board was down, and the timed prompts, a weekly
    one too, the briefs and closes and keep-alive went undone, with nobody told. The first tick that acts after a
    gap lists them for the grooveherdr to offer; nothing goes out on its own."""

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        import daily
        import watch
        self.w, self.daily = watch, daily
        self.t = Path(tempfile.mkdtemp())
        (self.t / "state").mkdir()
        (self.t / "cfg").mkdir()
        env = mock.patch.dict(os.environ, {"HERDR_PLUGIN_STATE_DIR": str(self.t / "state"),
                                           "HERDR_PLUGIN_CONFIG_DIR": str(self.t / "cfg")})
        env.start()
        self.addCleanup(env.stop)

    def at(self, text):
        return datetime.strptime(text, "%Y-%m-%d %H:%M").timestamp()

    def test_what_went_undone_on_the_days_before_today(self):
        s = {"timed": [{"id": "t1", "at": "09:00", "when": "weekdays", "to": "notes"},
                       {"id": "t2", "at": "16:00", "when": "days", "days": "fri", "to": "desk"},
                       {"id": "t3", "at": "10:00", "when": "2026-12-18", "to": "notes"},
                       {"id": "t4", "at": "08:00", "when": "daily", "to": "notes"},
                       {"id": "t5", "when": "idle", "to": "notes"}],
             "daily": True, "day_start": "08:00", "day_end": "18:00", "daily_days": "weekdays"}
        due = lambda now, s: ["start", "end"] if now.date().isoformat() == "2026-12-18" else []  # noqa: E731
        with mock.patch.object(self.daily, "due", side_effect=due):
            items = self.w.missed(self.at("2026-12-17 21:40"), self.at("2026-12-19 18:59"), s, timed_state={})
            sent = self.w.missed(self.at("2026-12-17 21:40"), self.at("2026-12-19 18:59"), s,
                                 timed_state={"t1": {"done": "2026-12-18"}})
        self.assertEqual(items, [
            "timed t1 (Fri 18 Dec 09:00, to notes)", "timed t2 (Fri 18 Dec 16:00, to desk)",
            "timed t3 (Fri 18 Dec 10:00, once, to notes)", "timed t4 (Fri 18 Dec 08:00, to notes)",
            "brief Fri 18 Dec (--day 2026-12-18)", "close Fri 18 Dec (--day 2026-12-18)"],
            "Thursday's were before the gap and Saturday's are today's; a when-idle prompt has no time")
        self.assertNotIn("timed t1 (Fri 18 Dec 09:00, to notes)", sent, "one that went out that day")

    def test_one_wake_after_a_gap_none_after_a_short_one(self):
        start = 1000000.0
        self.assertEqual(self.w.catch_up(start), "", "no tick that acted before: nothing to go by")
        with mock.patch.object(self.w, "missed", return_value=["brief Fri 18 Dec (--day 2026-12-18)"]):
            self.assertEqual(self.w.catch_up(start + 600), "", "ten minutes is no gap")
            line = self.w.catch_up(start + 600 + 4 * 3600)
        self.assertTrue(line.startswith("missed ") and line.endswith(": brief Fri 18 Dec (--day 2026-12-18)"), line)
        self.assertEqual(json.loads((self.t / "state" / "watch.json").read_text())["pending_wake"], [line],
                         "the next tick's wake takes it to the grooveherdr")
        with mock.patch.object(self.w, "missed", return_value=[]):
            self.assertEqual(self.w.catch_up(start + 600 + 8 * 3600), "", "a gap with nothing missed says nothing")
        (self.t / "cfg" / "watch.json").write_text(json.dumps({"enabled": False}))
        with mock.patch.object(self.w, "missed", return_value=["timed t1 (Fri 18 Dec 09:00, to notes)"]), \
                mock.patch.object(self.w, "herdr", return_value=(0, {})) as herdr:
            self.w.catch_up(start + 600 + 12 * 3600)
        self.assertEqual(herdr.call_args[0][:3], ("notification", "show", "grooveherdr"), "the watch off: told")


class WatchTick(unittest.TestCase):
    """watch.py tick: the board's token-free watch. It wakes the grooveherdr session only for what it acts on, and
    never types into a busy or unready session: the wake waits for the next tick."""

    def tick(self, agents=("idle",), ready=True, before=(), after=(), enabled=True, pending=None, away=False):
        t = Path(tempfile.mkdtemp())
        (t / "bin").mkdir()
        stub = t / "bin" / "herdr"
        make_stub(stub, ENSURE_HERDR.format(python=sys.executable))
        (t / "bin" / "state.json").write_text(json.dumps({"agents": list(agents), "ready": ready}))
        state, cfg = t / "state", t / "cfg"
        state.mkdir()
        cfg.mkdir()
        if not enabled:
            (cfg / "watch.json").write_text(json.dumps({"enabled": False}))
        env = dict(os.environ, PATH=bin_path(stub.parent),
                   HERDR_PLUGIN_STATE_DIR=str(state), HERDR_PLUGIN_CONFIG_DIR=str(cfg))
        env.pop("HERDR_PANE_ID", None)
        report = t / "report.json"
        out = []
        for i, agents_now in enumerate((before, after) + ((after,) if away else ())):
            report.write_text(json.dumps(watch_report(agents_now)))
            if i == 1 and away:  # the computer slept since the first tick
                (state / "tick-at").write_text("{:.0f}\n".format(time.time() - 17 * 60))
            if i == 1 and pending is not None:
                st = json.loads((state / "watch.json").read_text())
                st["pending_wake"] = pending
                (state / "watch.json").write_text(json.dumps(st))
            p = subprocess.run([sys.executable, str(SCRIPTS / "watch.py"), "tick", "--report", str(report)],
                               capture_output=True, text=True, env=env, timeout=30)
            self.assertEqual(p.returncode, 0, p.stderr)
            out.append(p.stdout.strip())
        log = t / "bin" / "prompts.log"
        st = json.loads((state / "watch.json").read_text()) if (state / "watch.json").exists() else {}
        return out, (log.read_text().splitlines() if log.exists() else []), st

    def test_a_task_worker_finishing_wakes_the_grooveherdr(self):
        out, prompts, _ = self.tick(before=[("w2:p1", "working", 3, "gt-0001")], after=[("w2:p1", "idle", 4, "gt-0001")])
        self.assertEqual(out[0], "baseline")
        self.assertEqual(len(prompts), 1)
        self.assertTrue(prompts[0].startswith("w1:p1 /grooveherdr:watch act worker-finished GT-0001"), prompts)

    def test_only_real_task_workers_or_pending_sessions_wake_it(self):
        """#109: a tab named `goals-2027` woke the grooveherdr with `worker-finished GOALS-2027` for every turn."""
        sys.path.insert(0, str(SCRIPTS))
        import watch
        root = Path(tempfile.mkdtemp())
        (root / ".groove" / "tasks" / "tasks").mkdir(parents=True)
        (root / ".groove" / "tasks" / "tasks" / "GT-0001 - Do-the-thing.md").write_text("---\nid: GT-0001\n---\n")
        (root / ".groove" / "tasks" / "completed").mkdir()
        (root / ".groove" / "tasks" / "completed" / "gt-0002.1 - Done-one.md").write_text("x")
        report = {"groovespaces": [{"name": "hub", "path": str(root)}, {"name": "old", "path": str(root / "nothing")}]}
        ev = lambda name, pane="w2:p1", where="hub · Area one", followed=False: {  # noqa: E731
            "kind": "finished", "name": name, "pane": pane, "where": where, "title": name, "followed": followed}
        is_worker = watch.worker_test(report, [])
        self.assertTrue(is_worker(ev("gt-0001")))
        self.assertTrue(is_worker(ev("gt-0002.1")), "a task in completed/ still counts")
        self.assertFalse(is_worker(ev("goals-2027")), "named like a task, but no such task")
        self.assertFalse(is_worker(ev("notes")))
        self.assertTrue(is_worker(ev("goals-2027", where="old · Area")), "no Backlog.md folder: the name decides")
        self.assertTrue(is_worker(ev("goals-2027", where="", followed=True)), "outside groovespaces: the name decides")
        pending = watch.worker_test(report, [{"id": "p1", "what": "the outline", "with": "w2:p6"}])
        self.assertTrue(pending(ev("goals-2027", pane="w2:p6")), "the grooveherdr is waiting on it")
        self.assertFalse(pending(ev("goals-2027", pane="w2:p7")))
        lines = watch.wake_lines([ev("goals-2027"), ev("gt-0001")], [], is_worker)
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("worker-finished GT-0001"), lines)

    def test_an_ordinary_session_finishing_doesnt(self):
        out, prompts, _ = self.tick(before=[("w2:p1", "working", 3, "notes")], after=[("w2:p1", "idle", 4, "notes")])
        self.assertEqual(prompts, [])
        self.assertIn("no wake", out[1])

    def test_never_types_into_a_busy_session_and_keeps_the_wake(self):
        out, prompts, st = self.tick(agents=("working",), before=[("w2:p1", "working", 3, "gt-0001")],
                                     after=[("w2:p1", "idle", 4, "gt-0001")])
        self.assertEqual(prompts, [])
        self.assertIn("wake pending", out[1])
        self.assertTrue(st["pending_wake"] and st["pending_wake"][0].startswith("worker-finished GT-0001"))
        out, prompts, _ = self.tick(ready=False, before=[("w2:p1", "working", 3, "gt-0001")],
                                    after=[("w2:p1", "idle", 4, "gt-0001")])
        self.assertEqual(prompts, [], "not ready: nothing typed")

    def test_a_tick_after_a_sleep_only_records_and_the_next_one_acts(self):
        """#99: on a sleeping Mac the board ticked in each dark wake, a second or two every quarter of an hour, and
        the wake it sent started a turn the next sleep cut off."""
        out, prompts, _ = self.tick(before=[("w2:p1", "working", 3, "gt-0001")], after=[("w2:p1", "idle", 4, "gt-0001")],
                                    away=True)
        self.assertEqual(out[0], "baseline")
        self.assertTrue(out[1].startswith("back after 17 min with no tick"), out[1])
        self.assertEqual(len(prompts), 1, "nothing sent by the tick after the gap, the wake by the one after it")
        self.assertTrue(prompts[0].startswith("w1:p1 /grooveherdr:watch act worker-finished GT-0001"), prompts)

    def test_a_tick_records_its_time_with_the_watch_off_too(self):
        out, prompts, _ = self.tick(enabled=False)
        self.assertEqual(out, ["watch off", "watch off"], "not taken for a gap: each tick recorded its time")

    def test_keep_awake_holds_off_sleep_only_when_asked_and_renews_late(self):
        sys.path.insert(0, str(SCRIPTS))
        import watch
        t = Path(tempfile.mkdtemp())
        (t / "bin").mkdir()
        (t / "cfg").mkdir()
        saved = {k: os.environ.get(k) for k in ("HERDR_PLUGIN_STATE_DIR", "HERDR_PLUGIN_CONFIG_DIR", "PATH")}
        os.environ.update(HERDR_PLUGIN_STATE_DIR=str(t / "state"), HERDR_PLUGIN_CONFIG_DIR=str(t / "cfg"),
                          PATH=str(t / "bin"))
        started = []
        popen = lambda cmd, **kw: started.append(cmd)  # noqa: E731
        try:
            cfg = t / "cfg" / "watch.json"
            cfg.write_text(json.dumps({"keep_awake": True}))
            self.assertEqual(watch.keep_awake(1000.0, popen), "", "no session kept going: nothing to hold")
            cfg.write_text(json.dumps({"keep_awake": True, "keep_alive": [{"target": "loop", "heartbeat": "hb"}]}))
            self.assertIn("no caffeinate here", watch.keep_awake(1000.0, popen))
            caffeinate = t / "bin" / "caffeinate"
            py_stub(caffeinate, "pass")
            self.assertIn("held for 10 min", watch.keep_awake(1000.0, popen))
            found = shutil.which("caffeinate")  # the stand-in, or on Windows its caffeinate.EXE launcher
            self.assertEqual(Path(found).parent, caffeinate.parent)
            self.assertEqual(started, [[found, "-i", "-t", "600"]])
            self.assertEqual(watch.keep_awake(1000.0 + 300, popen), "", "plenty left: not started again")
            self.assertIn("held", watch.keep_awake(1000.0 + 400, popen), "under two ticks left: renewed")
            self.assertEqual(len(started), 2)
            cfg.write_text(json.dumps({"keep_alive": [{"target": "loop", "heartbeat": "hb"}]}))
            self.assertEqual(watch.keep_awake(5000.0, popen), "", "off unless asked")
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def test_a_pending_wake_goes_out_with_the_next_tick(self):
        out, prompts, st = self.tick(before=[("w2:p1", "idle", 3)], after=[("w2:p1", "idle", 3)],
                                     pending=["upgrade-due hub"])
        self.assertEqual(prompts, ["w1:p1 /grooveherdr:watch act upgrade-due hub"])
        self.assertEqual(st["pending_wake"], [])

    def test_the_day_wakes_once_each(self):
        sys.path.insert(0, str(SCRIPTS))
        import daily
        import watch
        state = Path(tempfile.mkdtemp())
        saved_env, saved_due = os.environ.get("HERDR_PLUGIN_STATE_DIR"), daily.due
        os.environ["HERDR_PLUGIN_STATE_DIR"] = str(state)
        daily.due = lambda now, s: ["start"]
        try:
            self.assertEqual(watch.daily_lines({}), ["daily-start-due"])
            stored = json.loads((state / "watch.json").read_text())
            self.assertEqual(watch.daily_lines(stored), [], "already woken for it today")
        finally:
            daily.due = saved_due
            if saved_env is None:
                os.environ.pop("HERDR_PLUGIN_STATE_DIR", None)
            else:
                os.environ["HERDR_PLUGIN_STATE_DIR"] = saved_env

    def test_the_day_is_asked_again_while_still_due(self):
        """#106: a close's turn died on the weekly usage limit, a brief's on a sleep, and nothing asked again."""
        sys.path.insert(0, str(SCRIPTS))
        import daily
        import watch
        state = Path(tempfile.mkdtemp())
        saved_env, saved_due = os.environ.get("HERDR_PLUGIN_STATE_DIR"), daily.due
        os.environ["HERDR_PLUGIN_STATE_DIR"] = str(state)
        daily.due = lambda now, s: ["end"]
        at = lambda minutes: datetime(2026, 12, 11, 18, 5) + timedelta(minutes=minutes)  # noqa: E731
        stored = lambda: json.loads((state / "watch.json").read_text())  # noqa: E731
        try:
            self.assertEqual(watch.daily_lines({}, at(0)), ["daily-end-due"])
            self.assertEqual(watch.daily_lines(stored(), at(10)), [], "asked ten minutes ago: its turn may be running")
            self.assertEqual(watch.daily_lines(stored(), at(46)), ["daily-end-due"], "still due 45 minutes on")
            self.assertEqual(watch.daily_lines(stored(), at(92)), ["daily-end-due"])
            self.assertEqual(watch.daily_lines(stored(), at(200)), [], "three asks a day at most")
            self.assertEqual(watch.daily_lines(stored(), at(24 * 60)), ["daily-end-due"], "a new day")
            old = {"daily_woken": {"end": "2026-12-11"}}  # an older grooveherdr kept the day only
            (state / "watch.json").write_text(json.dumps(old))
            self.assertEqual(watch.daily_lines(old, at(0)), [], "counted as asked just now")
            self.assertEqual(watch.daily_lines(stored(), at(46)), ["daily-end-due"])
        finally:
            daily.due = saved_due
            if saved_env is None:
                os.environ.pop("HERDR_PLUGIN_STATE_DIR", None)
            else:
                os.environ["HERDR_PLUGIN_STATE_DIR"] = saved_env

    def test_weekdays_of(self):
        sys.path.insert(0, str(SCRIPTS))
        from common import weekdays_of
        self.assertEqual(weekdays_of(None), frozenset(range(5)))
        self.assertEqual(weekdays_of("every"), frozenset(range(7)))
        self.assertEqual(weekdays_of("weekends"), frozenset((5, 6)))
        self.assertEqual(weekdays_of("Mon, thursday"), frozenset((0, 3)))
        self.assertEqual(weekdays_of(["fri"]), frozenset((4,)))
        self.assertIsNone(weekdays_of("mon,someday"))
        self.assertIsNone(weekdays_of(7))

    def test_the_day_wakes_once_across_checks(self):
        """8 Dec: run_check saved the state with four keys only, dropping daily_woken on every other check, so the
        morning brief was asked for again and again."""
        sys.path.insert(0, str(SCRIPTS))
        import daily
        import watch
        state = Path(tempfile.mkdtemp())
        report = state / "report.json"
        report.write_text(json.dumps(watch_report([("w1:p1", "idle", 1)])))
        saved_env, saved_due = os.environ.get("HERDR_PLUGIN_STATE_DIR"), daily.due
        os.environ["HERDR_PLUGIN_STATE_DIR"] = str(state)
        daily.due = lambda now, s: ["start"]
        try:
            asked = []
            for _ in range(4):  # what the board's tick does: a check, then the day's lines
                r = watch.run_check(str(report))
                asked += watch.daily_lines(r["stored"] or {})
            self.assertEqual(asked, ["daily-start-due"], "once, not on every other check")
            self.assertIn("daily_woken", json.loads((state / "watch.json").read_text()))
        finally:
            daily.due = saved_due
            if saved_env is None:
                os.environ.pop("HERDR_PLUGIN_STATE_DIR", None)
            else:
                os.environ["HERDR_PLUGIN_STATE_DIR"] = saved_env

    def test_pending_lines_are_collapsed_and_stale_day_lines_dropped(self):
        sys.path.insert(0, str(SCRIPTS))
        import watch
        lines = ["daily-start-due", "upgrade-due hub", "daily-start-due", "", "upgrade-due hub", "daily-end-due"]
        self.assertEqual(watch.still_wanted(lines, ["start", "end"]), ["daily-start-due", "upgrade-due hub", "daily-end-due"])
        self.assertEqual(watch.still_wanted(lines, []), ["upgrade-due hub"],
                         "the brief and the close were written meanwhile: no longer due")

    def test_off_means_off(self):
        out, prompts, _ = self.tick(enabled=False, before=[("w2:p1", "working", 3, "gt-0001")],
                                    after=[("w2:p1", "idle", 4, "gt-0001")])
        self.assertEqual(out, ["watch off", "watch off"])
        self.assertEqual(prompts, [])

class BoardRead(unittest.TestCase):
    """Unread is herdr's own `done`, which clears when the pane is focused: the board keeps no record of its own."""

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        import board
        self.board = board

    def test_unread_until_herdr_says_its_read(self):
        report = watch_report([("w1:p1", "done", 6), ("w1:p2", "idle", 9), ("w1:p3", "idle", 9, "grooveherdr")])
        model = self.board.build_model(report)
        self.assertEqual([(a["pane_id"], a["mark"]) for a in model["needs_you"]], [("w1:p1", "unread")])
        report = watch_report([("w1:p1", "idle", 6), ("w1:p2", "idle", 9)])
        self.assertEqual(self.board.build_model(report)["needs_you"], [],
                         "focused in herdr: idle, read, whatever its completion_seq")
        self.assertFalse(hasattr(self.board, "Seen"), "no board-seen.json any more")


class GroovespacesTurns(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        import groovespaces
        self.g = groovespaces

    def test_completion_seq_and_name_come_from_agent_list(self):
        """herdr's pane list has no completion_seq; agent list has it once an agent finished a turn."""
        panes = [{"pane_id": "w1:p1", "agent": "claude"}, {"pane_id": "w1:p2", "agent": "claude"}, {"pane_id": "w1:p3"}]
        agents = [{"pane_id": "w1:p1", "name": "worker", "completion_seq": 6}, {"pane_id": "w1:p2", "name": ""}]
        out = {p["pane_id"]: p for p in self.g.with_agents(panes, agents)}
        self.assertEqual((out["w1:p1"]["completion_seq"], out["w1:p1"]["agent_name"]), (6, "worker"))
        self.assertEqual(out["w1:p2"]["completion_seq"], 0, "absent before the first finished turn")
        self.assertNotIn("completion_seq", out["w1:p3"], "not an agent")

    def test_a_reloads_own_turn_is_read(self):
        """#189: herdr can count grooveherdr's /reload-plugins as a turn, and a session you'd read came back done:
        unread on the board and the sidebar. The turn the reload made, and only that one, is read."""
        import reloadturns
        mine = {"pane_id": "w1:p1", "agent": "claude", "agent_status": "done"}
        agent = {"pane_id": "w1:p1", "completion_seq": 9, "agent_session": {"value": "s1"}}
        note = {"w1:p1": {"seq": 9, "session": "s1", "at": time.time()}}

        def status(a, reloads):
            return self.g.with_agents([dict(mine)], [a], reloads)[0]["agent_status"]
        self.assertEqual(status(agent, note), "idle", "done only with the reload's turn: read")
        self.assertEqual(status(dict(agent, completion_seq=12), note), "done", "a turn since: news")
        self.assertEqual(status(dict(agent, agent_session={"value": "s2"}), note), "done", "another session")
        self.assertEqual(status(agent, {}), "done", "no reload noted")
        with mock.patch.dict(os.environ, {"HERDR_PLUGIN_STATE_DIR": tempfile.mkdtemp()}):
            reloadturns.save({"w1:p1": dict(note["w1:p1"], at=time.time() - reloadturns.KEEP - 1)})
            self.assertEqual(reloadturns.load(), {}, "herdr numbers turns afresh after a restart: kept half a day")
            reloadturns.save(note)
            self.assertEqual(status(agent, None), "idle", "read from the state folder when not given")

    def test_the_reload_turn_is_the_one_seen_after_it(self):
        """settle() waits for each reload to finish and notes the turn herdr counted for it. herdr may not count it
        at all (it missed the moment): then nothing is noted, and no later turn is taken for the reload's."""
        import reloadturns
        lists = [
            [{"pane_id": "a", "agent_status": "working", "completion_seq": 5},
             {"pane_id": "b", "agent_status": "idle", "completion_seq": 7}],
            [{"pane_id": "a", "agent_status": "done", "completion_seq": 11, "agent_session": {"value": "sa"}},
             {"pane_id": "b", "agent_status": "idle", "completion_seq": 7}],
        ]
        now = [100.0]

        def agents():
            return lists[0] if len(lists) == 1 else lists.pop(0)

        def sleep(s):
            now[0] += s
        with mock.patch.dict(os.environ, {"HERDR_PLUGIN_STATE_DIR": tempfile.mkdtemp()}):
            found = reloadturns.settle({"a": 5, "b": 7, "gone": 3}, agents, wait=10, clock=lambda: now[0], sleep=sleep)
            self.assertEqual(found, {"a": {"seq": 11, "session": "sa", "at": found["a"]["at"]}})
            self.assertLessEqual(now[0], 111, "b's reload made no turn: waited for it only as long as `wait`")
            self.assertEqual(set(reloadturns.load(now=now[0])), {"a"}, "kept in the state folder")
            self.assertEqual(reloadturns.settle({"x": 1}, lambda: [], clock=lambda: now[0], sleep=sleep), {},
                             "herdr can't be read: nothing waited for")

    def test_real_agent_list_after_a_restart(self):
        """herdr 0.9.5's agent list, captured after a server restart: the grooveherdr had finished turns since
        (completion_seq 8), the worker none yet, so herdr leaves its completion_seq out."""
        agents = json.loads((FIXTURES / "agent-list-turns.json").read_text())["result"]["agents"]
        panes = [{"pane_id": a["pane_id"], "agent": "claude"} for a in agents]
        out = {p["pane_id"]: p for p in self.g.with_agents(panes, agents)}
        self.assertEqual((out["w1:p2"]["agent_name"], out["w1:p2"]["completion_seq"]), ("grooveherdr", 8))
        self.assertEqual((out["w2:p1"]["agent_name"], out["w2:p1"]["completion_seq"]), ("worker", 0))

    def test_line_uses_the_agreed_words(self):
        report = {"groovespaces": [], "other_agents": [{"state": "blocked"}, {"state": "done"}, {"state": "done"},
                                                        {"state": "idle"}]}
        self.assertEqual(self.g.line(report), "groove · 1 asking · 2 unread")

    def test_line_says_when_the_watch_stopped(self):
        report = {"groovespaces": [], "other_agents": []}
        state = Path(os.environ["HERDR_PLUGIN_STATE_DIR"])
        hb = state / "watch-heartbeat"
        try:
            self.assertEqual(self.g.line(report), "groove · all quiet", "never used: nothing to say")
            hb.write_text("{:.0f}\n".format(time.time() - 3600))
            self.assertEqual(self.g.line(report), "groove · watch off")
            hb.write_text("{:.0f}\n".format(time.time()))
            self.assertEqual(self.g.line(report), "groove · all quiet")
        finally:
            if hb.exists():
                hb.unlink()


KA_HERDR = """#!{python}
# A stand-in for herdr for keepalive.py: world.json has agents and tabs, and each pane's output. Prompts and
# notifications are logged to calls.log.
import json, os, sys
here = os.path.dirname(os.path.abspath(__file__))
w = json.load(open(os.path.join(here, "world.json")))
args = sys.argv[1:]
def out(result):
    print(json.dumps({{"result": result}}))
if args[:2] == ["agent", "list"]:
    out({{"agents": w["agents"]}})
elif args[:2] == ["tab", "list"]:
    out({{"tabs": w["tabs"]}})
elif args[:2] == ["workspace", "list"]:
    out({{"workspaces": w.get("workspaces", [])}})
elif args[:2] == ["agent", "read"]:
    print(w["output"].get(args[2], ""))
else:
    with open(os.path.join(here, "calls.log"), "a") as f:
        f.write(json.dumps(args) + "\\n")
    out({{"type": "ok"}})
"""


class KeepAlive(unittest.TestCase):
    """keepalive.py: a session meant to run continuously is resumed when its heartbeat goes stale, and the user hears
    about a disconnected browser extension, once per occurrence."""

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        import keepalive
        self.k = keepalive
        self.entry = {"target": "outreach", "heartbeat": "/x/heartbeat", "stale": 30}
        self.idle = {"pane_id": "w1:p1", "agent_status": "idle", "interactive_ready": True, "completion_seq": 4}

    def test_stale_and_idle_gets_one_resume_message_per_limit(self):
        now = 100000.0
        actions, st = self.k.decide(self.entry, self.idle, 45 * 60, "", {}, now)
        self.assertEqual([a[0] for a in actions], ["prompt"])
        self.assertIn("hasn't changed for 45 minutes", actions[0][1])
        self.assertEqual(self.k.decide(self.entry, self.idle, 50 * 60, "", st, now + 300)[0], [],
                         "not again until another limit has passed")
        self.assertEqual([a[0] for a in self.k.decide(self.entry, self.idle, 80 * 60, "", st, now + 1900)[0]], ["prompt"])

    def test_a_heartbeat_over_twelve_hours_old_is_asked_about_not_resumed(self):
        """#162: after two days with the board down, keep-alive would have resumed a loop whose work may be out of
        date. Past ASK_AFTER the user hears once per stop, and nothing is typed into it."""
        now = 1000000.0
        actions, st = self.k.decide(self.entry, self.idle, 40 * 3600, "", {}, now)
        self.assertEqual([a[0] for a in actions], ["notify"])
        self.assertIn("stopped 40 hours ago", actions[0][1])
        self.assertEqual(self.k.decide(self.entry, self.idle, 40 * 3600 + 600, "", st, now + 600)[0], [], "once a stop")
        actions, _ = self.k.decide(self.entry, self.idle, 45 * 60, "", st, now + 3600)
        self.assertEqual([a[0] for a in actions], ["prompt"], "once it beats again, it's resumed as usual")
        actions, _ = self.k.decide(self.entry, self.idle, 40 * 3600, "❯", {}, now, restarted=now - 60)
        self.assertEqual([a[0] for a in actions], ["notify"], "a restart after a long stop asks too")
        actions, _ = self.k.decide(self.entry, self.idle, 40 * 3600, "❯", {}, now, alive=True, restarted=now - 60)
        self.assertEqual([a[0] for a in actions], ["prompt"], "a loop due to wake later still gets resumed")

    def test_alive_busy_or_asking_is_left_alone(self):
        self.assertEqual(self.k.decide(self.entry, self.idle, 5 * 60, "", {}, 1000.0)[0], [], "fresh heartbeat")
        for status in ("working", "blocked"):
            busy = dict(self.idle, agent_status=status)
            self.assertEqual(self.k.decide(self.entry, busy, 45 * 60, "", {}, 1000.0)[0], [], status)
            # a later now: 300 minutes before 1000.0 is before 1970, which Windows' localtime() refuses
            self.assertNotIn("prompt", [a[0] for a in self.k.decide(self.entry, busy, 300 * 60, "", {}, 100000.0)[0]],
                             "never typed into, however old the heartbeat")
        self.assertEqual([a[0] for a in self.k.decide(self.entry, self.idle, None, "", {}, 1000.0)[0]], ["prompt"],
                         "no heartbeat file at all counts as stale")

    def test_a_browser_extension_drop_is_told_once_per_occurrence(self):
        out = "⏺ Checked 12 profiles.\n  Browser extension is not connected, so I can't open the next page.\n❯ "
        actions, st = self.k.decide(self.entry, self.idle, 90 * 60, out, {}, 1000.0)
        self.assertEqual([a[0] for a in actions], ["notify"], "the user reconnects it; no resume message")
        self.assertIn("Reconnect it", actions[0][1])
        self.assertEqual(self.k.decide(self.entry, self.idle, 90 * 60, out, st, 1300.0)[0], [], "same occurrence")
        later = dict(self.idle, completion_seq=9)
        self.assertEqual([a[0] for a in self.k.decide(self.entry, later, 90 * 60, out, st, 2000.0)[0]], ["notify"],
                         "a new occurrence, after another turn")

    def test_a_drop_holds_the_resume_for_one_limit_only(self):
        """#104: the line stayed on screen, and keep-alive stayed silent for as long as it did."""
        out = "⏺ Checked 12 profiles.\n  Browser extension is not connected, so I can't open the next page.\n❯ "
        _, st = self.k.decide(self.entry, self.idle, 90 * 60, out, {}, 1000.0)
        self.assertEqual(self.k.decide(self.entry, self.idle, 100 * 60, out, st, 1000.0 + 29 * 60)[0], [])
        actions, _ = self.k.decide(self.entry, self.idle, 125 * 60, out, st, 1000.0 + 31 * 60)
        self.assertEqual([a[0] for a in actions], ["prompt"], "told a limit ago: the heartbeat decides again")
        old = {"extension": "4:" + out.splitlines()[1].strip()}  # state from before 0.17.1: no time of the notice
        self.assertEqual([a[0] for a in self.k.decide(self.entry, self.idle, 90 * 60, out, old, 100000.0)[0]],
                         ["prompt"])

    def test_working_with_a_long_stale_heartbeat_is_told_once_per_stall(self):
        """#103: a background job hung for hours, the session showed as working, and nobody heard."""
        working = dict(self.idle, agent_status="working")
        now = 100000.0
        self.assertEqual(self.k.decide(self.entry, working, 50 * 60, "", {}, now)[0], [], "under two limits")
        actions, st = self.k.decide(self.entry, working, 61 * 60, "", {}, now)
        self.assertEqual([a[0] for a in actions], ["notify"])
        self.assertIn("working for over 61 min with no heartbeat since", actions[0][1])
        self.assertEqual(self.k.decide(self.entry, working, 90 * 60, "", st, now + 29 * 60)[0], [], "same stall")
        _, st = self.k.decide(self.entry, working, 60, "", st, now + 40 * 60)  # it beat again
        self.assertEqual([a[0] for a in self.k.decide(self.entry, working, 65 * 60, "", st, now + 110 * 60)[0]],
                         ["notify"], "a new stall")
        blocked = dict(self.idle, agent_status="blocked")
        self.assertEqual(self.k.decide(self.entry, blocked, 300 * 60, "", {}, now)[0], [], "asking: the watch says so")

    def test_no_session_is_told_once(self):
        actions, st = self.k.decide(self.entry, None, None, "", {}, 1000.0)
        self.assertEqual([a[0] for a in actions], ["notify"])
        self.assertEqual(self.k.decide(self.entry, None, None, "", st, 2000.0)[0], [])
        self.assertFalse(self.k.decide(self.entry, self.idle, 60, "", st, 3000.0)[1]["missing"], "back again")

    def test_extension_text(self):
        for line in ("Browser extension is not connected", "The Chrome extension disconnected.",
                     "Claude in Chrome isn't connected right now", "browser lost the connection to the extension"):
            self.assertTrue(self.k.extension_problem(line), line)
        for line in ("I connected the two notes", "Opened the browser and read the page",
                     "This evening had two stalls. The 17:35 scan hung when the Chrome extension disconnected.",
                     "The browser extension disconnected earlier; it's reconnected now"):
            self.assertEqual(self.k.extension_problem(line), "", line)

    def test_finds_by_tab_label_agent_name_or_session(self):
        agents = [{"pane_id": "w1:p1", "tab_id": "w1:t1", "name": "", "agent_session": {"value": "abc-123"}},
                  {"pane_id": "w2:p1", "tab_id": "w2:t1", "name": "loop"}]
        tabs = [{"tab_id": "w1:t1", "label": "Outreach"}]
        self.assertEqual(self.k.find("outreach", agents, tabs)["pane_id"], "w1:p1")
        self.assertEqual(self.k.find("loop", agents, tabs)["pane_id"], "w2:p1")
        self.assertEqual(self.k.find("abc-123", agents, tabs)["pane_id"], "w1:p1")
        self.assertIsNone(self.k.find("nothing", agents, tabs))

    def test_run_prompts_and_notifies_through_herdr(self):
        t = Path(tempfile.mkdtemp())
        (t / "bin").mkdir()
        stub = t / "bin" / "herdr"
        make_stub(stub, KA_HERDR.format(python=sys.executable))
        beat = t / "heartbeat"
        beat.write_text("x")
        os.utime(beat, (time.time() - 3600, time.time() - 3600))
        (t / "bin" / "world.json").write_text(json.dumps({
            "agents": [dict(self.idle, tab_id="w1:t1"), {"pane_id": "w2:p1", "tab_id": "w2:t1", "agent_status": "idle",
                                                         "interactive_ready": True, "completion_seq": 2}],
            "tabs": [{"tab_id": "w1:t1", "label": "outreach"}, {"tab_id": "w2:t1", "label": "sync"}],
            "output": {"w2:p1": "Chrome extension disconnected"}}))
        saved = os.environ["PATH"]
        os.environ["PATH"] = bin_path(t / "bin", rest=saved)
        try:
            lines, state = self.k.run([dict(self.entry, heartbeat=str(beat)),
                                       {"target": "sync", "heartbeat": str(beat), "stale": 30}], {})
        finally:
            os.environ["PATH"] = saved
        calls = [json.loads(l) for l in (t / "bin" / "calls.log").read_text().splitlines()]
        self.assertEqual(calls[0][:3], ["agent", "prompt", "w1:p1"])
        self.assertEqual(calls[1][:3], ["notification", "show", "grooveherdr"])
        self.assertEqual(len(lines), 2)
        self.assertEqual(sorted(state), ["outreach", "sync"])

    def test_config(self):
        cfg = Path(tempfile.mkdtemp())
        env = dict(os.environ, HERDR_PLUGIN_CONFIG_DIR=str(cfg))
        w = [sys.executable, str(SCRIPTS / "watch.py"), "config"]
        self.assertNotEqual(subprocess.run(w + ["--keep-alive", "outreach"], capture_output=True, text=True,
                                           env=env).returncode, 0, "a heartbeat file is required")
        p = subprocess.run(w + ["--keep-alive", "outreach", "--heartbeat", "/tmp/hb", "--stale", "20"],
                           capture_output=True, text=True, env=env)
        entries = json.loads(p.stdout)["keep_alive"]
        self.assertEqual([(e["target"], e["stale"]) for e in entries], [("outreach", 20.0)])
        p = subprocess.run(w + ["--no-keep-alive", "outreach"], capture_output=True, text=True, env=env)
        self.assertEqual(json.loads(p.stdout)["keep_alive"], [])


RELAY_HERDR = """#!{python}
# A stand-in for herdr for relay.py: world.json has agents, tabs and each pane's screen (with ANSI codes). Prompts
# are logged to prompts.log, one JSON list per call.
import json, os, sys
here = os.path.dirname(os.path.abspath(__file__))
w = json.load(open(os.path.join(here, "world.json")))
args = sys.argv[1:]
def out(result):
    print(json.dumps({{"result": result}}))
if args[:2] == ["agent", "list"]:
    out({{"agents": w["agents"]}})
elif args[:2] == ["tab", "list"]:
    out({{"tabs": w["tabs"]}})
elif args[:2] == ["workspace", "list"]:
    out({{"workspaces": w.get("workspaces", [])}})
elif args[:2] == ["agent", "read"]:
    print(w["screens"].get(args[2], ""))
elif args[:2] == ["agent", "prompt"]:
    with open(os.path.join(here, "prompts.log"), "a") as f:
        f.write(json.dumps(args[2:]) + "\\n")
    out({{"agent": {{"pane_id": args[2]}}}})
else:
    out({{"type": "ok"}})
"""


class Relay(unittest.TestCase):
    """relay.py: the user's words verbatim and dated, then the grooveherdr's, then where it's recorded; never without
    the user's words, never over unsent text."""

    EMPTY = "⏺ Done.\n\n───\n❯\xa0\n───\n  status line"
    SUGGESTION = '───\n❯\xa0\x1b[0m\x1b[2mTry "how do I log an error?"\x1b[0m\n───'
    TYPED = "───\n❯\xa0half typed note\n───"

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        import relay
        self.r = relay

    def test_the_format(self):
        text = self.r.compose("Merge it.\nBut not before CI is green.", "2026-12-08 12:00", "the user",
                              "CI went green at 11:58.", "groove#71")
        self.assertEqual(text, "From the user, 2026-12-08 12:00:\n> Merge it.\n> But not before CI is green.\n\n"
                               "the grooveherdr adds: CI went green at 11:58.\n\nRecorded: groove#71")
        plain = self.r.compose("Go ahead.", "2026-12-08 12:00", record="none")
        self.assertNotIn("adds", plain, "nothing to add: no line for it")
        self.assertTrue(plain.endswith("Recorded: nowhere yet"))

    def test_refuses_without_the_users_words_or_a_record(self):
        for said, record in (("", "groove#71"), ("  \n", "groove#71"), ("Go.", "")):
            with self.assertRaises(self.r.Refused):
                self.r.compose(said, record=record)

    def test_unsent_input(self):
        self.assertEqual(self.r.unsent(self.EMPTY), "")
        self.assertEqual(self.r.unsent(self.SUGGESTION), "", "Claude Code's dim suggestion isn't typed text")
        self.assertEqual(self.r.unsent(self.TYPED), "half typed note")
        self.assertEqual(self.r.unsent("❯ an earlier message\n⏺ reply\n───\n❯\xa0\n───"), "",
                         "the input line is the last one; earlier messages don't count")

    def test_an_open_question_counts_as_unsent(self):
        """#96: herdr listed a session with a question open as done once its free-text option was highlighted, and
        that option's empty field is drawn dim, so the watch's `/rename` went in as the question's answer."""
        question = ("  Ask · Colour\n  Which colour do you prefer?\n    1. Red\n"
                    "  \x1b[38;5;12m❯\x1b[0m 4. \x1b[2mType something else\x1b[0m\n"
                    "  ↑/↓ to navigate · enter to select · esc to cancel\n")
        self.assertTrue(self.r.unsent(question).startswith("(a question is open"), self.r.unsent(question))
        typed_answer = "  ❯ 4. purple\n  ↑/↓ to navigate · enter to submit · ctrl+g to edit in Notepad · esc to cancel\n"
        self.assertEqual(self.r.unsent(typed_answer), "(a question is open: 4. purple)")
        trust = " Trust this folder?\n ❯ No, exit\n   Yes, I trust this folder\n enter to confirm · esc to cancel\n"
        self.assertTrue(self.r.unsent(trust).startswith("(a question is open"))
        self.assertEqual(self.r.unsent(self.EMPTY), "", "an idle input with no menu stays free")
        talk = "⏺ Its footer reads \"↑/↓ to navigate · enter to select · esc to cancel\".\n\n" + self.EMPTY
        self.assertEqual(self.r.unsent(talk), "", "the same words in the conversation, above an idle input line")

    def test_unsent_never_raises_and_knows_every_dim(self):
        """#91: a ❯ the dim code removes raised IndexError; a dim run ended by 22, and a grey placeholder, read as
        typed text."""
        cases = {
            '\x1b[2m❯\x1b[22m Try "hello"\n': "",  # the ❯ itself dim: nothing typed
            '\x1b[2mx ❯ Try "x"\x1b[0m\n': "",
            '❯ \x1b[90mTry "edit foo"\x1b[39m\n': "",  # grey, not dim
            '❯ \x1b[38;5;8mTry "edit foo"\x1b[0m': "",
            '❯ \x1b[38;5;244mTry "edit foo"\x1b[0m': "",
            '❯ \x1b[38;2;128;128;128mTry "edit foo"\x1b[0m': "",
            '❯ \x1b[2mTry "x"\x1b[22m': "",
            '❯ \x1b[1;2mTry "x"\x1b[m': "",
            '❯ \x1b[2mTry "x"\x1b[22mtyped': "typed",  # what comes after the dim run counts
            '❯ \x1b[90mTry\x1b[39m \x1b[32mgreen text\x1b[0m': "green text",
            '❯ \x1b[38;2;200;100;50mcoloured\x1b[0m': "coloured",
            '❯ \x1b[2': "",  # a screen read cut off mid-code: no text typed (#95)
            '❯ \x1b[': "",
            '❯ hi\x1b[0': "hi",
            "\x1b[2m❯": "",
        }
        for screen, typed in cases.items():
            self.assertEqual(self.r.unsent(screen), typed, repr(screen))

    def send(self, *args, screens=None, status="idle"):
        t = Path(tempfile.mkdtemp())
        (t / "bin").mkdir()
        stub = t / "bin" / "herdr"
        make_stub(stub, RELAY_HERDR.format(python=sys.executable))
        (t / "bin" / "world.json").write_text(json.dumps({
            "agents": [{"pane_id": "w1:p1", "tab_id": "w1:t1", "name": "", "agent_status": status}],
            "tabs": [{"tab_id": "w1:t1", "label": "notes"}], "screens": screens or {"w1:p1": self.EMPTY}}))
        env = dict(os.environ, PATH=bin_path(t / "bin"))
        p = subprocess.run([sys.executable, str(SCRIPTS / "relay.py"), "send", "--to", "notes"] + list(args),
                           capture_output=True, text=True, env=env)
        log = t / "bin" / "prompts.log"
        return p, [json.loads(l) for l in log.read_text().splitlines()] if log.exists() else []

    def test_sends_exactly_the_format(self):
        p, prompts = self.send("--said", "Ship it.", "--said-at", "2026-12-08 12:00", "--adds", "Tests pass.",
                               "--record", "daily log 2026-12-08")
        self.assertEqual(p.returncode, 0, p.stderr)
        (pane, text), = prompts
        message, hint = text.split("\n\nTo answer the grooveherdr, ", 1)
        self.assertEqual((pane, message), ("w1:p1", "From the user, 2026-12-08 12:00:\n> Ship it.\n\nthe grooveherdr "
                                                    "adds: Tests pass.\n\nRecorded: daily log 2026-12-08"))
        self.assertTrue(hint.startswith("send a message to the session named `grooveherdr`"), hint)

    def test_refusals_send_nothing(self):
        cases = [(["--record", "none"], {}, "idle", "no words from the user"),
                 (["--said", "Go.", "--record", "none"], {"w1:p1": self.TYPED}, "idle", "unsent text"),
                 (["--said", "Go.", "--record", "none"], {}, "blocked", "is asking something")]
        for args, screens, status, why in cases:
            with self.subTest(why=why):
                p, prompts = self.send(*args, screens=screens or None, status=status)
                self.assertEqual(p.returncode, 2)
                self.assertIn(why, p.stderr)
                self.assertEqual(prompts, [])

    def test_a_recorded_decision_goes_out_word_for_word(self):
        repo = Path(tempfile.mkdtemp())
        git(repo, "init", "-q")
        (repo / ".groove" / "memory").mkdir(parents=True)
        (repo / ".groove" / "memory" / "decisions.md").write_text(
            "# Decisions\n\n## D-0004 — Always on\n- date: 2026-12-08 12:00 · by: Sam · status: active\n\n"
            "> Keep it running.\n> All the time.\n")
        p, prompts = self.send("--decision", "d-0004", "--in", str(repo), "--adds", "Starting now.")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(prompts[0][1].split("\n\nTo answer the grooveherdr, ")[0],
                         "From Sam, 2026-12-08 12:00:\n> Keep it running.\n> All the time.\n\n"
                                        "the grooveherdr adds: Starting now.\n\nRecorded: D-0004 in {}".format(
                                            os.path.realpath(repo / ".groove" / "memory" / "decisions.md")))
        for args, why in ((["--decision", "D-0009", "--in", str(repo)], "no decision D-0009"),
                          (["--decision", "D-0004", "--in", str(repo), "--said", "other words"], "don't give --said")):
            with self.subTest(why=why):
                p, prompts = self.send(*args)
                self.assertEqual((p.returncode, prompts), (2, []))
                self.assertIn(why, p.stderr)

    def test_a_suggestion_in_the_input_doesnt_stop_it(self):
        p, prompts = self.send("--said", "Go.", "--record", "none", screens={"w1:p1": self.SUGGESTION})
        self.assertEqual((p.returncode, len(prompts)), (0, 1))


TIMED_HERDR = """#!{python}
# A stand-in for herdr for timed.py: world.json has agents, tabs and each pane's screen (with ANSI codes). Prompts
# and notifications are logged to calls.log, one JSON list per call.
import json, os, sys
here = os.path.dirname(os.path.abspath(__file__))
w = json.load(open(os.path.join(here, "world.json")))
args = sys.argv[1:]
def out(result):
    print(json.dumps({{"result": result}}))
if args[:2] == ["agent", "list"]:
    out({{"agents": w["agents"]}})
elif args[:2] == ["tab", "list"]:
    out({{"tabs": w["tabs"]}})
elif args[:2] == ["workspace", "list"]:
    out({{"workspaces": w.get("workspaces", [])}})
elif args[:2] == ["agent", "read"]:
    print(w["screens"].get(args[2], ""))
else:
    with open(os.path.join(here, "calls.log"), "a") as f:
        f.write(json.dumps(args) + "\\n")
    out({{"type": "ok"}})
"""


class Timed(unittest.TestCase):
    """timed.py: "at 09:43, send this to that session", kept by the board so it survives session restarts."""

    EMPTY = "───\n❯\xa0\n───"
    TYPED = "───\n❯\xa0half typed\n───"

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        import timed
        self.t = timed
        self.entry = {"id": "t1", "at": "09:43", "when": "daily", "to": "outreach", "said": "Start the morning batch.",
                      "said_at": "2026-12-08 18:00", "by": "the user", "record": "none", "adds": ""}
        self.idle = {"pane_id": "w1:p1", "agent_status": "idle", "interactive_ready": True}

    def at(self, stamp):
        return datetime.strptime(stamp, "%Y-%m-%d %H:%M")

    def test_when_its_due(self):
        decide = lambda now, st=None, e=None: self.t.decide(e or self.entry, self.idle, "", st, self.at(now))  # noqa: E731
        self.assertEqual(decide("2026-12-09 09:42")[0][0], None, "not yet")
        (action, text), st = decide("2026-12-09 09:44")
        self.assertEqual(action, "send", "due from its time on, not only at that exact minute")
        self.assertEqual(text, "Scheduled for 09:43.\nFrom the user, 2026-12-08 18:00:\n> Start the morning batch.\n\n"
                               "Recorded: nowhere yet")
        self.assertEqual(decide("2026-12-09 10:30", st)[0][0], None, "once a day")
        self.assertEqual(decide("2026-12-10 09:50", st)[0][0], "send", "and again the next day")
        weekdays = dict(self.entry, when="weekdays")
        self.assertEqual(decide("2026-12-12 09:50", e=weekdays)[0][0], None, "a Saturday")
        fridays = dict(self.entry, when="days", days="fri")  # #110: a weekly job
        self.assertEqual(decide("2026-12-11 09:50", e=fridays)[0][0], "send", "a Friday")
        self.assertEqual(decide("2026-12-14 09:50", e=fridays)[0][0], None, "a Monday")
        once = dict(self.entry, when="2026-12-09")
        self.assertEqual(decide("2026-12-09 09:50", e=once)[0][0], "send")
        self.assertEqual(decide("2026-12-10 09:50", e=once)[0][0], None, "not the next day")

    def test_it_waits_for_the_target_then_gives_up(self):
        now = self.at("2026-12-09 09:45")
        for agent, typed, why in ((dict(self.idle, agent_status="working"), "", "working"),
                                  (dict(self.idle, agent_status="blocked"), "", "blocked"),
                                  (self.idle, "half typed", "unsent text")):
            (action, detail), _ = self.t.decide(self.entry, agent, typed, {}, now)
            self.assertEqual(action, "hold", why)
            self.assertIn(why, detail)
        (action, detail), st = self.t.decide(self.entry, self.idle, "half typed", {}, self.at("2026-12-09 12:50"))
        self.assertEqual(action, "notify", "three hours on, the user hears it didn't go out")
        self.assertEqual(self.t.decide(self.entry, self.idle, "", st, self.at("2026-12-09 13:00"))[0][0], None)

    def test_a_missing_session_is_told_once(self):
        now = self.at("2026-12-09 09:45")
        (action, _), st = self.t.decide(self.entry, None, "", {}, now)
        self.assertEqual(action, "notify")
        self.assertEqual(self.t.decide(self.entry, None, "", st, self.at("2026-12-09 10:00"))[0][0], "hold")

    def stub(self, screens):
        t = Path(tempfile.mkdtemp())
        (t / "bin").mkdir()
        stub = t / "bin" / "herdr"
        make_stub(stub, TIMED_HERDR.format(python=sys.executable))
        (t / "bin" / "world.json").write_text(json.dumps({
            "agents": [dict(self.idle, tab_id="w1:t1"), dict(self.idle, pane_id="w2:p1", tab_id="w2:t1")],
            "tabs": [{"tab_id": "w1:t1", "label": "outreach"}, {"tab_id": "w2:t1", "label": "notes"}],
            "screens": screens}))
        (t / "cfg").mkdir()
        (t / "state").mkdir()
        env = dict(os.environ, PATH=bin_path(t / "bin"), HERDR_PLUGIN_CONFIG_DIR=str(t / "cfg"),
                   HERDR_PLUGIN_STATE_DIR=str(t / "state"))
        return t, env

    def timed(self, env, *args):
        return subprocess.run([sys.executable, str(SCRIPTS / "timed.py")] + list(args), capture_output=True, text=True, env=env)

    def calls(self, t):
        log = t / "bin" / "calls.log"
        return [json.loads(l) for l in log.read_text().splitlines()] if log.exists() else []

    def test_add_list_remove_and_refusals(self):
        t, env = self.stub({})
        for args in (["--at", "9:43", "--to", "x", "--said", "y", "--record", "none"],
                     ["--at", "09:43", "--to", "x", "--record", "none"],
                     ["--at", "09:43", "--to", "x", "--said", "y"]):
            with self.subTest(args=args):
                self.assertNotEqual(self.timed(env, "add", *args).returncode, 0)
        p = self.timed(env, "add", "--at", "09:43", "--weekdays", "--to", "outreach", "--said", "Start the batch.",
                       "--record", "none")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("t1: on weekdays at 09:43, to outreach", p.stdout)
        self.assertIn("Start the batch.", self.timed(env, "list").stdout)
        self.assertEqual(self.timed(env, "remove", "t1").returncode, 0)
        self.assertIn("no timed prompts", self.timed(env, "list").stdout)

    def test_a_recorded_decision_is_the_words(self):
        t, env = self.stub({})
        repo = t / "repo"
        (repo / ".groove" / "memory").mkdir(parents=True)
        git(repo, "init", "-q")
        (repo / ".groove" / "memory" / "decisions.md").write_text(
            "# Decisions\n\n## D-0002 — Mornings\n- date: 2026-12-08 12:00 · by: the user · status: active\n\n> Start every morning.\n")
        p = self.timed(env, "add", "--at", "09:00", "--daily", "--to", "outreach", "--decision", "D-0002", "--in", str(repo))
        self.assertEqual(p.returncode, 0, p.stderr)
        e = json.loads(self.timed(env, "list", "--json").stdout)["timed"][0]
        self.assertEqual((e["said"], e["said_at"]), ("Start every morning.", "2026-12-08 12:00"))
        self.assertTrue(e["record"].startswith("D-0002 in "))

    def test_check_sends_holds_and_drops_a_one_off(self):
        t, env = self.stub({"w1:p1": self.EMPTY, "w2:p1": self.TYPED})
        for to, when in (("outreach", "--on"), ("notes", "--daily")):
            args = ["add", "--at", "09:00", "--to", to, "--said", "Go.", "--record", "none"]
            args += ["--on", "2026-12-09"] if when == "--on" else ["--daily"]
            self.assertEqual(self.timed(env, *args).returncode, 0)
        out = self.timed(env, "check", "--now", "2026-12-09 09:05").stdout
        self.assertIn("timed t1: sent to outreach", out)
        self.assertIn("timed t2: waiting (notes has unsent text in its input)", out)
        prompts = [c for c in self.calls(t) if c[:2] == ["agent", "prompt"]]
        self.assertEqual([c[2] for c in prompts], ["w1:p1"])
        self.assertTrue(prompts[0][3].startswith("Scheduled for 09:00.\nFrom the user"))
        self.assertEqual([e["id"] for e in json.loads(self.timed(env, "list", "--json").stdout)["timed"]], ["t2"],
                         "the one-off is gone once it went out; the daily one stays")
        self.assertIn("nothing due", self.timed(env, "check", "--now", "2026-12-09 09:10").stdout.replace("timed t2: waiting", "nothing due"))

    def test_every_week_on_set_days(self):
        """#110: a weekly job had to be added again as a one-off each week."""
        t, env = self.stub({"w1:p1": self.EMPTY})
        p = self.timed(env, "add", "--at", "15:00", "--days", "fri", "--to", "outreach", "--said", "Plan next week.",
                       "--record", "none")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("t1: every fri at 15:00, to outreach", p.stdout)
        self.assertNotEqual(self.timed(env, "add", "--at", "15:00", "--days", "someday", "--to", "outreach", "--said",
                                       "x", "--record", "none").returncode, 0)
        self.assertIn("nothing due", self.timed(env, "check", "--now", "2026-12-10 15:05").stdout, "a Thursday")
        self.assertIn("timed t1: sent to outreach", self.timed(env, "check", "--now", "2026-12-11 15:05").stdout)
        self.assertIn("every fri", self.timed(env, "list").stdout, "kept after it went out")

    def test_paused_and_the_watch_off(self):
        t, env = self.stub({"w1:p1": self.EMPTY})
        self.timed(env, "add", "--at", "09:00", "--daily", "--to", "outreach", "--said", "Go.", "--record", "none")
        self.timed(env, "off")
        self.assertIn("nothing due", self.timed(env, "check", "--now", "2026-12-09 09:05").stdout)
        self.timed(env, "on")
        cfg = Path(env["HERDR_PLUGIN_CONFIG_DIR"]) / "watch.json"
        settings = json.loads(cfg.read_text())
        settings["enabled"] = False  # the watch off: timed prompts still go out, from the board's tick
        cfg.write_text(json.dumps(settings))
        just_now = datetime.now() - timedelta(minutes=1)
        settings["timed"][0]["at"] = (just_now if just_now.date() == datetime.now().date() else datetime.now()).strftime("%H:%M")
        cfg.write_text(json.dumps(settings))
        (Path(env["HERDR_PLUGIN_STATE_DIR"]) / "tick-at").write_text("{:.0f}\n".format(time.time() - 3600))
        p = subprocess.run([sys.executable, str(SCRIPTS / "watch.py"), "tick"], capture_output=True, text=True, env=env)
        self.assertNotIn("timed t1", p.stdout, "the first tick after a sleep sends nothing (#99)")
        self.assertIn("back after 60 min", p.stdout)
        p = subprocess.run([sys.executable, str(SCRIPTS / "watch.py"), "tick"], capture_output=True, text=True, env=env)
        self.assertIn("timed t1: sent to outreach", p.stdout)
        self.assertIn("watch off", p.stdout)


class Sidebar(unittest.TestCase):
    """sidebar.py, the grooveboard: the board in herdr's own sidebar, in the agents part, where a click on a session
    goes to it; tokens the board reports fill herdr's row templates."""

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        import board
        import sidebar
        self.b, self.s = board, sidebar
        self.report = {
            "spaces": [{"workspace_id": "w2", "label": "notes", "tabs": [{"tab_id": "w2:t1"}, {"tab_id": "w2:t2"}]},
                       {"workspace_id": "w9", "label": "grooveherdr", "tabs": [{"tab_id": "w9:t1"}]}],
            "groovespaces": [{"name": "notes", "agents_detail": [
                {"pane_id": "w2:p1", "workspace_id": "w2", "workspace": "notes", "tab_id": "w2:t1", "tab": "notes",
                 "state": "working", "role": "coordinator"},
                {"pane_id": "w2:p2", "workspace_id": "w2", "workspace": "notes", "tab_id": "w2:t2", "tab": "gt-0012",
                 "state": "done"}]}],
            "other_agents": [{"pane_id": "w9:p1", "workspace_id": "w9", "workspace": "grooveherdr", "tab_id": "w9:t1",
                              "tab": "", "name": "grooveherdr", "title": "chat", "state": "idle"}]}
        self.model = board.build_model(self.report)

    class Fake:
        """A transport to a herdr that keeps what it's sent: `state` is the pane tokens it holds, and held() gives them
        back (None when `unread`, as when herdr doesn't answer)."""

        def __init__(self, state=None):
            self.calls, self.views, self.state, self.unread = [], 0, state or {}, False
            self.fail, self.orders = set(), []  # panes whose reports fail; the order after each report
            self.error = ""

        def report(self, kind, target, changed):
            self.calls.append((kind, target, dict(changed)))
            if target in self.fail:
                self.error = "pane_not_found: pane {} not found".format(target)
                return False
            if kind == "pane":
                t = self.state.setdefault(target, {})
                for k, v in changed.items():
                    if v is None:
                        t.pop(k, None)
                    else:
                        t[k] = v
                if not t:
                    self.state.pop(target)
                self.orders.append({p: x["gh_order"] for p, x in self.state.items() if "gh_order" in x})
            return True

        def held(self):
            return None if self.unread else json.loads(json.dumps(self.state))

        def view(self):
            self.views += 1
            return True

        def live(self):
            return True

    def test_agents_are_the_board(self):
        spaces, panes = self.s.tokens(self.model)
        self.assertEqual(spaces, {}, "spaces is herdr's own now")
        self.assertEqual(sorted(panes, key=lambda p: panes[p]["gh_order"]), ["w9:p1", "w2:p1", "w2:p2"],
                         "the grooveherdr's space first, then each space's sessions in the board's order")
        self.assertEqual(panes["w2:p1"], {"gh_order": "000001", "gh_group": "notes", "gh_mark_working": "●",
                                          "gh_title_working": "★ notes"},
                         "a space's first session carries its header; the role's mark leads the name")
        self.assertEqual(panes["w2:p2"], {"gh_order": "000002", "gh_mark_unread": self.s.INDENT + "◆",
                                          "gh_title_unread": "gt-0012"},
                         "the others line up with it: herdr indents a row's later lines, not its first")
        self.assertEqual(self.s.GLYPH, self.b.GLYPH, "one set of marks, board and sidebar")

    def test_only_what_changed_is_reported(self):
        fake = self.Fake()
        pub = self.s.Publisher(fake)
        pub.publish(self.model, now=1000.0)
        self.assertEqual(sorted((k, t) for k, t, _ in fake.calls if k == "pane"),
                         [("pane", "w2:p1"), ("pane", "w2:p2"), ("pane", "w9:p1")])
        old = [(t, c) for k, t, c in fake.calls if k == "workspace"]
        self.assertEqual(sorted(t for t, _ in old), ["w2", "w9"], "0.27.0's board in spaces is cleared, once")
        self.assertTrue(all(v is None for _, c in old for v in c.values()))
        self.assertEqual(fake.views, 1)
        fake.calls.clear()
        pub.publish(self.model, now=1001.0)
        self.assertEqual(fake.calls, [], "nothing changed: nothing sent")
        moved = json.loads(json.dumps(self.model))
        s = next(x for sp in moved["spaces"] for x in sp["sessions"] if x["pane_id"] == "w2:p1")
        s["mark"] = "idle"
        pub.publish(moved, now=1002.0)
        self.assertEqual(fake.calls, [("pane", "w2:p1", {"gh_mark_idle": "○", "gh_title_idle": "★ notes",
                                                         "gh_mark_working": None, "gh_title_working": None})],
                         "the old state's tokens cleared")
        fake.calls.clear()
        pub.publish(moved, now=1000.0 + self.s.RESEND_EVERY + 1)
        self.assertEqual(fake.calls, [], "every few minutes it compares with herdr: nothing lost, nothing sent")
        fake.state.clear()
        pub.publish(moved, now=1000.0 + 2 * self.s.RESEND_EVERY + 2)
        self.assertEqual(len(fake.calls), 3, "herdr lost its tokens (a restart): everything goes again")

    def row_states(self, fake, pane):
        return sorted(k[len("gh_mark_"):] for k in fake.state.get(pane, {}) if k.startswith("gh_mark_"))

    def test_a_new_board_clears_an_earlier_boards_tokens(self):
        """#170: a board that starts (a restart, an upgrade) clears what an earlier board left for another state, and
        on panes it no longer shows: one mark and one name a row."""
        fake = self.Fake({"w2:p1": {"gh_order": "000001", "gh_group": "notes", "gh_mark_idle": "○",
                                    "gh_title_idle": "★ notes", "gh_mark_working": "⣿"},
                          "w2:p2": {"gh_order": "000002", "gh_mark_working": self.s.INDENT + "⣿",
                                    "gh_title_working": "gt-0012", "gh_group": "notes"},
                          "w7:p1": {"gh_mark_idle": "○", "gh_title_idle": "gone"}})
        self.s.Publisher(fake).publish(self.model, now=1000.0)
        _, panes = self.s.tokens(self.model)
        self.assertEqual(fake.state, panes, "herdr holds exactly the board: the old states' tokens and the gone "
                                            "pane's cleared")
        sent = dict((t, c) for k, t, c in fake.calls if k == "pane")
        self.assertEqual(sent["w2:p1"], {"gh_mark_working": "●", "gh_title_working": "★ notes", "gh_mark_idle": None,
                                         "gh_title_idle": None}, "what herdr already had isn't sent again")

    def test_a_state_change_at_the_comparison_leaves_one_state(self):
        """#170: a session that changes state in the same publish as the comparison every few minutes keeps one."""
        fake = self.Fake()
        pub = self.s.Publisher(fake)
        pub.publish(self.model, now=1000.0)
        pub.spin(5)
        moved = json.loads(json.dumps(self.model))
        next(x for sp in moved["spaces"] for x in sp["sessions"] if x["pane_id"] == "w2:p1")["mark"] = "idle"
        pub.publish(moved, now=1000.0 + self.s.RESEND_EVERY + 1)
        self.assertEqual(self.row_states(fake, "w2:p1"), ["idle"])
        self.assertEqual(self.row_states(fake, "w2:p2"), ["unread"])

    def test_when_herdr_cant_be_read_every_other_token_is_cleared(self):
        fake = self.Fake({"w2:p2": {"gh_mark_idle": "○", "gh_title_idle": "gt-0012", "gh_group": "notes"}})
        fake.unread = True
        pub = self.s.Publisher(fake)
        pub.publish(self.model, now=1000.0)
        self.assertEqual(self.row_states(fake, "w2:p2"), ["unread"])
        self.assertNotIn("gh_group", fake.state["w2:p2"], "only a space's first session carries the header")
        call = next(c for k, t, c in fake.calls if t == "w2:p2")
        self.assertEqual(sorted(k for k, v in call.items() if v is None),
                         sorted(set(self.s.pane_names()) - set(fake.state["w2:p2"])), "every other token, in one report")
        self.assertLessEqual(len(call), self.s.PER_REPORT)

    def test_the_spinner_turns_only_working_marks_and_isnt_remembered(self):
        fake = self.Fake()
        pub = self.s.Publisher(fake)
        pub.publish(self.model, now=1000.0)
        fake.calls.clear()
        self.assertEqual(pub.spin(3), 1, "the working session's row")
        self.assertEqual(fake.calls, [("pane", "w2:p1", {"gh_mark_working": self.s.SPIN[3]})])
        self.assertEqual(pub.sent["pane"]["w2:p1"]["gh_mark_working"], "●", "publish() still knows the state")
        later = json.loads(json.dumps(self.model))
        for sp in later["spaces"]:
            for x in sp["sessions"]:
                x["mark"] = "working"
        pub.publish(later, now=1001.0)
        fake.calls.clear()
        pub.spin(0)
        self.assertEqual(dict((t, c) for _, t, c in fake.calls)["w2:p2"], {"gh_mark_working": self.s.INDENT + self.s.SPIN[0]},
                         "an indented mark keeps its indent")
        dead = self.s.Publisher(self.s.Transport(live=False))
        self.assertEqual(dead.spin(1), 0, "no socket (Windows): no spinner")

    def test_a_tab_with_no_claude_session_gets_no_row_in_the_grooveboard(self):
        """herdr's agents panel has rows for agents only: the board's terminal rows (a named tab with no session)
        get no tokens, or herdr would refuse the report and hold the rows after it back."""
        report = json.loads(json.dumps(self.report))
        report["spaces"][0]["tabs"].append({"tab_id": "w2:t3", "label": "PDM-0038"})
        model = self.b.build_model(report)
        self.assertIn("PDM-0038", [r["name"] for r in model["spaces"][0]["rows"]], "the board lists it")
        self.assertEqual(self.s.tokens(model), self.s.tokens(self.b.build_model(self.report)))

    def board_of(self, spaces):
        """A model for spaces [(workspace_id, [pane, ...])], one tab a pane, in that order."""
        report = {"spaces": [{"workspace_id": w, "label": "space-" + w,
                              "tabs": [{"tab_id": p + "t"} for p in panes]} for w, panes in spaces],
                  "other_agents": [{"pane_id": p, "workspace_id": w, "workspace": "space-" + w, "tab_id": p + "t",
                                    "tab": "s-" + p, "state": "idle"} for w, panes in spaces for p in panes]}
        return self.b.build_model(report)

    def assert_no_crossing(self, fake, before, after):
        """Between any two reports: no two rows share a position, and no two rows are in an order that's neither
        the one before nor the one after."""
        for orders in fake.orders:
            vals = list(orders.values())
            self.assertEqual(len(vals), len(set(vals)), "two rows share a position: {}".format(sorted(orders.items())))
            for a in orders:
                for b in orders:
                    was = before.get(a) and before.get(b) and before[a] < before[b]
                    will = after.get(a) and after.get(b) and after[a] < after[b]
                    if was and will:
                        self.assertLess(orders[a], orders[b], "{} crossed {}".format(a, b))

    def orders_of(self, model):
        return {p: t["gh_order"] for p, t in self.s.tokens(model)[1].items()}

    def test_rows_never_cross_while_positions_change(self):
        """#176: one session opening or closing near the top moves every later row by one, and herdr sorts between
        two reports: the reports go in an order where no row passes another."""
        full = [("w1", ["a1", "a2"]), ("w2", ["b1", "b2", "b3"]), ("w3", ["c1", "c2", "c3", "c4"])]
        fewer = [("w1", ["a1"]), ("w2", ["b1", "b2", "b3"]), ("w3", ["c1", "c2", "c3", "c4"])]
        no_w2 = [("w1", ["a1", "a2"]), ("w3", ["c1", "c2", "c3", "c4"])]
        for first, then in ((full, fewer), (fewer, full), (full, no_w2), (no_w2, full)):
            fake = self.Fake()
            pub = self.s.Publisher(fake)
            a, b = self.board_of(first), self.board_of(then)
            pub.publish(a, now=1000.0)
            fake.orders.clear()
            pub.publish(b, now=1001.0)
            self.assert_no_crossing(fake, self.orders_of(a), self.orders_of(b))
            self.assertEqual({p: t.get("gh_order") for p, t in fake.state.items()}, self.orders_of(b))

    def test_a_failed_report_holds_the_later_moves(self):
        """#176: a row whose new position didn't go through keeps the rows after it from moving into it; the next
        publish finishes. A pane that's gone, whose report fails, holds nothing up."""
        full = self.board_of([("w1", ["a1", "a2"]), ("w2", ["b1", "b2", "b3"])])
        fewer = self.board_of([("w1", ["a1"]), ("w2", ["b1", "b2", "b3"])])
        fake = self.Fake()
        pub = self.s.Publisher(fake)
        pub.publish(full, now=1000.0)
        fake.orders.clear()
        fake.fail = {"b1"}
        pub.publish(fewer, now=1001.0)
        self.assert_no_crossing(fake, self.orders_of(full), self.orders_of(fewer))
        self.assertEqual(fake.state["b2"]["gh_order"], self.orders_of(full)["b2"], "held back")
        fake.fail = set()
        pub.publish(fewer, now=1002.0)
        self.assertEqual({p: t.get("gh_order") for p, t in fake.state.items()}, self.orders_of(fewer))
        fake = self.Fake()
        pub = self.s.Publisher(fake)
        pub.publish(full, now=1000.0)
        fake.fail = {"a2"}
        pub.publish(fewer, now=1001.0)
        moved = {p: t.get("gh_order") for p, t in fake.state.items() if p != "a2"}
        self.assertEqual(moved, self.orders_of(fewer), "the gone pane's failure didn't stop the others")

    def test_a_row_herdr_keeps_refusing_holds_the_others_back_only_twice(self):
        """A new session's row stayed empty in herdr, and every row after it kept its old place and state, because
        its report kept failing and each failure held the later moves back. Now it holds them back for two tries, and
        the refusal is logged once, with herdr's answer, and again when the others stop waiting."""
        full = self.board_of([("w1", ["a1", "a2"]), ("w2", ["b1", "b2", "b3"])])
        fewer = self.board_of([("w1", ["a1"]), ("w2", ["b1", "b2", "b3"])])
        fake, lines = self.Fake(), []
        pub = self.s.Publisher(fake, log=lines.append)
        pub.publish(full, now=1000.0)
        fake.fail = {"b1"}
        for i in range(self.s.HOLD_TRIES):
            pub.publish(fewer, now=1001.0 + i)
            self.assertEqual(fake.state["b2"]["gh_order"], self.orders_of(full)["b2"], "held back, try {}".format(i + 1))
        pub.publish(fewer, now=1010.0)
        later = {p: t.get("gh_order") for p, t in fake.state.items() if p in ("b2", "b3")}
        self.assertEqual(later, {p: self.orders_of(fewer)[p] for p in ("b2", "b3")}, "then they go ahead")
        pub.publish(fewer, now=1011.0)
        self.assertEqual(len(lines), 2, lines)
        self.assertIn("pane b1 refused: pane_not_found: pane b1 not found", lines[0])
        self.assertIn("3 times; the rows after it no longer wait", lines[1])
        self.assertEqual(pub.refused["b1"]["times"], self.s.HOLD_TRIES + 2)
        fake.fail = set()
        pub.publish(fewer, now=1012.0)
        self.assertEqual(pub.refused, {}, "a report that goes through clears it")
        self.assertEqual({p: t.get("gh_order") for p, t in fake.state.items()}, self.orders_of(fewer))
        gone, lines = self.Fake(), []
        pub = self.s.Publisher(gone, log=lines.append)
        pub.publish(full, now=1000.0)
        gone.fail = {"a2"}
        pub.publish(fewer, now=1001.0)
        self.assertEqual((lines, pub.refused), ([], {}), "a pane that's gone isn't a refusal")
        gone.fail = {"a1"}
        pub.publish(fewer, now=1002.0)
        pub.publish(self.board_of([("w2", ["b1", "b2", "b3"])]), now=1003.0)
        self.assertEqual(pub.refused, {}, "a refused session that closes leaves the list")

    def test_a_moved_session_herdr_refuses_doesnt_freeze_the_rest(self):
        """What was seen: a tab moved into another space (j8) and a new session opened there (j7). herdr held nothing
        for j7, and every row after it kept its old place, which is what a refused report for j8, moving up, leaves:
        j7 is never sent, and the rows moving down wait behind j8. After two tries they go ahead."""
        before = self.board_of([("wj", ["j6"]), ("wk", ["k3", "k5", "j8"]), ("wm", ["m1", "m2"])])
        after = self.board_of([("wj", ["j6", "j7", "j8"]), ("wk", ["k3", "k5"]), ("wm", ["m1", "m2"])])
        fake, lines = self.Fake(), []
        pub = self.s.Publisher(fake, log=lines.append)
        pub.publish(before, now=1000.0)
        fake.fail = {"j8"}
        pub.publish(after, now=1001.0)
        self.assertNotIn("j7", fake.state, "the new session waits behind the refused move, as seen")
        self.assertEqual(fake.state["k3"]["gh_order"], self.orders_of(before)["k3"], "and so do the rows after it")
        for i in range(self.s.HOLD_TRIES):
            pub.publish(after, now=1002.0 + i)
        want = self.orders_of(after)
        self.assertEqual({p: t.get("gh_order") for p, t in fake.state.items() if p != "j8"},
                         {p: o for p, o in want.items() if p != "j8"}, "then everyone but j8 is in place")
        self.assertIn("pane j8 refused", lines[0])

    def test_herdrs_refusal_reads_as_one_line(self):
        self.assertEqual(self.s.describe({"code": "pane_not_found", "message": "pane w1:p9 not found"}),
                         "pane_not_found: pane w1:p9 not found")
        self.assertEqual(self.s.describe("no answer"), "no answer")
        path = Path(tempfile.mkdtemp()) / "sidebar.log"
        for i in range(2 * self.s.LOG_LINES + 1):
            self.s.log("line {}".format(i), path=str(path))
        kept = path.read_text().splitlines()
        self.assertEqual(len(kept), self.s.LOG_LINES)
        self.assertTrue(kept[-1].endswith("line {}".format(2 * self.s.LOG_LINES)))

    def test_rows_pass_herdrs_own_check_when_herdr_is_here(self):
        rows = self.s.rows()
        self.assertIn('[ui.sidebar.spaces]\nrows = [["state_icon", "workspace"]]', rows, "herdr's own, a line a space")
        self.assertIn("[ui.sidebar.agents]", rows)
        self.assertIn('"$gh_group"', rows)
        self.assertIn('"$gh_title_asking"', rows)
        if shutil.which("herdr"):
            path = Path(tempfile.mkdtemp()) / "config.toml"
            path.write_text(rows)
            env = dict(os.environ, HERDR_CONFIG_PATH=str(path))
            env.pop("HERDR_SOCKET_PATH", None)
            p = subprocess.run(["herdr", "config", "check"], capture_output=True, text=True, env=env)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)


class Names(unittest.TestCase):
    """names.py: session names saved with /rename so they survive a herdr restart (#152), and the chat's reload (#154)."""

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        import names
        self.n = names
        self.home = Path(tempfile.mkdtemp())
        self.env = mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.home)})
        self.env.start()
        self.addCleanup(self.env.stop)

    def transcript(self, sid, *titles, cwd=None):
        d = self.home / "projects" / "-x"
        d.mkdir(parents=True, exist_ok=True)
        lines = [json.dumps(dict({"type": "user", "message": {"content": "hi"}}, **({"cwd": cwd} if cwd else {})),
                            separators=(",", ":"))]
        lines += [json.dumps({"type": "custom-title", "customTitle": t, "sessionId": sid}, separators=(",", ":"))
                  for t in titles]
        (d / (sid + ".jsonl")).write_text("\n".join(lines) + "\n")

    def test_a_session_is_named_after_its_tab(self):
        want = self.n.wanted([{"pane_id": "a", "tab": "coordinator", "group": "notes"},
                              {"pane_id": "b", "tab": "coordinator", "group": "coding"},
                              {"pane_id": "c", "tab": "outreach", "group": "hiring"},
                              {"pane_id": "d", "tab": "validator/tester", "group": "pers"},
                              {"pane_id": "e", "tab": "3", "group": "pers"},
                              {"pane_id": "f", "tab": "", "group": "pers"},
                              {"pane_id": "g", "tab": "grooveherdr", "group": "herd"}])
        self.assertEqual(want, {"a": "notes-coordinator", "b": "coding-coordinator", "c": "outreach",
                                "d": "validator-tester"},
                         "a shared label gets its groovespace; a number, nothing or the chat's name get no name")

    def test_only_unnamed_and_generated_names_are_replaced(self):
        self.transcript("s1")
        self.transcript("s2", "my-pick")
        self.transcript("s3", "notes", "Mapping the spaces")
        self.transcript("s4", "outreach")
        report = {"groovespaces": [{"name": "gs", "agents_detail": [
            {"pane_id": p, "tab": t} for p, t in (("w1:p1", "desk-one"), ("w1:p2", "research"), ("w1:p3", "coder"),
                                                  ("w1:p4", "outreach"), ("w1:p5", "chat"))]}]}
        agents = [{"pane_id": "w1:p{}".format(i), "agent": "claude", "agent_session": {"value": "s{}".format(i)}}
                  for i in range(1, 6)]
        self.assertEqual([(p, have, name) for p, _, have, name in self.n.plan(report, agents, chat_pane="w1:p5")],
                         [("w1:p1", "", "desk-one"), ("w1:p3", "Mapping the spaces", "coder")],
                         "no saved name, or a generated title: renamed; a plain name someone chose stays; the chat "
                         "is left to ensure_chat_name")
        cache = {}
        self.assertEqual(self.n.saved_name("s3", cache), "Mapping the spaces")
        self.assertEqual(self.n.saved_name("s3", cache), "Mapping the spaces", "from the cache")
        self.assertIsNone(self.n.saved_name("nope"))

    def test_rename_and_chat_reload_only_when_idle_and_nothing_typed(self):
        self.transcript("s1")
        state = Path(tempfile.mkdtemp()) / "names.json"
        report = {"groovespaces": [{"name": "gs", "agents_detail": [{"pane_id": "w1:p1", "tab": "desk-one"}]}]}
        idle = {"pane_id": "w1:p1", "agent": "claude", "agent_session": {"value": "s1"}, "interactive_ready": True,
                "agent_status": "idle"}
        chat = {"pane_id": "w9:p1", "agent": "claude", "agent_session": {"value": "c"}, "interactive_ready": True,
                "agent_status": "working"}
        sent = []
        with mock.patch.object(self.n, "state_path", lambda: str(state)), \
                mock.patch.object(self.n, "typed", lambda pane: ""), \
                mock.patch.object(self.n, "herdr_call", lambda *a, **kw: (sent.append(a[2:]) or True, {})):
            self.n.reload_chat_due()
            lines = self.n.apply(report, [dict(idle, agent_status="working"), chat], chat_pane="w9:p1")
            self.assertEqual((lines, sent), ([], []), "both busy: nothing sent")
            lines = self.n.apply(report, [idle, dict(chat, agent_status="idle")], chat_pane="w9:p1")
            self.assertEqual(sent, [("w1:p1", "/rename desk-one"), ("w9:p1", "/reload-plugins")])
            self.assertTrue(self.n.ready({"agent": "claude", "agent_status": "idle", "interactive_ready": None}),
                            "herdr has no readiness for an agent without a herdr name: idle is enough")
            self.assertFalse(self.n.ready({"agent": "claude", "agent_status": "idle", "interactive_ready": False}))
            self.assertEqual(len(lines), 2)
            sent.clear()
            self.n.apply(report, [idle, dict(chat, agent_status="idle")], chat_pane="w9:p1")
            self.assertNotIn(("w9:p1", "/reload-plugins"), sent, "the reload goes once")

    def run_apply(self, report, agents, state, ticks=1):
        sent, lines = [], []
        with mock.patch.object(self.n, "state_path", lambda: str(state)), \
                mock.patch.object(self.n, "typed", lambda pane: ""), \
                mock.patch.object(self.n, "herdr_call", lambda *a, **kw: (sent.append(a[2:]) or True, {})):
            for _ in range(ticks):
                lines += self.n.apply(report, agents)
        return sent, lines

    def test_a_transcript_from_another_folder_isnt_the_panes(self):
        """#169: herdr pairs a pane with the last session that started in it, and a `claude -p` run from the pane's
        shell is one: its transcript isn't the pane's session's, so nothing is renamed or told from it."""
        work, elsewhere = tempfile.mkdtemp(), tempfile.mkdtemp()
        os.makedirs(os.path.join(work, "tests"))
        self.transcript("child", cwd=elsewhere)
        self.transcript("own", cwd=os.path.join(work, "tests"))
        self.transcript("old")
        report = {"groovespaces": [{"name": "gs", "agents_detail": [
            {"pane_id": p, "tab": t} for p, t in (("w1:p1", "desk-one"), ("w1:p2", "desk-two"), ("w1:p3", "desk-three"))]}]}
        idle = {"agent": "claude", "interactive_ready": True, "agent_status": "idle", "cwd": work}
        agents = [dict(idle, pane_id="w1:p1", agent_session={"value": "child"}),
                  dict(idle, pane_id="w1:p2", agent_session={"value": "own"}, foreground_cwd=work),
                  dict(idle, pane_id="w1:p3", agent_session={"value": "old"}, cwd=None)]
        self.assertEqual([p for p, *_ in self.n.plan(report, agents)], ["w1:p2", "w1:p3"],
                         "a subfolder of the pane's folder is the pane's; a transcript with no folder, or a pane with "
                         "none, is trusted as before")
        self.assertEqual([(p, s) for p, s, _ in self.n.strangers(agents)], [("w1:p1", "child")])
        state = Path(tempfile.mkdtemp()) / "names.json"
        sent, lines = self.run_apply(report, agents, state, ticks=3)
        self.assertNotIn("w1:p1", [p for p, _ in sent])
        self.assertEqual(len([l for l in lines if "herdr pairs w1:p1 with session child" in l]), 1, "logged once")
        task = {"id": "GM-0001", "session": "child", "title": "x", "repo": "", "worktree": ""}
        with mock.patch.object(self.n, "open_tasks", lambda r: [({"name": "gs"}, dict(task))]):
            self.assertEqual(self.n.to_tell(report, agents, {}), [], "nor told it's a task's worker")
            self.assertEqual(len(self.n.to_tell(report, [dict(agents[0], cwd=elsewhere)], {})), 1,
                             "in its own folder it is")
        self.assertTrue(self.n.belongs({"cwd": "/a/b"}, ["/a"]), "a folder around the pane's counts too")
        self.assertFalse(self.n.belongs({"cwd": "/a/b"}, ["/a/bc"]))

    def test_a_rename_goes_once_per_session_and_name(self):
        """#169: a /rename that didn't take isn't sent again every tick: it's logged once. A new session in the pane,
        or a new name, gets one."""
        self.transcript("s1")
        report = {"groovespaces": [{"name": "gs", "agents_detail": [{"pane_id": "w1:p1", "tab": "desk-one"}]}]}
        agent = {"pane_id": "w1:p1", "agent": "claude", "agent_session": {"value": "s1"}, "interactive_ready": True,
                 "agent_status": "idle"}
        state = Path(tempfile.mkdtemp()) / "names.json"
        sent, lines = self.run_apply(report, [agent], state, ticks=4)
        self.assertEqual(sent, [("w1:p1", "/rename desk-one")], "once, not every tick")
        self.assertEqual(len([l for l in lines if "not sent again" in l]), 1)
        self.transcript("s2")
        sent, _ = self.run_apply(report, [dict(agent, agent_session={"value": "s2"})], state)
        self.assertEqual(sent, [("w1:p1", "/rename desk-one")], "another session in the pane gets one")
        path = self.home / "projects" / "-x" / "s2.jsonl"
        before = path.stat().st_mtime
        self.transcript("s2", "desk-one")
        os.utime(path, (before, before))  # a quick rewrite can keep the file's time: its size tells
        self.run_apply(report, [dict(agent, agent_session={"value": "s2"})], state)
        self.assertEqual(json.loads(state.read_text())["renames"], {}, "it took: forgotten")

    def test_an_adopted_worker_is_told_its_task_hub_and_coordinator_once(self):
        """#159: a session adopted as a task's worker (GM-0004 in a code repo) gets one message naming its coordinator;
        a session briefed by /groove:session-start gets none."""
        hub = Path(tempfile.mkdtemp())
        (hub / ".groove" / "tasks" / "tasks").mkdir(parents=True)
        (hub / ".groove" / "index.md").write_text("---\ngroove-version: 3.0.0\nroles:\n  coordinator: gs-lead\n---\n")
        for tid, sid in (("GM-0004", "s1"), ("GM-0005", "s2"), ("GM-0006", ""), ("GM-0007", "s9")):
            (hub / ".groove" / "tasks" / "tasks" / "{} - x.md".format(tid.lower())).write_text(
                "---\nid: {}\ntitle: Launch\nstatus: {}\nrepo: /code/monorepo\nworktree: ''\nsession: {}\n---\n"
                .format(tid, "Done" if tid == "GM-0007" else "In Progress", sid))
        self.transcript("s1", "gm-0004")
        self.transcript("s2", "gm-0005")
        d = self.home / "projects" / "-x"
        with open(d / "s2.jsonl", "a") as f:
            f.write(json.dumps({"type": "user", "message": {"content": "Read {}/.groove/handoffs/GM-0005.brief.md and do "
                                "the task it describes.".format(hub)}}) + "\n")
        self.transcript("s3", "gm-0006")
        self.transcript("s9", "gm-0007")
        report = {"groovespaces": [{"name": "groovespace-monorepo", "path": str(hub), "agents_detail": []}],
                  "other_agents": [{"pane_id": "w2:p{}".format(i), "tab": "GM-000{}".format(i), "workspace": "monorepo"}
                                   for i in (4, 5, 6, 7)]}
        agents = [{"pane_id": "w2:p{}".format(i), "agent": "claude", "agent_session": {"value": s},
                   "interactive_ready": True, "agent_status": "idle"} for i, s in ((4, "s1"), (5, "s2"), (6, "s3"), (7, "s9"))]
        state = Path(tempfile.mkdtemp()) / "names.json"
        sent = []
        with mock.patch.object(self.n, "state_path", lambda: str(state)), \
                mock.patch.object(self.n, "typed", lambda pane: ""), \
                mock.patch.object(self.n, "herdr_call", lambda *a, **kw: (sent.append(a[2:]) or True, {})):
            lines = self.n.apply(report, agents)
            told = [(p, m) for p, m in sent if m.startswith("grooveherdr:")]
            self.assertEqual([p for p, _ in told], ["w2:p4", "w2:p6"],
                             "by session, and by tab label when the task has no session yet; not the briefed one, "
                             "not a Done task's")
            msg = told[0][1]
            for part in ("task GM-0004", str(hub), "coordinator is the session `gs-lead`", "SendMessage", "`.groove/`"):
                self.assertIn(part, msg)
            self.assertTrue(any("told the session in w2:p4 it works on GM-0004" in l for l in lines), lines)
            sent.clear()
            self.n.apply(report, agents)
            self.assertEqual([m for _, m in sent if m.startswith("grooveherdr:")], [], "once per session")
        (hub / ".groove" / "index.md").write_text("---\ngroove-version: 3.0.0\n---\n")
        self.assertIn("names no coordinator", self.n.worker_message(report["groovespaces"][0],
                                                                    {"id": "GM-0004", "title": "x", "repo": "", "worktree": ""}))

    def test_roles_are_suggested_where_none_are_set(self):
        import roles
        with mock.patch.object(roles, "kept_alive", lambda: {"outreach"}), \
                mock.patch.object(roles, "roles_of", lambda path: {"coordinator": [], "loops": [], "desks": []}):
            rows = roles.suggest({"groovespaces": [
                {"name": "hiring", "path": "/h", "agents_detail": [
                    {"name": "", "tab": "coordinator", "workspace": "hiring"},
                    {"name": "looper", "tab": "outreach", "workspace": "hiring"}]},
                {"name": "herd", "path": "/x", "agents_detail": [{"name": "grooveherdr", "tab": "grooveherdr"},
                                                                  {"name": "", "tab": "notes"}]},
                {"name": "busy", "path": "/b", "agents_detail": [{"name": "a", "tab": "a"}, {"name": "b", "tab": "b"}]},
                {"name": "quiet", "path": "/q", "agents_detail": []}]})
        self.assertEqual([(r["groovespace"], r["commands"]) for r in rows], [
            ("hiring", ["roles.py set hiring coordinator hiring/coordinator", "roles.py add hiring loop looper"]),
            ("herd", ["roles.py set herd coordinator grooveherdr"]),
            ("busy", [])], "never a bare `coordinator`; a groovespace with no sessions gets nothing")
        self.assertIn("ask which of a, b", rows[2]["note"])


class Setup(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp())
        stub = py_stub(self.t / "bin" / "herdr", 'print("config: ok")')
        self.cfg = self.t / "plugin-config"
        self.env = dict(os.environ, PATH=bin_path(stub.parent),
                        HERDR_PLUGIN_CONFIG_DIR=str(self.cfg))

    def setup(self, *args):
        p = subprocess.run([sys.executable, str(SCRIPTS / "setup.py")] + list(args), capture_output=True, text=True,
                           env=self.env)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout

    def test_sidebar_on_and_off(self):
        """grooveherdr's look in herdr's Agents panel: its rows go in grooveherdr's block, on unless turned off. A
        user on herdr's default sidebar saw each name three times and never knew the grooveboard was there."""
        cfg = self.t / "config.toml"
        cfg.write_text('onboarding = false\n')
        self.setup("install", "--config", str(cfg))
        text = cfg.read_text()
        self.assertIn("[ui.sidebar.agents]", text, "on by default (0.34.0)")
        self.assertLess(text.index("[ui.sidebar.agents]"), text.index("# <<< grooveherdr"), "inside grooveherdr's block")
        self.setup("sidebar", "off", "--config", str(cfg))
        self.assertNotIn("[ui.sidebar.agents]", cfg.read_text())
        self.assertFalse(json.loads((self.cfg / "watch.json").read_text())["sidebar"])
        self.setup("install", "--config", str(cfg))
        self.assertNotIn("[ui.sidebar.agents]", cfg.read_text(), "turned off stays off through a later install")
        out = self.setup("sidebar", "on", "--config", str(cfg))
        self.assertIn("turned grooveherdr's sidebar on in", out)
        self.assertIn("[ui.sidebar.agents]", cfg.read_text())
        self.assertTrue(json.loads((self.cfg / "watch.json").read_text())["sidebar"])

    def test_the_board_publishes_the_grooveboard_unless_it_was_turned_off(self):
        sys.path.insert(0, str(SCRIPTS))
        import sidebar
        with mock.patch.dict(os.environ, {"HERDR_PLUGIN_CONFIG_DIR": str(self.cfg)}):
            self.assertTrue(sidebar.enabled(), "no setting: on")
            self.cfg.mkdir(parents=True, exist_ok=True)
            (self.cfg / "watch.json").write_text(json.dumps({"sidebar": False}))
            self.assertFalse(sidebar.enabled())

    def test_sidebar_refused_next_to_another_plugins_rows(self):
        cfg = self.t / "config.toml"
        cfg.write_text('onboarding = false\n\n# >>> HERDR-SCOPE-BEGIN sidebar\n[ui.sidebar.spaces]\nrows = []\n')
        out = self.setup("install", "--config", str(cfg))
        self.assertIn("the grooveboard left out", out, "install goes ahead without it, and says so")
        self.assertEqual(cfg.read_text().count("[ui.sidebar.spaces]"), 1, "only the other plugin's rows")
        before = cfg.read_text()
        p = subprocess.run([sys.executable, str(SCRIPTS / "setup.py"), "sidebar", "on", "--config", str(cfg)],
                           capture_output=True, text=True, env=self.env)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("herdr-scope", p.stderr)
        self.assertEqual(cfg.read_text(), before, "nothing written")

    def test_sidebar_on_replace_puts_the_grooveboard_in_another_plugins_place(self):
        cfg = self.t / "config.toml"
        other = ('onboarding = false\n\n# >>> HERDR-SCOPE-BEGIN sidebar\n[ui.sidebar.agents]\nrows = [\n'
                 '  ["state_icon", "workspace"],\n  ["agent"],\n]\n\n[[ui.sidebar.agents.rules]]\nequals = "x"\n'
                 'hide = true\n# <<< HERDR-SCOPE-END sidebar\n\n[ui.toast]\ndelivery = "system"\n')
        cfg.write_text(other)
        self.assertIn("sidebar on --replace", self.setup("install", "--config", str(cfg)))
        before = cfg.read_text()
        out = self.setup("sidebar", "on", "--replace", "--config", str(cfg))
        self.assertIn("took the other plugin's sidebar rows out", out)
        text = cfg.read_text()
        self.assertEqual(text.count("[ui.sidebar.agents]"), 1)
        self.assertIn('"$gh_title_working"', text, "the grooveboard's rows")
        self.assertNotIn("equals = \"x\"", text)
        self.assertNotIn('["agent"]', text)
        self.assertIn('[ui.toast]\ndelivery = "system"', text, "the next table stays")
        self.assertIn("onboarding = false", text)
        self.assertIn("# >>> HERDR-SCOPE-BEGIN sidebar", text)
        self.assertIn("# <<< HERDR-SCOPE-END sidebar", text, "the other plugin's markers stay together")
        self.assertEqual((self.t / "config.toml.bak-grooveherdr-sidebar").read_text(), before, "the old file is kept")
        sys.path.insert(0, str(SCRIPTS))
        import setup
        own = '[ui.sidebar]\nwidth = 30\n\n[ui.sidebar.spaces]\nrows = []\n'
        self.assertEqual(setup.without_other_sidebar(own), '[ui.sidebar]\nwidth = 30\n\n',
                         "a plain [ui.sidebar] table is the user's own settings: it stays")

    def test_install_is_idempotent_and_remove_restores_the_file(self):
        cfg = self.t / "config.toml"
        original = 'onboarding = false\n\n[ui.toast]\ndelivery = "system"\n'
        cfg.write_text(original)
        self.setup("install", "--config", str(cfg))
        text = cfg.read_text()
        self.assertIn('command = "grooveherdr.open{}"'.format("-windows" if os.name == "nt" else ""), text)
        self.assertIn('agent_panel_sort = "priority"', text)
        if os.name == "nt":  # run with cmd.exe /d /c: this Python and run.py, quoted as TOML has it (WindowsRunner)
            self.assertIn("command = {}".format(json.dumps(subprocess.list2cmdline(run_argv(self.cfg / RUN) + [
                "groovespaces.py", "--line"]))), text)
        else:
            self.assertIn('command = "{}/run groovespaces.py --line"'.format(self.cfg), text,
                          "the tab-bar entry calls the runner in the plugin's config folder")
        self.assertTrue(os.access(str(self.cfg / RUN), os.X_OK))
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

    def test_install_sets_the_home_and_reloads_herdr(self):
        cfg = self.t / "config.toml"
        home = self.t / "hub"
        (home / ".groove").mkdir(parents=True)
        (home / ".groove" / "index.md").write_text("---\n---\n")
        p = subprocess.run([sys.executable, str(SCRIPTS / "setup.py"), "install", "--config", str(cfg)],
                           capture_output=True, text=True, env=self.env, cwd=str(home))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("home: {}".format(os.path.realpath(str(home))), p.stdout, "a groovespace's own folder")
        self.assertIn("herdr reloaded", p.stdout)
        saved = json.loads((self.cfg / "space.json").read_text())
        self.assertEqual(saved["home"], os.path.realpath(str(home)))
        other = self.t / "other"
        other.mkdir()
        self.assertIn("home: {}".format(os.path.realpath(str(other))),
                      self.setup("install", "--config", str(cfg), "--home", str(other)))
        self.assertIn("(kept)", self.setup("install", "--config", str(cfg)), "a home already set is kept")

    def test_an_inline_tab_bar_array_becomes_tables(self):
        cfg = self.t / "config.toml"
        original = ('[ui]\naccent = "blue"\ntab_bar_right = [{ type = "zoom" }, '
                    '{ type = "command", command = "echo a, b", interval_seconds = 5 }]\n'
                    'window_title = "{hostname}"\n\n[ui.toast]\ndelivery = "herdr"\n')
        cfg.write_text(original)
        out = self.setup("install", "--config", str(cfg))
        self.assertIn("rewrote tab_bar_right", out)
        self.assertEqual((self.t / "config.toml.bak-grooveherdr").read_text(), original)
        text = cfg.read_text()
        self.assertNotRegex(text, r"(?m)^tab_bar_right")
        self.assertIn('window_title = "{hostname}"', text, "the rest of [ui] stays")
        self.assertEqual(text.count("\n[[ui.tab_bar_right]]"), 3)
        self.assertLess(text.index('type = "zoom"'), text.index('command = "echo a, b"'))
        self.assertLess(text.index('command = "echo a, b"'), text.index("groovespaces.py --line"),
                        "the user's entries keep their order, grooveherdr's comes last")
        try:
            import tomllib
        except ImportError:  # Python < 3.11
            tomllib = None
        if tomllib:
            bar = tomllib.loads(text)["ui"]["tab_bar_right"]
            self.assertEqual([e["type"] for e in bar], ["zoom", "command", "command"])
            self.assertEqual(bar[1]["interval_seconds"], 5)
        self.assertIn("already set up", self.setup("install", "--config", str(cfg)))
        self.setup("remove", "--config", str(cfg))
        self.assertEqual(cfg.read_text().count("\n[[ui.tab_bar_right]]"), 2, "remove keeps the user's own entries")


class CoordinatorArgs(unittest.TestCase):
    """The grooveherdr chat runs with groove's worklog gate off: it coordinates, it doesn't do tracked work."""

    def test_gate_off_unless_the_user_passes_settings(self):
        sys.path.insert(0, str(SCRIPTS))
        import space
        args = space.coordinator_args(["--model", "sonnet"])
        self.assertEqual(args[:1], ["--settings"])
        self.assertEqual(json.loads(args[1]), {"env": {"GROOVE_WORKLOG_GATE": "off", "GROOVEHERDR_COORDINATOR": "1"}})
        self.assertEqual(args[2:], ["--model", "sonnet"])
        self.assertEqual(space.coordinator_args(["--settings", "mine.json"]), ["--settings", "mine.json"])


class CoordinatorHome(unittest.TestCase):
    """Only the grooveherdr writes in its home: other sessions there are told so, and flagged."""

    def setUp(self):
        self.t = Path(tempfile.mkdtemp())
        self.cfg = self.t / "plugin-config"
        self.cfg.mkdir()
        self.home = self.t / "hub"
        (self.home / ".groove").mkdir(parents=True)
        (self.home / ".groove" / "index.md").write_text("---\ngroove-version: 2.3.0\n---\n")
        (self.cfg / "space.json").write_text(json.dumps({"home": str(self.home)}))
        self.env = dict(os.environ, HERDR_PLUGIN_CONFIG_DIR=str(self.cfg))
        self.env.pop("GROOVEHERDR_COORDINATOR", None)

    def guard(self, project, **extra):
        p = subprocess.run([sys.executable, str(SCRIPTS.parent / "hooks" / "home-guard.py")], input="{}",
                           capture_output=True, text=True, env=dict(self.env, CLAUDE_PROJECT_DIR=str(project), **extra))
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout

    def test_other_sessions_in_the_home_are_told(self):
        out = json.loads(self.guard(self.home))["hookSpecificOutput"]["additionalContext"]
        self.assertIn("only the grooveherdr session writes here", out)
        self.assertEqual(self.guard(self.home, GROOVEHERDR_COORDINATOR="1"), "", "the grooveherdr itself")
        self.assertIn("/grooveherdr:new", out, "it names the way out")
        elsewhere = self.t / "other"
        elsewhere.mkdir()
        self.assertEqual(self.guard(elsewhere), "", "silent outside the home")
        beside = self.t / "hub-notes"
        beside.mkdir()
        self.assertEqual(self.guard(beside), "", "a folder whose name only starts like the home's")

    def test_a_session_in_a_folder_inside_the_home_is_told_too(self):
        """#171: a session ran in a folder of notes inside the home, and nothing told it."""
        inside = self.home / ".groove" / "memory" / "imports"
        inside.mkdir(parents=True)
        out = json.loads(self.guard(inside))["hookSpecificOutput"]["additionalContext"]
        self.assertIn("is inside the grooveherdr's home", out)
        self.assertIn("/grooveherdr:new", out)
        own = self.home / "projects" / "app"
        (own / ".groove").mkdir(parents=True)
        (own / ".groove" / "index.md").write_text("---\ngroove-version: 4.0.0\n---\n")
        subprocess.run(["git", "init", "-q", str(own)], check=True)
        self.assertEqual(self.guard(own), "", "a groovespace of its own inside the home isn't the home")

    def test_a_resumed_coordinator_is_known_by_its_pane(self):
        bin_ = self.t / "bin"
        bin_.mkdir()
        make_stub((bin_ / "herdr"), ENSURE_HERDR.format(python=sys.executable))
        (bin_ / "state.json").write_text(json.dumps({"agents": ["idle"]}))
        path = bin_path(bin_)
        self.assertEqual(self.guard(self.home, HERDR_PANE_ID="w1:p1", PATH=path), "",
                         "the grooveherdr space's chat pane, resumed without its env")
        self.assertIn("only the grooveherdr session writes here", self.guard(self.home, HERDR_PANE_ID="w2:p1", PATH=path))

    def test_the_home_runs_without_the_worklog_gate(self):
        sys.path.insert(0, str(SCRIPTS))
        import space
        settings = self.home / ".claude" / "settings.local.json"
        self.assertIn("worklog gate off", space.ensure_home_settings(str(self.home)))
        self.assertEqual(json.loads(settings.read_text())["env"], {"GROOVE_WORKLOG_GATE": "off"})
        self.assertEqual(space.ensure_home_settings(str(self.home)), "", "already set")
        settings.write_text(json.dumps({"model": "opus", "env": {"X": "1"}}))
        space.ensure_home_settings(str(self.home))
        self.assertEqual(json.loads(settings.read_text()), {"model": "opus", "env": {"X": "1", "GROOVE_WORKLOG_GATE": "off"}})
        settings.write_text("{ nope")
        self.assertIn("isn't valid JSON", space.ensure_home_settings(str(self.home)))
        self.assertEqual(settings.read_text(), "{ nope")

    def test_agents_in_the_home_are_flagged(self):
        sys.path.insert(0, str(SCRIPTS))
        import groovespaces
        panes = [{"pane_id": "w1:p1", "cwd": str(self.home), "agent": "claude", "agent_name": "grooveherdr"},
                 {"pane_id": "w1:p2", "cwd": str(self.home), "agent": "claude", "agent_name": "coder"}]
        home = os.path.realpath(str(self.home))
        g = groovespaces.status(home, str(self.t), panes, {}, home)
        self.assertTrue(g["home"])
        self.assertEqual(g["others_in_home"], ["coder"], "the grooveherdr itself isn't flagged")
        self.assertEqual(g["others_in_home_panes"], {"w1:p2": "coder"})
        self.assertEqual(groovespaces.status(home, str(self.t), panes, {}, "")["others_in_home"], [])

    def test_the_grooveherdr_chat_is_known_without_its_agent_name(self):
        """#133: herdr reported the chat pane with no agent name, so it was flagged as another session in the home,
        under its terminal title."""
        sys.path.insert(0, str(SCRIPTS))
        import groovespaces
        home = os.path.realpath(str(self.home))
        chat = {"pane_id": "w4:p1", "cwd": home, "agent": "claude", "agent_name": None, "label": "chat",
                "workspace_id": "w4", "terminal_title_stripped": "Herdr left sidebar collapse"}
        elsewhere = dict(chat, pane_id="w5:p1", workspace_id="w5", terminal_title_stripped="another chat")
        g = groovespaces.status(home, str(self.t), [chat, elsewhere], {"w4": "grooveherdr", "w5": "Area one"}, home)
        self.assertEqual(g["others_in_home_panes"], {"w5:p1": "another chat"},
                         "the chat pane of the grooveherdr space is the grooveherdr; a `chat` pane elsewhere isn't")
        self.assertTrue(groovespaces.is_coordinator_pane(chat, {"w4": "Grooveherdr"}), "the space label, any case")

    def test_the_watch_reports_a_new_agent_in_the_home(self):
        sys.path.insert(0, str(SCRIPTS))
        import watch
        events = watch.diff({"agents": {}, "behind": {}, "in_home": []},
                            {"agents": {}, "behind": {}, "in_home": ["w1:p2"], "in_home_names": {"w1:p2": "coder"}})
        self.assertEqual(events, [{"kind": "in-home", "agent": "coder", "pane": "w1:p2"}])
        self.assertIn("only the grooveherdr writes there", watch.describe(events[0]))
        self.assertIn("in-home", watch.NOTIFY)

    def test_the_chat_gets_its_agent_name_back(self):
        """#133: herdr had lost the chat's agent name; the watch gives it back, and only there."""
        sys.path.insert(0, str(SCRIPTS))
        import watch
        calls, agents = [], {"w4:p1": {"name": None}}
        saved = watch.herdr

        def herdr(*args):
            calls.append(args)
            if args[:2] == ("agent", "get"):
                return 0, {"result": {"agent": agents.get(args[2])}}
            return 0, {"result": {}}
        watch.herdr = herdr
        try:
            self.assertIn("unnamed: renamed it grooveherdr again", watch.ensure_chat_name("w4:p1"))
            self.assertIn(("agent", "rename", "w4:p1", "grooveherdr"), calls)
            agents["w4:p1"] = {"name": "grooveherdr"}
            calls.clear()
            self.assertEqual(watch.ensure_chat_name("w4:p1"), "", "already right: nothing renamed")
            self.assertEqual([c[:2] for c in calls], [("agent", "get")])
            self.assertEqual(watch.ensure_chat_name("w5:p9"), "", "no agent there: nothing")
        finally:
            watch.herdr = saved

    def test_a_session_in_the_home_is_reported_once_whatever_its_title(self):
        """#133: the in-home list was keyed by a title that changes with every tool call, so it fired on most ticks."""
        sys.path.insert(0, str(SCRIPTS))
        import watch
        snap = lambda names: {"agents": {}, "behind": {}, "in_home": sorted(names), "in_home_names": names}  # noqa: E731
        before = snap({"w1:p2": "Herdr left sidebar collapse"})
        self.assertEqual(watch.diff(before, snap({"w1:p2": "powershell.exe"})), [], "same pane, new title")
        self.assertEqual([e["pane"] for e in watch.diff(before, snap({"w1:p2": "x", "w1:p3": "coder"}))], ["w1:p3"])
        legacy = {"agents": {}, "behind": {}, "in_home": ["Herdr left sidebar collapse"]}
        self.assertEqual(watch.diff(legacy, before), [], "a snapshot from before #133 is a baseline")
        report = {"groovespaces": [{"name": "hub", "others_in_home_panes": {"w1:p2": "coder"}, "agents_detail": []}]}
        new = watch.snapshot(report, {"follow": []})
        self.assertEqual((new["in_home"], new["in_home_names"]), (["w1:p2"], {"w1:p2": "coder"}))


ARRANGE_HERDR = """#!{python}
# A stand-in herdr for arrange.py (#37): a small world of spaces, tabs, panes and agents in world.json, changed by
# pane move, tab create, tab close and agent start the way herdr 0.9.5 does (a moved pane gets a new id; an empty tab
# closes, and so does an empty space). Every call is logged to calls.log.
import json, os, sys
here = os.path.dirname(os.path.abspath(__file__))
path = os.path.join(here, "world.json")
w = json.load(open(path))
args = sys.argv[1:]
open(os.path.join(here, "calls.log"), "a").write(json.dumps(args) + "\\n")
def out(result):
    print(json.dumps({{"result": result}}))
def save():
    json.dump(w, open(path, "w"))
def opt(name, default=None):
    return args[args.index(name) + 1] if name in args else default
def new_id(prefix, items, key):
    n = max([int(x[key].rsplit(prefix, 1)[1]) for x in items if x[key].startswith(w0 + prefix)] + [0]) + 1
    return "{{}}{{}}{{}}".format(w0, prefix, n)
def tidy():
    for t in list(w["tabs"]):
        if not any(p["tab_id"] == t["tab_id"] for p in w["panes"]):
            w["tabs"].remove(t)
    for s in list(w["workspaces"]):
        if not any(t["workspace_id"] == s["workspace_id"] for t in w["tabs"]):
            w["workspaces"].remove(s)
def tabs():
    return [dict(t, pane_count=sum(p["tab_id"] == t["tab_id"] for p in w["panes"])) for t in w["tabs"]]
w0 = ""
if args[:2] == ["workspace", "list"]:
    out({{"workspaces": w["workspaces"]}})
elif args[:2] == ["tab", "list"]:
    out({{"tabs": tabs()}})
elif args[:2] == ["pane", "list"]:
    ws = opt("--workspace")
    out({{"panes": [p for p in w["panes"] if not ws or p["workspace_id"] == ws]}})
elif args[:2] == ["agent", "list"]:
    out({{"agents": w["agents"]}})
elif args[:2] == ["agent", "get"]:
    out({{"agent": next((a for a in w["agents"] if args[2] in (a["pane_id"], a.get("name"))), None)}})
elif args[:2] == ["tab", "create"]:
    ws = opt("--workspace"); w0 = ws + ":"
    tab = {{"tab_id": new_id("t", w["tabs"], "tab_id"), "workspace_id": ws, "label": opt("--label", "")}}
    pane = {{"pane_id": new_id("p", w["panes"], "pane_id"), "workspace_id": ws, "tab_id": tab["tab_id"],
            "terminal_id": "term" + str(len(w["panes"]) + 10), "cwd": opt("--cwd")}}
    w["tabs"].append(tab); w["panes"].append(pane); save()
    out({{"tab": tab, "root_pane": pane}})
elif args[:2] == ["pane", "move"]:
    pane = next(p for p in w["panes"] if p["pane_id"] == args[2])
    old = dict(pane)
    if "--new-tab" in args:
        ws = opt("--workspace"); w0 = ws + ":"
        tab = {{"tab_id": new_id("t", w["tabs"], "tab_id"), "workspace_id": ws, "label": opt("--label", "")}}
        w["tabs"].append(tab)
    else:
        tab = next(t for t in w["tabs"] if t["tab_id"] == opt("--tab")); ws = tab["workspace_id"]; w0 = ws + ":"
    pane.update(pane_id=new_id("p", w["panes"], "pane_id"), workspace_id=ws, tab_id=tab["tab_id"])
    for a in w["agents"]:
        if a["pane_id"] == old["pane_id"]:
            a.update(pane_id=pane["pane_id"], workspace_id=ws, tab_id=tab["tab_id"])
    tidy(); save()
    out({{"move_result": {{"changed": True, "pane": pane, "previous_pane_id": old["pane_id"]}}}})
elif args[:2] == ["tab", "close"]:
    w["panes"] = [p for p in w["panes"] if p["tab_id"] != args[2]]; tidy(); save(); out({{}})
elif args[:2] == ["agent", "start"]:
    pane = next(p for p in w["panes"] if p["pane_id"] == opt("--pane"))
    w["agents"].append({{"pane_id": pane["pane_id"], "name": args[2], "workspace_id": pane["workspace_id"],
                       "tab_id": pane["tab_id"], "agent_status": "idle"}}); save(); out({{}})
else:
    out({{}})
"""


class Arrange(unittest.TestCase):
    """arrange.py (#37): move a session to another space, close a finished one, and undo, on request."""

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        import arrange
        self.a = arrange
        self.t = Path(tempfile.mkdtemp())
        (self.t / "bin").mkdir()
        make_stub(self.t / "bin" / "herdr", ARRANGE_HERDR.format(python=sys.executable))
        world = {"workspaces": [{"workspace_id": "w1", "label": "notes"}, {"workspace_id": "w2", "label": "planning"},
                                {"workspace_id": "w9", "label": "grooveherdr"}],
                 "tabs": [{"tab_id": "w1:t1", "workspace_id": "w1", "label": "notes"},
                          {"tab_id": "w1:t2", "workspace_id": "w1", "label": "week-prep"},
                          {"tab_id": "w2:t1", "workspace_id": "w2", "label": "goals"},
                          {"tab_id": "w9:t1", "workspace_id": "w9", "label": "1"}],
                 "panes": [{"pane_id": "w1:p1", "workspace_id": "w1", "tab_id": "w1:t1", "terminal_id": "term1"},
                           {"pane_id": "w1:p2", "workspace_id": "w1", "tab_id": "w1:t2", "terminal_id": "term2"},
                           {"pane_id": "w2:p1", "workspace_id": "w2", "tab_id": "w2:t1", "terminal_id": "term3"},
                           {"pane_id": "w9:p1", "workspace_id": "w9", "tab_id": "w9:t1", "terminal_id": "term4"}],
                 "agents": [{"pane_id": "w1:p1", "name": "notes", "workspace_id": "w1", "tab_id": "w1:t1"},
                            {"pane_id": "w1:p2", "name": "", "workspace_id": "w1", "tab_id": "w1:t2"},
                            {"pane_id": "w2:p1", "name": "", "workspace_id": "w2", "tab_id": "w2:t1"},
                            {"pane_id": "w9:p1", "name": "grooveherdr", "workspace_id": "w9", "tab_id": "w9:t1"}]}
        (self.t / "bin" / "world.json").write_text(json.dumps(world))
        self.saved = {k: os.environ.get(k) for k in ("PATH", "HERDR_PLUGIN_STATE_DIR", "HERDR_PLUGIN_CONFIG_DIR",
                                                    "HERDR_WORKSPACE_ID", "HERDR_PANE_ID")}
        os.environ.update(PATH=bin_path(self.t / "bin"),
                          HERDR_PLUGIN_STATE_DIR=str(self.t / "state"), HERDR_PLUGIN_CONFIG_DIR=str(self.t / "cfg"))
        for k in ("HERDR_WORKSPACE_ID", "HERDR_PANE_ID"):  # this test may run inside herdr: not its spaces
            os.environ.pop(k, None)

    def tearDown(self):
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def world(self):
        return json.loads((self.t / "bin" / "world.json").read_text())

    def where(self, terminal):
        w = self.world()
        p = next(p for p in w["panes"] if p["terminal_id"] == terminal)
        tab = next(t for t in w["tabs"] if t["tab_id"] == p["tab_id"])
        return next(s["label"] for s in w["workspaces"] if s["workspace_id"] == p["workspace_id"]), tab["label"]

    def test_move_and_undo(self):
        change, text = self.a.move("week-prep", "Planning", "b1")
        self.assertEqual(text, "move week-prep from notes to planning")
        self.assertEqual(self.where("term2"), ("planning", "week-prep"), "its own tab, under its label")
        self.assertNotEqual(change["pane"], "w1:p2", "herdr gave it a new id; undo finds it by its terminal")
        self.a.save_log([change])
        self.assertEqual(self.a.undo_move(change), "moved week-prep back to notes")
        self.assertEqual(self.where("term2"), ("notes", "week-prep"))

    def test_a_space_it_leaves_empty_is_kept_and_undo_tidies_it(self):
        change, _ = self.a.move("goals", "notes", "b1")
        self.assertTrue(change["placeholder_tab"], "planning would have closed with its last pane")
        self.assertIn("planning", [s["label"] for s in self.world()["workspaces"]])
        self.a.undo_move(change)
        self.assertEqual(self.where("term3"), ("planning", "goals"))
        self.assertEqual(len([t for t in self.world()["tabs"] if t["workspace_id"] == "w2"]), 1, "the shell tab went")

    def test_refusals(self):
        for target, to, why in (("grooveherdr", "notes", "grooveherdr's own"), ("week-prep", "grooveherdr", "own space"),
                                ("week-prep", "nowhere", "no space called nowhere"), ("nobody", "notes", "no session")):
            with self.subTest(target=target, to=to):
                with self.assertRaises(self.a.Refused) as e:
                    self.a.move(target, to, "b1")
                self.assertIn(why, str(e.exception))
        self.assertEqual(self.a.move("week-prep", "notes", "b1"), (None, "week-prep is already in notes"))

    def test_apply_a_gather_then_undo_it_whole(self):
        saved = self.a.suggested
        self.a.suggested = lambda: [{"kind": "gather", "change": "gather", "reason": "spread", "to": "planning",
                                     "sessions": ["notes/week-prep", "notes/notes"]}]
        argv = sys.argv
        try:
            sys.argv = ["arrange.py", "apply", "1"]
            self.a.main()
            self.assertEqual([self.where(t)[0] for t in ("term1", "term2")], ["planning", "planning"])
            self.assertEqual(len(self.a.load_log()), 2, "both moves, one request")
            sys.argv = ["arrange.py", "undo"]
            self.a.main()
            self.assertEqual([self.where(t)[0] for t in ("term1", "term2")], ["notes", "notes"], "undo took back both")
            self.assertEqual(self.a.load_log(), [])
        finally:
            sys.argv, self.a.suggested = argv, saved

    def test_close_asks_refuses_busy_sessions_and_undo_resumes(self):
        import board
        saved = (self.a.board_session, board.session_plan, board.close_session)
        plans = {"idle": {"lines": ["Close week-prep in notes?", "Its Claude session is kept"], "word": None, "id": "abc-1"},
                 "working": {"lines": ["Close week-prep in notes?", "It's working right now."], "word": "close", "id": "abc-1"}}
        state = {"mark": "idle"}
        closed = []
        self.a.board_session = lambda agent: {"pane_id": agent["pane_id"], "space": "notes", "workspace_id": "w1",
                                              "cwd": "/repo", "agent_name": "", "mark": state["mark"]}
        board.session_plan = lambda s, protected: plans[s["mark"]]
        board.close_session = lambda s, sid: closed.append(sid) or "closed week-prep"
        try:
            change, text = self.a.close("week-prep", "b1")
            self.assertIsNone(change, "not without the user's yes")
            self.assertTrue(text.startswith("Close week-prep in notes?"))
            state["mark"] = "working"
            with self.assertRaises(self.a.Refused) as e:
                self.a.close("week-prep", "b1", yes=True)
            self.assertIn("working right now", str(e.exception))
            state["mark"] = "idle"
            change, text = self.a.close("week-prep", "b1", yes=True)
            self.assertEqual((closed, change["session"]), (["abc-1"], "abc-1"))
        finally:
            self.a.board_session, board.session_plan, board.close_session = saved
        with self.assertRaises(self.a.Refused) as e:
            self.a.undo_close(change)
        self.assertIn("wasn't saved (it had no messages)", str(e.exception), "seen live: nothing to resume")
        saved_check = self.a.saved_conversation
        self.a.saved_conversation = lambda sid: True
        try:
            self.assertIn("reopened week-prep in notes", self.a.undo_close(change))
        finally:
            self.a.saved_conversation = saved_check
        calls = [json.loads(l) for l in (self.t / "bin" / "calls.log").read_text().splitlines()]
        start = next(c for c in calls if c[:2] == ["agent", "start"])
        self.assertEqual(start[-3:], ["--", "--resume", "abc-1"])
        self.assertEqual(start[start.index("--timeout") + 1], "120000", "resuming takes longer than herdr's 30 s")
        self.assertTrue(re.match(r"^[a-z][a-z0-9_-]*$", start[2]), "a name herdr takes")

    def test_a_failed_resume_leaves_no_empty_tab(self):
        change = {"do": "close", "label": "week-prep", "session": "abc-1", "cwd": "/repo", "agent_name": "",
                  "from": {"space": "notes", "workspace_id": "w1"}}
        saved = (self.a.saved_conversation, self.a.call)
        real_call = self.a.call

        def call(*args, **kw):
            if args[:2] == ("agent", "start"):
                raise self.a.Refused("timed out waiting for agent startup")
            return real_call(*args, **kw)
        self.a.saved_conversation, self.a.call = (lambda sid: True), call
        try:
            with self.assertRaises(self.a.Refused) as e:
                self.a.undo_close(change)
        finally:
            self.a.saved_conversation, self.a.call = saved
        self.assertIn("by hand: claude --resume abc-1 in /repo", str(e.exception))
        self.assertEqual([t["label"] for t in self.world()["tabs"] if t["workspace_id"] == "w1"], ["notes", "week-prep"],
                         "the tab made for it was closed again")


class Roles(unittest.TestCase):
    """roles.py and common.roles_of (#119): which session is a groovespace's coordinator, a loop or a desk, kept in
    its .groove/index.md, so the watch, the board and the brief stop guessing from names."""

    INDEX = "---\ngroove-version: 2.8.1\ncommits:\n  template: \"{subject} (NOTES-1)\"\nworklog:\n  gate: on\n---\n\n# notes\n"

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        import common
        import roles
        self.c, self.r = common, roles
        self.t = Path(tempfile.mkdtemp())
        self.root = self.t / "notes"
        (self.root / ".groove").mkdir(parents=True)
        # LF as committed: on Windows git's system config converts line endings for this commit, and roles.py runs
        # without that config (self.env), where a CRLF copy would show as changed
        (self.root / ".groove" / "index.md").write_bytes(self.INDEX.encode("utf-8"))
        git(self.root, "init", "-q")
        git(self.root, "config", "user.email", "t@example.com")
        git(self.root, "config", "user.name", "t")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "init")
        self.report = self.t / "report.json"
        self.report.write_text(json.dumps({"groovespaces": [{"name": "notes", "path": str(self.root), "agents_detail": [
            {"pane_id": "w1:p1", "name": "", "tab": "notes", "workspace": "Notes"},
            {"pane_id": "w1:p2", "name": "outreach", "tab": "Outreach", "workspace": "Notes"}]}]}))
        # no global or system git config, and a throwaway HOME: the machine's own identity mustn't count (#131)
        (self.t / "home").mkdir()
        self.env = dict(os.environ, HERDR_PLUGIN_CONFIG_DIR=str(self.t / "cfg"), HERDR_PLUGIN_STATE_DIR=str(self.t / "st"),
                        HOME=str(self.t / "home"), GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", EMAIL="")

    def roles(self, *args):
        p = subprocess.run([sys.executable, str(SCRIPTS / "roles.py")] + list(args) + ["--report", str(self.report)],
                           capture_output=True, text=True, env=self.env)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout

    def test_reading_roles(self):
        self.assertEqual(self.c.roles_of(str(self.root)), {"coordinator": [], "loops": [], "desks": []}, "none set")
        (self.root / ".groove" / "index.md").write_text(self.INDEX.replace("---\n\n", "roles:\n  coordinator: notes\n"
            "  loops:\n    - outreach\n    - \"sync, nightly\"\n  desks: [week-prep, 'brief']\n---\n\n"))
        r = self.c.roles_of(str(self.root))
        self.assertEqual(r, {"coordinator": ["notes"], "loops": ["outreach", "sync, nightly"], "desks": ["week-prep", "brief"]})
        self.assertEqual(self.c.role_of(r, ["", "Notes", "Notes/Notes"]), "coordinator", "by tab label, any case")
        self.assertEqual(self.c.role_of(r, ["week-prep"]), "desk")
        self.assertEqual(self.c.role_of(r, ["gt-0001"]), "")

    def test_set_add_remove_keep_the_rest_and_commit(self):
        out = self.roles("set", "notes", "coordinator", "notes")
        self.assertIn("written and committed", out)
        self.roles("add", "notes", "loop", "outreach")
        self.assertIn("no session called week-prep", self.roles("add", "notes", "desk", "week-prep"))
        text = (self.root / ".groove" / "index.md").read_text()
        self.assertIn("roles:\n  coordinator: notes\n  loops: [outreach]\n  desks: [week-prep]\n---", text)
        self.assertIn("commits:\n  template: \"{subject} (NOTES-1)\"", text, "the rest of the file is untouched")
        self.assertTrue(text.endswith("---\n\n# notes\n"))
        subject = subprocess.check_output(["git", "-C", str(self.root), "log", "-1", "--format=%s"], text=True).strip()
        self.assertEqual(subject, "groove: week-prep is a desk (NOTES-1)",
                         "committed alone, in the repo's convention")
        self.roles("set", "notes", "coordinator", "outreach")  # one role per session: it stops being a loop
        self.assertEqual(self.c.roles_of(str(self.root)), {"coordinator": ["outreach"], "loops": [], "desks": ["week-prep"]})
        self.roles("remove", "notes", "outreach")
        out = self.roles("remove", str(self.root), "week-prep")  # by folder, as /grooveherdr:new does (no herdr)
        self.assertIn("written and committed", out)
        self.assertNotIn("roles:", (self.root / ".groove" / "index.md").read_text(), "no roles: no block")

    def test_not_committed_without_an_identity_or_over_local_changes(self):
        git(self.root, "config", "--unset", "user.email")
        env = {k: v for k, v in self.env.items() if not k.startswith(("GIT_AUTHOR_", "GIT_COMMITTER_"))}
        p = subprocess.run([sys.executable, str(SCRIPTS / "roles.py"), "set", "notes", "coordinator", "notes", "--report",
                            str(self.report)], capture_output=True, text=True, env=env)
        self.assertIn("written, not committed (no git identity)", p.stdout)
        self.assertIn("coordinator: notes", (self.root / ".groove" / "index.md").read_text())
        git(self.root, "config", "user.email", "t@example.com")
        self.assertIn("already had uncommitted changes", self.roles("add", "notes", "desk", "week-prep"))

    def test_show_flags_what_to_look_at(self):
        self.roles("set", "notes", "coordinator", "lead")
        self.roles("add", "notes", "loop", "outreach")
        out = self.roles("show")
        self.assertIn("notes: coordinator lead; loop outreach", out)
        self.assertIn("⚠ coordinator lead: no session by that name now", out)
        self.assertIn("⚠ loop outreach: not kept going", out)

    def test_the_watch_the_board_and_the_brief_use_roles(self):
        import watch
        import board
        tasks = self.root / ".groove" / "tasks" / "tasks"
        tasks.mkdir(parents=True)
        (tasks / "gt-2027 - x.md").write_text("x")
        report = {"groovespaces": [{"name": "notes", "path": str(self.root)}]}
        ev = {"kind": "finished", "name": "gt-2027", "pane": "w1:p3", "where": "notes · Notes", "title": "",
              "followed": False}
        self.assertTrue(watch.worker_test(report, [])(ev))
        self.assertFalse(watch.worker_test(report, [])(dict(ev, role="desk")), "a desk is never a worker")
        model = board.build_model({"groovespaces": [{"name": "notes", "agents_detail": [
            {"pane_id": "w1:p1", "workspace": "Notes", "tab": "notes", "state": "idle", "role": "coordinator"}]}]})
        self.assertEqual(model["spaces"][0]["sessions"][0]["detail"], "coordinator")


class DailyAcross(unittest.TestCase):
    """daily.py: one brief and one close across groovespaces, in the grooveherdr's home log."""

    TASK = "---\nid: {id}\ntitle: {title}\nstatus: {status}\npriority: {prio}\ndependencies: [{deps}]\nlabels: []\n" \
           "updated_date: '{day}T10:00:00Z'\n{extra}---\n\n## Final Summary\n\n<!-- SECTION:FINAL_SUMMARY:BEGIN -->\n" \
           "{summary}\n<!-- SECTION:FINAL_SUMMARY:END -->\n"

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        import daily
        self.d = daily
        self.t = Path(tempfile.mkdtemp())
        self.day = "2026-12-07"
        self.home, self.repo = self.space("hub"), self.space("api")
        self.task(self.repo, "AP-0001", "Ship it", "Done", "high", summary="Shipped the API")
        self.task(self.repo, "AP-0002", "Next thing", "To Do", "high")
        self.task(self.repo, "AP-0003", "Waits", "To Do", "critical", deps="AP-0004")
        self.task(self.repo, "AP-0004", "Doing", "In Progress", "normal")
        self.task(self.repo, "AP-0005", "Groove Memory", "To Do", "normal", extra="type: milestone\n")
        self.task(self.repo, "AP-0006", ">-\n  A long title Backlog.md\n  folded", "To Do", "low")
        (self.repo / "x.txt").write_text("x")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "Add x")
        (self.home / ".groove" / "memory" / "daily").mkdir(parents=True)
        (self.home / ".groove" / "memory" / "daily" / "2026-12-06.md").write_text("# 2026-12-06\n\n## Work log\n\n### Set up\n")
        report = {"groovespaces": [{"name": "hub", "path": str(self.home), "agents_detail": [], "needs_upgrade": []},
                                   {"name": "api", "path": str(self.repo), "needs_upgrade": ["plugin 2.3.1 → 2.4.0"],
                                    "agents_detail": [{"pane_id": "w1:p1", "name": "ap-0004", "state": "blocked"}]}]}
        self.saved = (daily.groovespaces.collect, daily.groovespaces.coordinator_home, daily.commits,
                      daily.groovespaces.refresh_marketplace)
        daily.groovespaces.refresh_marketplace = lambda *a, **k: "fresh"
        daily.groovespaces.collect = lambda history=True: report
        daily.groovespaces.coordinator_home = lambda: os.path.realpath(str(self.home))
        real_commits = self.saved[2]
        daily.commits = lambda root, day: real_commits(root, datetime.now().date().isoformat())

    def tearDown(self):
        (self.d.groovespaces.collect, self.d.groovespaces.coordinator_home, self.d.commits,
         self.d.groovespaces.refresh_marketplace) = self.saved

    def space(self, name):
        root = self.t / name
        (root / ".groove" / "tasks" / "tasks").mkdir(parents=True)
        (root / ".groove" / "index.md").write_text("---\ngroove-version: 2.4.0\n---\n")
        git(root, "init", "-q")
        git(root, "config", "user.email", "t@example.com")
        git(root, "config", "user.name", "t")
        git(root, "add", "-A")
        git(root, "commit", "-qm", "init")
        return root

    def task(self, root, tid, title, status, prio, deps="", summary="", extra=""):
        (root / ".groove" / "tasks" / "tasks" / "{} - x.md".format(tid.lower())).write_text(self.TASK.format(
            id=tid, title=title, status=status, prio=prio, deps=deps, day=self.day, summary=summary, extra=extra))

    def test_the_brief_gathers_every_groovespace(self):
        r = self.d.gather("start", self.day)
        hub, api = r["groovespaces"]
        self.assertTrue(hub["home"])
        self.assertEqual((hub["last_day"], hub["last_day_log"]), ("2026-12-06", ["Set up"]))
        self.assertEqual(api["in_progress"], ["AP-0004 Doing"])
        self.assertEqual(api["ready"], ["AP-0002 Next thing", "AP-0006 A long title Backlog.md folded"],
                         "the Groove Memory tree isn't work; a folded title reads whole")
        self.assertEqual(api["blocked"], ["AP-0003 Waits (waits on AP-0004)"])
        self.assertEqual((api["asking"], api["behind"]), (["ap-0004"], ["plugin 2.3.1 → 2.4.0"]))
        self.assertIn("## api", self.d.text(r))

    def test_each_groovespace_names_its_coordinator(self):
        report = self.d.groovespaces.collect()
        report["groovespaces"][1]["roles"] = {"coordinator": ["api"], "loops": [], "desks": []}  # #119
        r = self.d.gather("start", self.day)
        self.assertEqual([g["coordinator"] for g in r["groovespaces"]], ["", "api"])
        self.assertIn("coordinator: api", self.d.text(r))

    def test_what_needs_the_user_comes_first(self):
        """#112: a one-action unblock (a slash command in a session's tab) stayed in that session's notes for days."""
        tasks = self.repo / ".groove" / "tasks" / "tasks"
        (tasks / "ap-0007 - x.md").write_text(self.TASK.format(
            id="AP-0007", title="Run /add-dir ~/data in the loop tab", status="To Do", prio="high", deps="",
            day=self.day, summary="", extra="").replace("labels: []", "labels:\n  - needs-you"))
        (tasks / "ap-0008 - x.md").write_text(self.TASK.format(
            id="AP-0008", title="Sign in again", status="Done", prio="high", deps="", day=self.day, summary="Signed in",
            extra="").replace("labels: []", "labels: [needs-you]"))
        for kind in ("start", "end"):
            r = self.d.gather(kind, self.day)
            api = r["groovespaces"][1]
            self.assertEqual(api["needs_you"], ["AP-0007 Run /add-dir ~/data in the loop tab"], "open ones only")
            text = self.d.text(r).split("## api")[1].splitlines()
            self.assertEqual(text[1], "needs you: AP-0007 Run /add-dir ~/data in the loop tab", "first, under its name")
        self.assertEqual(self.d.gather("start", self.day)["groovespaces"][0]["needs_you"], [])

    def test_the_brief_names_sessions_on_an_older_groove(self):
        saved = self.d.stale_sessions
        try:
            self.d.stale_sessions = lambda: {os.path.realpath(str(self.repo)): ["coordinator (groove 2.6.0)"]}
            r = self.d.gather("start", self.day)
            api = next(g for g in r["groovespaces"] if g["name"] == "api")
            self.assertEqual(api["stale"], ["coordinator (groove 2.6.0)"])
            self.assertIn("sessions on an older groove: coordinator (groove 2.6.0)", self.d.text(r))
        finally:
            self.d.stale_sessions = saved

    def test_the_brief_has_new_decisions_and_deviations_due(self):
        (self.repo / ".groove" / "memory").mkdir(parents=True, exist_ok=True)
        (self.repo / ".groove" / "memory" / "decisions.md").write_text(
            "# Decisions\n\n## D-0001 — Old\n- date: 2026-11-01 09:00 · by: the user · status: active\n\n> Old.\n\n"
            "### Deviations\n- 2026-11-02: Paused · review {} · open\n\n"
            "## D-0002 — Always on\n- date: {} 09:00 · by: the user · status: active\n\n> Keep it running.\n".format(
                self.day, self.day))
        api = self.d.gather("start", self.day)["groovespaces"][1]
        self.assertEqual(api["decisions_new"], ["D-0002 Always on"])
        self.assertEqual(api["deviations_due"], ["D-0001: Paused (review {})".format(self.day)])
        text = self.d.text(self.d.gather("start", self.day))
        self.assertIn("decisions recorded: D-0002 Always on", text)
        self.assertNotIn("Keep it running", text, "the brief names decisions; their words stay in the record")

    def test_the_close_fills_a_quiet_log_and_writes_once(self):
        r = self.d.gather("end", self.day)
        api = r["groovespaces"][1]
        self.assertEqual(api["done"][0]["summary"], "Shipped the API")
        self.assertTrue(api["commits"])
        self.d.fill(self.day)
        log = (self.repo / ".groove" / "memory" / "daily" / (self.day + ".md")).read_text()
        self.assertIn(self.d.FILL, log)
        self.assertIn("Done: AP-0001 Ship it — Shipped the API", log)
        status = subprocess.run(["git", "-C", str(self.repo), "status", "--porcelain"], capture_output=True, text=True)
        self.assertEqual(status.stdout.strip(), "", "the filled log is committed")
        self.assertFalse((self.home / ".groove" / "memory" / "daily" / (self.day + ".md")).exists(),
                         "fill never writes the home")
        page = self.t / "close.md"
        page.write_text("Shipped the API in api.")
        self.d.write("end", str(page), self.day)
        self.d.write("end", str(page), self.day)
        home_log = (self.home / ".groove" / "memory" / "daily" / (self.day + ".md")).read_text()
        self.assertEqual(home_log.count(self.d.CLOSE), 1, "once a day")
        brief = self.t / "brief.md"
        brief.write_text("Today: AP-0002.")
        self.d.write("start", str(brief), self.day)
        home_log = (self.home / ".groove" / "memory" / "daily" / (self.day + ".md")).read_text()
        self.assertLess(home_log.index("Today: AP-0002."), home_log.index("## Work log"), "the brief goes in the plan")

    def test_due(self):
        at = lambda hm: datetime.combine(datetime.now().date(), datetime.strptime(hm, "%H:%M").time())  # noqa: E731
        every = {"daily_days": "every"}  # today may be a Saturday
        self.assertEqual(self.d.due(at("07:00"), every), [])
        self.assertEqual(self.d.due(at("09:00"), every), ["start"])
        self.assertEqual(self.d.due(at("19:00"), every), ["start", "end"])
        self.assertEqual(self.d.due(at("19:00"), dict(every, daily=False)), [])
        self.assertEqual(self.d.due(at("09:00"), dict(every, day_start="10:00")), [])
        log = self.home / ".groove" / "memory" / "daily" / (datetime.now().date().isoformat() + ".md")
        log.write_text("# today\n\n## Work log\n\n### Across groovespaces\n{}\nthe brief\n".format(self.d.BRIEF))
        self.assertEqual(self.d.due(at("09:00"), every), [], "the brief is in the home's log already")
        log.write_text(log.read_text() + "\n## Day close across groovespaces\n{}\nthe close\n".format(self.d.CLOSE))
        self.assertEqual(self.d.due(at("19:00"), every), [], "and the close")

    def test_due_on_the_days_set(self):
        """#106: a Sunday brief said nothing had run since Friday."""
        saturday, monday = datetime(2026, 12, 12, 9, 0), datetime(2026, 12, 14, 9, 0)
        self.assertEqual(self.d.due(saturday, {}), [], "weekdays by default")
        self.assertEqual(self.d.due(monday, {}), ["start"])
        self.assertEqual(self.d.due(saturday, {"daily_days": "every"}), ["start"])
        self.assertEqual(self.d.due(monday, {"daily_days": "tue,thu"}), [])
        self.assertEqual(self.d.due(monday, {"daily_days": "nonsense"}), ["start"], "an unreadable setting: weekdays")


class Runner(unittest.TestCase):
    """runner.py: a script in grooveherdr's config folder that finds the plugin's current install folder."""

    def setUp(self):
        self.t = Path(tempfile.mkdtemp())
        self.cfg = self.t / "plugin-config"
        self.bin = self.t / "bin"
        self.bin.mkdir()
        self.env = dict(os.environ, HERDR_PLUGIN_CONFIG_DIR=str(self.cfg),
                        PATH=bin_path(self.bin))
        p = subprocess.run([sys.executable, str(SCRIPTS / "runner.py")], capture_output=True, text=True, env=self.env)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.run_path = p.stdout.strip()

    def herdr_stub(self, code):
        py_stub(self.bin / "herdr", code)

    def test_it_runs_scripts_from_the_folder_herdr_reports(self):
        self.assertEqual(self.run_path, str(self.cfg / RUN))
        root = self.t / "installed" / "grooveherdr"
        (root / "scripts").mkdir(parents=True)
        (root / "scripts" / "hello.py").write_text("import sys; print('hello from', sys.argv[1:])\n")
        listing = {"result": {"plugins": [{"plugin_id": "other", "plugin_root": "/nope"},
                                          {"plugin_id": "grooveherdr", "plugin_root": str(root)}]}}
        self.herdr_stub("print({!r})".format(json.dumps(listing)))
        p = subprocess.run(run_argv(self.run_path) + ["hello.py", "a", "b"], capture_output=True, text=True,
                           env=self.env)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.strip(), "hello from ['a', 'b']")

    def test_it_falls_back_to_the_folder_it_was_written_from(self):
        self.herdr_stub("sys.exit(1)")
        report = self.t / "report.json"
        report.write_text(json.dumps(report_with(["blocked"])))
        p = subprocess.run(run_argv(self.run_path) + ["board.py", "--once", "--report", str(report)],
                           capture_output=True, text=True, env=self.env)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("NEEDS YOU", p.stdout)


class Drafts(unittest.TestCase):
    """Text typed into a session and not sent yet: nothing grooveherdr does may lose it or type over it."""

    EMPTY = "───\n❯\xa0\n───"
    TYPED = "───\n❯\xa0half typed\n───"
    SUGGESTION = "───\n❯\xa0\x1b[2mTry \"fix the tests\"\x1b[0m\n───"

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        self.t = Path(tempfile.mkdtemp())
        (self.t / "bin").mkdir()
        make_stub((self.t / "bin" / "herdr"), TIMED_HERDR.format(python=sys.executable))
        for d in ("cfg", "state"):
            (self.t / d).mkdir()
        self.env = dict(os.environ, PATH=bin_path(self.t / "bin"),
                        HERDR_PLUGIN_CONFIG_DIR=str(self.t / "cfg"), HERDR_PLUGIN_STATE_DIR=str(self.t / "state"))

    def world(self, screens):
        idle = {"agent_status": "idle", "interactive_ready": True}
        (self.t / "bin" / "world.json").write_text(json.dumps({
            "agents": [dict(idle, pane_id="w1:p1", tab_id="w1:t1", name="a1"),
                       dict(idle, pane_id="w2:p1", tab_id="w2:t1", name="a2"),
                       dict(idle, pane_id="w3:p1", tab_id="w3:t1", name="a3")],
            "tabs": [{"tab_id": "w1:t1", "label": "outreach"}, {"tab_id": "w2:t1", "label": "notes"},
                     {"tab_id": "w3:t1", "label": "2"}],
            "screens": screens}))

    def script(self, name, *args):
        return subprocess.run([sys.executable, str(SCRIPTS / name)] + list(args), capture_output=True, text=True,
                              env=self.env)

    def test_drafts_lists_unsent_text_and_not_suggestions(self):
        self.world({"w1:p1": self.TYPED, "w2:p1": self.SUGGESTION, "w3:p1": self.TYPED})
        r = self.script("relay.py", "drafts")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout.splitlines(), ["outreach: half typed", "a3: half typed"],
                         "named by tab, or by the session's name when the tab only has a number")
        self.world({"w1:p1": self.EMPTY, "w2:p1": self.SUGGESTION, "w3:p1": self.EMPTY})
        r = self.script("relay.py", "drafts")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, ""))

    def test_restart_refuses_while_anything_is_unsent(self):
        self.world({"w1:p1": self.TYPED})
        r = self.script("restart_herdr.py", "--delay", "0")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("not restarting", r.stdout)
        self.assertIn("outreach ('half typed')", r.stdout)
        calls = (self.t / "bin" / "calls.log").read_text() if (self.t / "bin" / "calls.log").exists() else ""
        self.assertNotIn("server", calls, "nothing stopped")
        self.world({"w1:p1": self.EMPTY})
        r = self.script("restart_herdr.py", "--dry-run")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("would stop", r.stdout)
        self.world({"w1:p1": self.TYPED})
        self.assertIn("would stop", self.script("restart_herdr.py", "--dry-run", "--force").stdout)

    def test_the_wake_waits_rather_than_type_over_the_chat(self):
        import relay
        import watch
        sent = []
        saved = (watch.coordinator_pane, watch.herdr, relay.screen_of)
        try:
            watch.coordinator_pane = lambda: "w1:p1"
            watch.herdr = lambda *a: (sent.append(a), (0, {"result": {"agent": {
                "interactive_ready": True, "agent_status": "idle"}}}))[1]
            relay.screen_of = lambda pane: self.TYPED
            ok, why = watch.deliver("wake")
            self.assertFalse(ok)
            self.assertIn("not sent yet", why)
            self.assertFalse([a for a in sent if a[:2] == ("agent", "prompt")])
            relay.screen_of = lambda pane: self.EMPTY
            self.assertTrue(watch.deliver("wake")[0])
        finally:
            watch.coordinator_pane, watch.herdr, relay.screen_of = saved

    def test_keep_alive_waits_and_says_so_once(self):
        import keepalive
        entry = {"target": "outreach", "heartbeat": "/x", "stale": 20}
        agent = {"pane_id": "w1:p1", "agent_status": "idle", "interactive_ready": True}
        actions, st = keepalive.decide(entry, agent, 3600, "", {}, 10000.0, typed="half typed")
        self.assertEqual([a[0] for a in actions], ["notify"])
        self.assertIn("not sent yet", actions[0][1])
        self.assertEqual(keepalive.decide(entry, agent, 3600, "", st, 10100.0, typed="half typed")[0], [], "once")
        actions, st = keepalive.decide(entry, agent, 3600, "", st, 10200.0, typed="")
        self.assertEqual([a[0] for a in actions], ["prompt"], "cleared: resumed on the next check")

    def test_closing_a_session_with_unsent_text_needs_close_typed(self):
        import board
        saved = (board.draft_of, board.session_id, board.last_in_space)
        try:
            board.session_id = lambda pane: "abc"
            board.last_in_space = lambda s: False
            s = {"pane_id": "w1:p1", "name": "outreach", "space": "Focus", "mark": "idle", "workspace_id": "w1"}
            board.draft_of = lambda pane: ""
            self.assertIsNone(board.session_plan(s, set())["word"])
            board.draft_of = lambda pane: "half typed"
            plan = board.session_plan(s, set())
            self.assertEqual(plan["word"], "close")
            self.assertTrue(any("half typed" in l for l in plan["lines"]), "the confirmation shows the text")
        finally:
            board.draft_of, board.session_id, board.last_in_space = saved

    def test_no_reload_key_into_an_open_board_prompt(self):
        import argparse
        import io
        import contextlib
        import board
        import space
        before = {k: os.environ.get(k) for k in ("HERDR_PLUGIN_STATE_DIR", "HERDR_PLUGIN_CONFIG_DIR")}
        os.environ["HERDR_PLUGIN_STATE_DIR"] = str(self.t / "state")
        os.environ["HERDR_PLUGIN_CONFIG_DIR"] = str(self.t / "cfg")
        sent = []
        saved = (space.find_space, space.panes_of, space.board_running, space.herdr)
        try:
            space.find_space = lambda label: {"workspace_id": "w1"}
            space.panes_of = lambda wid: [{"pane_id": "w1:p2", "label": "board"}]
            space.board_running = lambda pane: True
            space.herdr = lambda *a, **k: (sent.append(a), (0, {}))[1]
            restart = argparse.Namespace(wait=0.0, restart=True)
            with board.modal():
                self.assertEqual(space.board_modal(), os.getpid())
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    space.cmd_board(restart)
                self.assertIn("prompt open", out.getvalue())
                self.assertFalse([a for a in sent if "send-keys" in a])
            self.assertIsNone(space.board_modal(), "gone once the prompt closes")
            gone = subprocess.Popen([sys.executable, "-c", "pass"])
            gone.wait()
            (self.t / "state" / "board-modal").write_text(str(gone.pid))
            self.assertIsNone(space.board_modal(), "a board that crashed with a prompt open doesn't hold reloads off")
            with contextlib.redirect_stdout(io.StringIO()):
                space.cmd_board(restart)
            self.assertIn(("pane", "send-keys", "w1:p2", "R"), sent)
        finally:
            space.find_space, space.panes_of, space.board_running, space.herdr = saved
            for k, v in before.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


class Targets(unittest.TestCase):
    """A target names one session, or is refused: two spaces can each have a tab with the same label."""

    AGENTS = [{"pane_id": "w1:p1", "tab_id": "w1:t1", "workspace_id": "w1", "name": "one",
               "agent_session": {"value": "abc-123"}},
              {"pane_id": "w2:p1", "tab_id": "w2:t1", "workspace_id": "w2", "name": "two"},
              {"pane_id": "w2:p2", "tab_id": "w2:t2", "workspace_id": "w2", "name": "three"}]
    TABS = [{"tab_id": "w1:t1", "workspace_id": "w1", "label": "coordinator"},
            {"tab_id": "w2:t1", "workspace_id": "w2", "label": "Coordinator"},
            {"tab_id": "w2:t2", "workspace_id": "w2", "label": "notes"}]
    SPACES = {"w1": "Area one", "w2": "Area two"}

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        import relay
        self.r = relay

    def test_a_shared_label_is_refused_and_space_slash_label_picks_one(self):
        lookup = lambda t: self.r.lookup(t, self.AGENTS, self.TABS, self.SPACES)  # noqa: E731
        with self.assertRaises(self.r.Ambiguous) as e:
            lookup("coordinator")
        self.assertIn("names 2 sessions (Area one/coordinator, Area two/Coordinator)", str(e.exception))
        self.assertEqual(lookup("Area two/coordinator")["pane_id"], "w2:p1")
        self.assertEqual(lookup("area one/Coordinator")["pane_id"], "w1:p1", "case doesn't matter")
        self.assertEqual(lookup("notes")["pane_id"], "w2:p2", "a label only one tab has still works")
        self.assertEqual(lookup("two")["pane_id"], "w2:p1", "an agent name names one")
        self.assertEqual(lookup("abc-123")["pane_id"], "w1:p1", "so does a Claude session id")
        self.assertEqual(lookup("w2:p2")["pane_id"], "w2:p2", "and a pane id")
        self.assertIsNone(lookup("nowhere"))
        self.assertIsNone(lookup("Area three/coordinator"), "an unknown space isn't a label with a slash in it")

    def test_relay_refuses_a_shared_label_and_timed_says_so_once(self):
        t = Path(tempfile.mkdtemp())
        (t / "bin").mkdir()
        make_stub((t / "bin" / "herdr"), TIMED_HERDR.format(python=sys.executable))
        idle = {"agent_status": "idle", "interactive_ready": True}
        (t / "bin" / "world.json").write_text(json.dumps({
            "agents": [dict(a, **idle) for a in self.AGENTS], "tabs": self.TABS,
            "workspaces": [{"workspace_id": k, "label": v} for k, v in self.SPACES.items()],
            "screens": {"w1:p1": "❯\xa0", "w2:p1": "❯\xa0"}}))
        env = dict(os.environ, PATH=bin_path(t / "bin"))
        send = [sys.executable, str(SCRIPTS / "relay.py"), "send", "--said", "hi", "--record", "none", "--to"]
        r = subprocess.run(send + ["coordinator"], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 2)
        self.assertIn("say which, as <space>/<tab label>", r.stderr)
        r = subprocess.run(send + ["Area two/coordinator"], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("sent to Area two/coordinator (w2:p1)", r.stdout)
        import timed
        saved = os.environ["PATH"]
        os.environ["PATH"] = env["PATH"]
        try:
            entry = {"id": "t1", "at": "00:00", "when": "daily", "to": "coordinator", "said": "x", "said_at": "",
                     "by": "the user", "record": "none", "adds": ""}
            lines, st, gone = timed.run([entry], {}, now=datetime.now())
            self.assertTrue(any("names 2 sessions" in l for l in lines), lines)
            lines, st, gone = timed.run([entry], st, now=datetime.now())
            self.assertEqual(lines, [], "said once")
        finally:
            os.environ["PATH"] = saved
        prompts = [c for c in (t / "bin" / "calls.log").read_text().splitlines() if '"agent", "prompt"' in c]
        self.assertEqual(len(prompts), 1, "only relay's explicit send went out")

    def test_skills_show_their_arguments_once(self):
        """Claude Code puts the arguments wherever $ARGUMENTS is: in a sentence it reads as nonsense."""
        for skill in sorted((HERDR / "skills").glob("*/SKILL.md")):
            with self.subTest(skill=skill.parent.name):
                lines = [l for l in skill.read_text().splitlines() if "$ARGUMENTS" in l]
                self.assertEqual(lines, ["Arguments given: $ARGUMENTS"])

    def test_the_brief_caps_a_long_day(self):
        import daily
        self.assertEqual(daily.threads([]), "no Work log entries")
        self.assertEqual(daily.threads(["a", "b"]), "a; b")
        self.assertEqual(daily.threads(list("abcdefg")), "7 threads, latest: d; e; f; g")


class Upgrade(unittest.TestCase):
    """upgrade.py: the no-migration upgrade in one step, while sessions work; a migration stays with the skill."""

    MIGRATIONS = "| From | To | File | Description |\n|---|---|---|---|\n| 0.1.0 | 1.0.0 | a.md | x |\n{extra}"

    def setUp(self):
        self.t = Path(tempfile.mkdtemp())
        self.repo = self.t / "space"
        make_repo(self.repo, "---\ngroove-version: 2.5.0\nworklog:\n  gate: on\n---\n")
        plugins = self.t / "claude" / "plugins"
        self.cache = plugins / "cache" / "groove" / "groove" / "2.6.0"
        (self.cache / "migrations").mkdir(parents=True)
        self.migrations("")
        self.installed = plugins / "installed_plugins.json"
        self.installed.write_text(json.dumps({"version": 2, "plugins": {"groove@groove": [
            {"scope": "project", "projectPath": str(self.repo.resolve()), "version": "2.5.0"}]}}))
        (self.t / "bin").mkdir()
        claude = self.t / "bin" / "claude"
        # `claude plugin update` records the new version, as Claude Code does
        make_stub(claude, "#!{}\nimport json, sys\np = {!r}\nd = json.load(open(p))\nif sys.argv[1:3] == ['plugin', 'update']:\n"
                          "    d['plugins']['groove@groove'][0]['version'] = '2.6.0'\n    json.dump(d, open(p, 'w'))\n"
                          "open({!r}, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n".format(
                              sys.executable, str(self.installed), str(self.t / "claude.log")))
        self.env = dict(os.environ, PATH=bin_path(self.t / "bin"),
                        CLAUDE_CONFIG_DIR=str(self.t / "claude"))

    def migrations(self, extra):
        (self.cache / "migrations" / "index.md").write_text(self.MIGRATIONS.format(extra=extra))

    def up(self, *args):
        return subprocess.run([sys.executable, str(SCRIPTS / "upgrade.py")] + list(args) + [str(self.repo)],
                              capture_output=True, text=True, env=self.env)

    def test_no_migration_upgrades_in_one_step(self):
        c = json.loads(self.up("check", "--json").stdout)
        self.assertEqual((c["groove_version"], c["target"], c["migrations"], c["clean"], c["scope"]),
                         ("2.5.0", "2.6.0", [], True, "project"))
        r = self.up("apply")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("plugin update groove@groove --scope project", (self.t / "claude.log").read_text())
        self.assertIn("groove-version: 2.6.0\n", (self.repo / ".groove" / "index.md").read_text())
        log = subprocess.run(["git", "-C", str(self.repo), "show", "--name-only", "--format=%s", "HEAD"],
                             capture_output=True, text=True).stdout
        self.assertEqual(log.split(), ["chore:", "groove", "2.5.0", "→", "2.6.0", "(no", "migration)", ".groove/index.md"])
        self.assertIn("up to date", self.up("apply").stdout, "a second run has nothing to do")

    def test_commits_follow_the_groovespace_convention(self):
        """#101: an upgrade commit in a repo whose convention wants an issue key had to be redone by hand."""
        (self.repo / ".groove" / "index.md").write_text(
            '---\ngroove-version: 2.5.0\ncommits:\n  template: "{subject} (NOTES-1)"\n---\n')
        git(self.repo, "commit", "-qam", "convention")
        message = subprocess.run([sys.executable, str(SCRIPTS / "upgrade.py"), "message", str(self.repo), "chore: x"],
                                 capture_output=True, text=True, env=self.env)
        self.assertEqual(message.stdout.strip(), "chore: x (NOTES-1)")
        self.assertEqual(self.up("apply").returncode, 0)
        subject = subprocess.run(["git", "-C", str(self.repo), "log", "-1", "--format=%s"], capture_output=True,
                                 text=True).stdout.strip()
        self.assertEqual(subject, "chore: groove 2.5.0 → 2.6.0 (no migration) (NOTES-1)")
        sys.path.insert(0, str(SCRIPTS))
        import common
        self.assertEqual(common.commit_message(str(self.repo), "Log the day (grooveherdr close)"),
                         "Log the day (grooveherdr close) (NOTES-1)", "daily.py's commits too")
        (self.t / "plain").mkdir()
        self.assertEqual(common.commit_message(str(self.t / "plain"), "x"), "x", "no template, no change")

    def test_a_migration_or_a_dirty_tree_is_refused(self):
        self.migrations("| 2.5.0 | 2.6.0 | 2.5.0-to-2.6.0.md | y |\n")
        r = self.up("apply")
        self.assertEqual(r.returncode, 3)
        self.assertIn("migration pending: 2.6.0 (2.5.0-to-2.6.0.md)", r.stdout)
        self.migrations("")
        (self.repo / "notes.md").write_text("someone's work\n")
        r = self.up("apply")
        self.assertEqual(r.returncode, 2)
        self.assertIn("tree not clean", r.stdout)
        self.assertFalse((self.t / "claude.log").exists(), "nothing was updated")
        self.assertIn("groove-version: 2.5.0", (self.repo / ".groove" / "index.md").read_text())


class MigrationsBeforeTheCache(unittest.TestCase):
    """The first repo upgraded after a release: the new version is known from the marketplace copy, but Claude Code's
    plugin cache has no copy of it yet, so its migrations/index.md read as empty and the upgrade skipped a migration.
    It reads the marketplace copy's, and when there's none to read, that's a hold, not "no migration"."""

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        self.t = Path(tempfile.mkdtemp())
        self.repo = self.t / "space"
        make_repo(self.repo, "---\ngroove-version: 3.9.0\n---\n")
        self.plugins = self.t / "claude" / "plugins"
        (self.plugins / "cache" / "groove" / "groove" / "3.9.0" / "migrations").mkdir(parents=True)
        (self.plugins / "installed_plugins.json").write_text(json.dumps({"version": 2, "plugins": {"groove@groove": [
            {"scope": "project", "projectPath": str(self.repo.resolve()), "version": "3.9.0"}]}}))
        self.market = self.plugins / "marketplaces" / "groove"
        (self.market / ".claude-plugin").mkdir(parents=True)
        (self.market / ".claude-plugin" / "plugin.json").write_text(json.dumps({"version": "4.0.0"}))
        (self.plugins / "known_marketplaces.json").write_text(json.dumps({"groove": {
            "installLocation": str(self.market), "lastUpdated": datetime.now(timezone.utc).isoformat()}}))
        (self.t / "bin").mkdir()
        make_stub(self.t / "bin" / "claude", "#!{}\nimport sys\nopen({!r}, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"
                  .format(sys.executable, str(self.t / "claude.log")))
        self.env = dict(os.environ, CLAUDE_CONFIG_DIR=str(self.t / "claude"), PATH=bin_path(self.t / "bin"))

    def up(self, *args):
        return subprocess.run([sys.executable, str(SCRIPTS / "upgrade.py")] + list(args) + [str(self.repo)],
                              capture_output=True, text=True, env=self.env)

    def index(self, folder):
        (folder / "migrations").mkdir(parents=True, exist_ok=True)
        (folder / "migrations" / "index.md").write_text(
            "| From | To | File | Description |\n|---|---|---|---|\n| 3.9.0 | 4.0.0 | 3.9.0-to-4.0.0.md | x |\n")

    def test_the_marketplace_copy_has_them(self):
        self.index(self.market)
        c = json.loads(self.up("check", "--json").stdout)
        self.assertEqual((c["target"], c["migrations"], c["migrations_known"]),
                         ("4.0.0", [{"to": "4.0.0", "file": "3.9.0-to-4.0.0.md"}], True))
        r = self.up("apply")
        self.assertEqual(r.returncode, 3, r.stdout)
        self.assertFalse((self.t / "claude.log").exists(), "nothing updated")
        self.assertIn("groove-version: 3.9.0", (self.repo / ".groove" / "index.md").read_text())

    def test_none_to_read_is_a_hold_not_none(self):
        c = json.loads(self.up("check", "--json").stdout)
        self.assertEqual((c["migrations"], c["migrations_known"]), ([], False))
        self.assertIn("migrations unknown", self.up("check").stdout)
        self.assertNotIn("ready", self.up("check").stdout)
        self.assertEqual(self.up("apply").returncode, 3)
        self.assertIn("groove-version: 3.9.0", (self.repo / ".groove" / "index.md").read_text())
        import watch
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.t / "claude")}):
            h = watch.hold_of(str(self.repo.resolve()))
        self.assertEqual(h["reasons"], ["migrations-unknown"])
        self.assertIn("can't be told yet", watch.describe_hold("space", h))

    def test_the_cache_copy_still_counts_first(self):
        self.index(self.plugins / "cache" / "groove" / "groove" / "4.0.0")
        c = json.loads(self.up("check", "--json").stdout)
        self.assertTrue(c["migrations_from"].endswith(os.path.join("cache", "groove", "groove", "4.0.0")))
        self.assertEqual(len(c["migrations"]), 1)


class AheadOfThisMachine(unittest.TestCase):
    """A repo upgraded on another machine (groove-version 4.9.0) where this machine's groove is older (3.1.0): not
    behind, and an upgrade from here must not lower its groove-version."""

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        self.t = Path(tempfile.mkdtemp())
        self.repo = self.t / "space"
        make_repo(self.repo, "---\ngroove-version: 4.9.0\n---\n")
        self.plugins = self.t / "claude" / "plugins"
        (self.plugins / "cache" / "groove" / "groove" / "3.1.0" / "migrations").mkdir(parents=True)
        (self.plugins / "installed_plugins.json").write_text(json.dumps({"version": 2, "plugins": {"groove@groove": [
            {"scope": "project", "projectPath": str(self.repo.resolve()), "version": "3.0.0"}]}}))
        self.env = dict(os.environ, CLAUDE_CONFIG_DIR=str(self.t / "claude"), PATH=system_path())

    def up(self, *args):
        return subprocess.run([sys.executable, str(SCRIPTS / "upgrade.py")] + list(args) + [str(self.repo)],
                              capture_output=True, text=True, env=self.env)

    def test_not_behind_and_never_lowered(self):
        c = json.loads(self.up("check", "--json").stdout)
        self.assertEqual((c["behind"], c["ahead"]), (False, True))
        self.assertIn("newer than any groove on this machine", self.up("check").stdout)
        r = self.up("apply")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("groove-version: 4.9.0", (self.repo / ".groove" / "index.md").read_text())

    def test_groovespaces_doesnt_list_it_as_behind(self):
        import groovespaces
        st = groovespaces.status(str(self.repo.resolve()), str(self.plugins), [], {})
        self.assertEqual(st["needs_upgrade"], [], "no plugin 3.0.0 → 3.1.0 for a repo at 4.9.0")
        self.assertIn("4.9.0 is newer than groove here (3.1.0)", st["ahead"])


class Snooze(unittest.TestCase):
    """An upgrade a session agreed a window for: no `upgrade due` every hour meanwhile."""

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        import watch
        self.w = watch

    def test_a_snoozed_target_isnt_due(self):
        report = {"groovespaces": [{"name": "busy", "needs_upgrade": ["x"]}, {"name": "calm", "needs_upgrade": ["x"]}]}
        cfg, now = {"auto_upgrade": True}, 100000.0
        self.assertEqual(self.w.upgrades_due(report, cfg, {}, now), ["busy", "calm"])
        self.assertEqual(self.w.upgrades_due(report, cfg, {}, now, {"busy": {"until": None}}), ["calm"],
                         "until it's unsnoozed")
        self.assertEqual(self.w.upgrades_due(report, cfg, {}, now, {"busy": {"until": now + 60}}), ["calm"])
        self.assertEqual(self.w.upgrades_due(report, cfg, {}, now, {"busy": {"until": now - 60}}), ["busy", "calm"],
                         "and due again once its time has come")

    def test_when(self):
        import datetime as dt
        now = dt.datetime(2026, 12, 9, 21, 0).timestamp()
        self.assertEqual(self.w.when("+90m", now), now + 5400)
        self.assertEqual(self.w.when("22:00", now), dt.datetime(2026, 12, 9, 22, 0).timestamp())
        self.assertEqual(self.w.when("08:00", now), dt.datetime(2026, 12, 10, 8, 0).timestamp(), "the next 08:00")
        self.assertEqual(self.w.when("2026-12-12 09:30", now), dt.datetime(2026, 12, 12, 9, 30).timestamp())
        with self.assertRaises(SystemExit):
            self.w.when("tonight", now)

    def test_snooze_and_unsnooze(self):
        state = Path(tempfile.mkdtemp())
        env = dict(os.environ, HERDR_PLUGIN_STATE_DIR=str(state), HERDR_PLUGIN_CONFIG_DIR=str(state))
        run = lambda *a: subprocess.run([sys.executable, str(SCRIPTS / "watch.py")] + list(a), capture_output=True,  # noqa: E731
                                        text=True, env=env).stdout
        self.assertIn("until it's unsnoozed", run("snooze", "busy", "--note", "after its run"))
        self.assertEqual(json.loads((state / "watch.json").read_text())["snoozed"]["busy"]["note"], "after its run")
        self.assertIn("unsnoozed busy", run("unsnooze", "busy"))
        self.assertEqual(json.loads((state / "watch.json").read_text())["snoozed"], {})


class RestartAndHeartbeats(unittest.TestCase):
    """A restart waits for working sessions; keep-alive reads a heartbeat's own timings, and resumes after a restart."""

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        import keepalive
        self.k = keepalive
        self.entry = {"target": "loop", "heartbeat": "/x/heartbeat.json", "stale": 75}
        self.idle = {"pane_id": "w1:p1", "agent_status": "idle", "interactive_ready": True}

    def test_a_heartbeat_says_when_it_is_stale(self):
        iso = lambda ts: datetime.fromtimestamp(ts, timezone.utc).isoformat()  # noqa: E731
        now = 1_800_000_000.0
        fresh = lambda data, age=10: self.k.fresh(self.entry, data, age, now)  # noqa: E731
        self.assertTrue(fresh({"stale_after": iso(now + 60)}, age=99999), "its stale_after wins over the file's age")
        self.assertFalse(fresh({"stale_after": iso(now - 60)}, age=10))
        self.assertTrue(fresh({"next_wake_at": iso(now - 600)}, age=99999), "a wake a few minutes late is still fine")
        self.assertFalse(fresh({"next_wake_at": iso(now - 3600)}, age=10))
        self.assertTrue(fresh({}, age=60 * 74), "no timings: the file's age against --stale")
        self.assertFalse(fresh({}, age=60 * 76))
        self.assertIsNone(fresh({}, age=None), "no heartbeat at all")
        self.assertEqual(self.k.unix("2026-12-09T10:00:00Z"), self.k.unix("2026-12-09T10:00:00+00:00"))
        self.assertEqual(self.k.unix("2026-12-09T10:00:00+00:00"), 1796810400.0)
        self.assertIsNone(self.k.unix("soon"))

    def test_resumed_straight_after_a_restart(self):
        now = 1_800_000_000.0
        restarted = now - 300
        old_beat = 600  # seconds: from before the restart
        early, st0 = self.k.decide(self.entry, self.idle, old_beat, "", {}, now, alive=True, restarted=restarted,
                                   restart_text="Pick up the run where it stopped.")
        self.assertEqual((early, st0.get("restart_seen")), ([], None),
                         "its screen doesn't read back yet (herdr still restoring panes): wait, the restart still due")
        actions, st = self.k.decide(self.entry, self.idle, old_beat, "❯", {}, now, alive=True, restarted=restarted,
                                    restart_text="Pick up the run where it stopped.")
        self.assertEqual(actions, [("prompt", "Pick up the run where it stopped.")],
                         "its heartbeat is still fresh, but the restart dropped its schedule")
        self.assertEqual(self.k.decide(self.entry, self.idle, old_beat, "❯", st, now + 120, alive=True,
                                       restarted=restarted)[0], [], "once per restart")
        actions, st = self.k.decide(self.entry, self.idle, 60, "", {}, now, alive=True, restarted=restarted)
        self.assertEqual(actions, [], "it has beaten since the restart: its loop is going")
        busy = dict(self.idle, agent_status="working")
        self.assertEqual(self.k.decide(self.entry, busy, old_beat, "", {}, now, alive=True, restarted=restarted)[0], [],
                         "a working session is left alone")
        self.assertEqual(self.k.decide(self.entry, self.idle, old_beat, "", {}, now, alive=True,
                                       restarted=now - 7200)[0], [], "an old restart doesn't count")
        actions, _ = self.k.decide(self.entry, self.idle, old_beat, "❯", {}, now, alive=True, restarted=restarted)
        self.assertIn("Carry on", actions[0][1], "without a restart_prompt, the usual resume message")

    def test_a_resume_that_isnt_sent_is_tried_again(self):
        k, now = self.k, 1_800_000_000.0
        saved = {n: getattr(k, n) for n in ("herdr_json", "herdr_call", "find", "read_output", "unsent",
                                            "heartbeat_age", "heartbeat_data", "last_restart")}
        sent = []
        try:
            k.herdr_json = lambda *a, **kw: {}
            k.find = lambda *a, **kw: self.idle
            k.read_output = lambda pane: "❯"
            k.unsent = lambda pane: ""
            k.heartbeat_age = lambda path, now: 600
            k.heartbeat_data = lambda path: {"restart_prompt": "Pick up the run."}
            k.last_restart = lambda: now - 2
            k.herdr_call = lambda *a, **kw: (sent.append(a) or False, {})
            lines, st = k.run([self.entry], {}, now=now)
            self.assertEqual(len(sent), 1)
            self.assertIn("couldn't send", lines[0])
            self.assertEqual(st[self.entry["target"]], {}, "the restart isn't counted as handled")
            k.herdr_call = lambda *a, **kw: (sent.append(a) or True, {})
            lines, st = k.run([self.entry], st, now=now + 120)
            self.assertEqual(len(sent), 2, "the next check sends it")
            self.assertEqual(st[self.entry["target"]]["restart_seen"], now - 2)
        finally:
            for n, f in saved.items():
                setattr(k, n, f)

    def test_restart_waits_for_working_sessions(self):
        t = Path(tempfile.mkdtemp())
        (t / "bin").mkdir()
        make_stub((t / "bin" / "herdr"), TIMED_HERDR.format(python=sys.executable))
        (t / "bin" / "world.json").write_text(json.dumps({
            "agents": [dict(self.idle, tab_id="w1:t1", agent_status="working", workspace_id="w1"),
                       {"pane_id": "w9:p1", "agent_status": "working", "tab_id": "w9:t1"}],
            "tabs": [{"tab_id": "w1:t1", "label": "loop"}, {"tab_id": "w9:t1", "label": "grooveherdr"}],
            "workspaces": [{"workspace_id": "w1", "label": "Area one"}], "screens": {}}))
        env = dict(os.environ, PATH=bin_path(t / "bin"), HERDR_PANE_ID="w9:p1",
                   HERDR_PLUGIN_STATE_DIR=str(t))
        run = lambda *a: subprocess.run([sys.executable, str(SCRIPTS / "restart_herdr.py"), "--dry-run"] + list(a),  # noqa: E731
                                        capture_output=True, text=True, env=env)
        r = run()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("1 session is working: loop in Area one", r.stdout, "not the one running the restart")
        self.assertIn("/loop, scheduled wake-ups", r.stdout)
        self.assertIn("would stop", run("--force").stdout)


class Coordination(unittest.TestCase):
    """Sessions answer the grooveherdr; prompts wait for a session to be idle; coordination in flight is kept."""

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        self.t = Path(tempfile.mkdtemp())
        for d in ("bin", "cfg", "state"):
            (self.t / d).mkdir()
        make_stub((self.t / "bin" / "herdr"), TIMED_HERDR.format(python=sys.executable))
        self.env = dict(os.environ, PATH=bin_path(self.t / "bin"),
                        HERDR_PLUGIN_CONFIG_DIR=str(self.t / "cfg"), HERDR_PLUGIN_STATE_DIR=str(self.t / "state"),
                        HERDR_PANE_ID="w2:p1")

    def world(self, coordinator="idle", screen="\u276f\xa0"):
        (self.t / "bin" / "world.json").write_text(json.dumps({
            "agents": [{"pane_id": "w9:p1", "name": "grooveherdr", "tab_id": "w9:t1", "workspace_id": "w9",
                        "agent_status": coordinator, "interactive_ready": True},
                       {"pane_id": "w2:p1", "name": "two", "tab_id": "w2:t1", "workspace_id": "w2",
                        "agent_status": "working", "interactive_ready": True}],
            "tabs": [{"tab_id": "w9:t1", "label": "chat", "workspace_id": "w9"},
                     {"tab_id": "w2:t1", "label": "coordinator", "workspace_id": "w2"}],
            "workspaces": [{"workspace_id": "w2", "label": "Area two"}, {"workspace_id": "w9", "label": "grooveherdr"}],
            "screens": {"w9:p1": screen}}))

    def script(self, name, *args):
        return subprocess.run([sys.executable, str(SCRIPTS / name)] + list(args), capture_output=True, text=True,
                              env=self.env)

    def prompts(self):
        log = self.t / "bin" / "calls.log"
        return [json.loads(l)[2:] for l in log.read_text().splitlines() if json.loads(l)[:2] == ["agent", "prompt"]] \
            if log.exists() else []

    def test_a_session_answers_the_grooveherdr(self):
        self.world()
        r = self.script("relay.py", "reply", "Ready for the upgrade now.\nThe run has finished.")
        self.assertEqual(r.returncode, 0, r.stderr)
        (pane, text), = self.prompts()
        self.assertEqual(pane, "w9:p1")
        self.assertRegex(text, r"^From the session in coordinator \(Area two\), \d{4}-\d\d-\d\d \d\d:\d\d, not from the user:\n"
                               r"> Ready for the upgrade now\.\n> The run has finished\.$")
        self.world(coordinator="blocked")
        self.assertIn("asking the user something", self.script("relay.py", "reply", "x").stderr)
        self.world(screen="\u276f\xa0half typed")
        self.assertIn("typing in the grooveherdr's input", self.script("relay.py", "reply", "x").stderr)
        self.assertEqual(len(self.prompts()), 1)

    def test_a_relayed_message_says_how_to_answer(self):
        self.world()
        run = self.t / "cfg" / RUN
        run.write_text("#!/bin/sh\n")
        r = self.script("relay.py", "send", "--to", "Area two/coordinator", "--said", "Stop at ten.", "--record", "none")
        self.assertEqual(r.returncode, 0, r.stderr)
        text = self.prompts()[0][1]
        self.assertTrue(text.endswith(
            "To answer the grooveherdr, send a message to the session named `grooveherdr` with Claude Code's session "
            "messaging (SendMessage). If you can't, run: {} relay.py reply \"<your answer>\"".format(
                " ".join('"{}"'.format(x) for x in run_argv(run)))), text)
        run.unlink()
        self.script("relay.py", "send", "--to", "Area two/coordinator", "--said", "Again.", "--record", "none")
        self.assertTrue(self.prompts()[1][1].endswith("session messaging (SendMessage)."),
                        "without grooveherdr's runner, session messaging alone")

    def test_a_prompt_for_when_a_session_is_idle(self):
        import timed
        entry = {"id": "t1", "at": "22:00", "when": "idle", "to": "coordinator", "said": "Upgrade window: go.",
                 "said_at": "2026-12-09 18:00", "by": "the user", "record": "none", "adds": "",
                 "not_before": datetime(2026, 12, 9, 22, 0).timestamp(),
                 "expires": datetime(2026, 12, 10, 18, 0).timestamp()}
        idle = {"pane_id": "w2:p1", "agent_status": "idle", "interactive_ready": True}
        working = dict(idle, agent_status="working")
        decide = lambda agent, now, st=None, e=None: timed.decide(e or entry, agent, "", st, now)  # noqa: E731
        self.assertEqual(decide(idle, datetime(2026, 12, 9, 21, 30))[0][0], None, "not before 22:00")
        self.assertEqual(decide(working, datetime(2026, 12, 9, 22, 30))[0][0], "hold", "waits for it to be idle")
        (action, text), st = decide(idle, datetime(2026, 12, 10, 0, 40))
        self.assertEqual(action, "send", "past midnight still counts: it isn't a daily time")
        self.assertTrue(text.startswith("Sent once coordinator was idle, after 22:00.\nFrom the user, 2026-12-09 18:00:\n"
                                        "> Upgrade window: go."), text)
        self.assertEqual(decide(idle, datetime(2026, 12, 10, 1, 0), st)[0][0], None, "once")
        self.assertEqual(decide(working, datetime(2026, 12, 10, 19, 0))[0][0], "notify", "given up once it expires")
        anytime = dict(entry, at="", not_before=None)
        self.assertEqual(decide(idle, datetime(2026, 12, 9, 9, 0), e=anytime)[0][0], "send", "no --at: as soon as idle")
        r = self.script("timed.py", "add", "--when-idle", "--at", "22:00", "--to", "coordinator", "--said", "Go.",
                        "--record", "none")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("once, when coordinator is idle, after 22:00", r.stdout)
        added = json.loads((self.t / "cfg" / "watch.json").read_text())["timed"][0]
        self.assertEqual((added["when"], added["at"]), ("idle", "22:00"))
        first = datetime.fromtimestamp(added["not_before"])
        self.assertEqual((first.hour, first.minute), (22, 0))
        self.assertTrue(0 < added["not_before"] - time.time() <= 86400, "the next 22:00")
        self.assertIn("when idle", self.script("timed.py", "list").stdout)

    def test_pending_coordination_survives_and_comes_due_once(self):
        r = self.script("watch.py", "pending", "add", "upgrade window agreed for after its run", "--with",
                        "Area two/coordinator", "--until", "+90m")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("p1  upgrade window agreed for after its run · with Area two/coordinator · by ", r.stdout)
        self.script("watch.py", "pending", "add", "waiting for the export to finish")
        self.assertEqual(len(json.loads(self.script("watch.py", "pending", "list", "--json").stdout)), 2)
        import watch
        saved = os.environ.get("HERDR_PLUGIN_STATE_DIR")
        os.environ["HERDR_PLUGIN_STATE_DIR"] = str(self.t / "state")
        try:
            self.assertEqual(watch.pending_due(time.time()), [], "not yet")
            later = time.time() + 2 * 3600
            self.assertEqual(watch.pending_due(later),
                             ["pending due: p1 upgrade window agreed for after its run (with Area two/coordinator)"])
            self.assertEqual(watch.pending_due(later + 120), [], "once")
        finally:
            os.environ["HERDR_PLUGIN_STATE_DIR"] = saved
        hook = subprocess.run([sys.executable, str(HERDR / "hooks" / "coordination.py")], capture_output=True,
                              text=True, input="{}", env=dict(self.env, CLAUDE_PLUGIN_ROOT=str(HERDR)))
        context = json.loads(hook.stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("- pending p1: upgrade window agreed for after its run (with Area two/coordinator), by ", context)
        self.assertIn("- pending p2: waiting for the export to finish", context)
        self.assertIn("done: p1", self.script("watch.py", "pending", "done", "p1", "--note", "upgraded").stdout)
        self.script("watch.py", "pending", "done", "p2")
        hook = subprocess.run([sys.executable, str(HERDR / "hooks" / "coordination.py")], capture_output=True,
                              text=True, input="{}", env=dict(self.env, CLAUDE_PLUGIN_ROOT=str(HERDR)))
        self.assertEqual(hook.stdout, "", "nothing in flight: nothing said")

    def test_before_a_compaction_the_summary_keeps_whats_agreed(self):
        """#164: the grooveherdr's agreements with sessions survive the summary, pending items by ID."""
        self.world()
        self.script("watch.py", "pending", "add", "upgrade window agreed for after its run", "--with",
                    "Area two/coordinator")
        payload = json.dumps({"hook_event_name": "PreCompact", "trigger": "auto", "session_id": "s"})
        hook = subprocess.run([sys.executable, str(HERDR / "hooks" / "coordination.py")], capture_output=True,
                              text=True, input=payload, env=dict(self.env, CLAUDE_PLUGIN_ROOT=str(HERDR)))
        self.assertEqual(hook.returncode, 0, hook.stderr)
        self.assertFalse(hook.stdout.lstrip().startswith("{"), "plain text: the summary's instructions")
        self.assertIn("doesn't have yet", hook.stdout)
        self.assertIn("`watch.py pending add`", hook.stdout)
        self.assertIn("p1 (upgrade window agreed for after its run)", hook.stdout)
        self.assertIn("verbatim", hook.stdout)
        self.script("watch.py", "pending", "done", "p1")
        hook = subprocess.run([sys.executable, str(HERDR / "hooks" / "coordination.py")], capture_output=True,
                              text=True, input=payload, env=dict(self.env, CLAUDE_PLUGIN_ROOT=str(HERDR)))
        self.assertIn("no pending items are open now", hook.stdout, "the agreements part stays: it's what's at risk")
        entries = json.loads((HERDR / "hooks" / "hooks.json").read_text())["hooks"]["PreCompact"]
        self.assertEqual([e.get("matcher") for e in entries], [None], "manual, auto and idle compaction alike")

    def test_the_hook_is_registered(self):
        hooks = json.loads((HERDR / "hooks" / "hooks.json").read_text())["hooks"]["SessionStart"][0]
        self.assertIn("compact", hooks["matcher"])
        script = re.search(r"\$\{CLAUDE_PLUGIN_ROOT\}/(hooks/[\w.-]+)", hooks["hooks"][0]["command"]).group(1)
        self.assertTrue((HERDR / script).is_file())

    def test_every_hook_script_is_registered(self):
        """#91: 0.15.0 put coordination.py in hooks.json in place of home-guard.py, and the home guard stopped."""
        text = (HERDR / "hooks" / "hooks.json").read_text(encoding="utf-8")
        for f in sorted((HERDR / "hooks").glob("*.py")):
            with self.subTest(hook=f.name):
                self.assertIn('"${{CLAUDE_PLUGIN_ROOT}}/hooks/{}"'.format(f.name).replace('"', '\\"'), text)


class ShapeFixture(unittest.TestCase):
    """shape.py's fixture: two groovespaces with sessions in several spaces, transcripts, keep-alive and timed."""

    NOW = 1_800_000_000.0

    def setUp(self):
        self.t = Path(tempfile.mkdtemp())
        t = self.t
        make_repo(t / "notes", "---\ngroove-version: 2.8.1\n---\n")
        make_repo(t / "api", "---\ngroove-version: 2.8.1\n---\n")
        tasks = t / "notes" / ".groove" / "tasks" / "tasks"
        tasks.mkdir(parents=True)
        (tasks / "nt-0012 - Open one.md").write_text("---\nid: NT-0012\ntitle: Open one\nstatus: In Progress\n---\n")
        (tasks / "nt-0003 - Done one.md").write_text("---\nid: NT-0003\ntitle: Done one\nstatus: Done\n---\n")
        agent = lambda pane, tab, space, state: {"pane_id": pane, "tab": tab, "workspace": space, "state": state,  # noqa: E731
                                                 "name": tab.lower()}
        report = {"herdr": {"space_labels": ["notes", "notes-planning", "scratch", "api-main", "elsewhere"]},
                  "groovespaces": [
                      {"name": "notes", "path": str(t / "notes"), "agents_detail": [
                          agent("w1:p1", "lead", "notes", "idle"),
                          agent("w1:p2", "NT-0012", "notes", "working"),
                          agent("w1:p3", "NT-0003", "notes", "idle"),
                          agent("w2:p1", "week-prep", "notes-planning", "idle"),
                          agent("w2:p2", "old-draft", "notes-planning", "idle")]},
                      {"name": "api", "path": str(t / "api"), "agents_detail": [
                          agent("w3:p1", "main", "api-main", "idle"),
                          agent("w4:p1", "spike", "elsewhere", "idle")]}],
                  "other_agents": [agent("w5:p1", "scratchpad", "scratch", "idle"),
                                   agent("w5:p2", "fresh-reply", "scratch", "done")]}
        (t / "report.json").write_text(json.dumps(report))
        projects = t / "claude" / "projects" / "-x"
        projects.mkdir(parents=True)
        agents = []
        for pane, days in (("w1:p1", 0.1), ("w1:p2", 0.01), ("w1:p3", 5), ("w2:p1", 4), ("w2:p2", 6), ("w3:p1", 0.2),
                           ("w4:p1", 0.5), ("w5:p1", 9), ("w5:p2", 9)):
            sid = "s-" + pane.replace(":", "-")
            f = projects / (sid + ".jsonl")
            f.write_text("{}\n")
            os.utime(f, (self.NOW - days * 86400,) * 2)
            agents.append({"pane_id": pane, "agent_session": {"value": sid}})
        (t / "agents.json").write_text(json.dumps({"result": {"agents": agents}}))
        cfg = t / "cfg"
        cfg.mkdir()
        beat = t / "beat"
        beat.write_text("x")
        os.utime(beat, (self.NOW - 240,) * 2)
        (cfg / "watch.json").write_text(json.dumps({
            "keep_alive": [{"target": "outreach", "heartbeat": str(beat), "stale": 30}],
            "timed": [{"id": "t4", "at": "15:00", "when": "days", "days": "fri", "to": "week-prep", "said": "Plan."},
                      {"id": "t5", "at": "15:00", "when": "2026-12-18", "to": "week-prep",
                       "said": "Next week's plan by Friday."}]}))
        self.env = dict(os.environ, HERDR_PLUGIN_CONFIG_DIR=str(cfg))

    def shape(self, *args):
        r = subprocess.run([sys.executable, str(SCRIPTS / "shape.py")] + list(args) +
                           ["--report", str(self.t / "report.json"), "--agents", str(self.t / "agents.json"),
                            "--claude-dir", str(self.t / "claude"), "--now", str(self.NOW)],
                           capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout



class Shape(ShapeFixture):
    """shape.py (#121): "show me my setup" and "suggest a layout", proposals only."""

    def test_show_is_one_picture(self):
        out = self.shape("show")
        self.assertIn("notes ({}) · spaces: notes, notes-planning · roles: not set".format(
            str((self.t / "notes")).replace(os.path.expanduser("~"), "~")), out)
        self.assertRegex(out, r"NT-0012\s+worker\s+● working")
        self.assertRegex(out, r"week-prep\s+○ idle · timed fri 15:00, 2026-12-18 15:00 · last active 4 days ago")
        self.assertIn("outside groovespaces\n  scratch\n    scratchpad", out)
        self.assertIn("kept going: outreach (heartbeat 4 min ago, no session)", out)
        self.assertIn("timed prompts: t4 fri 15:00 → week-prep; t5 2026-12-18 15:00 → week-prep", out)
        data = json.loads(self.shape("show", "--json"))
        self.assertEqual(data["groovespaces"][0]["open_tasks"], ["NT-0012"])

    def test_roles_show_and_a_missing_coordinator_is_proposed(self):
        """#119's roles: a session's role in the picture, and a groovespace with sessions but no coordinator."""
        index = self.t / "notes" / ".groove" / "index.md"
        index.write_text("---\ngroove-version: 2.8.1\nroles:\n  coordinator: lead\n  desks: [week-prep]\n---\n")
        report = json.loads((self.t / "report.json").read_text())
        for g in report["groovespaces"]:  # collect() gives every groovespace its roles since #119
            g["roles"] = {"coordinator": ["lead"] if g["name"] == "notes" else [], "loops": [],
                          "desks": ["week-prep"] if g["name"] == "notes" else []}
        (self.t / "report.json").write_text(json.dumps(report))
        out = self.shape("show")
        self.assertIn("roles: coordinator lead", out)
        self.assertRegex(out, r"lead\s+coordinator\s+○ idle")
        self.assertRegex(out, r"week-prep\s+desk\s+○ idle")
        found = json.loads(self.shape("suggest", "--json"))
        coordinators = [x for x in found if x["kind"] == "coordinator"]
        self.assertEqual(len(coordinators), 1, "notes has one; api has sessions and none")
        self.assertIn("name a coordinator for api, such as main (roles.py set api coordinator main)",
                      coordinators[0]["change"])

    def test_suggest_proposes_and_says_why(self):
        found = json.loads(self.shape("suggest", "--json"))
        changes = {(x["kind"], x["change"]) for x in found}
        self.assertIn(("close", "close the tab notes-planning/old-draft"), changes, "idle 6 days, nothing keeps it")
        self.assertIn(("close", "close the tab scratch/scratchpad"), changes, "outside groovespaces too")
        self.assertNotIn("fresh-reply", str(changes), "an unread turn isn't idle: nobody has looked at it yet")
        self.assertNotIn(("close", "close the tab notes-planning/week-prep"), changes, "a timed prompt goes to it")
        self.assertIn(("park", "park notes/NT-0003 (/groove:session-park NT-0003 in notes)"), changes)
        self.assertNotIn("park notes/NT-0012", str(changes), "its task is still open")
        gather = [x for x in found if x["kind"] == "gather"]
        self.assertEqual([x["change"] for x in gather], ["gather api's sessions into the space api-main: move "
                                                         "elsewhere/spike"],
                         "notes' spaces are named after it: focus areas, left alone")
        weekly = [x for x in found if x["kind"] == "weekly"]
        self.assertEqual(len(weekly), 1)
        self.assertIn("make t5 weekly: timed.py add --days fri --at 15:00 --to week-prep", weekly[0]["change"])
        self.assertTrue(any(x["kind"] == "keep-alive" and "outreach" in x["change"] for x in found))
        self.assertIn("— idle, last active 6 days ago", self.shape("suggest"), "text: each change with its reason")


def usage_line(model, tokens, **extra):
    """A transcript's assistant reply with its usage, as Claude Code writes it."""
    return json.dumps(dict({"type": "assistant", "message": {"model": model, "role": "assistant", "content": [], "usage": {
        "input_tokens": 10, "cache_read_input_tokens": tokens - 1010, "cache_creation_input_tokens": 500,
        "output_tokens": 500}}}, **extra))


class Compaction(unittest.TestCase):
    """compaction.py (#161): the window and idle compaction a folder's settings give a session, and setting them."""

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        import compaction
        self.c = compaction
        self.t = Path(tempfile.mkdtemp())
        self.user = self.t / "claude"
        self.user.mkdir()
        self.folder = self.t / "notes"
        (self.folder / ".claude").mkdir(parents=True)

    def write(self, path, data):
        Path(path).write_text(json.dumps(data))

    def window(self, model="claude-haiku-5-5"):
        r = self.c.resolved(str(self.folder), model, str(self.user))
        return r["window"], r["window_from"]

    def test_sizes(self):
        for given, want in (("200k", 200000), ("1m", 1000000), ("400000", 400000), ("250", 250000), ("auto", "auto"),
                            ("1.5M", 1500000), (300000, 300000)):
            self.assertEqual(self.c.parse_tokens(given), want, given)
        for bad in ("99k", "50", "lots", ""):
            with self.assertRaises(ValueError, msg=bad):
                self.c.parse_tokens(bad)
        self.assertEqual([self.c.tokens(n) for n in (812345, 1000000, 1200000)], ["812k", "1M", "1.2M"])

    def test_settings_files_as_claude_code_reads_them(self):
        """The cases checked against Claude Code 2.1.351 (/context in a scratch folder, the user's file pinning 1M)."""
        self.write(self.user / "settings.json", {"modelSettings": {"claude-haiku-5-5": {"autoCompactWindow": 1000000,
                                                                                        "effortLevel": "high"}}})
        local, project = self.folder / ".claude" / "settings.local.json", self.folder / ".claude" / "settings.json"
        self.assertEqual(self.window(), (1000000, "user"))
        self.write(local, {"modelSettings": {"claude-haiku-5-5": {"autoCompactWindow": 200000}}})
        self.assertEqual(self.window(), (200000, "local"))
        local.unlink()
        self.write(project, {"autoCompactWindow": 300000})
        self.assertEqual(self.window(), (300000, "project"), "a closer file's top level beats the user's per-model value")
        self.write(project, {"modelSettings": {"claude-haiku-5-5": {"effortLevel": "low"}}})
        self.assertEqual(self.window(), (1000000, "user"), "an entry with no window leaves it to the next file")
        self.write(project, {"modelSettings": {"claude-haiku-5-5": {"autoCompactWindow": 300000}}})
        self.write(local, {"modelSettings": {"claude-haiku-5-5": {"autoCompactWindow": 250000}}})
        self.assertEqual(self.window(), (250000, "local"), "local before project")
        local.unlink()
        self.write(project, {"modelSettings": {"claude-opus-5-5": {"autoCompactWindow": 300000}}})
        self.assertEqual(self.window(), (1000000, "user"), "another model's entry")
        self.write(project, {"modelSettings": {"claude-haiku-5-5": {"autoCompactWindow": "auto"}}})
        self.assertEqual(self.window(), ("auto", "project"))
        self.write(project, {"autoCompactWindow": 300000, "modelSettings": {"claude-haiku-5-5": {
            "autoCompactWindow": 500000}}})
        self.assertEqual(self.window("claude-haiku-5-5[1m]"), (500000, "project"),
                         "within one file the model's entry wins, and [1m] is the same model")
        project.unlink()
        self.assertEqual(self.window("claude-sonnet-5-5"), ("auto", "default"))

    def test_idle_compaction_is_on_unless_a_file_says_off(self):
        self.assertEqual(self.c.resolved(str(self.folder), "", str(self.user))["idle"], True)
        self.write(self.user / "settings.json", {"idleCompaction": False})
        r = self.c.resolved(str(self.folder), "", str(self.user))
        self.assertEqual((r["idle"], r["idle_from"]), (False, "user"))
        self.write(self.folder / ".claude" / "settings.local.json", {"idleCompaction": True})
        r = self.c.resolved(str(self.folder), "", str(self.user))
        self.assertEqual((r["idle"], r["idle_from"]), (True, "local"))

    def test_context_is_the_last_replys_tokens(self):
        tx = self.t / "s.jsonl"
        tx.write_text("\n".join([usage_line("claude-opus-5-5", 300000), usage_line("claude-opus-5-5", 812000),
                                  usage_line("claude-haiku-5-5", 50000, isSidechain=True),
                                  usage_line("<synthetic>", 5), '{"type":"user","message":{"content":"hi"}}']) + "\n")
        self.assertEqual(self.c.context_of(str(tx)), ("claude-opus-5-5", 812000))
        self.assertEqual(self.c.context_of(str(self.t / "missing.jsonl")), ("", None))

    def cli(self, *args):
        # no global git ignore from this machine: Claude Code adds **/.claude/settings.local.json to it
        env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, XDG_CONFIG_HOME=str(self.t / "xdg"))
        return subprocess.run([sys.executable, str(SCRIPTS / "compaction.py")] + list(args) +
                              ["--claude-dir", str(self.user)], capture_output=True, text=True, env=env)

    def test_set_writes_the_folder_and_keeps_it_out_of_git(self):
        shutil.rmtree(self.folder)
        make_repo(self.folder, "---\ngroove-version: 3.1.0\n---\n")
        local = self.folder / ".claude" / "settings.local.json"
        local.parent.mkdir()
        self.write(local, {"permissions": {"allow": ["Bash(ls)"]},
                           "modelSettings": {"claude-opus-5-5": {"autoCompactWindow": 900000}}})
        r = self.cli("set", str(self.folder), "--window", "200k", "--idle", "on", "--dry-run")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("would set autoCompactWindow: 200000", r.stdout)
        self.assertIn("claude-opus-5-5", json.loads(local.read_text())["modelSettings"], "a dry run writes nothing")
        r = self.cli("set", str(self.folder), "--window", "200k", "--idle", "on")
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(local.read_text())
        self.assertEqual(data, {"permissions": {"allow": ["Bash(ls)"]}, "autoCompactWindow": 200000,
                                "idleCompaction": True}, "its own per-model window would beat it: removed")
        self.assertIn("per-model windows removed (claude-opus-5-5)", r.stdout)
        self.assertIn("kept out of git", r.stdout)
        self.assertEqual(self.c.resolved(str(self.folder), "claude-opus-5-5", str(self.user))["window"], 200000)
        self.assertEqual(subprocess.run(["git", "-C", str(self.folder), "status", "--porcelain"], capture_output=True,
                                        text=True).stdout, "", "git doesn't see it")
        again = self.cli("set", str(self.folder), "--window", "default")
        self.assertNotIn("kept out of git", again.stdout, "ignored already: nothing added twice")
        self.assertNotIn("autoCompactWindow", json.loads(local.read_text()))
        check = self.cli("check", str(self.folder))
        self.assertIn("auto-compact window auto (400k) (default settings), idle compaction on (local settings)",
                      check.stdout)

    def test_set_refuses_what_claude_code_wouldnt_take(self):
        self.assertIn("at least 100k", self.cli("set", str(self.folder), "--window", "50k").stderr)
        self.assertIn("needs --window, --idle", self.cli("set", str(self.folder)).stderr)
        (self.folder / ".claude" / "settings.local.json").write_text("[1, 2]")
        self.assertIn("isn't a JSON object", self.cli("set", str(self.folder), "--idle", "on").stderr)
        self.assertIn("no groovespace or folder called nowhere", self.cli("set", "nowhere", "--idle", "on",
                                                                          "--registry", str(self.t / "r.json")).stderr)


class RecommendedSetup(ShapeFixture):
    """shape.py recommend: the defaults grooveherdr stands for, pushed until followed or dismissed. The grooveboard
    comes with grooveherdr, so it can't be dismissed."""

    def config(self, text):
        path = self.t / "config.toml"
        path.write_text(text)
        return ["--herdr-config", str(path)]

    def recommend(self, *args):
        return json.loads(self.shape("recommend", "--json", *args))

    def test_the_grooveboard_comes_first_until_its_on(self):
        sys.path.insert(0, str(SCRIPTS))
        import setup
        mine = "{}\n[ui.sidebar.agents]\nrows = []\n{}\n".format(setup.BEGIN, setup.END)
        found = self.recommend(*self.config(""))
        self.assertEqual(found[0]["key"], "grooveboard")
        self.assertIn("setup.py install", found[0]["change"], "not set up in herdr at all")
        self.assertNotIn("grooveboard", [x["key"] for x in self.recommend(*self.config(mine))], "it's on")
        other = 'x = 1\n[ui.sidebar.agents]\nrows = [\n  ["agent"],\n]\n' + mine.replace("[ui.sidebar.agents]\nrows = []\n", "")
        self.assertIn("setup.py sidebar on --replace", self.recommend(*self.config(other))[0]["change"])
        settings = json.loads((self.t / "cfg" / "watch.json").read_text())
        (self.t / "cfg" / "watch.json").write_text(json.dumps(dict(settings, sidebar=False)))
        self.assertIn("turn the grooveboard on (setup.py sidebar on)", self.recommend(*self.config(mine))[0]["change"],
                      "turned off by the user: still recommended")
        p = subprocess.run([sys.executable, str(SCRIPTS / "shape.py"), "dismiss", "grooveboard"], capture_output=True,
                           text=True, env=self.env)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("comes with grooveherdr", p.stderr)

    def test_defaults_in_order_and_not_for_me_is_kept(self):
        found = self.recommend()
        kinds = [x["kind"] for x in found]
        self.assertEqual(kinds, sorted(kinds, key=lambda k: ["grooveboard", "groovespace", "home", "gather",
                                                              "coordinator", "compact", "idle-compact"].index(k)))
        self.assertTrue({"gather", "coordinator"} <= set(kinds), kinds)
        self.assertFalse({"close", "park", "weekly", "keep-alive"} & set(kinds), "tidy-ups stay in suggest")
        self.assertIn("coordinator:api", [x["key"] for x in found])
        self.assertIn("not recommended again: coordinator:api", self.shape("dismiss", "coordinator:api"))
        self.assertNotIn("coordinator:api", [x["key"] for x in self.recommend()])
        self.shape("undismiss", "coordinator:api")
        self.assertIn("coordinator:api", [x["key"] for x in self.recommend()])
        text = self.shape("recommend")
        self.assertTrue(text.startswith("Recommended setup:\n1. "), text)
        self.assertIn("[coordinator:api]", text)

    def test_the_grooveherdrs_home_is_kept_to_it(self):
        """#171: a work session ran in the grooveherdr's home. Setup recommended nothing about where work goes."""
        report = json.loads((self.t / "report.json").read_text())
        notes = report["groovespaces"][0]
        notes["others_in_home"] = ["old-draft"]
        report["groovespaces"] = [notes]
        (self.t / "report.json").write_text(json.dumps(report))
        found = self.recommend("--home", notes["path"])
        by = {x["kind"]: x for x in found}
        self.assertIn("/grooveherdr:new", by["groovespace"]["change"], "the home is the only groovespace")
        self.assertIn("move old-draft out of the grooveherdr's home", by["home"]["change"])
        self.assertNotIn("coordinator", by, "the home's coordinator is the grooveherdr")
        self.assertNotIn("groovespace", [x["kind"] for x in self.recommend()], "with no home set, nothing to say")


class ShapeCompaction(ShapeFixture):
    """#161: suggest proposes a window per folder from its sessions' roles, and idle compaction where it's off."""

    def setUp(self):
        super().setUp()
        t = self.t
        report = json.loads((t / "report.json").read_text())
        notes, api = report["groovespaces"]
        for a in notes["agents_detail"]:  # a desk with a plain name
            if a["pane_id"] == "w2:p1":
                a["tab"], a["name"] = "planner", "planner"
        notes["roles"] = {"coordinator": ["lead"], "loops": ["old-draft"], "desks": ["planner"]}
        api["roles"] = {"coordinator": ["main"], "loops": [], "desks": []}
        (t / "report.json").write_text(json.dumps(report))
        (t / "claude" / "settings.json").write_text(json.dumps({"idleCompaction": False, "modelSettings": {
            "claude-opus-5-5": {"autoCompactWindow": 1000000}}}))
        for sid, model, n in (("s-w1-p1", "claude-opus-5-5", 150000), ("s-w2-p1", "claude-opus-5-5", 620000),
                              ("s-w2-p2", "claude-opus-5-5", 812000), ("s-w3-p1", "claude-haiku-5-5", 90000)):
            f = t / "claude" / "projects" / "-x" / (sid + ".jsonl")
            mtime = f.stat().st_mtime
            f.write_text(usage_line(model, n) + "\n")
            os.utime(f, (mtime, mtime))

    def test_show_names_each_sessions_context(self):
        self.assertRegex(self.shape("show"), r"old-draft\s+loop\s+○ idle · last active 6 days ago · 812k of 1M context")

    def test_suggest_proposes_windows_and_idle_compaction(self):
        found = json.loads(self.shape("suggest", "--json"))
        compact = [x for x in found if x["kind"] == "compact"]
        self.assertEqual(len(compact), 1, "api's coordinator is on auto (400k): nothing to propose")
        self.assertEqual(compact[0]["change"], "compact the sessions in notes at 200k (compaction.py set notes "
                                               "--window 200k)")
        reason = compact[0]["reason"]
        self.assertIn("a loop re-sends its whole context on every tick: ", reason)
        self.assertIn("old-draft (loop) has 812k in context, of a 1M window (user settings)", reason)
        self.assertIn("lead (coordinator), planner (desk) share the folder, so they compact at 200k too", reason)
        self.assertIn("a herdr restart resumes them all", reason)
        idle = [x for x in found if x["kind"] == "idle-compact"]
        idle = {x["change"]: x["reason"] for x in idle}
        notes = idle.pop("turn idle compaction on in notes (compaction.py set notes --idle on)")
        self.assertIn("it's off (user settings)", notes)
        self.assertIn("planner has 620k in context, idle 4 days", notes)
        self.assertEqual(list(idle), ["turn idle compaction on in api (compaction.py set api --idle on)"])
        self.assertNotIn("in context", list(idle.values())[0], "api's coordinator is small: no evidence to name")


class BoardPid(unittest.TestCase):
    """#95: a pid record for the board, for when herdr's process list has no command lines and the screen read fails."""

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        import board
        import space
        self.b, self.s = board, space
        self.saved = {k: os.environ.get(k) for k in ("HERDR_PLUGIN_STATE_DIR", "HERDR_PANE_ID")}
        os.environ["HERDR_PLUGIN_STATE_DIR"] = tempfile.mkdtemp()
        self.funcs = (space.herdr, space.herdr_text)

    def tearDown(self):
        self.s.herdr, self.s.herdr_text = self.funcs
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def world(self, names):
        """herdr's process-info with these foreground names and no command lines (as on Windows), and no screen."""
        self.s.herdr = lambda *a, **k: (0, {"result": {"process_info": {"foreground_processes": [
            {"name": n} for n in names]}}})
        self.s.herdr_text = lambda *a, **k: (1, "")

    def test_the_record_tells_a_live_board(self):
        os.environ["HERDR_PANE_ID"] = "w1:p2"
        self.b.record_pid(True)
        self.assertEqual(json.loads(Path(self.b.pid_path()).read_text()), {"w1:p2": os.getpid()})
        self.world(["python"])
        self.assertTrue(self.s.board_running("w1:p2"), "no argv, no screen: the record says it runs")
        self.assertFalse(self.s.board_running("w9:p9"), "another pane")
        windows = self.s.procs.WINDOWS
        try:
            self.s.procs.WINDOWS = False
            self.world(["zsh"])
            self.assertFalse(self.s.board_running("w1:p2"), "only a shell runs there: the board is gone, whatever the record")
            self.s.procs.WINDOWS = True
            self.world(["powershell"])
            self.assertTrue(self.s.board_running("w1:p2"), "Windows lists only the shell over a live board (#96)")
            self.assertFalse(self.s.board_running("w9:p9"), "Windows, another pane: no record, no header")
        finally:
            self.s.procs.WINDOWS = windows
        self.b.record_pid(False)
        self.assertEqual(json.loads(Path(self.b.pid_path()).read_text()), {})

    def test_a_dead_pid_doesnt_count(self):
        gone = subprocess.Popen([sys.executable, "-c", "pass"])
        gone.wait()
        Path(self.b.pid_path()).parent.mkdir(parents=True, exist_ok=True)
        Path(self.b.pid_path()).write_text(json.dumps({"w1:p2": gone.pid}))
        self.world(["python"])
        self.assertFalse(self.s.board_running("w1:p2"))


class RecapReads(unittest.TestCase):
    """#96: on Windows herdr repaints a pane whose `recent-unwrapped` lines are read, and the board read every session
    that way once a minute, so they all flickered. Recaps come from the visible screen, and a session whose recap is in
    isn't read again until it changes."""

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        import board
        self.b = board
        self.screens = {"w1:p1": "⏺ Done.\n\n※ recap: Shipped the fix. (turn off recaps in /config)\n", "w1:p2": "⏺ Still on it.\n"}
        self.reads = []

    def read(self, pane):
        self.reads.append(pane)
        return self.screens[pane]

    def report(self, state="idle", seq=1):
        return {"other_agents": [{"pane_id": p, "state": state, "completion_seq": seq} for p in ("w1:p1", "w1:p2")]}

    def test_a_found_recap_isnt_read_again_until_the_session_changes(self):
        r = self.b.Recaps(read=self.read)
        self.assertEqual(r.update(self.report(), full=True), {"w1:p1": "Shipped the fix.", "w1:p2": "Still on it."})
        self.reads.clear()
        r.update(self.report(), full=False)
        self.assertEqual(self.reads, [], "nothing changed: nothing read")
        r.update(self.report(), full=True)
        self.assertEqual(self.reads, ["w1:p2"], "a full refresh reads only the session still without a recap")
        self.reads.clear()
        r.update(self.report(seq=2), full=False)
        self.assertEqual(sorted(self.reads), ["w1:p1", "w1:p2"], "another turn finished: both read again")

    def test_an_earlier_turns_recap_isnt_the_recap(self):
        """#178: a recap printed after an earlier turn can still be on screen above the newer reply. It isn't the
        session's recap, and it doesn't stop the next full refresh from reading the pane for the new one."""
        self.screens["w1:p1"] = "\n".join([
            "⏺ Fixed.", "", "※ recap: Fixed the build. (turn off recaps in /config)", "",
            "> now bump the version", "", "⏺ Bumped to 1.2.", "", "❯ "])
        r = self.b.Recaps(read=self.read)
        self.assertEqual(r.update(self.report(), full=True)["w1:p1"], "Bumped to 1.2.", "the newer reply, not the old recap")
        self.screens["w1:p1"] = self.screens["w1:p1"].replace(
            "❯ ", "※ recap: Bumped to 1.2; ready to release. (turn off recaps in /config)\n\n❯ ")
        self.reads.clear()
        self.assertEqual(r.update(self.report(), full=True)["w1:p1"], "Bumped to 1.2; ready to release.")
        self.assertIn("w1:p1", self.reads, "no current recap yet: read again on the full refresh")
        self.reads.clear()
        r.update(self.report(), full=True)
        self.assertNotIn("w1:p1", self.reads, "now it's in: not read again until the session changes")

    def test_recaps_read_the_visible_screen(self):
        calls = []
        saved = self.b.herdr
        self.b.herdr = lambda *a, **k: (calls.append(a), (0, "※ recap: ok"))[1]
        try:
            self.assertEqual(self.b.Recaps().update(self.report(), full=True)["w1:p1"], "ok")
        finally:
            self.b.herdr = saved
        self.assertTrue(calls and all("visible" in c and "recent-unwrapped" not in c for c in calls), calls)


NEW_HERDR = """#!{python}
# A stand-in for herdr for newspace.py: world.json has panes, workspaces and the new session's screen. Every call is
# logged to calls.log, one JSON list per line.
import json, os, sys
here = os.path.dirname(os.path.abspath(__file__))
w = json.load(open(os.path.join(here, "world.json")))
args = sys.argv[1:]
with open(os.path.join(here, "calls.log"), "a") as f:
    f.write(json.dumps(args) + "\\n")
def out(result, code=0):
    print(json.dumps({{"result": result}}))
    sys.exit(code)
if args[:2] == ["pane", "list"]:
    out({{"panes": w.get("panes", [])}})
elif args[:2] == ["workspace", "list"]:
    out({{"workspaces": w.get("workspaces", [])}})
elif args[:2] == ["workspace", "create"] and w.get("fail_create"):
    print(json.dumps({{"error": {{"code": "internal", "message": "no room"}}}}))
    sys.exit(1)
elif args[:2] == ["workspace", "create"]:
    out({{"root_pane": {{"pane_id": "w9:p1"}}, "workspace": {{"workspace_id": "w9"}}, "tab": {{"tab_id": "w9:t1"}}}})
elif args[:2] == ["agent", "get"]:
    print(json.dumps({{"error": {{"code": "agent_not_found"}}}}))
    sys.exit(1)
elif args[:2] == ["agent", "start"]:
    print(json.dumps({{"error": {{"code": "agent_not_ready", "message": "blocked during startup"}}}}))
    sys.exit(1)
elif args[:2] == ["agent", "read"]:
    print(w.get("screen", ""))
else:
    out({{"type": "ok"}})
"""


CLAUDE_LOG = ('with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "claude.log"), "a") as f:\n'
              '    f.write(" ".join(sys.argv[1:]) + "\\n")')


class NewSpace(unittest.TestCase):
    """newspace.py sets up a new groovespace: folder, git, an identity the user picked, groove, the registry, a space."""

    # Claude Code's question in a folder it hasn't seen, as `herdr agent read` shows it (the prompt line left out)
    TRUST = ("Accessing workspace:\n /work/new\n Quick safety check: Is this a project you created or one you "
             "trust?\n ❯ No, exit\n   Yes, I trust this folder\n Enter to confirm · Esc to cancel")

    def setUp(self):
        self.t = Path(tempfile.mkdtemp(prefix="newspace-"))
        t = self.t
        self.bin = t / "bin"
        self.bin.mkdir()
        make_stub(self.bin / "herdr", NEW_HERDR.format(python=sys.executable))
        py_stub(self.bin / "claude", CLAUDE_LOG)
        self.world({"screen": self.TRUST})
        self.work = t / "work"
        self.work.mkdir()
        self.folder = self.work / "new"
        claude = t / "claude-config" / "plugins"
        claude.mkdir(parents=True)
        (claude / "installed_plugins.json").write_text(json.dumps({"version": 2, "plugins": {"groove@groove": [
            {"scope": "project", "projectPath": str(self.folder.resolve()), "installPath": str(ROOT)}]}}))
        (t / "config").mkdir()
        # USERPROFILE too: on Windows expanduser("~") reads it, not HOME
        self.env = dict(os.environ, PATH=bin_path(self.bin, rest=system_path()), HOME=str(t / "home"),
                        USERPROFILE=str(t / "home"),
                        CLAUDE_CONFIG_DIR=str(t / "claude-config"), HERDR_PLUGIN_CONFIG_DIR=str(t / "config"),
                        HERDR_PLUGIN_STATE_DIR=str(t / "state"), XDG_CACHE_HOME=str(t / "cache"),
                        GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", EMAIL="", GIT_CONFIG_COUNT="1",
                        GIT_CONFIG_KEY_0="user.useConfigOnly", GIT_CONFIG_VALUE_0="true")
        for k in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL",
                  "CLAUDE_PLUGIN_ROOT", "CLAUDE_PROJECT_DIR"):
            self.env.pop(k, None)
        # the module's socket with no server behind it: a herdr found anyway can't reach the real one
        self.env["HERDR_SOCKET_PATH"] = os.environ["HERDR_SOCKET_PATH"]

    def world(self, w):
        (self.bin / "world.json").write_text(json.dumps(w))

    def calls(self):
        log = self.bin / "calls.log"
        return [json.loads(l) for l in log.read_text().splitlines()] if log.exists() else []

    def new(self, *args, folder=None, temp=True):
        cmd = [sys.executable, str(SCRIPTS / "newspace.py"), str(folder or self.folder)] + list(args)
        return subprocess.run(cmd + (["--include-temp"] if temp else []), capture_output=True, text=True,
                              env=self.env)

    def test_refusals(self):
        home = self.t / "home"
        home.mkdir()
        self.assertEqual(self.new(folder=home).returncode, 2)
        (self.t / "config" / "space.json").write_text(json.dumps({"home": str(self.work.resolve())}))
        self.assertIn("grooveherdr's own home", self.new(folder=self.work).stdout)
        make_repo(self.t / "gs", "---\ngroove-version: 2.5.0\n---\n")
        r = self.new(folder=self.t / "gs" / "sub" / "new")
        self.assertEqual(r.returncode, 2)
        self.assertIn("inside the groovespace", r.stdout, "a folder that doesn't exist yet is checked too")
        self.assertFalse((self.t / "gs" / "sub").exists())
        r = self.new(temp=False)
        self.assertEqual(r.returncode, 2)
        self.assertIn("temp or cache", r.stdout)
        self.assertFalse(self.folder.exists(), "a refusal makes nothing")

    def test_the_identity_is_the_users_pick_then_everything_is_set_up(self):
        make_repo(self.t / "gs", "---\ngroove-version: 2.5.0\n---\n")  # in the registry, as t <t@example.com>
        git(self.t / "gs", "config", "user.email", "work@example.com")
        (self.t / "state").mkdir()
        (self.t / "state" / "groovespaces.json").write_text(json.dumps({"groovespaces": [str(self.t / "gs")]}))
        notes = self.work / "notes"
        notes.mkdir()
        git(notes, "init", "-q")
        git(notes, "config", "user.name", "Sam Example")
        git(notes, "config", "user.email", "sam@example.com")
        r = self.new()
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn("Ask the user which to commit as", r.stdout)
        self.assertIn("{}: Sam Example <sam@example.com>".format(notes), r.stdout)
        self.assertIn("t <work@example.com>", r.stdout, "the registry's groovespaces too")
        self.assertTrue((self.folder / ".git").is_dir())
        self.assertFalse((self.folder / ".groove").exists(), "nothing else until the user picks")
        self.assertFalse([c for c in self.calls() if c[:2] in (["workspace", "create"], ["agent", "start"])])

        r = self.new("--identity-from", str(notes))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("commits as Sam Example <sam@example.com>", r.stdout)
        out = subprocess.run(["git", "-C", str(self.folder), "log", "--format=%an <%ae>|%s"], capture_output=True,
                             text=True, env=self.env).stdout.strip()
        self.assertEqual(out.splitlines(), ["Sam Example <sam@example.com>|groove: new is the coordinator",
                                            "Sam Example <sam@example.com>|groove: the coordinator's role (grooveherdr new)",
                                            "Sam Example <sam@example.com>|groove: set up this repo (admin-install)"])
        self.assertIn("plugin install groove@groove --scope project", (self.bin / "claude.log").read_text())
        registry = json.loads((self.t / "state" / "groovespaces.json").read_text())
        self.assertIn(str(self.folder.resolve()), registry["groovespaces"])
        calls = self.calls()
        self.assertIn(["workspace", "create", "--cwd", str(self.folder.resolve()), "--label", "new", "--no-focus"],
                      calls)
        self.assertTrue(any(c[:3] == ["agent", "start", "new"] and "w9:p1" in c for c in calls))
        self.assertIn("ℹ trust:", r.stdout)
        self.assertIn("never answers it", r.stdout)
        self.assertFalse([c for c in calls if "send-keys" in c or "send-text" in c or c[:2] == ["agent", "prompt"]],
                         "Claude's trust question is the user's to answer")

        self.world({"panes": [{"pane_id": "w9:p1", "workspace_id": "w9", "cwd": str(self.folder.resolve())}]})
        r = self.new()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("no second one", r.stdout, "a re-run finishes, and makes no second space")

    def test_the_first_session_is_the_coordinator_unless_bare(self):
        """#120: a new groovespace starts with a default shape: its first session is its coordinator."""
        notes = self.work / "notes"
        notes.mkdir()
        git(notes, "init", "-q")
        git(notes, "config", "user.name", "Sam Example")
        git(notes, "config", "user.email", "sam@example.com")
        r = self.new("--identity-from", str(notes))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        calls = self.calls()
        self.assertIn(["tab", "rename", "w9:t1", "new"], calls, "its tab is named after the groovespace")
        start = next(c for c in calls if c[:3] == ["agent", "start", "new"])
        hello = start[start.index("--") + 1]
        self.assertIn("You're this groovespace's coordinator (new)", hello)
        self.assertIn("introduce yourself", hello.lower(), "its first turn says what it's for and what to ask it")
        identity = (self.folder / ".groove" / "IDENTITY.md").read_text()
        self.assertIn("## Coordinator\n\nThis groovespace's coordinator is the session in the `new` tab", identity)
        self.assertIn("session messaging", identity)
        log = subprocess.run(["git", "-C", str(self.folder), "log", "--format=%s"], capture_output=True, text=True,
                             env=self.env).stdout
        self.assertIn("groove: the coordinator's role (grooveherdr new)", log)
        self.assertIn("✓ roles: new is the coordinator", r.stdout)
        sys.path.insert(0, str(SCRIPTS))
        import common
        self.assertEqual(common.roles_of(str(self.folder))["coordinator"], ["new"], "recorded in .groove/index.md (#119)")

    def test_no_identity_commits_nothing_and_says_why(self):
        """#127: with no identity the Coordinator section was committed anyway, under the author git makes up on macOS,
        as the repo's first commit. #129: the role's line read ✓ though it wasn't committed."""
        env = {k: v for k, v in self.env.items() if not k.startswith("GIT_CONFIG_") or k == "GIT_CONFIG_GLOBAL"}
        env.update(GIT_CONFIG_NOSYSTEM="1")  # no useConfigOnly: git may make an author up, as on macOS
        r = subprocess.run([sys.executable, str(SCRIPTS / "newspace.py"), str(self.folder), "--no-identity",
                            "--include-temp"], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("ℹ IDENTITY.md: a Coordinator section, not committed (no git identity)", r.stdout)
        self.assertIn("ℹ roles: new is the coordinator, not committed (no git identity)", r.stdout)
        self.assertNotIn("✓ roles", r.stdout)
        self.assertNotEqual(subprocess.run(["git", "-C", str(self.folder), "rev-parse", "-q", "--verify", "HEAD"],
                                           capture_output=True, env=env).returncode, 0, "no commit at all")
        sys.path.insert(0, str(SCRIPTS))
        import common
        saved = {k: os.environ.get(k) for k in ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM", "EMAIL",
                                                 "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL")}
        try:
            os.environ.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", EMAIL="")
            for k in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
                os.environ.pop(k, None)
            self.assertFalse(common.has_identity(str(self.folder)), "whatever git would make up")
            git(self.folder, "config", "user.email", "me@example.com")
            self.assertTrue(common.has_identity(str(self.folder)))
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def test_no_session_no_shape(self):
        """#128: the shape describes a session, so it's written only once one was started: herdr missing,
        --no-space and a failed space all leave IDENTITY and roles: alone, and say how to add it later."""
        sys.path.insert(0, str(SCRIPTS))
        import common
        nobin = self.t / "nobin"
        nobin.mkdir()
        py_stub(nobin / "claude", CLAUDE_LOG)
        cases = {"--no-space": (["--no-space"], self.env, {"screen": self.TRUST}),
                 "herdr missing": ([], dict(self.env, PATH=bin_path(nobin, rest=system_path())), {"screen": self.TRUST}),
                 "failed space": ([], self.env, {"screen": self.TRUST, "fail_create": True})}
        for i, (why, (args, env, world)) in enumerate(cases.items()):
            with self.subTest(why=why):
                folder = self.work / "case{}".format(i)
                self.world(world)
                r = subprocess.run([sys.executable, str(SCRIPTS / "newspace.py"), str(folder), "--no-identity",
                                    "--include-temp"] + args, capture_output=True, text=True, env=env)
                self.assertIn(r.returncode, (0, 1), r.stderr)
                self.assertNotIn("## Coordinator", (folder / ".groove" / "IDENTITY.md").read_text())
                self.assertEqual(common.roles_of(str(folder))["coordinator"], [])
                self.assertIn("ℹ shape: no Claude session was started here", r.stdout)
                self.assertIn('"make the case{} tab the coordinator of case{}"'.format(i, i), r.stdout)

    def test_bare_keeps_todays_behaviour(self):
        r = self.new("--no-identity", "--bare")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        calls = self.calls()
        self.assertFalse([c for c in calls if c[:2] == ["tab", "rename"]])
        start = next(c for c in calls if c[:2] == ["agent", "start"])
        self.assertNotIn("--", start, "no opening prompt")
        self.assertNotIn("## Coordinator", (self.folder / ".groove" / "IDENTITY.md").read_text())

    def test_no_identity_goes_on_without_committing(self):
        r = self.new("--no-identity", "--no-space")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("no git identity here", r.stdout)
        self.assertTrue((self.folder / ".groove" / "index.md").is_file())
        self.assertNotEqual(subprocess.run(["git", "-C", str(self.folder), "rev-parse", "-q", "--verify", "HEAD"],
                                           capture_output=True, env=self.env).returncode, 0)
        self.assertFalse([c for c in self.calls() if c[:2] == ["workspace", "create"]])

    def test_a_label_another_folder_has_is_refused(self):
        self.world({"workspaces": [{"workspace_id": "w2", "label": "New"}]})
        r = self.new("--no-identity")
        self.assertEqual(r.returncode, 2)
        self.assertIn("--label", r.stdout)
        self.assertFalse(self.folder.exists(), "refused before anything is made")
        self.assertFalse([c for c in self.calls() if c[:2] == ["workspace", "create"]])


# ---------------------------------------------------------------- dreams and groovehub (0.33.0)

# A stand-in groove 4.0: dream.py, groovehub.py and task.py that log how they were called (calls.log beside them,
# one JSON line each: argv, cwd, CLAUDE_PROJECT_DIR) and answer as groove does. `due` exits 0 unless the
# groovespace has .groove/not-due.
FAKE_GROOVE_SCRIPT = """import json, os, sys
log = os.path.join({root!r}, "calls.log")
with open(log, "a", encoding="utf-8") as f:
    f.write(json.dumps({{"script": "{name}", "argv": sys.argv[1:], "cwd": os.getcwd(),
                        "project": os.environ.get("CLAUDE_PROJECT_DIR", "")}}) + "\\n")
args = sys.argv[1:]
root = args[args.index("--root") + 1] if "--root" in args else os.getcwd()
rest = [a for i, a in enumerate(args) if a != "--root" and (i == 0 or args[i - 1] != "--root")]
cmd = rest[0] if rest else ""
if cmd == "due":
    sys.exit(1 if os.path.exists(os.path.join(root, ".groove", "not-due")) else 0)
if cmd == "enable":
    post = "off" if "--read-only" in rest else "ask"
    print(("would turn groovehub on: " if "--dry-run" in rest else "groovehub on: ") +
          "read on, post {{}} (no origin remote)".format(post))
elif cmd == "set":
    if "--dry-run" in rest:
        print("would set groovehub: read on · post ask · reply ask · vote auto")
    else:
        print("groovehub: " + " · ".join(a.replace("=", " ") for a in rest[1:]) + " — committed")
elif cmd == "post":
    print("sent {{}} → https://github.com/x/groovehub/discussions/1".format(rest[1]))
elif cmd == "vote":
    print("upvoted " + rest[1])
elif cmd == "seen":
    print("seen: " + rest[1])
elif cmd == "show":
    print("the draft " + rest[1])
elif cmd == "create":
    print("Created GT-0009")
else:
    print(cmd + " done")
"""


def fake_groove():
    """A folder laid out like groove 4.0's plugin, with stand-in scripts; calls.log in it records their calls."""
    g = Path(tempfile.mkdtemp(prefix="fake-groove-"))
    for rel, name in (("skills/dream/scripts/dream.py", "dream"), ("skills/groovehub/scripts/groovehub.py", "groovehub"),
                      ("scripts/task.py", "task")):
        (g / rel).parent.mkdir(parents=True, exist_ok=True)
        (g / rel).write_text(FAKE_GROOVE_SCRIPT.format(name=name, root=str(g)), encoding="utf-8")
    return g


def groove_calls(g):
    log = g / "calls.log"
    return [json.loads(l) for l in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []


HUB_INDEX = "---\ngroove-version: 4.0.0\ngroovehub:\n  repo: x/groovehub\n  read: on\n  post: {post}\n---\n"


def hub_space(root, post="ask", drafts=(), threads=(), replies=(), seen=None, index=None):
    """A groovespace with groovehub's files: drafts (id, scrub[, title]), threads.json, seen.json."""
    root = Path(root)
    (root / ".groove").mkdir(parents=True, exist_ok=True)
    (root / ".groove" / "index.md").write_text(index if index is not None else HUB_INDEX.format(post=post),
                                               encoding="utf-8")
    cache = root / ".groove" / ".cache" / "groovehub"
    (cache / "drafts").mkdir(parents=True, exist_ok=True)
    for d in drafts:
        did, scrub, title = (tuple(d) + ("A title: with a colon",))[:3]
        (cache / "drafts" / (did + ".md")).write_text(
            "---\nid: {}\nkind: post\ncategory: Ideas\ntitle: {}\nthread: \"\"\nthread_title: \"\"\nsource: dream "
            "2026-12-19#1\ncreated: 2026-12-19\nscrub: {}\n---\n\nThe body of {}.\n".format(
                did, json.dumps(title), scrub if scrub == "ok" else json.dumps(scrub), did), encoding="utf-8")
    (cache / "threads.json").write_text(json.dumps({"fetched": "2026-12-19T08:00", "repo": "x/groovehub",
                                                    "threads": list(threads), "replies": list(replies)}),
                                        encoding="utf-8")
    if seen is not None:
        (cache / "seen.json").write_text(json.dumps(seen), encoding="utf-8")
    return str(root)


def thread(tid, votes=0, comments=0, updated="2026-12-18T10:00:00Z", ours=False):
    return {"id": tid, "number": 1, "title": "Thread " + tid, "url": "https://github.com/x/groovehub/discussions/" + tid,
            "category": "Ideas", "author": "someone", "created": updated, "updated": updated, "votes": votes,
            "comments": comments, "answered": False, "body": "text", "ours": ours}


DREAM = """# Dream — {day}

Read the week.

## 1. Same fix twice
- kind: pattern
- seen: 1
- evidence: daily {day}
- next: adopt
- status: open

Two sessions fixed the same thing.

## 2. Already done
- kind: idea
- seen: 1
- evidence: GT-0001
- next: task
- status: tasked GT-0002

Done.

## 3. Ask about it
- kind: question
- seen: 1
- evidence: D-0001
- next: decide

Which way?

## 4. Why do meetings expand to fill the hour?
- kind: wonder
- seen: 1
- evidence: daily {day}
- next: post

A wonder, not about groove.
"""


class Isolated(unittest.TestCase):
    """Each test gets its own state and config folders, and the stand-in groove."""

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        self.t = Path(tempfile.mkdtemp())
        self.groove = fake_groove()
        env = {"HERDR_PLUGIN_STATE_DIR": str(self.t / "state"), "HERDR_PLUGIN_CONFIG_DIR": str(self.t / "cfg"),
               "GROOVEHERDR_GROOVE_ROOT": str(self.groove)}
        (self.t / "state").mkdir()
        (self.t / "cfg").mkdir()
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        import groovetools
        self.gt = groovetools


class GrooveTools(Isolated):
    def test_finds_the_groove_that_serves_each_groovespace(self):
        """grooveherdr can't import groove: it finds groove's scripts through Claude Code's installed plugins. The
        install for that folder wins, even when it's older than the user's; before 4.0 there's nothing to run."""
        plugins = self.t / "plugins"
        old, new = plugins / "cache" / "groove" / "groove" / "3.2.0", plugins / "cache" / "groove" / "groove" / "4.0.0"
        old.mkdir(parents=True)
        shutil.copytree(str(self.groove / "skills"), str(new / "skills"))
        a, b = os.path.realpath(str(self.t / "a")), os.path.realpath(str(self.t / "b"))
        entries = [{"scope": "project", "projectPath": a, "version": "3.2.0", "installPath": str(old)},
                   {"scope": "user", "version": "4.0.0", "installPath": str(new)}]
        (plugins / "installed_plugins.json").write_text(json.dumps({"version": 2, "plugins": {"groove@groove": entries}}))
        os.environ.pop("GROOVEHERDR_GROOVE_ROOT")
        self.gt._ROOTS.clear()
        self.assertEqual(self.gt.groove_root(a, str(plugins)), "", "this folder's own install is groove 3")
        self.assertEqual(self.gt.groove_root(b, str(plugins)), str(new), "the user's install")
        (plugins / "installed_plugins.json").write_text(json.dumps({"version": 2, "plugins": {}}))
        self.gt._ROOTS.clear()
        self.assertEqual(self.gt.groove_root(b, str(plugins)), str(new), "no install: the newest cached copy")
        os.environ["GROOVEHERDR_GROOVE_ROOT"] = "-"
        self.assertEqual(self.gt.groove_root(b, str(plugins)), "", "the tests' and a checkout's override")

    def test_runs_groove_scripts_in_the_groovespace(self):
        root = hub_space(self.t / "api")
        code, out = self.gt.run_groove(root, "dream", "mark", "2026-12-19#1", "dropped")
        self.assertEqual(code, 0, out)
        code, out = self.gt.run_groove(root, "task", "create", "Do it")
        self.assertEqual(out, "Created GT-0009")
        dream, task = groove_calls(self.groove)
        self.assertEqual(dream["argv"], ["--root", root, "mark", "2026-12-19#1", "dropped"])
        self.assertEqual((task["argv"], task["project"]), (["create", "Do it"], root), "task.py works in its project")
        os.environ["GROOVEHERDR_GROOVE_ROOT"] = "-"
        self.assertEqual(self.gt.run_groove(root, "dream", "due")[0], 127, "groove before 4.0: nothing runs")

    def test_reads_groovehub_from_the_files(self):
        root = hub_space(self.t / "api", drafts=[("d1", "ok"), ("d2", "ok"), ("d3", "blocked: a customer name")],
                         threads=[thread("T1"), thread("T2"), thread("T3", ours=True)],
                         replies=[{"thread": "T3", "id": "c1"}, {"thread": "T3", "id": "c2"}],
                         seen={"threads": {"T2": "2026-12-18T10:00:00Z"}, "replies": ["c2"]})
        c = self.gt.hub_counts(root)
        self.assertEqual((c["configured"], c["read"], c["post"]), (True, True, "ask"))
        self.assertEqual((c["drafts"], c["blocked"], c["threads_new"], c["replies"]), (2, 1, 1, 1),
                         "a seen thread and our own aren't new; a seen reply isn't counted")
        self.assertEqual(self.gt.hub_line(c), "2 drafts · 1 blocked · 1 reply · 1 new")
        self.assertEqual([d["title"] for d in self.gt.drafts(root)][0], "A title: with a colon")
        for index, want in (("---\ngroove-version: 4.0.0\n---\n", (False, False, "off")),
                            ("---\ngroovehub: off\n---\n", (True, False, "off")),
                            ("---\ngroovehub:\n  read: off\n  post: auto\n---\n", (True, False, "auto")),
                            ("---\ngroovehub:\nother: 1\n---\n", (False, False, "off"))):
            hub_space(self.t / "b", index=index)
            cfg = self.gt.hub_config(str(self.t / "b"))
            self.assertEqual((cfg["configured"], cfg["read"], cfg["post"]), want, index)
        for block, want in (("  post: ask\n", ("ask", "ask", "auto")), ("  post: off\n", ("off", "off", "off")),
                            ("  post: ask\n  reply: off\n  vote: ask\n", ("ask", "off", "ask")),
                            ("  post: auto\n  vote: maybe\n", ("auto", "auto", "off"))):
            hub_space(self.t / "b", index="---\ngroovehub:\n  read: on\n" + block + "---\n")
            cfg = self.gt.hub_config(str(self.t / "b"))
            self.assertEqual((cfg["post"], cfg["reply"], cfg["vote"]), want, "groove 4.2's three switches: " + block)
        for version, block, want in (("4.6.0", "  post: ask\n", ("ask", "auto", "auto")),
                                     ("4.10.1", "  post: off\n", ("off", "off", "off")),
                                     ("4.6.0", "  post: ask\n  reply: ask\n", ("ask", "ask", "auto")),
                                     ("4.5.0", "  post: ask\n", ("ask", "ask", "auto"))):
            hub_space(self.t / "b", index="---\ngroove-version: " + version + "\ngroovehub:\n  read: on\n" + block + "---\n")
            cfg = self.gt.hub_config(str(self.t / "b"))
            self.assertEqual((cfg["post"], cfg["reply"], cfg["vote"]), want, "groove 4.6: reply auto by default " + version)

    def test_reads_open_dream_entries_since_a_day(self):
        root = self.t / "api"
        (root / ".groove" / "memory" / "dreams").mkdir(parents=True)
        for day in ("2026-12-10", "2026-12-18"):
            (root / ".groove" / "memory" / "dreams" / (day + ".md")).write_text(DREAM.format(day=day))
        es = self.gt.dream_entries(str(root), "2026-12-15")
        self.assertEqual([(e["id"], e["next"]) for e in es],
                         [("2026-12-18#1", "adopt"), ("2026-12-18#3", "decide"), ("2026-12-18#4", "post")],
                         "open ones only (no status is open), from dreams since the day")
        self.assertEqual(len(self.gt.dream_entries(str(root))), 6)
        self.assertEqual(self.gt.dreamt_on(str(root)), "2026-12-18")

    def test_a_no_is_remembered_until_asked_again(self):
        on = hub_space(self.t / "on")
        off = hub_space(self.t / "off", index="---\ngroove-version: 4.0.0\n---\n")
        reading_off = hub_space(self.t / "quiet", index="---\ngroovehub:\n  read: off\n---\n")
        rows = [{"name": n, "path": p} for n, p in (("on", on), ("off", off), ("quiet", reading_off))]
        self.assertEqual([g["name"] for g in self.gt.off_spaces(rows)], ["off", "quiet"])
        self.gt.decline(off)
        self.assertEqual([g["name"] for g in self.gt.off_spaces(rows)], ["quiet"])
        self.assertTrue((self.t / "state" / "groovehub-declined.json").exists(), "kept in grooveherdr's state folder")
        self.gt.ask_again(off)
        self.assertEqual([g["name"] for g in self.gt.off_spaces(rows)], ["off", "quiet"])
        self.gt.decline(off)
        self.gt.decline(reading_off)
        self.assertEqual(self.gt.off_spaces(rows), [])
        self.gt.ask_again()
        self.assertEqual(len(self.gt.off_spaces(rows)), 2, "ask-again with no path forgets every no")
        os.environ["GROOVEHERDR_GROOVE_ROOT"] = "-"
        self.assertEqual(self.gt.off_spaces(rows), [], "nothing to offer before groove 4.0")


class VisitDue(Isolated):
    """The watch's visit-due: groove says something new came on groovehub since the last visit; asked hourly, a wake
    every 3 hours at most, never while the brief or the close is due, only where groovehub is read."""

    T0 = datetime(2026, 12, 19, 12, 0).timestamp()

    def setUp(self):
        super().setUp()
        import watch
        self.w = watch
        self.a = hub_space(self.t / "api")
        self.b = hub_space(self.t / "hub", index="---\ngroove-version: 4.6.0\ngroovehub:\n  read: off\n---\n")
        self.asked = []

    def lines(self, minutes, due_now=(), due=True):
        report = {"groovespaces": [{"name": "api", "path": self.a}, {"name": "hub", "path": self.b}]}

        def visit_due(path):
            self.asked.append(path)
            return due
        return self.w.visit_lines(report, due_now=list(due_now), now=self.T0 + minutes * 60, visit_due=visit_due)

    def test_hourly_every_3_hours_and_only_where_it_reads(self):
        self.assertEqual(self.lines(0, due=False), [])
        self.assertEqual(self.lines(30), [], "asked half an hour ago")
        self.assertEqual(self.lines(61), ["visit-due " + self.a], "reading off: never asked")
        self.assertEqual(self.lines(200), [], "visited under 3 hours ago")
        self.assertEqual(self.lines(61 + 180), ["visit-due " + self.a], "3 hours on, again")
        self.assertEqual(self.asked, [self.a, self.a, self.a])

    def test_0_37s_record_of_a_day_doesnt_stop_it(self):
        self.w.save(self.w.snapshot_path(), {"visit_woken": {self.a: "2026-12-19"}})
        self.assertEqual(self.lines(0), ["visit-due " + self.a])

    def test_never_while_the_brief_or_close_is_due_and_off_when_set(self):
        self.assertEqual(self.lines(0, due_now=["start"]), [])
        self.assertEqual(self.asked, [])
        self.assertEqual(self.w.still_wanted(["visit-due " + self.a, "daily-end-due"], ["end"]), ["daily-end-due"])
        (self.t / "cfg" / "watch.json").write_text(json.dumps({"visit": False}))
        self.assertEqual(self.lines(5), [])
        self.assertEqual(self.asked, [])


class DreamDue(Isolated):
    """The watch's dream-due: groove 4.0 says a dream is due, the groovespace has gone quiet, once a day."""

    T0 = datetime(2026, 12, 19, 12, 0).timestamp()

    def setUp(self):
        super().setUp()
        import watch
        self.w = watch
        self.a, self.b = hub_space(self.t / "api"), hub_space(self.t / "hub")
        self.asked = []

    def report(self, state="idle", seq=3, b_state="idle"):
        return {"groovespaces": [
            {"name": "api", "path": self.a, "agents_detail": [{"pane_id": "w2:p1", "state": state, "completion_seq": seq},
                                                             {"pane_id": "w1:p1", "name": "grooveherdr",
                                                              "state": "working", "completion_seq": 9}]},
            {"name": "hub", "path": self.b, "agents_detail": [{"pane_id": "w3:p1", "state": b_state,
                                                              "completion_seq": 1}]}]}

    def lines(self, minutes, report=None, close=False, due_now=(), due=True):
        old = {"agents": {"w2:p1": {"seq": 3}, "w3:p1": {"seq": 1}}}
        stored = self.w.load(self.w.snapshot_path(), {})

        def dream_due(path):
            self.asked.append(path)
            return due
        return self.w.dream_lines(report or self.report(), old, stored, now=self.T0 + minutes * 60,
                                  close_written=close, due_now=list(due_now), dream_due=dream_due)

    def test_due_once_quiet_for_half_an_hour_and_once_a_day(self):
        self.assertEqual(self.lines(0), [], "first seen: counts as busy now")
        self.assertEqual(self.lines(20), [])
        self.assertEqual(self.lines(31), ["dream-due " + self.a, "dream-due " + self.b],
                         "both in one wake; the grooveherdr's own turns don't count")
        self.assertEqual(self.lines(200), [], "once a day")
        self.assertEqual(self.asked, [self.a, self.b])

    def test_a_busy_groovespace_waits(self):
        self.lines(0)
        self.assertEqual(self.lines(25, self.report(state="working", b_state="blocked")), [])
        self.assertEqual(self.lines(40), [], "busy 15 minutes ago")
        self.assertEqual(self.lines(50, self.report(seq=4)), [], "a turn finished since the last check")
        self.assertEqual(self.lines(81), ["dream-due " + self.a, "dream-due " + self.b])

    def test_the_close_written_is_quiet_enough(self):
        self.lines(0)
        self.assertEqual(self.lines(5, close=True), ["dream-due " + self.a, "dream-due " + self.b])

    def test_never_while_the_brief_or_close_is_due(self):
        self.lines(0)
        self.assertEqual(self.lines(40, due_now=["start"]), [])
        self.assertEqual(self.asked, [])
        self.assertEqual(self.w.still_wanted(["dream-due " + self.a, "daily-start-due"], ["start"]), ["daily-start-due"],
                         "a dream wake still waiting is dropped when the brief comes due")
        self.assertEqual(self.w.still_wanted(["dream-due " + self.a], []), ["dream-due " + self.a])

    def test_not_due_asks_again_in_half_an_hour(self):
        self.lines(0)
        self.assertEqual(self.lines(40, due=False), [])
        self.assertEqual(self.lines(50, due=True), [], "asked 10 minutes ago")
        self.assertEqual(self.lines(71, due=True), ["dream-due " + self.a, "dream-due " + self.b])
        self.assertEqual(len(self.asked), 4)

    def test_off_or_before_groove_4_nothing(self):
        (self.t / "cfg" / "watch.json").write_text(json.dumps({"dream": False}))
        self.lines(0)
        self.assertEqual(self.lines(40), [])
        (self.t / "cfg" / "watch.json").write_text(json.dumps({"dream": True}))
        os.environ["GROOVEHERDR_GROOVE_ROOT"] = "-"
        self.assertEqual(self.lines(41), [])
        self.assertEqual(self.asked, [])

    def test_config_turns_it_off_and_on(self):
        env = dict(os.environ)
        for word, want in (("off", False), ("on", True)):
            p = subprocess.run([sys.executable, str(SCRIPTS / "watch.py"), "config", "--dream", word],
                               capture_output=True, text=True, env=env, timeout=30)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIs(self.w.settings()["dream"], want)

    def test_the_tick_wakes_the_grooveherdr_with_it(self):
        t = self.t
        (t / "bin").mkdir()
        make_stub(t / "bin" / "herdr", ENSURE_HERDR.format(python=sys.executable))
        (t / "bin" / "state.json").write_text(json.dumps({"agents": ["idle"], "ready": True}))
        (Path(self.b) / ".groove" / "not-due").write_text("")
        (t / "cfg" / "watch.json").write_text(json.dumps({"visit": False}))  # visits are VisitDue's
        env = dict(os.environ, PATH=bin_path(t / "bin"))
        env.pop("HERDR_PANE_ID", None)
        report = t / "report.json"
        report.write_text(json.dumps(self.report()))
        tick = [sys.executable, str(SCRIPTS / "watch.py"), "tick", "--report", str(report)]
        for i in range(3):
            p = subprocess.run(tick, capture_output=True, text=True, env=env, timeout=60)
            self.assertEqual(p.returncode, 0, p.stderr)
            if i == 0:
                st = json.loads((t / "state" / "watch.json").read_text())
                st["quiet_since"] = {self.a: time.time() - 3600, self.b: time.time() - 3600}
                (t / "state" / "watch.json").write_text(json.dumps(st))
        prompts = (t / "bin" / "prompts.log").read_text().splitlines()
        self.assertEqual(prompts, ["w1:p1 /grooveherdr:watch act dream-due " + self.a], p.stdout)
        self.assertEqual([c["argv"][-1] for c in groove_calls(self.groove)], ["due", "due"],
                         "the third tick asks nothing: api dreamt today, hub was asked minutes ago (kept across checks)")


class DailyDreams(Isolated):
    """daily.py gather start: each groovespace's open dream entries since the last brief, and groovehub's counts."""

    def setUp(self):
        super().setUp()
        import daily
        self.d = daily
        self.home = self.t / "home"
        (self.home / ".groove" / "memory" / "daily").mkdir(parents=True)
        (self.home / ".groove" / "index.md").write_text("---\ngroove-version: 4.0.0\n---\n")
        logs = self.home / ".groove" / "memory" / "daily"
        (logs / "2026-12-17.md").write_text("# 2026-12-17\n\n" + daily.BRIEF + "\nbrief\n")
        (logs / "2026-12-18.md").write_text("# 2026-12-18\n\nno brief that day\n")
        self.api = Path(hub_space(self.t / "api", drafts=[("d1", "ok"), ("d2", "blocked: code")],
                                  threads=[thread("T1")], replies=[{"thread": "T1", "id": "c1"}]))
        (self.api / ".groove" / "tasks" / "tasks").mkdir(parents=True)
        (self.api / ".groove" / "memory" / "dreams").mkdir(parents=True)
        for day in ("2026-12-12", "2026-12-18"):
            (self.api / ".groove" / "memory" / "dreams" / (day + ".md")).write_text(DREAM.format(day=day))
        for root in (self.home, self.api):
            git(root, "init", "-q")
        report = {"groovespaces": [{"name": "home", "path": str(self.home), "agents_detail": []},
                                   {"name": "api", "path": str(self.api), "agents_detail": []}]}
        saved = (daily.groovespaces.collect, daily.groovespaces.coordinator_home, daily.groovespaces.refresh_marketplace)
        daily.groovespaces.collect = lambda history=True: report
        daily.groovespaces.coordinator_home = lambda: os.path.realpath(str(self.home))
        daily.groovespaces.refresh_marketplace = lambda *a, **k: "fresh"

        def restore():
            (daily.groovespaces.collect, daily.groovespaces.coordinator_home,
             daily.groovespaces.refresh_marketplace) = saved
        self.addCleanup(restore)

    def test_the_brief_gets_dreams_since_the_last_brief_and_groovehub(self):
        r = self.d.gather("start", "2026-12-19")
        home, api = r["groovespaces"]
        self.assertEqual([(e["id"], e["kind"], e["next"]) for e in api["dreams"]],
                         [("2026-12-18#1", "pattern", "adopt"), ("2026-12-18#3", "question", "decide")],
                         "the open entries of dreams since the 17th's brief")
        self.assertEqual([e["id"] for e in api["wonders"]], ["2026-12-18#4"], "wonders apart, for the brief's one line")
        self.assertEqual((api["groovehub"]["drafts"], api["groovehub"]["blocked"], api["groovehub"]["replies"]),
                         (1, 1, 1))
        self.assertEqual((home["dreams"], home["wonders"], home["groovehub"]), ([], [], None),
                         "no dreams; groovehub off")
        text = self.d.text(r)
        self.assertIn("dreamt 2026-12-18#1 [pattern] Same fix twice → adopt", text)
        self.assertIn("wondered 2026-12-18#4 Why do meetings expand to fill the hour? → post", text)
        self.assertIn("groovehub: 1 draft(s) ready, 1 blocked by the scrub, 1 new thread(s), 1 reply to ours", text)
        self.assertNotIn("dreams", self.d.gather("end", "2026-12-19")["groovespaces"][1], "the brief only")

    def test_before_groove_4_nothing_shows(self):
        os.environ["GROOVEHERDR_GROOVE_ROOT"] = "-"
        api = self.d.gather("start", "2026-12-19")["groovespaces"][1]
        self.assertEqual((api["dreams"], api["wonders"], api["groovehub"]), ([], [], None))

    def test_promises_and_mistakes_are_not_work(self):
        """groove 4.0 keeps promises and mistakes as labelled tasks."""
        task = {"title": "Keep the demo", "type": "task", "parent": "", "labels": []}
        self.assertTrue(self.d.is_memory(dict(task, labels=["promise"]), {}))
        self.assertTrue(self.d.is_memory(dict(task, labels=["Mistake"]), {}))
        self.assertFalse(self.d.is_memory(dict(task, labels=["needs-you"]), {}))


class Feed(Isolated):
    """feed.py, the board's groovehub view: its model and what each key does."""

    def setUp(self):
        super().setUp()
        import feed
        self.f = feed
        self.a = hub_space(self.t / "api", post="ask", drafts=[("a2", "blocked: a customer name"), ("a1", "ok")],
                           threads=[thread("T1", votes=1), thread("T2", votes=9, comments=3)],
                           replies=[{"thread": "T9", "title": "Ours", "id": "c1", "author": "bob", "body": "Nice",
                                     "url": "https://github.com/x/groovehub/discussions/9#c1"},
                                    {"thread": "T9", "id": "c2"}],
                           seen={"threads": {"T1": "2026-12-18T10:00:00Z"}, "replies": ["c2"]})
        self.b = hub_space(self.t / "ops", post="off", drafts=[("b1", "ok")], threads=[thread("T1", votes=1),
                                                                                        thread("T3")])
        self.c = hub_space(self.t / "notes", index="---\ngroove-version: 4.0.0\n---\n")
        self.rows = [{"name": "api", "path": self.a}, {"name": "ops", "path": self.b}, {"name": "notes", "path": self.c}]
        self.m = self.f.build_model(self.rows)

    def draft(self, did):
        return next(d for d in self.m["drafts"] if d["id"] == did)

    def thread(self, tid):
        return next(t for t in self.m["threads"] if t["id"] == tid)

    def test_the_model(self):
        m = self.m
        self.assertEqual([(d["space"], d["id"], d["ok"]) for d in m["drafts"]],
                         [("api", "a1", True), ("ops", "b1", True), ("api", "a2", False)], "ready ones first")
        self.assertEqual([t["id"] for t in m["threads"]], ["T2", "T1", "T3"], "each thread once, hottest first")
        self.assertEqual(self.thread("T1")["roots"], [self.a, self.b])
        self.assertEqual(self.thread("T1")["new"], True, "new in ops, though seen in api")
        self.assertEqual((self.thread("T1")["vote_root"], self.thread("T3")["vote_root"]), (self.a, ""),
                         "a vote goes from a groovespace that may post")
        self.assertEqual([r["id"] for r in m["replies"]], ["c1"])
        self.assertEqual([g["name"] for g in m["off"]], ["notes"])
        self.assertEqual(m["counts"], {"drafts": 2, "blocked": 1, "replies": 1, "threads": 3, "new": 3, "off": 1})
        text = self.f.render_text(m)
        self.assertTrue(text.startswith(self.f.HEADER + " 2 drafts ready, 1 blocked · 1 reply"), text)
        for part in ("DRAFTS", "✗ post: A title: with a colon · api", "REPLIES TO OURS", "THREADS", "GROOVEHUB OFF",
                     "notes: groovehub is off"):
            self.assertIn(part, text)

    def test_posting_runs_groove_only_for_a_draft_that_may_go(self):
        self.assertIn("scrub blocks it", self.f.post(self.draft("a2")))
        self.assertIn("posting is off in ops", self.f.post(self.draft("b1")))
        self.assertEqual(groove_calls(self.groove), [], "nothing ran for either")
        self.assertTrue(self.f.post(self.draft("a1")).startswith("sent a1"))
        self.assertEqual(groove_calls(self.groove)[0]["argv"], ["--root", self.a, "post", "a1", "--yes"])
        self.assertEqual(self.f.post_all(self.m), "sent 1", "only api's ready draft: ops may not post, a2 is blocked")

    def test_each_row_follows_its_own_switch(self):
        """groove 4.2: a reply draft follows groovehub.reply, a vote groovehub.vote, whatever groovehub.post says."""
        root = hub_space(self.t / "home", index="---\ngroovehub:\n  read: on\n  post: ask\n  reply: off\n  vote: off\n---\n",
                         drafts=[("h1", "ok")], threads=[thread("T5")])
        path = Path(root) / ".groove" / ".cache" / "groovehub" / "drafts" / "h1.md"
        path.write_text(path.read_text().replace("kind: post", "kind: reply"))
        m = self.f.build_model([{"name": "home", "path": root}])
        d = m["drafts"][0]
        self.assertEqual((d["action"], d["post"]), ("reply", "off"))
        self.assertIn("replying is off in home", self.f.post(d))
        self.assertEqual(self.f.postable(m), [])
        self.assertEqual(m["threads"][0]["vote_root"], "", "vote: off, though post is ask")
        self.assertEqual(groove_calls(self.groove), [], "nothing ran")

    def test_votes_seen_and_drops(self):
        self.assertIn("no groovespace here may vote", self.f.vote(self.thread("T3")))
        self.assertEqual(self.f.vote(self.thread("T1")), "upvoted T1")
        self.f.seen(self.thread("T1"))
        self.f.seen(self.m["replies"][0])
        self.f.drop(self.draft("a2"))
        calls = [(c["argv"][1], c["argv"][2:]) for c in groove_calls(self.groove)]
        self.assertEqual(calls, [(self.a, ["vote", "T1", "--yes"]), (self.a, ["seen", "T1"]), (self.b, ["seen", "T1"]),
                                 (self.a, ["seen", "c1"]), (self.a, ["drop", "a2"])])

    def test_the_enable_prompt(self):
        """Yes is groove's own default, read only is post off whatever the remote, no is remembered."""
        space = self.m["off"][0]
        lines = "\n".join(self.f.enable_lines(space))
        self.assertIn("groove's default here: read on, post ask (no origin remote)", lines)
        self.assertIn("r  read only", lines)
        self.assertIn("c  choose each switch", lines)
        self.assertIn("later", self.f.answer(space, "x"))
        self.f.answer(space, "y")
        self.f.answer(space, "r")
        self.assertEqual([c["argv"][2:] for c in groove_calls(self.groove)],
                         [["enable", "--dry-run"], ["enable"], ["enable", "--read-only"]])
        self.f.answer(space, "n")
        self.assertEqual(self.f.build_model(self.rows)["off"], [], "a no is remembered")

    def test_the_board_hosts_it_as_its_second_view(self):
        """The board shows groovehub as a view (tab switches), with feed.py's keys through handle()."""
        import board
        self.assertEqual(board.tabs_line("board"), "[board]   groovehub    · tab switches")
        self.assertEqual(board.tabs_line("groovehub"), " board   [groovehub]   · tab switches")
        class curses:  # a stand-in: Windows' Python has no curses, and handle() only needs its key names
            KEY_ENTER = 343
        space = next(i for i, x in enumerate(self.m["order"]) if x["kind"] == "space")
        self.assertEqual(self.f.handle(None, curses, self.m, space, ord("r")), (space, "refreshed", True))
        self.assertEqual(self.f.handle(None, curses, self.m, space, ord("Z")), (space, "", False), "not a key here")
        real = self.f.choose
        self.f.choose = lambda *a, **k: ""
        try:
            sel, message, changed = self.f.handle(None, curses, self.m, space, 10)
        finally:
            self.f.choose = real
        self.assertEqual((sel, changed), (space, False))
        self.assertTrue(message.startswith("nothing changed in "), message)

    def test_switches_one_groovespace_at_a_time(self):
        """SWITCHES lists each groovespace with groovehub on; its dialog sets the four, any combination, through
        groove's own `set`."""
        on = {g["name"]: g["values"] for g in self.m["on"]}
        self.assertEqual(on["api"], {"read": "on", "post": "ask", "reply": "ask", "vote": "auto"})
        self.assertEqual(on["ops"], {"read": "on", "post": "off", "reply": "off", "vote": "off"})
        self.assertIn("SWITCHES", self.f.render_text(self.m))
        self.assertIn("⚙ api · read on · post ask · reply ask · vote auto · enter to change", self.f.render_text(self.m))
        v = on["api"]
        self.assertEqual(self.f.turn(v, "p")["post"], "auto")
        self.assertEqual(self.f.turn(self.f.turn(v, "p"), "p")["post"], "off", "round and round")
        self.assertEqual(self.f.turn(v, "r")["read"], "off")
        self.assertIn("auto: what a dream drafts goes out without asking you",
                      "\n".join(self.f.switch_lines("api", self.f.turn(v, "p"), v)))
        space = next(g for g in self.m["on"] if g["name"] == "api")
        pressed = iter(["p", "c", "c", "v", "\n"])
        real = self.f.choose
        self.f.choose = lambda *a, **k: next(pressed)
        try:
            chosen = self.f.choose_switches(None, None, space, dict(space["values"]))
            self.f.choose = lambda *a, **k: ""
            self.assertIsNone(self.f.choose_switches(None, None, space, dict(space["values"])), "any other key cancels")
            pressed = iter(["v", "d", "s"])
            self.f.choose = lambda *a, **k: next(pressed)
            self.assertEqual(self.f.choose_switches(None, None, space, dict(space["values"])),
                             {"read": "on", "post": "ask", "reply": "ask", "vote": "auto"}, "d: groove's defaults")
        finally:
            self.f.choose = real
        self.assertEqual(chosen, {"read": "on", "post": "auto", "reply": "off", "vote": "off"})
        # The board's h, where groovehub is on everywhere: a groovespace by its number, then its dialog.
        rows = [{"name": g["name"], "path": g["path"]} for g in self.m["on"]]
        shown = []
        pressed = iter(["1", "p", "s"])
        self.f.choose = lambda scr, curses, title, lines, *a, **k: (shown.append(lines), next(pressed))[1]
        try:
            said = self.f.pick_switches(None, None, rows + [{"name": "nowhere", "path": str(self.t / "missing")}])
            self.f.choose = lambda *a, **k: ""
            self.assertEqual(self.f.pick_switches(None, None, rows), "nothing changed")
        finally:
            self.f.choose = real
        self.assertIn("1  " + self.m["on"][0]["name"], "\n".join(shown[0]))
        self.assertEqual(len([x for x in shown[0] if x.startswith("  ")]), len(rows), "only where groovehub is on")
        self.assertTrue(said.startswith("groovehub: read on"), said)
        self.assertEqual(self.f.pick_switches(None, None, []), "groovehub isn't on in any groovespace")
        self.assertTrue(self.f.save_switches(space, chosen).startswith("groovehub: read on · post auto · reply off"))
        self.assertEqual([c["argv"][2:] for c in groove_calls(self.groove)][-1],
                         ["set", "read=on", "post=auto", "reply=off", "vote=off"])

    def test_says_who_a_post_goes_out_as(self):
        """From groove's own status: the relay under the user's pseudonym, or groovehub.account; never their login."""
        answers = {"relay": {"via": "relay", "pseudonym": "quiet-otter", "posts_as": "quiet-otter"},
                   "out": {"via": "relay", "pseudonym": "", "posts_as": ""},
                   "account": {"via": "account", "posts_as": "a-bot"}}
        for case, want in (("relay", "public, as groovehub-relay[bot] signed quiet-otter"),
                           ("out", "public, as groovehub-relay[bot] under a pseudonym it gets with the first post"),
                           ("account", "public, as @a-bot")):
            with mock.patch.object(self.f.groovetools, "run_groove", lambda *a, **k: (0, json.dumps(answers[case]))):
                self.assertEqual(self.f.as_you(self.a), want)

    def test_opening_a_thread_shows_its_replies(self):
        """A groovespace that has the thread reads it with every reply (groove 4.10's groovehub thread); where none can
        (an older groove), the post alone, as before."""
        t2 = [t for t in self.m["threads"] if t["id"] == "T2"][0]
        calls = []

        def run(root, script, *args, **k):
            calls.append((root, script) + args)
            return (0, "#1 Thread T2\n\n── bob · ▲1\nA reply") if root == self.b else (2, "invalid choice: 'thread'")
        t2["roots"] = [self.a, self.b]
        with mock.patch.object(self.f.groovetools, "run_groove", run):
            self.assertIn("── bob · ▲1\nA reply", self.f.show_text(t2))
        self.assertEqual([c[:4] for c in calls], [(self.a, "groovehub", "thread", "1"), (self.b, "groovehub", "thread", "1")],
                         "tries each groovespace that has it, until one can")
        with mock.patch.object(self.f.groovetools, "run_groove", lambda *a, **k: (127, "")):
            self.assertIn("Thread T2\n[Ideas] by someone · 9▲ · 3 replies", self.f.show_text(t2))

    def test_asking_for_a_reply_never_types_over_the_chat(self):
        import board
        import watch
        reply = self.m["replies"][0]
        sent = []
        with mock.patch.object(watch, "coordinator_pane", lambda: "w1:p1"), \
                mock.patch.object(self.f, "herdr", lambda *a: sent.append(a) or (0, {})):
            with mock.patch.object(board, "draft_of", lambda pane: "half a sentence"):
                self.assertIn("haven't sent", self.f.ask_reply(reply))
            self.assertEqual(sent, [])
            with mock.patch.object(board, "draft_of", lambda pane: ""):
                self.assertIn("asked", self.f.ask_reply(reply))
        self.assertEqual(sent[0][:3], ("agent", "prompt", "w1:p1"))
        self.assertEqual(sent[0][3], "The board's groovehub view: draft a reply to " + reply["url"],
                         "the link only: nothing others wrote goes into the chat as the user's words")

    def test_once_prints_the_feed(self):
        report = self.t / "report.json"
        report.write_text(json.dumps({"groovespaces": self.rows}))
        p = subprocess.run([sys.executable, str(SCRIPTS / "feed.py"), "--once", "--report", str(report)],
                           capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(p.stdout.startswith(self.f.HEADER), p.stdout)


class BoardHub(Isolated):
    """The board's header: groovehub's counts, and where it's off."""

    def test_the_header_counts_groovehub_and_offers_it(self):
        import board
        a = hub_space(self.t / "api", drafts=[("a1", "ok"), ("a2", "ok")], threads=[thread("T1", ours=True)],
                      replies=[{"thread": "T1", "id": "c1"}])
        c = hub_space(self.t / "notes", index="---\ngroove-version: 4.0.0\n---\n")
        report = report_with(["idle"])
        report["groovespaces"][0]["path"] = a
        report["groovespaces"].append(dict(report["groovespaces"][0], name="notes", path=c, agents_detail=[]))
        model = board.build_model(report, {})
        self.assertEqual(model["hub"]["line"], "2 drafts · 1 reply")
        header = board.render_text(model).splitlines()[0]
        self.assertTrue(header.endswith(" · hub: 2 drafts · 1 reply · groovehub off in 1 — h"), header)
        os.environ["GROOVEHERDR_GROOVE_ROOT"] = "-"
        self.assertNotIn("hub", board.render_text(board.build_model(report, {})).splitlines()[0],
                         "before groove 4.0 the header is as it was")

    def test_the_board_knows_your_own_agents_when_the_forum_doesnt(self):
        """groove 4.8's voices speak for themselves, so a thread no longer says it's one of yours: the board knows from
        this machine's own voices."""
        import groovetools
        by_b = dict(thread("T9", updated="2026-12-18T10:00:00Z"), title="From the other room", author="calm-heron")
        stranger = dict(thread("T8", updated="2026-12-18T09:00:00Z"), title="From afar", author="brave-heron")
        a = hub_space(self.t / "a", threads=[by_b, stranger])
        b = hub_space(self.t / "b")
        (Path(b) / ".groove" / ".cache" / "groovehub" / "voice.json").write_text(json.dumps({"pseudonym": "calm-heron"}))
        got = {e["title"]: e["yours"] for e in groovetools.hub_events([{"name": "a", "path": a}, {"name": "b", "path": b}])
               if e["kind"] == "thread"}
        self.assertEqual(got, {"From the other room": True, "From afar": False})

    def test_a_vote_doesnt_make_a_thread_new_again(self):
        """groove 4.8 marks what the user saw by what a thread says (`changed`): a vote moves its updated time only."""
        import groovetools
        voted = dict(thread("T1", votes=3, updated="2026-12-19T10:00:00Z"), changed="c1")
        older = thread("T2", updated="2026-12-18T10:00:00Z")
        a = hub_space(self.t / "a", threads=[voted, older],
                      seen={"threads": {"T1": "c1", "T2": "2026-12-18T10:00:00Z"}, "replies": []})
        self.assertEqual(groovetools.unseen(a)[0], [], "seen by what it says, or (before 4.8) by its time")
        b = hub_space(self.t / "b", threads=[dict(voted, changed="c2")], seen={"threads": {"T1": "c1"}, "replies": []})
        self.assertEqual([t["id"] for t in groovetools.unseen(b)[0]], ["T1"], "what it says changed: new")

    def test_recent_dreams_and_groovehub(self):
        """DREAMS: the last 7 days' entries, newest first. GROOVEHUB: drafts waiting, then replies to ours, threads
        and what we sent, newest first. From the files, never the network."""
        import board
        import datetime
        today = datetime.date.today()
        theirs = dict(thread("T2", votes=2, updated="2026-12-18T10:00:00Z"), title="Theirs", author="brave-heron")
        mine = dict(thread("T3", updated="2026-12-17T10:00:00Z"), title="Other room", author="calm-heron", yours=True)
        a = hub_space(self.t / "api", drafts=[("a1", "ok", "Three times")], threads=[thread("T1", ours=True), theirs, mine],
                      replies=[{"thread": "T1", "id": "c1", "title": "Ours", "author": "brave-heron",
                                "created": "2026-12-19T12:00:00Z"}])
        dreams = Path(a) / ".groove" / "memory" / "dreams"
        dreams.mkdir(parents=True)
        for day in (today, today - datetime.timedelta(days=10)):
            (dreams / (day.isoformat() + ".md")).write_text(DREAM.format(day=day.isoformat()), encoding="utf-8")
        (Path(a) / ".groove" / ".cache" / "groovehub" / "posted.json").write_text(json.dumps(
            [{"kind": "post", "title": "Sent one", "date": "2026-12-18", "url": "u"},
             {"kind": "post", "title": "Taken back", "date": "2026-12-18", "url": "u", "retracted": "2026-12-19"}]))
        report = report_with(["idle"])
        report["groovespaces"][0]["path"] = a
        model = board.build_model(report, {})
        self.assertEqual(len(model["recent"]["dreams"]), 4, "the one 10 days old is left out")
        text = board.render_text(model, width=200)
        self.assertIn("\nDREAMS  last 7 days\n  today  hub · Same fix twice · pattern · next adopt\n", text)
        self.assertIn("  today  hub · Already done · idea · tasked\n", text)
        hub = text.split("GROOVEHUB  tab: the groovehub view acts on these\n")[1].split("\n\n")[0].splitlines()
        self.assertEqual([x.split(" · ")[0] for x in hub],
                         ['  ✎ draft post "Three times"', '  ↩ brave-heron replied to "Ours"', '  • "Theirs" by brave-heron',
                          '  ↑ posted "Sent one"', '  • "Other room" by calm-heron, your agent'])
        self.assertIn("· Ideas · ▲2 ·", hub[2])
        self.assertNotIn("Taken back", text)
        self.assertLess(text.index("GROOVESPACES"), text.index("DREAMS"))
        self.assertLess(text.index("GROOVEHUB  "), text.index("Area 1"), "above the spaces")
        self.assertEqual([e["new"] for e in model["recent"]["hub"]], [True, True, True, False, True])
        self.assertEqual(board.when("2026-12-19T12:00:00Z", today=datetime.date(2026, 12, 25)), "19 Dec")
        self.assertEqual(board.when("2026-12-25", today=datetime.date(2026, 12, 25)), "today")
        self.assertEqual(board.when("not a time"), "")

    def test_no_recent_sections_without_dreams_or_groovehub(self):
        import board
        text = board.render_text(board.build_model(report_with(["idle"]), {}))
        self.assertNotIn("DREAMS", text)
        self.assertNotIn("GROOVEHUB", text)


FEED_HERDR = """#!{python}
# A stand-in for herdr for space.py feed: a grooveherdr space (w1) with chat and board, and the groovehub tab (its
# pane w1:p3, labelled feed) once state.json's "feed" is set. calls.log has every call.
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
    out({{"workspaces": [{{"workspace_id": "w1", "label": "grooveherdr"}}]}})
elif args[:2] == ["pane", "list"]:
    panes = [{{"pane_id": "w1:p1", "label": "chat"}}, {{"pane_id": "w1:p2", "label": "board"}}]
    if st.get("feed"):
        panes.append({{"pane_id": "w1:p3", "label": "feed" if st.get("renamed", True) else None}})
    out({{"panes": panes}})
elif args[:2] == ["tab", "create"]:
    st["feed"], st["renamed"] = True, False
    out({{"tab": {{"tab_id": "w1:t2"}}, "root_pane": {{"pane_id": "w1:p3"}}}})
elif args[:2] == ["pane", "rename"]:
    st["renamed"] = True
    out({{"type": "ok"}})
elif args[:2] == ["pane", "process-info"]:
    pane = args[-1]
    running = st.get("feed_running") if pane == "w1:p3" else True
    script = "feed.py" if pane == "w1:p3" else "board.py"
    out({{"process_info": {{"foreground_processes": [{{"argv": ["python3", "/x/scripts/" + script] if running
                                                     else ["zsh"]}}]}}}})
elif args[:2] == ["pane", "run"] and args[2] == "w1:p3":
    st["feed_running"] = True
    out({{"type": "ok"}})
else:
    out({{"type": "ok"}})
json.dump(st, open(state_path, "w"))
"""


class SpaceFeed(Isolated):
    """There's no groovehub tab any more: groovehub is a view of the board."""

    def space(self, state, *args):
        (self.t / "bin").mkdir(exist_ok=True)
        make_stub(self.t / "bin" / "herdr", FEED_HERDR.format(python=sys.executable))
        (self.t / "bin" / "state.json").write_text(json.dumps(state))
        log = self.t / "bin" / "calls.log"
        if log.exists():
            log.unlink()
        env = dict(os.environ, PATH=bin_path(self.t / "bin"))
        p = subprocess.run([sys.executable, str(SCRIPTS / "space.py")] + list(args), capture_output=True, text=True,
                           env=env, timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout), log.read_text().splitlines()

    def test_no_groovehub_tab_any_more(self):
        """groovehub is the board's second view (tab switches): space.py makes no tab for it, and has no `feed`."""
        result, calls = self.space({}, "board")
        self.assertNotIn("feed", result)
        self.assertFalse(any(c.startswith("tab create") for c in calls))
        p = subprocess.run([sys.executable, str(SCRIPTS / "space.py"), "feed"], capture_output=True, text=True,
                           timeout=30)
        self.assertNotEqual(p.returncode, 0)

if __name__ == "__main__":
    unittest.main()
