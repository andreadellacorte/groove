# groove

<p align="center"><img src="groove.png" alt="groove" /></p>

Compound engineering workflow skills for AI productivity — daily rhythm, task tracking, memory logs, solid tools and compound engineering loop.

```bash
npx skills add andreadellacorte/groove --all
```

Then bootstrap your backends:

```bash
/groove-admin-install
```

**Don't memorise the commands** — just type what you want:

```bash
/groove start my day
/groove plan the auth refactor
/groove how are we doing
```

`/groove <intent>` routes to the right skill and runs it (and `/groove` with no arguments prints the full catalog).

---

## Skills

**Daily**

| Skill | Purpose |
|---|---|
| `/groove-daily-start` | Start the workday |
| `/groove-daily-end` | End the workday |

**Work**

| Skill | Purpose |
|---|---|
| `/groove-work-brainstorm` | Clarify scope through dialogue |
| `/groove-work-plan` | Write implementation plan |
| `/groove-work-exec` | Execute the plan |
| `/groove-work-review` | Evaluate output |
| `/groove-work-compound` | Capture lessons |
| `/groove-work-spec [topic]` | Create outcome spec |
| `/groove-work-audit` | Review branch for blindspots |
| `/groove-work-doc [topic]` | Document how a component works |

**Utilities — Tasks**

| Skill | Purpose |
|---|---|
| `/groove-utilities-task-list` | List active tasks |
| `/groove-utilities-task-create` | Create a task |
| `/groove-utilities-task-update` | Update a task |
| `/groove-utilities-task-archive` | Archive a completed task |
| `/groove-utilities-task-analyse` | Analyse task status |
| `/groove-utilities-task-install` | Set up task backend |
| `/groove-utilities-task-config` | Configure task backend |
| `/groove-utilities-task-doctor` | Health check task backend |

**Utilities — Memory**

| Skill | Purpose |
|---|---|
| `/groove-utilities-memory-log-daily` | Write daily memory log |
| `/groove-utilities-memory-log-weekly` | Roll up weekly log from daily entries |
| `/groove-utilities-memory-log-monthly` | Roll up monthly log from weekly entries |
| `/groove-utilities-memory-log-git` | Record git activity in memory |
| `/groove-utilities-memory-install` | Set up memory backend |
| `/groove-utilities-memory-doctor` | Health check memory backend |
| `/groove-utilities-memory-mistakes` | Log and resolve workflow mistakes |
| `/groove-utilities-memory-promises` | Capture and resolve deferred items |
| `/groove-utilities-memory-retrospective [week\|month\|all]` | Analyse ratings, mistakes, and learnings |
| `/groove-utilities-memory-graduate [topic]` | Promote a stable lesson to AGENTS.md permanently |

**Utilities — Graph** (optional)

| Skill | Purpose |
|---|---|
| `/groove-utilities-graph-install [path]` | Turn on the relationship graph (people, teams, products, resources) |
| `/groove-utilities-graph-node` | Add or update a node and its edges |
| `/groove-utilities-graph-render [id\|type:\|tag:]` | Draw part of the graph as Mermaid |

**Utilities — Session**

| Skill | Purpose |
|---|---|
| `/groove-utilities-prime` | Load workflow context into conversation |
| `/groove-utilities-check` | Check if a newer version is available |
| `/groove-utilities-stats` | Compound-loop metrics dashboard |
| `/groove-utilities-onboard` | Generate GROOVE.md contributor onboarding guide |

**Admin**

| Skill | Purpose |
|---|---|
| `/groove-admin-install` | Install backends and bootstrap AGENTS.md |
| `/groove-admin-config` | Create or update `.groove/index.md` |
| `/groove-admin-update` | Pull latest and apply migrations |
| `/groove-admin-help` | Show all commands with live config |
| `/groove-admin-doctor` | Run all health checks |
| `/groove-admin-claude-hooks` | Install Claude Code native shell hooks into `.claude/settings.json` |
| `/groove-admin-claude-statusline` | Install a Claude Code statusline into `~/.claude/` (model, git, tokens, usage limits) |

**Groovebook** *(opt-in — requires `groovebook:` in config)*

| Skill | Purpose |
|---|---|
| `/groove-groovebook-publish` | Publish a workflow learning to the shared commons |
| `/groove-groovebook-review` | Browse and review open learning PRs |

## Companions

Companions extend groove and are not listed in the core skills table above. Installed and checked by `/groove-admin-install` / `/groove-admin-doctor`:

| Companion | Purpose |
|---|---|
| `find-skills` | Discover and install agent skills |
| `agent-browser` | Browser automation for AI agents |
| `pdf-to-markdown` | Convert PDFs to Markdown (npx-based) |

## Usage

```
/groove-daily-start           — start the workday
/groove-daily-end             — end the workday

/groove-work-brainstorm       — clarify scope
/groove-work-plan             — write implementation plan
/groove-work-exec             — execute the plan
/groove-work-review           — evaluate output
/groove-work-compound         — capture lessons

/groove-utilities-task-list   — show active tasks
/groove-utilities-task-create — create a task
/groove-utilities-task-analyse — summarise by status

/groove-utilities-memory-log-daily — write daily end log
/groove-utilities-memory-mistakes  — log a workflow mistake
/groove-utilities-memory-promises  — capture a deferred item

/groove-utilities-prime       — load workflow context
/groove-admin-doctor          — check all backends are healthy
/groove-admin-update          — apply pending migrations
```

## Config

Settings live in `.groove/index.md` frontmatter — created on first run by `/groove-admin-config`.

```yaml
---
groove-version: 0.14.0
groovebook: andreadellacorte/groovebook
tasks:
  storage: beans           # beans | linear | github | none
  list_limit: 15
  analyse_limit: 30
memory:
  review_days: 5           # business days reviewed at daily start
git:
  memory: ignore-all       # ignore-all | hybrid | commit-all
  tasks: ignore-all        # ignore-all | commit-all
  hooks: commit-all        # ignore-all | commit-all
---
```

Memory path (`.groove/memory/`) and specs path (`.groove/memory/specs/`) are hardcoded — not configurable.

Per-component `git.*` keys control what gets committed and what `.groove/.gitignore` ignores.

**Identity file**: create `.groove/IDENTITY.md` with free-form context (mission, goals, active projects) — `groove-utilities-prime` reads it and injects it into every session automatically.

## Hooks

groove has two hook layers:

### Markdown hooks (advisory)

User-defined actions executed by the agent at session start/end. No runtime required.

| Hook file | Trigger |
|---|---|
| `.groove/hooks/start.md` | End of `/groove-daily-start` |
| `.groove/hooks/end.md` | End of `/groove-daily-end` |

Each hook file has a `## Actions` section. groove reads and executes each item in order. `/groove-admin-install` scaffolds both files with commented examples.

```markdown
# Hook: Session End

## Actions

- Run `git push` to push today's commits
```

Hooks follow the `git.hooks` git strategy — set `commit-all` to share hooks with the team, `ignore-all` to keep them local.

### Claude Code native hooks (deterministic)

Shell hooks wired into Claude Code's `.claude/settings.json` — run outside the model, unconditionally. Install with `/groove-admin-claude-hooks`.

| Hook | Event | What it does |
|---|---|---|
| `context-reprime` | `SessionStart` | Outputs re-prime instruction after startup/compaction — ensures `/groove-utilities-prime` runs reliably |
| `daily-end-reminder` | `Stop` | Reminds about `/groove-daily-end` during work hours (16–21h) |
| `git-activity-buffer` | `PostToolUse/Bash` | Buffers git commit messages for automatic memory logging |
| `worklog-gate` (opt-in) | `Stop` | Sends the turn back once when work isn't tracked (no Work log entry from this session, or uncommitted `.groove/` files that your git strategy commits) and tells Claude to log, update the task and commit. `STRICT=1` in the script makes any uncommitted file count. Install with `/groove-admin-claude-hooks all, worklog-gate` |
| `block-managed-paths` | `PreToolUse/Write+Edit+Bash` | Blocks writes to `.agents/skills/groove*` and `.claude/skills/groove*`; for Bash, a string match on redirects and `sed -i`/`perl -i` (`cp`, `mv` and Python writes still get through) |
| `version-check` | `PostToolUse` | Checks for a newer groove version at most once per hour |
| `session-capture` | `Stop` | Stages a capture draft from git activity (commits, diff, buffered commits) to `.groove/.cache/pending-capture.md` for next-session review; surfaced by prime and consumed by `/groove-work-compound` and `/groove-utilities-memory-log-daily` |

## Skills that run as subagents

Some skills only read files and summarise them, so they run in a forked subagent on a cheaper model (`context: fork`, `background: false`) and hand back the result: `memory-log-git` and `task-analyse` on Haiku, `memory-log-weekly`, `memory-log-monthly` and `memory-retrospective` on Sonnet. Skills that talk with you, need this session's history or ask before acting stay in the main conversation. `daily-start`, `work-audit`, `work-doc` and `work-plan` delegate only their reading step to an agent with a set model.

## Platform compatibility

groove targets **Claude Code** only. Session bootstrap and deterministic behaviour rely on Claude Code's native hooks (SessionStart, PreToolUse, Stop and so on).

The layout stays tool-neutral where that costs nothing: skills install to `.agents/skills/` and are symlinked into `.claude/skills/`, and groove's sections and graduated lessons go in `AGENTS.md`. groove never writes `CLAUDE.md`, which stays yours. Claude Code reads `AGENTS.md` by itself only when the repo has no `CLAUDE.md`. If yours has one, add a line `@AGENTS.md` to it, or groove's sections never reach the model. `/groove-admin-doctor` checks this.

Cursor support was removed in 0.23.0. The 0.23.0 migration removes groove's Cursor symlinks, hook entries and hook scripts from existing installs.

## Requirements

- Node.js (for `npx skills`)
- Git repository

## License

MIT — [andreadellacorte](https://github.com/andreadellacorte)
