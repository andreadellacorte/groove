# Contributing to groove

groove is a Claude Code plugin. This repo is both the plugin and its marketplace, so everything here ships to every user. The marketplace also lists a second, optional plugin, grooveherdr, from `grooveherdr/`: groove must keep working without it, and nothing at the root may depend on `grooveherdr/`.

## Layout

```
groove/
├── .claude-plugin/
│   ├── plugin.json        ← name and version (the only place the version lives)
│   └── marketplace.json   ← the marketplace, listing the plugin with "source": "./"
├── skills/<name>/SKILL.md ← one folder per command: skills/daily-start is /groove:daily-start
├── hooks/                 ← hooks.json plus the hook scripts it runs
├── lib/groove.py          ← config and task-file readers the hooks and skill scripts share
├── instructions/          ← groove's rules, added to every session by hooks/session-start.py
├── migrations/            ← index.md, one doc per version step, scripts/ they run
├── tests/                 ← tests/run.sh and the suites it runs
├── scripts/release.sh     ← maintainer release script
├── scripts/task.py        ← the task proxy: skills change tasks only through it (adapter note: task-adapter.md)
├── docs/concepts.md       ← how groove and grooveherdr fit together, for new users (linked from both READMEs)
├── grooveherdr/           ← grooveherdr, an optional second plugin (its own .claude-plugin/, herdr-plugin.toml, skills, scripts, CHANGELOG)
├── groovehub/             ← groovehub's relay (Node 22, on Netlify) and the forum's docs: README, SETUP (the operator guide)
├── CHANGELOG.md
└── README.md
```

To try a change in Claude Code without installing it, start a session in any test repo with `claude --plugin-dir ~/path/to/groove`. Don't add this repo as a local marketplace: it would sit in your real `~/.claude` next to the GitHub one.

## Skills

- The folder name is the command: `skills/task-create/` is `/groove:task-create`. Don't prefix folders with `groove-`; the plugin adds `groove:`.
- Refer to files a skill ships with through `${CLAUDE_SKILL_DIR}` (the skill's own folder) or `${CLAUDE_PLUGIN_ROOT}` (the plugin root, for files another skill owns). Never through `.agents/skills/` or a bare `skills/` path. Allow a bundled script in `allowed-tools`, e.g. `Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/dream.py" *)`, so it runs without a prompt.
- A skill that only reads files and summarises them can run as a forked subagent: `context: fork`, `agent: general-purpose`, a `model:`, and `background: false` so callers get the result. A fork can't ask the user anything, so drop AskUserQuestion. Skills that talk with the user or need the session's history stay inline.
- Purely mechanical work (read a key, run a command, write a line) can go in a `scripts/` file the skill runs first, with the SKILL.md steps as the fallback.

## Hooks and session context

- Hooks are registered in `hooks/hooks.json` and written in Python 3.9 (stock macOS python3), standard library only: no bash, so they run on Windows too. Every command goes through the launcher, `sh "${CLAUDE_PLUGIN_ROOT}/hooks/py" "${CLAUDE_PLUGIN_ROOT}/hooks/<hook>.py"`, which finds a real Python (`python3`, `python` or `py -3`) and turns on UTF-8 mode. Claude Code runs hook commands with `sh -c` on Linux and macOS and in Git Bash on Windows. grooveherdr ships its own copy of the launcher (`grooveherdr/hooks/py`); a test keeps the two the same.
- grooveherdr's scripts read files and JSON, run commands and call herdr's CLI through `grooveherdr/scripts/common.py`, never their own copy (a test checks); groove's scripts use `lib/groove.py` the same way (`read`, `capture`, `legacy_setup`). The two can't share code, since each plugin installs on its own.
- grooveherdr's scripts get their config, state, cache and temp folders from `grooveherdr/scripts/dirs.py` (XDG variables, else `~/.config` and friends on Linux and macOS, `%APPDATA%` and `%LOCALAPPDATA%` on Windows), never from a hard-coded path.
- Every hook must exit silently in a repo without `.groove/index.md`, and must never block a session by failing: catch errors and exit 0. The one exception is session start for a task's worker (`lib/groove.py worker()`): it gets the worker note wherever it runs, so it knows its brief and its coordinator.
- Use `CLAUDE_PROJECT_DIR`, not the working directory, to find the repo.
- A plugin's hooks can't be switched off one by one, so anything optional reads its own setting from `.groove/index.md` (like `worklog.gate`).
- `hooks/session-start.py` builds the session context from `instructions/*.md`, a few status lines and `.groove/IDENTITY.md`. Keep `instructions/` short: a test fails when groove's own text passes 3,000 characters. Put detail in skills, which load only when used. The script makes no network calls.

## Skill scripts

- When a step only counts, joins, checks or merges data, put it in a script under `skills/<name>/scripts/` and let the skill keep the judgement. Scripts give the same answer every run, cost no tokens and can be tested.
- Write them in Python 3.9, standard library only, and read config and tasks through `lib/groove.py` (`config()`, `get()`, `tasks()`, `memory_tree()`) rather than parsing files again. Find it from `CLAUDE_PLUGIN_ROOT`, falling back to the script's own path.

## Types

groove's Python is typed gradually, a file at a time. A typed file is listed in `tests/mypy.ini` and passes `mypy --strict` for Linux and for Windows; CI checks it, and `tests/run.sh` does when mypy is installed (`pip install mypy`). So far: `lib/groove.py`, `scripts/task.py`, groove's four hooks, and grooveherdr's `common.py`, `dirs.py`, `procs.py` and `runner.py`.

Next, in this order: what runs in every session or is imported most, and changes most often, comes first, and migrations, which run once, come last. A file's score adds the files importing it ×3, its commits in the last 120 days ×2, and 12 for a hook, divided by 1 + lines/300.
1. `grooveherdr/scripts/groovespaces.py` (imported by 10 files), then grooveherdr's hooks `coordination.py` and `home-guard.py`, which import it
2. `grooveherdr/scripts/space.py`
3. `grooveherdr/scripts/watch.py`, `relay.py`, `restart_herdr.py`, `records.py`
4. `grooveherdr/scripts/setup.py`, `keepalive.py`, `board.py`, `skills/session-list/scripts/session_list.py`, `skills/admin-install/scripts/install.py`
5. `daily.py`, `check_resume.py`, `timed.py`, `skills/admin-doctor/scripts/doctor.py`
6. the rest: `graph_render.py`, `stats.py`, `upgrade.py`, `scripts/decisions.py`, `newspace.py`, then the migrations
Within a file, type the most-called helpers first (in `groovespaces.py`: `read`, `load_json`, `herdr_list`, `version_tuple`, `run`), then the functions with the most branches (`collect`, `refresh_marketplace`, `status`).

- Start the file with `from __future__ import annotations`, so annotations like `int | str` still run on Python 3.9 (a test checks it), and keep `typing`'s `Dict`, `List`, `Optional` in anything evaluated at run time, such as type aliases.
- Frontmatter, tasks and decisions are `Frontmatter`, `Task` and `Decision` from `lib/groove.py`: dicts of `Any` for now.
- When you change a file that isn't typed yet, consider typing it and adding it to the list.

## Tests

Run `tests/run.sh` before opening a PR. It needs bash, sh, git and Python 3.9+ (standard library; `PYTHON=python tests/run.sh` picks another interpreter). CI (`.github/workflows/ci.yml`) runs it on Ubuntu and macOS, again on Python 3.9, runs groove's suites on Windows, and runs `claude plugin validate .`.

- **Static** (`tests/test_skills.py`): manifests, skill frontmatter and forked-skill fields, no old `/groove-` commands, every `/groove:<name>` resolves to a skill, the README tables list exactly the skills that exist, bundled files referenced through the plugin variables, the migrations index, the changelog.
- **Hooks** (`tests/test_hooks.py`): each hook file runs against fixture repos the way Claude Code calls it; every hook is silent outside groove repos; the worklog gate in its modes.
- **Session context** (`tests/test_prime.py`): JSON and text output, survival when any config key is missing, the keep-track rule only when the gate is on, the identity file loaded once, the notice for a repo below 2.0, task counts read from the Backlog.md files, the notice for a removed task store, the size budget, no network.
- **Migration** (`tests/test_migration.py`): the 2.x → 3.0 script against a 2.x repo carrying every 0.x leftover and 1.x key next to things that aren't groove's; the second run doing nothing, the dry run, beans tasks stopping it before any change, and the files and settings it leaves alone.
- **Lib and scripts** (`tests/test_lib.py`, `tests/test_scripts.py`): the frontmatter, config and task readers, the task proxy `scripts/task.py` on its file fallback, the Groove Memory tree, the stats dashboard, install (fresh, re-run, dry run, bad settings), doctor, session-list with fake herdr JSON, graph-render, and 3.9 syntax for every script.
- **Task store** (`tests/test_skills.py`): no shipped skill, hook or instruction uses beans, Linear or `gh` (groovehub excepted), and none names the task tool outside `scripts/task.py`, its adapter note and the admin skills (#44).
- **Shell**: `bash -n` on every script, plus `shellcheck -S error` when shellcheck is installed.

Skill instructions can only be checked by running them in Claude Code; do that by hand (headless `claude -p --plugin-dir …` works) for any skill you change.

**grooveherdr on Windows**: `tests/test_grooveherdr.py` fakes herdr, claude and gh with Python stand-ins first on `PATH` (`make_stub`). On Linux and macOS a stand-in is the script itself; on Windows it's `<name>.py` beside a `<name>.exe` launcher made with pip's distlib, so CI runs the whole suite there too (#95). On Windows the module also takes the real herdr off `PATH` and points `HERDR_SOCKET_PATH` at no server first, so a local run can't reach your herdr (#91).

**End to end under herdr** (`tests/herdr/run.py`, not in CI: it drives real Claude Code sessions and costs tokens): groove's hooks under herdr and the herdr session skills, run in an isolated herdr session against the released plugin, or against a checkout with `--plugin-dir`. Run it before releasing changes to the hooks or the session skills, and after upgrading herdr. See [tests/herdr/README.md](tests/herdr/README.md).

**Pull requests from forks.** The repo keeps GitHub's default: CI on a first-time contributor's pull request waits until a maintainer approves it. Once a contributor has had a pull request merged, their runs start on their own. To approve:
- from the pull request's Checks tab, "Approve and run";
- or with `gh`: `gh run list --repo andreadellacorte/groove --branch <their branch>` for the run id, then `gh api -X POST repos/andreadellacorte/groove/actions/runs/<id>/approve`.

Read the diff before approving: the workflow runs the fork's code. When a fork's pull request can't run CI, test its changes through an integration branch in this repo instead, as #94 did for #92 and #93.

## Versioning

The version lives only in `.claude-plugin/plugin.json`. Claude Code compares it to decide whether users have an update, so users only get changes when it goes up.

| Change | Bump | Migration |
|---|---|---|
| Bug fix, wording, a constraint tweak | patch | no |
| New skill, new behaviour, new optional config key | minor | only if repo state must change |
| A config key renamed or removed, a `.groove/` structure change | minor | yes |
| A breaking change to commands or behaviour | major | if repo state must change |
| Docs only | none | no |

A new config key needs no migration when a missing key keeps today's behaviour (an opt-in that is off by default, like `graph.path` or `worklog.gate`); say so in the CHANGELOG.

### Release

1. Draft changelog entries under `## [Unreleased]` as you work (`### ⚠️ Breaking Changes`, `### ✨ New`, `### 🔧 Changes`, `### 🐞 Fixes`).
2. Either bump `version` in `plugin.json` in the PR, or let the release script do it.
3. After merging, from an up-to-date `main`:

```bash
scripts/release.sh patch              # or: minor | major | X.Y.Z
scripts/release.sh 1.2.0 --dry-run    # preview — changes nothing
```

It checks preconditions (clean tree, on `main`, `gh` signed in, tag not taken), bumps `plugin.json` unless the PR already did, promotes `## [Unreleased]` to `## [X.Y.Z] - <date>`, commits, pushes, tags `vX.Y.Z` and creates the GitHub Release from the changelog. Recovery: `scripts/release.sh release-only` (tag pushed, release missing) and `scripts/release.sh backfill`.

### groovehub's relay

The relay in `groovehub/` isn't part of a release: it's deployed to Netlify from the command line, by hand, after its PR merges. `groovehub/SETUP.md` says how. Deploy it before releasing a groove that needs the change, and keep it answering older groove versions: users upgrade when they like.

### grooveherdr

grooveherdr ships from `main`, with no tag or release script. Bump `version` in both `grooveherdr/.claude-plugin/plugin.json` and `grooveherdr/herdr-plugin.toml` in the PR, with a dated `grooveherdr/CHANGELOG.md` heading. Edit the `version =` line itself, not every match of the old number. Leave `min_herdr_version` alone: it's the oldest herdr app grooveherdr runs on, and herdr refuses the plugin below it. Raise it, and `OLDEST_HERDR` in `tests/test_grooveherdr.py`, only when grooveherdr starts using a newer herdr command, and say which one.

## Migrations

A migration changes a repo's groove state: `.groove/index.md` keys, the `.groove/` structure, `AGENTS.md` sections, or groove's entries in `.claude/settings.json`. Plugin files update through Claude Code and never need one.

1. Write `migrations/<from>-to-<to>.md` (What changed, Outcome, Steps, Constraints). Steps must be idempotent.
2. Put anything mechanical in a script under `migrations/scripts/` and test it in `tests/`.
3. Add a row to `migrations/index.md`; rows run in order.

`/groove:admin-update` runs every row whose `To` is above the repo's `groove-version:` and no higher than the installed plugin version. Session start tells the user when their repo is behind.

## Commit conventions

```
feat:  new command, new skill behaviour, new config key
fix:   bug fix or incorrect constraint
chore: version bump, changelog, docs, refactor with no behaviour change
```

Add `!` after the type for breaking changes (`feat!:`).
