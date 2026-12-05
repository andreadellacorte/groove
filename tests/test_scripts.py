"""The skill scripts that do the deterministic parts of admin-install, admin-doctor, session-list and graph-render."""
import json
import os
import unittest

from helpers import INDEX, ROOT, SKILLS, git, make_repo, run_hook, with_section

INSTALL = SKILLS / "admin-install" / "scripts" / "install.py"
DOCTOR = SKILLS / "admin-doctor" / "scripts" / "doctor.py"
SESSIONS = SKILLS / "session-list" / "scripts" / "session_list.py"
GRAPH = SKILLS / "graph-render" / "scripts" / "graph_render.py"
NO_CLI = {"PATH": "/usr/bin:/bin"}  # keep a developer's backlog or herdr out of the results


def run(script, repo, *args):
    return run_hook(script, {}, repo, extra_env=NO_CLI, args=args)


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
        for d in ["tasks/tasks", "tasks/archive/tasks", "memory/daily", "memory/learned", "hooks", ".cache"]:
            self.assertTrue((repo / ".groove" / d).is_dir(), d)
        self.assertIn("# memory/", (repo / ".groove" / ".gitignore").read_text())
        settings = json.loads((repo / ".claude" / "settings.json").read_text())
        self.assertEqual(settings["model"], "opus")
        self.assertEqual(settings["enabledPlugins"], {"x@y": True, "groove@groove": True})
        self.assertIn("groove", settings["extraKnownMarketplaces"])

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

    def test_old_setups_go_through_admin_update(self):
        repo = make_repo(INDEX.replace("---\n", "---\ntasks:\n  storage: beans\n", 1))
        r = run(INSTALL, repo, "--prefix", "GRV")
        self.assertEqual(r.returncode, 3)
        self.assertFalse((repo / "backlog.config.yml").exists())


class Doctor(unittest.TestCase):
    def test_healthy_after_install(self):
        repo = make_repo(index_md=None)
        run(INSTALL, repo, "--prefix", "GRV")
        r = run(DOCTOR, repo)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("All checks passed.", r.stdout)
        self.assertIn("ℹ backlog isn't on PATH", r.stdout)

    def test_problems_come_with_fixes(self):
        repo = make_repo(with_section(INDEX.replace("2.0.0", "1.0.0"), "git:\n  memory: commit-all\ngraph:\n  path: graph"))
        (repo / "AGENTS.md").write_text("x")
        (repo / "CLAUDE.md").write_text("# c\n")
        r = run(DOCTOR, repo)
        self.assertEqual(r.returncode, 1)
        for text in ["✗ repo at 1.0.0", "✗ leftover 1.x settings (git.memory)", "✗ task store not set up",
                     "✗ missing memory folders", "✗ graph.path is graph", "✗ CLAUDE.md doesn't import AGENTS.md"]:
            self.assertIn(text, r.stdout)
        self.assertIn("6 issues found.", r.stdout)

    def test_no_groove(self):
        r = run(DOCTOR, make_repo(index_md=None))
        self.assertEqual(r.returncode, 1)
        self.assertIn("no .groove/index.md", r.stdout)


class SessionList(unittest.TestCase):
    def setUp(self):
        self.repo = make_repo(with_section(INDEX, "herdr:\n  enabled: on\n  max_active: 1"))
        (self.repo / "backlog.config.yml").write_text('task_prefix: "GRV"\n')
        write_task(self.repo, "GRV-0042", "title: 'Add the retry guard'\nstatus: In Progress\nkind: ship\nworktree: ../api-GRV-0042\n")
        write_task(self.repo, "GRV-0048", "title: 'Stalled'\nstatus: In Progress\nworktree: ../api-GRV-0048\n")
        write_task(self.repo, "GRV-0051", "title: 'Survey'\nstatus: In Progress\nkind: scout\n")
        (self.repo / ".groove" / "handoffs").mkdir()
        (self.repo / ".groove" / "handoffs" / "GRV-0051.md").write_text("report")

    def listing(self, workspaces, agents):
        ws, ag = self.repo / "ws.json", self.repo / "ag.json"
        ws.write_text(json.dumps(workspaces))
        ag.write_text(json.dumps(agents))
        return run(SESSIONS, self.repo, "--workspaces", str(ws), "--agents", str(ag))

    def test_join_and_flags(self):
        r = self.listing({"workspaces": [{"id": "w1", "label": "GRV-0042"}, {"id": "w2", "name": "grv-0051"},
                                         {"id": "w3", "label": "GRV-0007"}, {"id": "w4", "label": "scratch"}]},
                         [{"workspace_id": "w1", "state": "working"}, {"workspaceId": "w2", "status": "idle"}])
        out = r.stdout
        self.assertIn("Sessions (3 of 1 open)", out)
        self.assertRegex(out, r"GRV-0042\s+ship\s+working\s+Add the retry guard\s+\.\./api-GRV-0042")
        self.assertRegex(out, r"GRV-0051\s+scout\s+idle\s+Survey\s+report ✓")
        self.assertIn("⚠ workspace GRV-0007 has no open task", out)
        self.assertIn("⚠ GRV-0048 is In Progress with a worktree but no workspace", out)
        self.assertNotIn("scratch", out)
        self.assertIn("over herdr.max_active (1)", out)

    def test_real_herdr_output(self):
        """herdr 0.9.5's own JSON (tests/fixtures/herdr-0.9.5): lists under "result", the state in agent_status."""
        fixtures = ROOT / "tests" / "fixtures" / "herdr-0.9.5"
        ws = json.loads((fixtures / "workspace-list.json").read_text())
        ag = json.loads((fixtures / "agent-list.json").read_text())
        labels = {"w1": "GRV-0042", "w2": "GRV-0051"}
        for w in ws["result"]["workspaces"]:
            w["label"] = labels[w["workspace_id"]]
        out = self.listing(ws, ag).stdout
        self.assertIn("Sessions (2 of 1 open)", out)
        self.assertRegex(out, r"GRV-0042\s+ship\s+idle\s+Add the retry guard", "the agent in w1 is idle")
        self.assertRegex(out, r"GRV-0051\s+scout\s+no agent", "w2 has panes but no agent")
        self.assertNotIn("GRV-0042 is In Progress with a worktree but no workspace", out)

    def test_bad_json(self):
        (self.repo / "ws.json").write_text("not json")
        self.assertEqual(run(SESSIONS, self.repo, "--workspaces", str(self.repo / "ws.json")).returncode, 2)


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
