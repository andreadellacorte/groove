"""The skill scripts that do the deterministic parts of admin-install, admin-doctor, session-list and graph-render."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from helpers import GIT_ENV, HOOKS, INDEX, NO_IDENTITY, ROOT, SKILLS, SYSTEM_PATH, git, make_repo, run_hook, with_section

INSTALL = SKILLS / "admin-install" / "scripts" / "install.py"
DOCTOR = SKILLS / "admin-doctor" / "scripts" / "doctor.py"
SESSIONS = SKILLS / "session-list" / "scripts" / "session_list.py"
GRAPH = SKILLS / "graph-render" / "scripts" / "graph_render.py"
TASK = ROOT / "scripts" / "task.py"
DECISIONS = ROOT / "scripts" / "decisions.py"
# keep a developer's backlog, herdr and Claude Code plugin installs out of the results
NO_CLI = {"PATH": SYSTEM_PATH, "CLAUDE_CONFIG_DIR": tempfile.mkdtemp(prefix="groove-claude-")}


def run(script, repo, *args, env=None):
    if script == INSTALL:
        args += ("--no-backlog-install",)  # never reach for npm unless a test asks
    return run_hook(script, {}, repo, extra_env=dict(NO_CLI, **(env or {})), args=args)


def stub_bin(**scripts):
    """A folder of stand-in commands (sh scripts), for PATH."""
    d = tempfile.mkdtemp(prefix="groove-bin-")
    for name, body in scripts.items():
        path = os.path.join(d, name)
        with open(path, "w") as f:
            f.write("#!/bin/sh\n" + body + "\n")
        os.chmod(path, 0o755)
    return d


def subprocess_code(cmd):
    import subprocess
    return subprocess.run(cmd, capture_output=True).returncode


def write_task(repo, tid, fm):
    folder = repo / ".groove" / "tasks" / "tasks"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "{} - x.md".format(tid.lower())).write_text("---\nid: {}\n{}---\n".format(tid, fm))


class Install(unittest.TestCase):
    def test_fresh_repo(self):
        repo = make_repo(index_md=None)
        (repo / ".claude").mkdir()
        (repo / ".claude" / "settings.json").write_text('{"model": "opus", "enabledPlugins": {"x@y": true}}')
        r = run(INSTALL, repo, "--prefix", "grv")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("groove-version:", (repo / ".groove" / "index.md").read_text())
        config = (repo / "backlog.config.yml").read_text()
        self.assertIn('task_prefix: "GRV"', config)
        self.assertIn('backlog_directory: ".groove/tasks"', config)
        self.assertNotIn("#", config)
        # Backlog.md's own defaults, so `backlog doctor` (1.57.4) has nothing to add to the committed file (#132)
        for key in ("date_format", "max_column_width", "auto_open_browser", "default_port", "bypass_git_hooks",
                    "active_branch_days"):
            self.assertRegex(config, r"(?m)^{}: ".format(key))
        for d in ["tasks/tasks", "tasks/archive/tasks", "memory/daily", "memory/learned", "hooks", ".cache"]:
            self.assertTrue((repo / ".groove" / d).is_dir(), d)
        self.assertIn("# memory/", (repo / ".groove" / ".gitignore").read_text())
        settings = json.loads((repo / ".claude" / "settings.json").read_text())
        self.assertEqual(settings["model"], "opus")
        self.assertEqual(settings["enabledPlugins"], {"x@y": True, "groove@groove": True})
        self.assertIn("groove", settings["extraKnownMarketplaces"])

    @unittest.skipIf(os.name == "nt", "sh stubs on PATH can't stand in for Windows commands")
    def test_decides_rather_than_asks(self):
        repo = make_repo(index_md=None)
        git(repo, "config", "user.name", "Ada Lovelace")
        no_herdr = tempfile.mkdtemp(prefix="groove-bin-")
        for tool, target in (("git", shutil.which("git")), ("python3", sys.executable), ("sh", shutil.which("sh"))):
            os.symlink(target, os.path.join(no_herdr, tool))  # sh: groove's hooks run through it
        r = run(INSTALL, repo, env={"PATH": no_herdr})
        self.assertEqual(r.returncode, 0, r.stderr)
        index = (repo / ".groove" / "index.md").read_text()
        self.assertIn("gate: on", index, "the worklog gate is on by default")
        self.assertNotIn("herdr:", index, "no herdr on PATH, no herdr sessions")
        self.assertIn("graph:\n  path: .groove/memory/graph", index, "the graph is on by default")
        graph = repo / ".groove" / "memory" / "graph"
        for d in ["people", "teams", "products", "resources"]:
            self.assertTrue((graph / d).is_dir(), d)
        self.assertTrue((graph / "README.md").exists())
        self.assertIn("# memory/graph/", (repo / ".groove" / ".gitignore").read_text())
        self.assertIn("✓ graph at .groove/memory/graph (0 nodes)", r.stdout)
        identity = (repo / ".groove" / "IDENTITY.md").read_text()
        self.assertIn("- Ada Lovelace", identity)
        self.assertIn("groove doctor", r.stdout, "it ends with the health checks")
        self.assertIn("All checks passed.", r.stdout)
        (repo / ".groove" / "IDENTITY.md").write_text("mine\n")
        run(INSTALL, repo, env={"PATH": no_herdr})
        self.assertEqual((repo / ".groove" / "IDENTITY.md").read_text(), "mine\n", "never overwritten")

    @unittest.skipIf(os.name == "nt", "sh stubs on PATH can't stand in for Windows commands")
    def test_herdr_on_path_turns_herdr_sessions_on(self):
        repo = make_repo(index_md=None)
        path = stub_bin(herdr="exit 0") + os.pathsep + SYSTEM_PATH
        self.assertEqual(run(INSTALL, repo, "--no-doctor", env={"PATH": path}).returncode, 0)
        self.assertIn("herdr:\n  enabled: on", (repo / ".groove" / "index.md").read_text())

    def test_a_folder_that_isnt_a_repo_gets_git_init(self):
        folder = tempfile.mkdtemp(prefix="groove-nogit-")
        r = run(INSTALL, folder, "--prefix", "GRV", "--no-doctor")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("initialised this folder as a repository", r.stdout)
        self.assertTrue(os.path.isdir(os.path.join(folder, ".git")))

    @unittest.skipIf(os.name == "nt", "sh stubs on PATH can't stand in for Windows commands")
    def test_installs_the_backlog_cli_with_npm(self):
        repo = make_repo(index_md=None)
        bindir = tempfile.mkdtemp(prefix="groove-bin-")
        npm = os.path.join(bindir, "npm")
        with open(npm, "w") as f:
            f.write('#!/bin/sh\necho "$@" > "{0}/npm-args"\nprintf \'#!/bin/sh\\necho 9.9.9\\n\' > "{0}/backlog"\n'
                    'chmod +x "{0}/backlog"\n'.format(bindir))
        os.chmod(npm, 0o755)
        r = run_hook(INSTALL, {}, repo, extra_env=dict(NO_CLI, PATH=bindir + os.pathsep + SYSTEM_PATH), args=("--no-doctor",))
        self.assertIn("✓ backlog 9.9.9 installed", r.stdout)
        with open(os.path.join(bindir, "npm-args")) as f:
            self.assertEqual(f.read().strip(), "install -g backlog.md")

    @unittest.skipIf(os.name == "nt", "sh stubs on PATH can't stand in for Windows commands")
    def test_grooveherdr_in_one_step(self):
        repo = make_repo(index_md=None)
        plugin = tempfile.mkdtemp(prefix="grooveherdr-")
        os.makedirs(os.path.join(plugin, "scripts"))
        with open(os.path.join(plugin, "scripts", "setup.py"), "w") as f:
            f.write("import sys; print('setup', *sys.argv[1:])\n")
        log = os.path.join(tempfile.mkdtemp(), "calls")
        listing = json.dumps({"result": {"plugins": [{"plugin_id": "grooveherdr", "plugin_root": plugin}]}})
        flag = log + ".installed"
        bindir = stub_bin(
            claude='echo "claude $*" >> {}'.format(log),
            herdr='echo "herdr $*" >> {log}\n'
                  'case "$*" in\n'
                  '  "plugin list --json") [ -f {flag} ] && echo \'{listing}\' || echo \'{{"result": {{"plugins": []}}}}\' ;;\n'
                  '  "plugin install"*) touch {flag} ;;\n'
                  'esac'.format(log=log, flag=flag, listing=listing))
        env = {"PATH": bindir + os.pathsep + SYSTEM_PATH}
        r = run(INSTALL, repo, "--no-doctor", env=env)
        self.assertIn("ℹ herdr found: grooveherdr", r.stdout, "offered, not done, without the flag")
        r = run(INSTALL, repo, "--no-doctor", "--grooveherdr", env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(log) as f:
            calls = f.read()
        self.assertIn("claude plugin install grooveherdr@groove --scope project", calls)
        self.assertIn("herdr plugin install andreadellacorte/groove/grooveherdr --yes", calls)
        self.assertIn("✓ grooveherdr: herdr set up (setup install --home {})".format(repo), r.stdout)
        r = run(INSTALL, repo, "--no-doctor", "--grooveherdr", env=env)
        self.assertIn("herdr plugin already installed", r.stdout, "re-running doesn't install it twice")

    def test_commits_what_it_wrote_and_nothing_else(self):
        repo = make_repo(index_md=None)
        (repo / ".claude").mkdir()
        (repo / ".claude" / "settings.json").write_text('{"model": "opus"}')
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "settings")
        (repo / "notes.md").write_text("mine, uncommitted\n")
        git(repo, "add", "notes.md")
        r = run(INSTALL, repo, "--no-doctor", env=GIT_ENV)
        self.assertIn("✓ git: committed groove's files locally", r.stdout)
        committed = git(repo, "show", "--name-only", "--format=", "HEAD")
        for path in [".groove/index.md", ".groove/IDENTITY.md", "backlog.config.yml", ".claude/settings.json"]:
            self.assertIn(path, committed)
        self.assertNotIn("notes.md", committed, "the user's staged work stays staged, uncommitted")
        self.assertIn("A  notes.md", git(repo, "status", "--porcelain"))
        gate = run_hook(HOOKS / "worklog-gate.py", {}, repo)
        self.assertEqual(gate.stdout.strip(), "", "the gate it just turned on has nothing to send back")
        head = git(repo, "rev-parse", "HEAD")
        (repo / ".groove" / "memory" / "daily" / "2026-01-02.md").write_text("the user's, uncommitted\n")
        self.assertNotIn("git:", run(INSTALL, repo, "--no-doctor", env=GIT_ENV).stdout, "a re-run writes nothing")
        self.assertEqual(git(repo, "rev-parse", "HEAD"), head, "and commits none of the user's later work")

    def test_the_setup_commit_follows_the_repo_convention(self):
        repo = make_repo(with_section(INDEX, 'commits:\n  template: "{subject} (NOTES-1)"'))
        run(INSTALL, repo, "--no-doctor", env=GIT_ENV)
        self.assertEqual(git(repo, "log", "-1", "--format=%s").strip(),
                         "groove: set up this repo (admin-install) (NOTES-1)")

    def test_no_git_identity_is_said_plainly(self):
        parent = tempfile.mkdtemp(prefix="groove-work-")
        repo = os.path.join(parent, "new")
        os.makedirs(repo)
        env = dict(NO_IDENTITY, HOME=tempfile.mkdtemp(prefix="groove-home-"))
        r = run(INSTALL, repo, "--no-doctor", env=env)
        self.assertIn("no git identity here", r.stdout)
        self.assertIn("A  .groove/index.md", git(repo, "status", "--porcelain"), "staged, ready for the commit")
        self.assertEqual(subprocess_code(["git", "-C", repo, "rev-parse", "--verify", "-q", "HEAD"]), 1,
                         "no commit under a made-up identity")
        os.makedirs(os.path.join(parent, "notes"))
        git(os.path.join(parent, "notes"), "init", "-q")
        git(os.path.join(parent, "notes"), "config", "user.name", "Sam Example")
        git(os.path.join(parent, "notes"), "config", "user.email", "sam@example.com")
        r = run(INSTALL, repo, "--no-doctor", env=env)
        self.assertIn(os.path.join("..", "notes") + ": Sam Example <sam@example.com>", r.stdout, "the identity next door, for the user to pick")
        self.assertIn("--identity-from", r.stdout)
        self.assertEqual(run(INSTALL, repo, "--no-doctor", "--identity-from", "../elsewhere", env=env).returncode, 2)
        r = run(INSTALL, repo, "--no-doctor", "--identity-from", "../notes", env=env)
        self.assertIn("this repo commits as Sam Example <sam@example.com>", r.stdout)
        self.assertIn("✓ git: committed groove's files locally", r.stdout, "the re-run makes the commit it couldn't")
        self.assertEqual(git(repo, "config", "--local", "user.email").strip(), "sam@example.com")
        self.assertEqual(git(repo, "log", "--format=%an <%ae>").strip(), "Sam Example <sam@example.com>")
        self.assertIn(".groove/index.md", git(repo, "show", "--name-only", "--format=", "HEAD"))
        self.assertNotIn("git:", run(INSTALL, repo, "--no-doctor", env=env).stdout, "then a re-run writes nothing")

    def test_settings_claude_plugin_install_wrote_are_committed_too(self):
        """`claude plugin install groove@groove --scope project` writes .claude/settings.json just before admin-install
        runs. Holding only groove's entries, it's groove's to commit, not the user's uncommitted change."""
        repo = make_repo(index_md=None)
        (repo / ".claude").mkdir()
        (repo / ".claude" / "settings.json").write_text(json.dumps({
            "enabledPlugins": {"groove@groove": True},
            "extraKnownMarketplaces": {"groove": {"source": {"source": "github", "repo": "andreadellacorte/groove"}}}}))
        run(INSTALL, repo, "--no-doctor", env=GIT_ENV)
        self.assertIn(".claude/settings.json", git(repo, "show", "--name-only", "--format=", "HEAD"))
        self.assertEqual(git(repo, "status", "--porcelain"), "")

    def test_settings_with_other_changes_are_left_to_the_user(self):
        repo = make_repo(index_md=None)
        (repo / ".claude").mkdir()
        (repo / ".claude" / "settings.json").write_text('{"model": "opus"}')
        run(INSTALL, repo, "--no-doctor", env=GIT_ENV)
        self.assertNotIn(".claude/settings.json", git(repo, "show", "--name-only", "--format=", "HEAD"))
        self.assertIn(".claude/", git(repo, "status", "--porcelain"))

    def test_rerun_keeps_what_the_user_owns(self):
        repo = make_repo()
        run(INSTALL, repo, "--prefix", "GRV")
        (repo / ".groove" / ".gitignore").write_text("memory/\n")
        (repo / "backlog.config.yml").write_text('backlog_directory: "backlog"\ntask_prefix: "X"\n')
        r = run(INSTALL, repo, "--prefix", "ABC")
        self.assertEqual((repo / ".groove" / ".gitignore").read_text(), "memory/\n")
        self.assertEqual((repo / "backlog.config.yml").read_text(), 'backlog_directory: "backlog"\ntask_prefix: "X"\n')
        self.assertIn("points at backlog", r.stdout)
        self.assertEqual((repo / ".groove" / "index.md").read_text(), INDEX)

    def test_dry_run_writes_nothing(self):
        repo = make_repo(index_md=None)
        r = run(INSTALL, repo, "--dry-run")
        self.assertIn("would write: index, backlog", r.stdout)
        self.assertFalse((repo / ".groove").exists())
        self.assertFalse((repo / "backlog.config.yml").exists())

    def test_default_prefix_and_bad_prefix(self):
        repo = make_repo(index_md=None)
        git(repo, "remote", "add", "origin", "git@github.com:me/groove.git")
        self.assertIn("prefix GRV", run(INSTALL, repo).stdout)
        self.assertEqual(run(INSTALL, make_repo(), "--prefix", "G-1").returncode, 2)

    def test_invalid_settings_are_left_alone(self):
        repo = make_repo()
        (repo / ".claude").mkdir()
        (repo / ".claude" / "settings.json").write_text("{ nope")
        self.assertIn("isn't valid JSON", run(INSTALL, repo, "--prefix", "GRV").stdout)
        self.assertEqual((repo / ".claude" / "settings.json").read_text(), "{ nope")

    def test_a_repo_below_2_0_is_refused(self):
        repo = make_repo(INDEX.replace("2.0.0", "1.0.1"))
        r = run(INSTALL, repo, "--prefix", "GRV")
        self.assertEqual(r.returncode, 3)
        self.assertIn("✗ This repo is on groove 1.0.1, and groove 3 moves only repos on 2.x", r.stdout)
        self.assertFalse((repo / "backlog.config.yml").exists())

    def test_keys_2_0_dropped_no_longer_stop_it(self):
        repo = make_repo(INDEX.replace("---\n", "---\ntasks:\n  storage: beans\n", 1))
        self.assertEqual(run(INSTALL, repo, "--prefix", "GRV").returncode, 0)


class Doctor(unittest.TestCase):
    def test_healthy_after_install(self):
        repo = make_repo(index_md=None)
        run(INSTALL, repo, "--prefix", "GRV")
        r = run(DOCTOR, repo)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("All checks passed.", r.stdout)
        self.assertIn("ℹ backlog isn't on PATH", r.stdout)
        self.assertRegex(r.stdout, r"python\n  ✓ hooks run Python 3\.\d+\.\d+ \(.+\)\n  ✓ hook output is UTF-8\n")

    def test_hook_output_not_utf8(self):
        r = run(DOCTOR, make_repo(), env={"PYTHONIOENCODING": "latin-1"})
        self.assertRegex(r.stdout, r"✗ hook output is \S+, not UTF-8")

    @unittest.skipIf(os.name == "nt", "a PATH with sh and no Python")
    def test_no_python_for_the_hooks(self):
        repo = make_repo()
        bindir = tempfile.mkdtemp(prefix="groove-bin-")
        for tool in ("sh", "git"):
            os.symlink(shutil.which(tool), os.path.join(bindir, tool))
        env = dict(os.environ, PATH=bindir, CLAUDE_PROJECT_DIR=str(repo), CLAUDE_PLUGIN_ROOT=str(ROOT))
        env.pop("GROOVE_PYTHON", None)
        r = subprocess.run([sys.executable, str(DOCTOR)], capture_output=True, text=True, env=env, cwd=str(repo))
        self.assertIn("✗ the hooks' launcher found no Python 3.9 or later", r.stdout)
        self.assertIn("set GROOVE_PYTHON", r.stdout)

    def test_problems_come_with_fixes(self):
        repo = make_repo(with_section(INDEX.replace("2.0.0", "1.0.0"), "graph:\n  path: graph"))
        (repo / "AGENTS.md").write_text("x")
        (repo / "CLAUDE.md").write_text("# c\n")
        r = run(DOCTOR, repo)
        self.assertEqual(r.returncode, 1)
        for text in ["✗ repo at groove 1.0.0: groove 3 moves only repos on 2.x", "✗ task store not set up",
                     "✗ missing memory folders", "✗ graph.path is graph", "✗ CLAUDE.md doesn't import AGENTS.md"]:
            self.assertIn(text, r.stdout)
        self.assertIn("5 issues found.", r.stdout)

    def test_a_moved_folder_has_no_install_record(self):
        repo = make_repo(index_md=None)
        run(INSTALL, repo, "--prefix", "GRV")
        home = tempfile.mkdtemp(prefix="groove-claude-")
        os.makedirs(os.path.join(home, "plugins"))

        def doctor(*records):
            with open(os.path.join(home, "plugins", "installed_plugins.json"), "w") as f:
                json.dump({"version": 2, "plugins": {"groove@groove": list(records)}}, f)
            return run_hook(DOCTOR, {}, repo, extra_env=dict(NO_CLI, CLAUDE_CONFIG_DIR=home))

        old = {"scope": "project", "installPath": str(ROOT), "projectPath": "/gone/herd"}
        r = doctor(old)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("✗ Claude Code has no groove install for this folder (installed for /gone/herd: moved?)", r.stdout)
        self.assertIn("claude plugin install groove@groove --scope project", r.stdout)
        self.assertEqual(doctor(old, dict(old, projectPath=str(repo))).returncode, 0, "installed here too")
        self.assertEqual(doctor({"scope": "user", "installPath": str(ROOT)}).returncode, 0, "a user install covers it")
        self.assertEqual(doctor(dict(old, installPath="/elsewhere")).returncode, 0,
                         "groove running from a checkout (--plugin-dir): the records say nothing about it")

    def test_no_groove(self):
        r = run(DOCTOR, make_repo(index_md=None))
        self.assertEqual(r.returncode, 1)
        self.assertIn("no .groove/index.md", r.stdout)


class DecisionsPy(unittest.TestCase):
    """scripts/decisions.py: the user's decisions in their own words, quoted by ID."""

    def setUp(self):
        self.repo = make_repo()

    def d(self, *args, ok=True):
        r = run(DECISIONS, self.repo, *args)
        if ok:
            self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def record(self):
        return (self.repo / ".groove" / "memory" / "decisions.md").read_text()

    def test_add_keeps_the_words_verbatim(self):
        words = "Keep it running all the time.\n\nNot in finite runs:  ever."
        self.assertEqual(self.d("add", "--title", "Always on", "--said", words, "--at", "2026-12-08 12:00").stdout.strip(),
                         "D-0001")
        text = self.record()
        self.assertIn("## D-0001 — Always on\n- date: 2026-12-08 12:00 · by: the user · status: active", text)
        self.assertIn("> Keep it running all the time.\n>\n> Not in finite runs:  ever.", text)
        shown = json.loads(self.d("show", "D-0001", "--json").stdout)
        self.assertEqual(shown["said"], words, "the same words come back out, spacing and all")

    def test_refuses_without_the_users_words(self):
        for args in (["--title", "x"], ["--title", "x", "--said", "   "], ["--said", "go"]):
            with self.subTest(args=args):
                self.assertEqual(self.d("add", *args, ok=False).returncode, 1)
        self.assertFalse((self.repo / ".groove" / "memory" / "decisions.md").exists(), "nothing written")

    def test_supersede_and_list(self):
        self.d("add", "--title", "Always on", "--said", "Keep it running.")
        self.assertEqual(self.d("add", "--title", "Weekdays", "--said", "Weekdays only.", "--supersedes", "d-0001")
                         .stdout.strip(), "D-0002")
        self.assertIn("status: superseded by D-0002", self.record())
        self.assertIn("- supersedes: D-0001", self.record())
        self.assertEqual([l.split()[0] for l in self.d("list").stdout.splitlines()], ["D-0002"])
        self.assertEqual(len(self.d("list", "--all").stdout.splitlines()), 2)
        self.assertEqual(self.d("add", "--title", "x", "--said", "y", "--supersedes", "D-0009", ok=False).returncode, 1)

    def test_deviations_due_and_review(self):
        self.d("add", "--title", "Always on", "--said", "Keep it running.")
        self.d("add", "--title", "Other", "--said", "Something else.")
        self.d("deviate", "D-0001", "--what", "Paused for a release", "--review", "2026-12-01", "--on", "2026-11-28")
        self.assertIn("D-0001 deviation 1: Paused for a release (review 2026-12-01)", self.d("due", "--today", "2026-12-08").stdout)
        self.assertEqual(self.d("due", "--today", "2026-11-30").stdout, "", "not due yet")
        self.d("review", "D-0001", "--next", "2026-12-20")
        self.assertEqual(self.d("due", "--today", "2026-12-08").stdout, "")
        self.d("review", "D-0001", "--close", "back on")
        self.assertRegex(self.record(), r"review 2026-12-20 · closed \d{4}-\d{2}-\d{2}: back on")
        self.assertIn("## D-0002 — Other", self.record(), "the next decision is still whole")
        self.assertEqual(self.d("review", "D-0001", "--close", "again", ok=False).returncode, 1, "no open deviation left")

    def test_since(self):
        self.d("add", "--title", "Old", "--said", "a", "--at", "2026-12-01 09:00")
        self.d("add", "--title", "New", "--said", "b", "--at", "2026-12-08 09:00")
        self.assertEqual(self.d("since", "2026-12-05").stdout.split()[0], "D-0002")

    def test_only_in_a_groove_repo(self):
        plain = make_repo(index_md=None)
        self.assertEqual(run(DECISIONS, plain, "list").returncode, 1)


class TaskPy(unittest.TestCase):
    """scripts/task.py (#44), on its file fallback, so CI needs no backlog binary."""

    def setUp(self):
        self.repo = make_repo(index_md=None)
        run(INSTALL, self.repo, "--prefix", "TP", "--no-doctor")

    def test_a_folded_title_reads_whole_and_survives_updates(self):
        """Backlog.md folds a long title over lines (`title: >-`); groove read it as `>-`."""
        folder = self.repo / ".groove" / "tasks" / "tasks"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "tp-0009 - A long title.md").write_text(
            "---\nid: TP-0009\ntitle: >-\n  A long title that Backlog.md\n  folded over two lines\nstatus: To Do\n"
            "kind: >-\n  scout\nlabels: []\ndependencies: []\n---\n\n## Description\n")
        self.assertEqual(self.rows()["TP-0009"]["title"], "A long title that Backlog.md folded over two lines")
        self.assertIn("A long title that Backlog.md folded over two lines", self.task("list").stdout)
        self.task("update", "TP-0009", "--status", "In Progress", "--set", "kind=ship")
        text = (folder / "tp-0009 - A long title.md").read_text()
        self.assertNotIn("  scout", text, "replacing a key takes its continuation lines with it")
        row = self.rows()["TP-0009"]
        self.assertEqual((row["title"], row["status"], row["kind"]),
                         ("A long title that Backlog.md folded over two lines", "In Progress", "ship"))

    def test_decisions_field_is_a_list(self):
        tid = self.task("create", "Carry it out").stdout.strip().split()[0]
        self.task("update", tid, "--set", "decisions=d-0003, D-0007")
        t = json.loads(self.task("show", tid, "--json").stdout)
        self.assertEqual(t.get("decisions"), ["D-0003", "D-0007"])
        self.assertIn("decisions: D-0003, D-0007", self.task("show", tid).stdout, "the text view shows them too")

    def task(self, *args, ok=True):
        r = run_hook(TASK, {}, self.repo, extra_env=dict(NO_CLI, GROOVE_TASK_NO_CLI="1"), args=args)
        if ok:
            self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def rows(self, *args):
        return {r["id"]: r for r in json.loads(self.task("list", "--json", *args).stdout)}

    def test_create_update_finish(self):
        a = self.task("create", "Add a hello doc", "--type", "task", "--desc", "Goal: hello",
                      "--ac", "docs/hello.md exists", "--ac", "linked from README", "--set", "kind=ship").stdout.strip()
        self.assertEqual(a, "TP-0001")
        b = self.task("create", "Later", "--status", "To Do", "--priority", "high").stdout.strip()
        self.task("update", b, "--dep", a)
        self.task("update", a, "--note", "started", "--check-ac", "1", "--add-label", "docs", "--set", "worktree=true")
        rows = self.rows("--open")
        self.assertEqual(list(rows), ["TP-0002", "TP-0001"], "highest priority first")
        self.assertFalse(rows[b]["is_ready"], "waits on an open task")
        self.assertEqual((rows[a]["kind"], rows[a]["worktree"], rows[a]["labels"]), ("ship", "true", ["docs"]))
        self.assertEqual([c["checked"] for c in rows[a]["acceptance"]], [True, False])
        shown = json.loads(self.task("show", a, "--json").stdout)
        self.assertIn("started", shown["notes"])
        self.assertEqual(shown["description"], "Goal: hello")
        self.assertNotEqual(self.task("update", a, "--status", "Done", ok=False).returncode, 0,
                            "Done only through `done`, with a Final Summary")
        self.task("done", a, "--summary", "Added docs/hello.md")
        self.assertTrue(self.rows()[b]["is_ready"], "its dependency is Done")
        self.task("scrap", b, "--reason", "not needed")
        done = self.rows("--done-since", "2000-01-01")
        self.assertEqual(done[a]["final_summary"], "Added docs/hello.md")
        self.assertEqual((done[b]["labels"], done[b]["final_summary"]), (["scrapped"], "Scrapped: not needed"))
        self.task("archive", a)
        self.assertNotIn(a, self.rows())
        self.assertIn(a, self.rows("--archived"))
        self.assertEqual(self.task("create", "Next").stdout.strip(), "TP-0003", "archived IDs aren't reused")
        desc = self.repo / "desc.md"
        desc.write_text("## Context\nfrom a file\n\n## Goal\nheadings survive\n")
        c = self.task("create", "From a file", "--desc-file", str(desc)).stdout.strip()
        self.assertEqual(json.loads(self.task("show", c, "--json").stdout)["description"],
                         "## Context\nfrom a file\n\n## Goal\nheadings survive")

    def test_promises_and_mistakes_are_labels(self):
        p = self.task("create", "Come back to it", "--label", "promise", "--status", "To Do", "--priority", "deferred").stdout.strip()
        self.task("create", "Wrong file", "--type", "bug", "--label", "mistake")
        listed = json.loads(self.task("list", "--label", "promise", "--open", "--json").stdout)
        self.assertEqual([t["id"] for t in listed], [p])
        self.assertNotEqual(self.task("container", "promises", ok=False).returncode, 0, "groove 4.0 has no containers")

    def test_refusals(self):
        self.assertNotEqual(self.task("show", "TP-9999", ok=False).returncode, 0)
        self.assertNotEqual(self.task("create", "x", "--status", "Done", ok=False).returncode, 0)
        self.assertNotEqual(self.task("create", "x", "--set", "title=y", ok=False).returncode, 0,
                            "--set is only for groove's fields")


class SessionList(unittest.TestCase):
    def setUp(self):
        self.repo = make_repo(with_section(INDEX, "herdr:\n  enabled: on\n  max_active: 1"))
        (self.repo / "backlog.config.yml").write_text('task_prefix: "GRV"\n')
        write_task(self.repo, "GRV-0042", "title: 'Add the retry guard'\nstatus: In Progress\nkind: ship\nworktree: ../api-GRV-0042\n")
        write_task(self.repo, "GRV-0048", "title: 'Stalled'\nstatus: In Progress\nworktree: ../api-GRV-0048\n")
        write_task(self.repo, "GRV-0051", "title: 'Survey'\nstatus: In Progress\nkind: scout\nrepo: ../notes\nworktree: ''\n")
        write_task(self.repo, "GRV-0060", "title: 'In the repo itself'\nstatus: In Progress\nkind: ship\nworktree:\n")
        write_task(self.repo, "GRV-0061", "title: 'Not started yet'\nstatus: In Progress\nkind: ship\nworktree: true\n")
        write_task(self.repo, "GRV-0062", "title: 'Plain task'\nstatus: In Progress\n")
        handoffs = self.repo / ".groove" / "handoffs"
        handoffs.mkdir()
        (handoffs / "GRV-0051.md").write_text("report")
        (handoffs / "GRV-0060.brief.md").write_text("brief")

    def listing(self, tabs=None, workspaces=None, agents=None):
        args = []
        for flag, data in (("--tabs", tabs), ("--workspaces", workspaces), ("--agents", agents)):
            if data is not None:
                path = self.repo / (flag.strip("-") + ".json")
                path.write_text(json.dumps(data))
                args += [flag, str(path)]
        return run(SESSIONS, self.repo, *args)

    def test_join_and_flags(self):
        r = self.listing({"tabs": [{"tab_id": "w1:t2", "workspace_id": "w1", "label": "GRV-0042"},
                                   {"tab_id": "w2:t1", "workspace_id": "w2", "name": "grv-0051"},
                                   {"tab_id": "w1:t3", "workspace_id": "w1", "label": "GRV-0007"},
                                   {"tab_id": "w1:t1", "workspace_id": "w1", "label": "scratch"}]},
                         {"workspaces": [{"workspace_id": "w1", "label": "Area one"}, {"id": "w2", "label": "Area two"}]},
                         [{"tab_id": "w1:t2", "state": "working"}, {"tabId": "w2:t1", "status": "idle"}])
        out = r.stdout
        self.assertIn("Sessions (3 of 1 open)", out)
        self.assertRegex(out, r"GRV-0042\s+ship\s+working\s+Add the retry guard\s+Area one\s+\.\./api-GRV-0042")
        self.assertRegex(out, r"GRV-0051\s+scout\s+idle\s+Survey\s+Area two\s+report ✓\s+\.\./notes",
                         "no worktree: the task runs in its repo")
        self.assertIn("⚠ tab GRV-0007 has no open task", out)
        self.assertIn("⚠ GRV-0048 is In Progress and had a session, but has no tab", out)
        self.assertIn("⚠ GRV-0060 is In Progress and had a session, but has no tab", out, "a brief, no worktree")
        self.assertNotIn("GRV-0061", out, "worktree: true is a request, not a session")
        self.assertNotIn("GRV-0062", out, "a plain In Progress task never had a session")
        self.assertNotIn("scratch", out)
        self.assertIn("over herdr.max_active (1)", out)

    def test_a_folded_title_shows_whole(self):
        write_task(self.repo, "GRV-0063", "title: >-\n  Folded by\n  Backlog.md\nstatus: In Progress\nkind: ship\n")
        out = self.listing({"tabs": [{"tab_id": "w1:t4", "workspace_id": "w1", "label": "GRV-0063"}]}).stdout
        self.assertRegex(out, r"GRV-0063\s+ship\s+no agent\s+Folded by Backlog\.md\s")

    def test_agent_states_in_the_agreed_words(self):
        """herdr's blocked is asking and its done is unread: `done` is for tasks."""
        out = self.listing({"tabs": [{"tab_id": "w1:t1", "workspace_id": "w1", "label": "GRV-0042"},
                                     {"tab_id": "w1:t2", "workspace_id": "w1", "label": "GRV-0051"}]},
                           {"workspaces": [{"workspace_id": "w1", "label": "Area one"}]},
                           [{"tab_id": "w1:t1", "agent_status": "blocked"}, {"tab_id": "w1:t2", "agent_status": "done"}]).stdout
        self.assertRegex(out, r"GRV-0042\s+ship\s+asking")
        self.assertRegex(out, r"GRV-0051\s+scout\s+unread")

    def test_says_resume_only_when_a_session_was_recorded(self):
        """session-start resumes the Claude session recorded in the task's `session`; without one it starts anew."""
        write_task(self.repo, "GRV-0070", "title: 'Resumable'\nstatus: In Progress\nkind: ship\nsession: 3f9c2a1e\n")
        out = self.listing({"tabs": []}).stdout
        self.assertIn("⚠ GRV-0070 is In Progress and had a session, but has no tab — /groove:session-start GRV-0070 "
                      "to resume it, or park it", out)
        self.assertIn("⚠ GRV-0060 is In Progress and had a session, but has no tab — /groove:session-start GRV-0060 "
                      "to start a new session, or park it", out)

    def test_task_space_from_before_2_2(self):
        """groove 2.1 gave each task its own space: a workspace labelled with the task ID is still its session."""
        out = self.listing({"tabs": []}, {"workspaces": [{"workspace_id": "w3", "label": "GRV-0048"},
                                                         {"workspace_id": "w4", "label": "GRV-0009"}]},
                           [{"workspace_id": "w3", "agent_status": "idle", "tab_id": "w3:t1"}]).stdout
        self.assertRegex(out, r"GRV-0048\s+-\s+idle\s+Stalled\s+own space\s+\.\./api-GRV-0048")
        self.assertNotIn("GRV-0048 is In Progress", out)
        self.assertIn("⚠ workspace GRV-0009 has no open task", out)

    def test_labels_must_look_like_task_ids(self):
        """Without a configured prefix, any letters work, but tabs named like "oi-ops" aren't task sessions."""
        (self.repo / "backlog.config.yml").unlink()
        out = self.listing({"tabs": [{"tab_id": "w1:t1", "workspace_id": "w1", "label": "oi-ops"},
                                     {"tab_id": "w1:t2", "workspace_id": "w1", "label": "GRV-0042"},
                                     {"tab_id": "w1:t3", "workspace_id": "w1", "label": "GRV-0042.01x"}]}).stdout
        self.assertIn("Sessions (1 of 1 open)", out)
        self.assertNotIn("oi-ops", out)

    def test_real_herdr_output(self):
        """herdr 0.9.5's own JSON (tests/fixtures/herdr-0.9.5): lists under "result", the state in agent_status,
        agents carrying their tab_id."""
        fixtures = ROOT / "tests" / "fixtures" / "herdr-0.9.5"
        tabs = json.loads((fixtures / "tab-list.json").read_text())
        ws = json.loads((fixtures / "workspace-list.json").read_text())
        ag = json.loads((fixtures / "agent-list.json").read_text())
        labels = {"w1:t1": "GRV-0042", "w2:t1": "GRV-0051"}
        for t in tabs["result"]["tabs"]:
            t["label"] = labels.get(t["tab_id"], t["label"])
        out = self.listing(tabs, ws, ag).stdout
        self.assertIn("Sessions (2 of 1 open)", out)
        self.assertRegex(out, r"GRV-0042\s+ship\s+idle\s+Add the retry guard\s+Area one", "the agent in w1:t1 is idle")
        self.assertRegex(out, r"GRV-0051\s+scout\s+no agent\s+Survey\s+Area two", "w2:t1 has no agent")
        self.assertNotIn("GRV-0042 is In Progress", out)
        self.assertNotIn("notes", out.split("\n")[0])

    def test_bad_json(self):
        (self.repo / "tabs.json").write_text("not json")
        self.assertEqual(run(SESSIONS, self.repo, "--tabs", str(self.repo / "tabs.json")).returncode, 2)

    def test_needs_tabs_or_workspaces(self):
        self.assertEqual(run(SESSIONS, self.repo).returncode, 2)


class GraphRender(unittest.TestCase):
    def setUp(self):
        self.repo = make_repo(with_section(INDEX, "graph:\n  path: graph"))
        g = self.repo / "graph"
        for folder in ("people", "teams"):
            (g / folder).mkdir(parents=True)
        (g / "README.md").write_text("x")
        (g / "people" / "sam-rivera.md").write_text("---\nid: sam-rivera\ntype: person\ntitle: Sam Rivera\n"
                                                     "reports_to: [jo-chen]\nmember_of: [platform-team]\n"
                                                     "owns: [billing-service]\ntags: [backend]\ntasks: [GRV-1]\n---\n")
        (g / "people" / "jo-chen.md").write_text("---\nid: jo-chen\ntype: person\ntitle: Jo Chen\nmanages: [ana]\n---\n")
        (g / "teams" / "platform-team.md").write_text("---\nid: platform-team\ntype: team\ntitle: Platform\n---\n")

    def test_around_a_node(self):
        out = run(GRAPH, self.repo, "sam-rivera").stdout
        self.assertIn('sam_rivera(["Sam Rivera"])', out)
        self.assertIn('platform_team[["Platform"]]', out)
        self.assertIn("sam_rivera -- reports_to --> jo_chen", out)
        self.assertIn('jo_chen_more("+1 more") -.- jo_chen', out)
        self.assertNotIn("GRV-1", out, "tasks aren't edges")
        self.assertIn("no node file for billing-service", out)

    def test_by_type_and_tag(self):
        out = run(GRAPH, self.repo, "type:team").stdout
        self.assertIn("platform_team", out)
        self.assertNotIn("sam_rivera(", out)
        self.assertIn("sam_rivera(", run(GRAPH, self.repo, "tag:backend").stdout)

    def test_errors(self):
        self.assertEqual(run(GRAPH, self.repo, "nobody").returncode, 1)
        self.assertEqual(run(GRAPH, make_repo(), "x").returncode, 1)


if __name__ == "__main__":
    unittest.main()
