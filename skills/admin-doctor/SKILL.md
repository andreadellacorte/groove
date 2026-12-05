---
name: admin-doctor
description: "Run groove's health checks for this repo: plugin and repo versions, leftovers of a 0.x setup, config, the task store and memory folders, project settings, the worklog gate, the graph, and whether AGENTS.md and the identity file load."
license: MIT
allowed-tools: Read Glob Grep Bash(git:*) Bash(backlog:*) Bash(herdr:*) Bash(python3:*) Bash(command:*)
metadata:
  author: andreadellacorte
---

# admin-doctor

## Outcome

Every check below is run and reported in one summary. Each `✗` comes with the exact command or change that fixes it. Doctor only reads; it never changes anything.

## Output format

```
groove doctor
─────────────────────────────────────
versions
  ✓ plugin 2.0.0, repo 2.0.0
setup
  ✓ no groove 0.x leftovers
config
  ✓ .groove/index.md has groove-version, no 1.x keys
stores
  ✓ task store (backlog.config.yml, .groove/tasks/)
  ✓ memory folders
  ✓ backlog on PATH for Claude Code
  ℹ herdr: off
project
  ✓ .claude/settings.json turns the groove plugin on
  ℹ worklog gate: strict
  ✓ graph at graph/ (98 nodes)
loading
  ✓ CLAUDE.md imports AGENTS.md
  ✓ .groove/IDENTITY.md loads through CLAUDE.md
─────────────────────────────────────
All checks passed.
```

## Checks

- **Git repo:** `git rev-parse --is-inside-work-tree`. If not a repo: `✗ not a git repository — groove needs one`.
- **Versions:** plugin version from `${CLAUDE_PLUGIN_ROOT}/.claude-plugin/plugin.json`; repo version from `groove-version:` in `.groove/index.md` (missing means `0.1.0`).
  - Repo behind the plugin: `✗ repo at <repo>, plugin at <plugin> — run: /groove:admin-update`
- **0.x leftovers:** any of `.agents/skills/groove*`, `.claude/skills/groove*`, a `.claude/settings.json` command mentioning `.groove/hooks/claude/` or `.agents/skills/groove`, or files in `.groove/hooks/claude/`.
  - Found: `✗ groove 0.x setup still present (<what>) — run: /groove:admin-update`
- **Config:** `.groove/index.md` exists and has `groove-version:`.
  - Missing file: `✗ no .groove/index.md — run: /groove:admin-install`
  - Keys 2.0 dropped still present (`tasks.*`, `memory.review_days`, `git.*`, `herdr.worktree_root`): `✗ leftover 1.x settings (<keys>) — run: /groove:admin-update`
- **Task store:** `backlog.config.yml` at the git root with `backlog_directory: ".groove/tasks"`, and `.groove/tasks/tasks/` exists (else `✗ task store not set up — run: /groove:admin-install`). No 1.x bean files (`*--*.md`) directly in `.groove/tasks/` (else `✗ 1.x task files left — run: /groove:admin-update`).
- **backlog on PATH:** `command -v backlog`. Hooks and skills run with Claude Code's PATH, not a project shell's.
  - Missing: `ℹ backlog isn't on PATH for Claude Code — skills fall back to the task files; see github.com/MrLesk/Backlog.md to install it`
  - Present: `backlog doctor` reports no duplicate IDs or dependency cycles (else `✗ <what> — run: backlog doctor --fix, after reading what it would change`).
- **Memory folders:** `.groove/memory/` has `daily/`, `weekly/`, `monthly/`, `specs/`, `learned/` (else `✗ missing <folders> — run: /groove:admin-install`).
- **herdr:** report `herdr.enabled` as `ℹ`. When on: `command -v herdr` (`✗ herdr isn't on PATH — see the herdr section of the README`), and `herdr workspace list` works (`✗ herdr isn't running`).
- **Project settings:** `.claude/settings.json` (or `.claude/settings.local.json`) has `"groove@groove": true` under `enabledPlugins`.
  - Missing: `ℹ the groove plugin isn't turned on in this repo's settings, so teammates won't be told to install it — run: /groove:admin-install`
- **Worklog gate:** report `worklog.gate` (`off`, `on` or `strict`) as `ℹ`.
- **Graph:** if `graph.path` is set, the folder and its README exist (`✓ graph at <path> (<N> nodes)`, else `✗ graph.path is <path> but the folder is missing — run: /groove:graph-install <path>`). Not set: skip.
- **AGENTS.md:** if `AGENTS.md` and a `CLAUDE.md` (root or `.claude/`) both exist, a CLAUDE.md must contain a line `@AGENTS.md`. Claude Code reads AGENTS.md by itself only when there is no CLAUDE.md.
  - Missing: `✗ CLAUDE.md doesn't import AGENTS.md, so groove's graduated lessons never load — add a line @AGENTS.md to CLAUDE.md`
- **Identity:** if `.groove/IDENTITY.md` exists, report how it loads: `✓ through CLAUDE.md` when a CLAUDE.md has `@.groove/IDENTITY.md`, otherwise `✓ through groove's session context`.

## Constraints

- Read-only: never edit `CLAUDE.md`, settings or config.
- Collect all results, then print once; every `✗` line carries its fix.
- Finish with `All checks passed.` or `N issues found.`
