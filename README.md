# groove

<p align="center"><img src="groove.png" alt="groove" /></p>

a daily work loop for claude code — daily logs, task tracking with [backlog.md](https://github.com/MrLesk/Backlog.md), memory, an optional relationship graph, optional [herdr](https://github.com/herdrdev/herdr) task sessions, and hooks that keep the record as you work.

groove is a claude code plugin. its skills and hooks live in the plugin; each repo that uses it keeps only its own state in `.groove/`.

## install

in the repo you want to use groove in:

```bash
claude plugin marketplace add andreadellacorte/groove
claude plugin install groove@groove --scope project
```

(on claude code 2.1.275 or later, `/plugin install groove --marketplace andreadellacorte/groove` does both in one step.)

restart claude code, then set the repo up:

```
/groove:admin-install
```

that creates `.groove/index.md`, sets up the task store (`backlog.config.yml` at the root, tasks in `.groove/tasks/`), creates the memory folders, and turns the plugin on in the repo's `.claude/settings.json`. commit that file: teammates who clone the repo are told to install the plugin, and each of them runs the `claude plugin install … --scope project` line once.

you don't need to remember the commands. say what you want ("start my day", "plan the auth refactor", "log what we did") and claude picks the matching skill. every command is `/groove:<name>`.

### upgrading from 1.x

groove 2.0 always tracks tasks, and only in backlog.md: beans, linear and github are gone, and tasks can't be turned off. after the plugin updates, run `/groove:admin-update`. its migration does a dry run first, then converts every bean in `.groove/tasks/` to a backlog.md task with the same id, status, priority, parent and body, writes `backlog.config.yml` and removes `.beans.yml`. the `tasks.storage` key goes away. a repo on `linear`, `github` or `none` gets an empty backlog.md store; nothing is imported from linear or github (see [the migration](migrations/1.0.0-to-2.0.0.md) for a manual import).

### upgrading from 0.x

groove 0.x copied its skills into `.agents/skills/` and its hook scripts into `.groove/hooks/claude/`. don't run the old 0.x update skill. instead install the plugin as above, restart claude code, and run:

```
/groove:admin-update
```

its one migration removes the copied skills, links and hook scripts (and their entries in `.claude/settings.json`), keeps your worklog gate setting, and leaves your memory, tasks and identity file alone. restart claude code once more afterwards.

---

## skills

**daily**

| skill | purpose |
|---|---|
| `/groove:daily-start` | start the workday |
| `/groove:daily-end` | end the workday |

**work**

| skill | purpose |
|---|---|
| `/groove:work-brainstorm` | clarify scope through dialogue |
| `/groove:work-plan` | write implementation plan |
| `/groove:work-exec` | execute the plan |
| `/groove:work-review` | evaluate output |
| `/groove:work-compound` | capture lessons |
| `/groove:work-spec [topic]` | create outcome spec |
| `/groove:work-audit` | review branch for blindspots |
| `/groove:work-doc [topic]` | document how a component works (in the repo's own docs when it has them) |

**tasks**

| skill | purpose |
|---|---|
| `/groove:task-list` | list active tasks |
| `/groove:task-create` | create a task |
| `/groove:task-update` | update a task |
| `/groove:task-archive` | archive done tasks |
| `/groove:task-analyse` | analyse task status |
| `/groove:task-install` | set up the backlog.md task store |
| `/groove:task-doctor` | health check the task store |

**memory**

| skill | purpose |
|---|---|
| `/groove:memory-log-daily` | write daily memory log |
| `/groove:memory-log-weekly` | roll up weekly log from daily entries |
| `/groove:memory-log-monthly` | roll up monthly log from weekly entries |
| `/groove:memory-log-git` | record git activity in memory |
| `/groove:memory-install` | set up memory folders |
| `/groove:memory-doctor` | health check memory folders |
| `/groove:memory-mistakes` | log and resolve workflow mistakes |
| `/groove:memory-promises` | capture and resolve deferred items |
| `/groove:memory-retrospective [week\|month\|all]` | analyse ratings, mistakes, and learnings |
| `/groove:memory-graduate [topic]` | promote a stable lesson to AGENTS.md permanently |

**graph** (optional)

| skill | purpose |
|---|---|
| `/groove:graph-install [path]` | turn on the relationship graph (people, teams, products, resources) |
| `/groove:graph-node` | add or update a node and its edges |
| `/groove:graph-render [id\|type:\|tag:]` | draw part of the graph as mermaid |

**herdr sessions** (optional — requires `herdr.enabled: on`)

| skill | purpose |
|---|---|
| `/groove:session-start <task-id\|new>` | open (or focus) a herdr workspace, worktree and worker for a task, and hand it the brief |
| `/groove:session-park <task-id>` | check the worker's report against the task, log it, set the status, close the workspace |
| `/groove:session-list` | tasks next to herdr workspaces and agent states, with mismatches flagged |

**session**

| skill | purpose |
|---|---|
| `/groove:prime` | show groove's session context again |
| `/groove:stats` | compound-loop metrics dashboard |
| `/groove:onboard` | generate a GROOVE.md onboarding guide for contributors |

**admin**

| skill | purpose |
|---|---|
| `/groove:admin-install` | set this repo up: config, task store, memory folders, project settings |
| `/groove:admin-config` | create or update `.groove/index.md` |
| `/groove:admin-update` | apply migrations after the plugin updates (including the move from 0.x) |
| `/groove:admin-help` | show all commands with live config |
| `/groove:admin-doctor` | run all health checks |
| `/groove:admin-statusline` | install a claude code statusline into `~/.claude/` (model, git, tokens, usage limits) |

**groovebook** *(opt-in — requires `groovebook:` in config)*

| skill | purpose |
|---|---|
| `/groove:groovebook-publish` | publish a workflow learning to the shared commons |
| `/groove:groovebook-review` | browse and review open learning prs |

some skills only read files and summarise them, so they run in a forked subagent on a cheaper model and hand back the result: `memory-log-git` and `task-analyse` on haiku, `memory-log-weekly`, `memory-log-monthly` and `memory-retrospective` on sonnet. skills that talk with you, or need this session's history, stay in the main conversation; `daily-start`, `work-audit`, `work-doc` and `work-plan` hand only their reading step to an agent.

## session context

at the start of every session, after `/clear` and after compaction, groove adds:

1. **its rules** — a short description of how groove works in this repo, plus the "keep track as you go" rule when the worklog gate is on. a test keeps groove's text under 3,000 characters.
2. **status lines** — repo behind the plugin version, today's log, an unsaved session capture, task counts, the graph.
3. **your identity file** — `.groove/IDENTITY.md`, unless your `CLAUDE.md` already imports it with `@.groove/IDENTITY.md` (then claude code loads it and groove skips it).

it makes no network calls, and each part fails on its own without breaking the rest. `/groove:prime` shows the same context on demand.

## config

settings live in `.groove/index.md` frontmatter, created by `/groove:admin-config`.

```yaml
---
groove-version: 2.0.0
groovebook: andreadellacorte/groovebook
tasks:
  list_limit: 15
  analyse_limit: 30
memory:
  review_days: 5           # business days reviewed at daily start
git:
  memory: ignore-all       # ignore-all | hybrid | commit-all
  tasks: ignore-all        # ignore-all | commit-all
  hooks: commit-all        # ignore-all | commit-all
worklog:
  gate: off                # off | on | strict
graph:
  path: .groove/memory/graph   # only when the graph is on
herdr:                     # only when herdr sessions are on
  enabled: on              # on | off (default off)
  max_active: 3            # open task workspaces allowed
  worktree_root: ../       # where task worktrees go, relative to each repo
---
```

memory lives in `.groove/memory/` and specs in `.groove/memory/specs/` (not configurable). tasks live in `.groove/tasks/` as backlog.md files, configured by `backlog.config.yml` at the repo root (backlog.md reads a custom folder only from there). the `git.*` keys control what gets committed and what `.groove/.gitignore` ignores.

**identity file**: create `.groove/IDENTITY.md` with free-form context (who you are, your role, goals, active projects). groove adds it to every session, or you can import it from `CLAUDE.md` yourself.

**AGENTS.md**: `/groove:memory-graduate` writes lessons there. claude code reads `AGENTS.md` by itself only when the repo has no `CLAUDE.md`; if yours has one, add a line `@AGENTS.md` to it. `/groove:admin-doctor` checks this.

## tasks

groove always tracks tasks, and there's one way to do it: [backlog.md](https://github.com/MrLesk/Backlog.md) markdown files in `.groove/tasks/`. they have frontmatter (id, title, status, priority, type, labels, parent, dependencies) and sections for the description, acceptance criteria, notes and a final summary. the skills use the `backlog` cli where it helps, but groove depends on the file format, not the cli: the session hook and `/groove:stats` read the files directly, and the other skills fall back to them when the cli is missing. nothing is synced to an issue tracker; a task can carry a `link:` to an external issue.

statuses are `To Do`, `In Progress` and `Done`; scrapped work is `Done` with the label `scrapped`. priorities are `critical`, `high`, `normal`, `low`, `deferred`. groove adds a few keys of its own, which backlog.md keeps: `kind` (`ship` delivers code, `scout` produces a report), `repo`, `worktree` and `link`.

you also get backlog.md's own tools for free: `backlog board` (a terminal kanban), `backlog browser` (a web board) and `backlog task list --json --watch`.

## herdr sessions (optional)

[herdr](https://github.com/herdrdev/herdr) runs coding agents in terminal workspaces. groove knows *what* the work is; herdr knows *where* agents run. with `herdr.enabled: on`, a groove task is the key for both: the task id is the herdr workspace label and the worktree and branch name.

the repo with `.groove/` is the hub. a lead session there runs `/groove:session-start GRV-0042`, which creates a worktree of the target repo, opens a herdr workspace labelled `GRV-0042`, starts a worker agent and hands it the brief (the task, rendered to `.groove/handoffs/GRV-0042.brief.md`). workers don't need groove. when the worker is done it writes a report to `.groove/handoffs/GRV-0042.md`, once; `/groove:session-park GRV-0042` refuses to park without one, checks it against the task's acceptance criteria, logs it in today's daily log, sets the task's status and closes the workspace. `herdr.max_active` caps how many task workspaces are open, and `/groove:daily-start` and `/groove:daily-end` offer to resume or park what's still open.

the brief and report templates (in `skills/task-create/templates/`) are useful without herdr: hand any agent the brief and ask for the report.

install herdr itself (see its readme), then:

```bash
npx skills add herdrdev/herdr --skill herdr -g    # herdr's own skill, so claude knows the cli
herdr integration install claude                   # session restore
```

and set `herdr.enabled: on` with `/groove:admin-config`. optionally, `npx skills add arronKler/herdr-skills --skill herdr-dispatch` lets a lead inside one task fan parts out to more workers; groove itself opens task sessions with herdr's own commands, because herdr-dispatch places workers in the lead's workspace.

## hooks

### plugin hooks

these come with the plugin and run outside the model. every one of them does nothing in a repo without `.groove/index.md`.

| hook | event | what it does |
|---|---|---|
| `session-start` | `SessionStart` (start, clear, compact) | adds groove's session context (see above) |
| `git-activity-buffer` | `PostToolUse` (Bash) | buffers git commit messages for the memory log |
| `session-capture` | `Stop` | stages a capture draft from git activity to `.groove/.cache/pending-capture.md` for next-session review |
| `daily-end-reminder` | `Stop` | reminds about `/groove:daily-end` during work hours (16–21h) |
| `worklog-gate` | `Stop` | off unless `worklog.gate` is `on` or `strict`. sends the turn back once when work isn't tracked (no Work log entry from this session, or uncommitted groove files your git strategy commits; with `strict`, any uncommitted file) and tells claude to log the thread, update the task and commit. it doesn't check tasks |

a plugin's hooks can't be switched off one by one, which is why the gate has its own setting.

### markdown hooks (advisory)

actions you write for the agent to run at the end of `/groove:daily-start` and `/groove:daily-end`.

| hook file | trigger |
|---|---|
| `.groove/hooks/start.md` | end of `/groove:daily-start` |
| `.groove/hooks/end.md` | end of `/groove:daily-end` |

each file has a `## Actions` section; groove reads and runs each item in order.

```markdown
# Hook: Session End

## Actions

- Run `git push` to push today's commits
```

they follow the `git.hooks` strategy: `commit-all` shares them with the team, `ignore-all` keeps them local.

## requirements

- claude code
- git
- bash and python 3.9 or later (the hooks use them), so macos or linux; windows isn't supported yet
- the [backlog.md](https://github.com/MrLesk/Backlog.md) cli (`backlog`) on the path claude code runs with (skills fall back to the task files without it)
- [herdr](https://github.com/herdrdev/herdr), only for the optional herdr sessions

## development

the repo root is both the plugin and its marketplace: `skills/`, `hooks/`, `instructions/`, `migrations/` and `.claude-plugin/`. run `tests/run.sh` before opening a pr; ci runs it on ubuntu and macos and validates the plugin. see [CONTRIBUTING.md](CONTRIBUTING.md).

## license

mit — [andreadellacorte](https://github.com/andreadellacorte)
