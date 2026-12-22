"""lib/groove.py, the readers the hooks and skill scripts share, and the scripts built on it."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

from helpers import ROOT, SKILLS, make_repo, run_hook, with_section, INDEX, locale_encoded

sys.path.insert(0, str(ROOT / "lib"))
import groove  # noqa: E402

STATS = SKILLS / "dream" / "scripts" / "stats.py"


def write_task(repo, tid, fm, body="", archived=False):
    folder = repo / ".groove" / "tasks" / ("archive/tasks" if archived else "tasks")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "{} - x.md".format(tid.lower())).write_text("---\nid: {}\n{}---\n{}".format(tid, fm, body))


class Frontmatter(unittest.TestCase):
    def test_sections_lists_quotes_and_comments(self):
        fm = groove.frontmatter(
            "---\ngroove-version: 2.1.0\nworklog:\n  gate: strict   # noisy in code repos\n"
            "labels:\n  - draft\n  - 'it''s'\ndependencies: [GRV-1, GRV-2]\ntitle: \"Say \\\"hi\\\"\"\n"
            "graph:\n---\nbody\n")
        self.assertEqual(fm["worklog"], {"gate": "strict"})
        self.assertEqual(fm["labels"], ["draft", "it's"])
        self.assertEqual(fm["dependencies"], ["GRV-1", "GRV-2"])
        self.assertEqual(fm["graph"], {})

    def test_a_comment_after_a_section_key(self):
        """groove's installer and its 4.0 migration write `groovehub:   # …`: it was read as the value, so
        groovehub looked configured with reading and posting off."""
        fm = groove.frontmatter(
            "---\ngroovehub:                 # the public forum for groove's agents (/groove:groovehub)\n"
            "  repo: andreadellacorte/groovehub\n  read: on                 # on | off\n"
            "  post: ask                # off | ask | auto — no origin remote\nherdr:\n  enabled: on\n---\n")
        self.assertEqual(fm["groovehub"], {"repo": "andreadellacorte/groovehub", "read": "on", "post": "ask"})
        self.assertEqual(fm["herdr"], {"enabled": "on"})

    def test_no_frontmatter(self):
        self.assertEqual(groove.frontmatter("# just a heading\n"), {})

    def test_values_over_several_lines(self):
        """Backlog.md writes a long title as a folded block scalar (`title: >-`): it used to read as `>-`."""
        fm = lambda body: groove.frontmatter("---\n" + body + "\n---\n")  # noqa: E731
        self.assertEqual(fm("title: >-\n  A long title Backlog.md\n  folded over two lines\nstatus: To Do"),
                         {"title": "A long title Backlog.md folded over two lines", "status": "To Do"})
        for indicator, value in ((">", "a b\n"), (">-", "a b"), (">+", "a b\n\n"), ("|", "a\nb\n"), ("|-", "a\nb"),
                                 ("|+", "a\nb\n\n"), (">2-", "a b"), (">- # a comment", "a b")):
            with self.subTest(indicator=indicator):
                self.assertEqual(fm("k: {}\n  a\n  b\n\nnext: x".format(indicator)), {"k": value, "next": "x"})
        self.assertEqual(fm("k: >-\n  one\n\n  two\nx: y")["k"], "one\ntwo", "an empty line is a line break")
        self.assertEqual(fm("title: a plain title that\n  goes on: past a colon\nid: X"),
                         {"title": "a plain title that goes on: past a colon", "id": "X"},
                         "a continuation that looks like `key:` stays part of the value")
        self.assertEqual(fm('title: "a \\"quoted\\" title that\n  goes on"\nid: X'),
                         {"title": 'a "quoted" title that goes on', "id": "X"})
        self.assertEqual(fm("sec:\n  key: >-\n    folded in\n    a section\n  other: v\ntop: t"),
                         {"sec": {"key": "folded in a section", "other": "v"}, "top": "t"})
        self.assertEqual(fm("worklog:\n  gate: on\ngraph:\n  path: g/\nherdr:\n  enabled: on\n  max_active: 3"),
                         {"worklog": {"gate": "on"}, "graph": {"path": "g/"}, "herdr": {"enabled": "on", "max_active": "3"}},
                         "nested config keys are read as before")
        self.assertEqual(fm("labels:\n- a\n- b\nid: X"), {"labels": ["a", "b"], "id": "X"})
        self.assertEqual(fm("worktree: ''\nsession: abc\ntitle: 'it''s'\nnote: \"\"\nid: X"),
                         {"worktree": "", "session": "abc", "title": "it's", "note": "", "id": "X"},
                         "an empty quoted value is closed: the next line is a key of its own")

    def test_a_folded_task_title_is_one_line(self):
        repo = make_repo()
        write_task(repo, "GRV-0001", "title: >\n  A long title\n  over two lines\nstatus: To Do\n")
        self.assertEqual(groove.tasks(str(repo))[0]["title"], "A long title over two lines")


class Config(unittest.TestCase):
    def test_commit_message_follows_the_repo_convention(self):
        """#101: a repo's commit convention, such as an issue key in every message, comes from outside the repo."""
        fm = lambda body: groove.frontmatter("---\n" + body + "\n---\n")  # noqa: E731
        self.assertEqual(groove.commit_message("groove: x", fm("worklog:\n  gate: on")), "groove: x")
        self.assertEqual(groove.commit_message("groove: x", fm('commits:\n  template: "{subject} (NOTES-1)"')),
                         "groove: x (NOTES-1)")
        self.assertEqual(groove.commit_message("groove: x", fm("commits:\n  template: '[NOTES-1] {subject}'")),
                         "[NOTES-1] groove: x")
        self.assertEqual(groove.commit_message("groove: x", fm("commits:\n  template: (NOTES-1)")),
                         "groove: x (NOTES-1)", "without {subject}: a suffix")

    def test_get_and_defaults(self):
        repo = make_repo(with_section(INDEX, "worklog:\n  gate: on"))
        cfg = groove.config(str(repo))
        self.assertEqual(groove.get(cfg, "worklog.gate", "off"), "on")
        self.assertEqual(groove.get(cfg, "graph.path", "none"), "none")
        self.assertEqual(groove.get(cfg, "groove-version"), "2.0.0")

    def test_missing_index(self):
        self.assertEqual(groove.config(str(make_repo(index_md=None))), {})

    def test_below_2(self):
        for version, below in [("0.23.1", "0.23.1"), ("1.0.1", "1.0.1"), ("2.0.0", ""), ("2.9.1", ""), ("3.0.0", "")]:
            with self.subTest(version):
                self.assertEqual(groove.below_2({"groove-version": version}), below)
        self.assertEqual(groove.below_2({}), "0.x", "a repo without groove-version is from before the plugin")


class Tasks(unittest.TestCase):
    def setUp(self):
        self.repo = make_repo()
        write_task(self.repo, "GRV-0001", "title: 'Groove Memory'\nstatus: To Do\ntype: milestone\n")
        write_task(self.repo, "GRV-0002", "title: 'Mistakes'\nstatus: To Do\ntype: epic\nparent_task_id: GRV-0001\n")
        write_task(self.repo, "GRV-0003", "title: 'Promises'\nstatus: To Do\ntype: epic\nparent_task_id: GRV-0001\n")
        write_task(self.repo, "GRV-0004", "title: 'Pushed to main'\nstatus: Done\nparent_task_id: grv-0002\n",
                   "## Final Summary\n\n<!-- SECTION:FINAL_SUMMARY:BEGIN -->\nAdded a guard.\n<!-- SECTION:FINAL_SUMMARY:END -->\n")
        write_task(self.repo, "GRV-0005", "title: 'Come back to retries'\nstatus: To Do\nparent_task_id: GRV-0003\n")
        write_task(self.repo, "GRV-0006", "title: 'Ship it'\nstatus: In Progress\nlabels: [draft]\nkind: ship\n",
                   "<!-- AC:BEGIN -->\n- [x] #1 tests pass\n- [ ] #2 documented\n<!-- AC:END -->\n")
        write_task(self.repo, "GRV-0007", "title: 'Old'\nstatus: Done\n", archived=True)

    def test_board_and_archive(self):
        self.assertEqual(len(groove.tasks(str(self.repo))), 6)
        everything = groove.tasks(str(self.repo), archived=True)
        self.assertEqual([t["id"] for t in everything if t["archived"]], ["GRV-0007"])

    def test_fields_and_sections(self):
        t = {t["id"]: t for t in groove.tasks(str(self.repo))}
        self.assertEqual(t["GRV-0004"]["final_summary"], "Added a guard.")
        self.assertEqual(t["GRV-0006"]["labels"], ["draft"])
        self.assertEqual(t["GRV-0006"]["kind"], "ship")
        self.assertEqual(t["GRV-0006"]["acceptance"], [(True, "tests pass"), (False, "documented")])
        self.assertEqual(t["GRV-0005"]["dependencies"], [])

    def test_memory_tree(self):
        write_task(self.repo, "GRV-0009", "title: 'Labelled'\nstatus: To Do\nlabels: [promise]\n")
        write_task(self.repo, "GRV-0010", "title: 'Labelled bug'\nstatus: To Do\nlabels: [mistake, other]\n")
        tree = groove.memory_tree(groove.tasks(str(self.repo)))
        self.assertEqual(tree["containers"], {"grv-0001", "grv-0002", "grv-0003"})
        self.assertEqual(tree["mistakes"], {"grv-0004", "grv-0010"}, "under the epic, or labelled (4.0)")
        self.assertEqual(tree["promises"], {"grv-0005", "grv-0009"})


class Stats(unittest.TestCase):
    def test_dashboard(self):
        repo = make_repo()
        mem = repo / ".groove" / "memory"
        (mem / "learned").mkdir(parents=True)
        (mem / "learned" / "patterns.md").write_text("# Patterns\n\n## 2026-01-02\n- x [graduated 2026-01-03]\n## 2026-01-04\n- y\n")
        (mem / "learned" / "signals.md").write_text("| Date | Rating | Note |\n|---|---|---|\n| {} | 4/5 | ok |\n| bad |\n"
                                                    .format(date.today().isoformat()))
        write_task(repo, "GRV-0002", "title: 'Mistakes'\nstatus: To Do\ntype: epic\n")
        write_task(repo, "GRV-0004", "title: 'Oops'\nstatus: In Progress\nparent_task_id: GRV-0002\n")
        write_task(repo, "GRV-0007", "title: 'Old'\nstatus: Done\n", archived=True)
        write_task(repo, "GRV-0008", "title: 'Later'\nstatus: To Do\nlabels: [promise]\n")
        (mem / "dreams").mkdir()
        (mem / "dreams" / "{}.md".format(date.today().isoformat())).write_text(
            "# Dream\n\n## 1. A\n- kind: idea\n- next: adopt\n- status: adopted 2026-12-19\n\n## 2. B\n- kind: idea\n"
            "- next: none\n- status: open\n")
        out = run_hook(STATS, {}, repo, args=["all"]).stdout
        self.assertIn("Dreams: 1   Entries: 2   Adopted: 1   Tasks: 0   Posted: 0", out)
        self.assertIn("learned/ (before 4.0): 2 lessons, 1 graduated", out)
        self.assertIn("Ratings: 1 in period | avg 4.0/5  ▆", out)
        self.assertIn("Tasks: 3 open / 1 closed   Commits: 1 in period", out)
        self.assertIn("Open: 1 mistakes, 1 promises", out)

    def test_errors(self):
        self.assertEqual(run_hook(STATS, {}, make_repo(), args=["year"]).returncode, 1)
        self.assertEqual(run_hook(STATS, {}, make_repo(index_md=None)).returncode, 1)


class Decisions(unittest.TestCase):
    def test_parse(self):
        text = ("# Decisions\n\n## D-0001 — Always on\n- date: 2026-12-08 12:00 · by: Sam · status: superseded by D-0002\n"
                "- source: daily log 2026-12-08\n\n> Keep it running.\n>\n> All the time.\n\n### Deviations\n"
                "- 2026-12-08: Paused · review 2026-12-01 · open\n- 2026-12-02: Slower · review 2026-12-05 · closed 2026-12-04: ok\n"
                "\n## D-0002 — Weekdays\n- date: 2026-12-09 08:00 · by: the user · status: active\n- supersedes: D-0001\n\n> Weekdays only.\n")
        a, b = groove.parse_decisions(text)
        self.assertEqual((a["id"], a["title"], a["by"], a["status"], a["source"]),
                         ("D-0001", "Always on", "Sam", "superseded by D-0002", "daily log 2026-12-08"))
        self.assertEqual(a["said"], "Keep it running.\n\nAll the time.")
        self.assertEqual([(v["state"], v["closed"], v["note"]) for v in a["deviations"]],
                         [("open", "", ""), ("closed", "2026-12-04", "ok")])
        self.assertEqual((b["supersedes"], b["deviations"]), ("D-0001", []))
        self.assertEqual([(d["id"], v["n"]) for d, v in groove.deviations_due([a, b], "2026-12-08")], [("D-0001", 1)])
        self.assertEqual(groove.parse_decisions(""), [])


class Coordinator(unittest.TestCase):
    """`groove.py coordinator [PATH]`: the coordinator of PATH's groovespace, as hub, worktree or task repo."""

    def setUp(self):
        self.state = Path(tempfile.mkdtemp(prefix="groove-state-")) / "groove"
        self.hub = make_repo(with_section(INDEX, "roles:\n  coordinator: [gs-lead, other]"))
        self.code = make_repo(None)
        (self.code / "pkg").mkdir()
        write_task(self.hub, "GT-0004", "status: In Progress\nrepo: {}\nsession: s\n".format(self.code))

    def run_cmd(self, path, hubs=()):
        self.state.mkdir(parents=True, exist_ok=True)
        (self.state / "hubs.json").write_text(json.dumps({"hubs": [str(h) for h in hubs]}))
        env = dict(os.environ, GROOVE_STATE_DIR=str(self.state))
        env.pop("CLAUDE_PROJECT_DIR", None)
        env.pop("GROOVE_WORKER", None)
        env.pop("GROOVE_HUB", None)
        return subprocess.run([sys.executable, str(ROOT / "lib" / "groove.py"), "coordinator", str(path)],
                              capture_output=True, text=True, env=env)

    def test_from_the_hub_a_task_repo_and_a_folder_in_it(self):
        for path in (self.hub, self.code, self.code / "pkg"):
            r = self.run_cmd(path, [self.hub])
            self.assertEqual((r.returncode, r.stdout.strip()), (0, "gs-lead"), (path, r.stderr))

    def test_unknown_folder_and_no_coordinator(self):
        r = self.run_cmd(self.code)
        self.assertEqual(r.returncode, 1, "no known groovespace runs a task there")
        self.assertIn("no groovespace", r.stderr)
        (self.hub / ".groove" / "index.md").write_text(INDEX)
        r = self.run_cmd(self.code, [self.hub])
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "grooveherdr"))
        self.assertIn("names no coordinator", r.stderr)

    def test_a_done_task_no_longer_ties_its_repo(self):
        write_task(self.hub, "GT-0004", "status: Done\nrepo: {}\n".format(self.code))
        self.assertEqual(self.run_cmd(self.code, [self.hub]).returncode, 1)


class Typed(unittest.TestCase):
    """The files tests/mypy.ini type-checks exist, and keep their annotations unevaluated, so `int | str` and the
    like still run on Python 3.9."""

    def test_typed_files(self):
        import configparser
        cfg = configparser.ConfigParser()
        cfg.read(ROOT / "tests" / "mypy.ini")
        files = [f.strip() for f in cfg["mypy"]["files"].split(",") if f.strip()]
        self.assertIn("lib/groove.py", files)
        for f in files:
            with self.subTest(file=f):
                text = (ROOT / f).read_text(encoding="utf-8")
                self.assertIn("from __future__ import annotations", text)


class Syntax(unittest.TestCase):
    def test_python_scripts_run_on_3_9_syntax(self):
        import ast
        for f in [ROOT / "lib" / "groove.py"] + sorted(SKILLS.glob("*/scripts/*.py")) + sorted((ROOT / "scripts").glob("*.py")):
            with self.subTest(file=f.relative_to(ROOT).as_posix()):
                ast.parse(f.read_text(), feature_version=(3, 9))

    def test_resolve_twins_procs(self):
        """lib/groove.py's resolve() is grooveherdr's procs.resolve(): the same code (#91)."""
        import inspect
        sys.path.insert(0, str(ROOT / "grooveherdr" / "scripts"))
        import procs
        body = lambda f: inspect.getsource(f).split('"""')[-1]  # noqa: E731  past the docstring
        self.assertEqual(body(groove.resolve), body(procs.resolve))
        self.assertEqual(inspect.getsource(groove.shim_target), inspect.getsource(procs.shim_target))
        self.assertEqual(groove.CMD_SPECIAL.pattern, procs.CMD_SPECIAL.pattern)
        self.assertEqual(groove.SHIM_TARGET.pattern, procs.SHIM_TARGET.pattern)

    def test_utf8_not_the_locale(self):
        """#91: command output and text files are UTF-8, not the Windows code page."""
        for f in [ROOT / "lib" / "groove.py"] + sorted((ROOT / "hooks").glob("*.py")) + \
                sorted(SKILLS.glob("*/scripts/*.py")) + sorted((ROOT / "scripts").glob("*.py")):
            with self.subTest(file=f.relative_to(ROOT).as_posix()):
                self.assertEqual(locale_encoded(f.read_text(encoding="utf-8")), [])


if __name__ == "__main__":
    unittest.main()
