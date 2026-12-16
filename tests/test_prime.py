"""The SessionStart hook (and its --text mode) in fixture repos."""
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import INDEX, SESSION_START, SYSTEM_PATH, make_repo, run_hook, with_section

BUDGET = 3000
DECISIONS_FILE = ("# Decisions\n\n## D-0001 — Always on\n- date: 2026-12-01 12:00 · by: the user · status: superseded by D-0002\n\n"
                  "> Keep it running.\n\n## D-0002 — Weekdays\n- date: 2026-12-08 09:00 · by: the user · status: active\n\n"
                  "> Weekdays only.\n\n### Deviations\n- 2026-12-01: Paused · review 2026-12-02 · open\n")  # groove's own text: rules plus status lines, identity excluded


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
        for mode, phrase in [("on", "only uncommitted groove files this session changed"), ("strict", "any uncommitted file in the repo this session changed")]:
            with self.subTest(mode=mode):
                text = context(make_repo(with_section(INDEX, "worklog:\n  gate: " + mode)))
                self.assertIn("Keep track as you go", text)
                self.assertIn(phrase, text)

    def test_keep_track_rule_names_the_commit_convention(self):
        index = with_section(INDEX, "worklog:\n  gate: on")
        self.assertNotIn("convention", context(make_repo(index)))
        text = context(make_repo(with_section(index, 'commits:\n  template: "{subject} (NOTES-1)"')))
        self.assertIn("Messages follow this repo's convention: `{subject} (NOTES-1)` ({subject} is yours).", text)

    def test_keep_track_rule_follows_the_session_override(self):
        repo = make_repo(with_section(INDEX, "worklog:\n  gate: on"))
        self.assertNotIn("Keep track as you go", context(repo, {"GROOVE_WORKLOG_GATE": "off"}))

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
        repo = make_repo(INDEX.replace("groove-version: 2.0.0", "groove-version: 0.23.1"))
        self.assertIn("/groove:admin-update", context(repo))
        repo = make_repo()
        (repo / ".agents" / "skills" / "groove-daily-start").mkdir(parents=True)
        self.assertIn("/groove:admin-update", context(repo))
        repo = make_repo()  # the leftovers admin-doctor lists count too (lib/groove.py legacy_setup)
        (repo / ".groove" / "hooks" / "claude").mkdir(parents=True)
        (repo / ".groove" / "hooks" / "claude" / "worklog-gate.sh").write_text("#!/bin/sh\n")
        self.assertIn("still has the groove 0.x setup", context(repo))
        self.assertNotIn("0.x setup", context(make_repo()), "a 2.x repo without leftovers")

    def test_task_counts_come_from_the_files(self):
        repo = make_repo()
        (repo / "backlog.config.yml").write_text('backlog_directory: ".groove/tasks"\n')
        tasks = repo / ".groove" / "tasks" / "tasks"
        tasks.mkdir(parents=True)
        for i, status in enumerate(["In Progress", "To Do", "To Do", "Done"]):
            (tasks / "grv-000{} - t.md".format(i)).write_text("---\nid: GRV-000{}\nstatus: {}\n---\n".format(i, status))
        self.assertIn("Tasks: 1 In Progress, 2 To Do", context(repo, {"PATH": SYSTEM_PATH}))

    def test_work_log_counts_thread_headings_until_the_next_section(self):
        from datetime import date
        repo = make_repo()
        daily = repo / ".groove" / "memory" / "daily"
        daily.mkdir(parents=True)
        log = daily / (date.today().isoformat() + ".md")
        log.write_text("# today\n\n## Work log\n\n<!-- one \"### <thread> — what, for whom\" entry per thread -->\n\n"
                       "### GRV-0001 — the first thread\n- did a thing\n- and another\n\n### a second thread\n- x\n\n"
                       "## Done today\n\n### a closing section heading, not an entry\n")
        self.assertIn("Today's log: 2 Work log entries.", context(repo))
        log.write_text("## Work log\n\n- a bullet\n- another bullet\n")
        self.assertIn("Today's log: 0 Work log entries.", context(repo), "bullets aren't threads")

    def test_a_missing_task_store_is_said(self):
        self.assertIn("Tasks: not set up yet", context(make_repo()))

    def test_groove_text_stays_within_budget(self):
        index = with_section(with_section(INDEX, "worklog:\n  gate: strict"), "graph:\n  path: graph/")
        repo = make_repo(index)
        (repo / ".groove" / ".cache").mkdir()
        (repo / ".groove" / ".cache" / "pending-capture.md").write_text("# Pending capture — 2026-12-04 10:00\n")
        (repo / ".groove" / "memory").mkdir(parents=True, exist_ok=True)
        (repo / ".groove" / "memory" / "decisions.md").write_text(DECISIONS_FILE)
        text = context(repo)
        self.assertIn("Decisions: 1 active", text, "the budget counts the decisions line")
        self.assertLess(len(text), BUDGET, "groove's session text is {} characters".format(len(text)))

    def test_decisions_line(self):
        repo = make_repo()
        self.assertNotIn("active, latest", context(repo), "no record, no line")
        (repo / ".groove" / "memory").mkdir(parents=True, exist_ok=True)
        (repo / ".groove" / "memory" / "decisions.md").write_text(DECISIONS_FILE)
        text = context(repo)
        self.assertIn("Decisions: 1 active, latest D-0002 (2026-12-08); 1 deviation due for review", text)
        self.assertNotIn("Keep it running", text, "the user's words stay in the record, not in every session")

    def test_no_network_calls(self):
        source = SESSION_START.read_text()
        for word in ("urllib", "http", "socket", "curl", "requests"):
            with self.subTest(word=word):
                self.assertIsNone(re.search(r"\b" + word + r"\b", source))



class WindowsRule(unittest.TestCase):
    """#66: on Windows the session is told to run skills' `python3 ...` commands through hooks/py."""

    def load(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("session_start_under_test", str(SESSION_START))
        mod = importlib.util.module_from_spec(spec)
        import sys
        saved, sys.dont_write_bytecode = sys.dont_write_bytecode, True  # no __pycache__ in hooks/
        try:
            spec.loader.exec_module(mod)
        finally:
            sys.dont_write_bytecode = saved
        return mod

    def test_only_on_windows(self):
        mod = self.load()
        mod.WINDOWS = False
        self.assertNotIn("hooks/py", mod.rules({}))
        mod.WINDOWS = True
        mod.python3_works = lambda: False  # the Microsoft Store placeholder
        saved = os.environ.pop("CLAUDE_ENV_FILE", None)  # no env file: the rule is the only way
        self.addCleanup(lambda: saved is None or os.environ.__setitem__("CLAUDE_ENV_FILE", saved))
        rules = mod.rules({})
        self.assertIn('`sh "{}/hooks/py" ...`'.format(mod.PLUGIN_ROOT.replace("\\", "/")), rules)
        self.assertNotIn("${CLAUDE_PLUGIN_ROOT}", rules)
        mod.python3_works = lambda: True  # #91: a real python3 needs no detour, which allowed-tools don't match
        self.assertNotIn("hooks/py", mod.rules({}))

    def test_the_bash_tool_gets_a_python3_through_claude_env_file(self):
        """#91: with the Store placeholder for python3, the rule's `sh …/hooks/py` doesn't match the skills'
        allowed-tools, so every command asked for permission. With CLAUDE_ENV_FILE, hooks/bin goes first on the Bash
        tool's PATH instead (once), its python3 hands over to hooks/py, and the skills' commands run as written."""
        import tempfile
        from pathlib import Path
        mod = self.load()
        mod.WINDOWS, mod.python3_works = True, lambda: False
        env_file = Path(tempfile.mkdtemp()) / "env.sh"
        env_file.write_text("export OTHER=1\n")
        saved = os.environ.get("CLAUDE_ENV_FILE")
        self.addCleanup(lambda: os.environ.pop("CLAUDE_ENV_FILE", None) if saved is None
                        else os.environ.__setitem__("CLAUDE_ENV_FILE", saved))
        os.environ["CLAUDE_ENV_FILE"] = str(env_file)
        self.assertNotIn("hooks/py", mod.rules({}), "no rule: the Bash tool's python3 works")
        mod.PLUGIN_ROOT = "C:\\Users\\Jörg\\.claude\\plugins\\groove"
        self.assertTrue(mod.python3_for_bash())
        self.assertTrue(mod.python3_for_bash())
        text = env_file.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("export OTHER=1\n"), "appended to what other hooks wrote")
        self.assertEqual(text.count('export PATH="/c/Users/Jörg/.claude/plugins/groove/hooks/bin:$PATH"\n'), 1,
                         "once, however many sessions start")

    def test_msys_paths(self):
        mod = self.load()
        self.assertEqual(mod.msys("C:\\Users\\me\\x"), "/c/Users/me/x")
        self.assertEqual(mod.msys("D:/a"), "/d/a")
        self.assertEqual(mod.msys("/home/me"), "/home/me")

    def test_python3_works_runs_a_real_python(self):
        import shutil
        mod = self.load()
        self.assertIsInstance(mod.python3_works(), bool)
        if not shutil.which("python3"):
            self.assertFalse(mod.python3_works())

    def test_fits_the_budget_on_windows(self):
        mod = self.load()
        self.assertLess(len(mod.WINDOWS_RULE), 160)

if __name__ == "__main__":
    unittest.main()


ROLE_HERDR = """#!{python}
import json, os, sys
here = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(here, "calls.log"), "a") as f:
    f.write(" ".join(sys.argv[1:]) + "\\n")
if os.path.exists(os.path.join(here, "down")):
    sys.exit(1)
lists = {{"tab": {{"tabs": [{{"tab_id": "w1:t1", "workspace_id": "w1", "label": "notes"}},
                         {{"tab_id": "w1:t2", "workspace_id": "w1", "label": "gt-0012"}},
                         {{"tab_id": "w2:t1", "workspace_id": "w2", "label": "2"}}]}},
         "agent": {{"agents": [{{"pane_id": "w2:p1", "name": "outreach"}}]}},
         "workspace": {{"workspaces": [{{"workspace_id": "w1", "label": "Notes"}}, {{"workspace_id": "w2", "label": "Loops"}}]}}}}
print(json.dumps({{"result": lists[sys.argv[1]]}}))
"""


@unittest.skipIf(os.name == "nt", "the stand-in herdr is a script with a shebang")
class Role(unittest.TestCase):
    """#130: a session named in the repo's `roles:` is told its role at session start, so a coordinator still knows
    after /clear or compaction. Its names come from herdr in the pane: tab label, agent name, <space>/<tab>."""

    def setUp(self):
        self.bin = Path(tempfile.mkdtemp()) / "herdr"
        self.bin.write_text(ROLE_HERDR.format(python=sys.executable))
        self.bin.chmod(0o755)

    def ctx(self, roles, tab="w1:t1", pane="w1:p1"):
        repo = make_repo(with_section(INDEX, roles) if roles else INDEX)
        return context(repo, {"HERDR_BIN_PATH": str(self.bin), "HERDR_TAB_ID": tab, "HERDR_PANE_ID": pane})

    def calls(self):
        log = self.bin.parent / "calls.log"
        return log.read_text().splitlines() if log.exists() else []

    def test_the_coordinator_is_told(self):
        text = self.ctx("roles:\n  coordinator: notes\n  desks: [week-prep]")
        self.assertIn("## Your role\n\nYou are this groovespace's coordinator", text)
        self.assertIn("(the `notes` tab;", text)
        self.assertEqual(self.calls(), ["tab list"], "the tab label settled it: one call")

    def test_a_worker_or_an_unnamed_session_is_not(self):
        self.assertNotIn("## Your role", self.ctx("roles:\n  coordinator: notes", tab="w1:t2", pane="w1:p2"))
        self.assertNotIn("## Your role", self.ctx("roles:\n  coordinator: notes", tab="w2:t1", pane="w2:p9"),
                         "herdr's default label (a number) names nothing")

    def test_by_agent_name_or_space_and_tab(self):
        self.assertIn("one of this groovespace's loops", self.ctx("roles:\n  loops: [outreach]", tab="w2:t1", pane="w2:p1"))
        self.assertIn("one of this groovespace's desks", self.ctx("roles:\n  desks: [Notes/notes]"))

    def test_nothing_without_roles_herdr_or_an_answer(self):
        self.assertNotIn("## Your role", self.ctx(""))
        self.assertEqual(self.calls(), [], "no roles: herdr isn't asked")
        self.assertNotIn("## Your role", self.ctx("roles:\n  coordinator: notes", tab="", pane=""))
        self.assertEqual(self.calls(), [], "outside herdr: not asked either")
        (self.bin.parent / "down").write_text("")
        text = self.ctx("roles:\n  coordinator: notes")
        self.assertNotIn("## Your role", text)
        self.assertIn("<!-- groove", text, "the rest of groove's context is unaffected")

