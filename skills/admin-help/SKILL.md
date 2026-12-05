---
name: admin-help
description: "Display all groove skills and commands with live config values."
license: MIT
allowed-tools: Read Write Edit Glob Grep Bash(git:*) Bash(mkdir:*) AskUserQuestion
metadata:
  author: andreadellacorte
---

# admin-help

Display a structured overview of all groove skills and their commands.

## Output

Print the following, substituting live config values from `.groove/index.md` where shown:

---

**groove** — compound engineering workflow

```
/groove:admin-help   /groove:prime   /groove:admin-install   /groove:admin-config   /groove:admin-update   /groove:stats   /groove:admin-doctor
```

**Daily**

| Skill | Purpose |
|---|---|
| `/groove:daily-start` | Start the workday |
| `/groove:daily-end` | End the workday |

**Work**

| Skill | Purpose |
|---|---|
| `/groove:work-brainstorm` | Clarify scope through dialogue |
| `/groove:work-plan` | Write implementation plan |
| `/groove:work-exec` | Execute the plan |
| `/groove:work-review` | Evaluate output |
| `/groove:work-compound` | Capture lessons |
| `/groove:work-spec [topic]` | Create outcome spec (what to build) |
| `/groove:work-doc [topic]` | Create reference doc (how it works) |
| `/groove:work-audit` | Review branch for blindspots |

**Utilities — Tasks**

| Skill | Purpose |
|---|---|
| `/groove:task-list` | List active tasks |
| `/groove:task-create` | Create a task |
| `/groove:task-update` | Update a task |
| `/groove:task-archive` | Archive Done tasks |
| `/groove:task-analyse` | Analyse task status |
| `/groove:task-install` | Set up the Backlog.md task store |
| `/groove:task-config` | Turn tasks on (backlog) or off (none) |
| `/groove:task-doctor` | Check the task store |

**Utilities — Memory**

| Skill | Purpose |
|---|---|
| `/groove:memory-log-daily` | Write daily log entry |
| `/groove:memory-log-weekly` | Roll up weekly log |
| `/groove:memory-log-monthly` | Roll up monthly log |
| `/groove:memory-log-git` | Record git activity |
| `/groove:memory-install` | Set up the memory folders |
| `/groove:memory-doctor` | Check the memory folders |
| `/groove:memory-mistakes` | Log and resolve a workflow mistake |
| `/groove:memory-promises` | Capture or resolve a deferred item |
| `/groove:memory-retrospective [week\|month\|all]` | Analyse ratings, mistakes, learnings |
| `/groove:memory-graduate [topic]` | Promote a stable lesson to AGENTS.md |

**Utilities — Graph** (optional)

| Skill | Purpose |
|---|---|
| `/groove:graph-install [path]` | Turn on the relationship graph (people, teams, products, resources) |
| `/groove:graph-node` | Add or update a node and its edges |
| `/groove:graph-render [id\|type:\|tag:]` | Draw part of the graph as Mermaid |

**Utilities — herdr sessions** *(only shown if `herdr.enabled: on`)*

| Skill | Purpose |
|---|---|
| `/groove:session-start <task-id\|new>` | Open or focus a task's herdr workspace, worktree and worker |
| `/groove:session-park <task-id>` | Check the report, log it, set the status, close the workspace |
| `/groove:session-list` | Tasks next to herdr workspaces and agent states |

**Utilities — Session**

| Skill | Purpose |
|---|---|
| `/groove:prime` | Load workflow context into conversation |
| `/groove:stats` | Compound-loop metrics dashboard |
| `/groove:onboard` | Generate GROOVE.md onboarding guide for contributors |

**Admin**

| Skill | Purpose |
|---|---|
| `/groove:admin-install` | Set this repo up for groove: config, task store, memory folders, project settings |
| `/groove:admin-config` | Create or update `.groove/index.md` |
| `/groove:admin-update` | Apply migrations after the plugin updates (including the move from 0.x) |
| `/groove:admin-help` | Show this help |
| `/groove:admin-doctor` | Run all health checks |
| `/groove:admin-statusline` | Install a Claude Code statusline into `~/.claude/` (model, git, tokens, usage limits) |

**Groovebook** *(only shown if `groovebook:` is set in `.groove/index.md`)*

| Skill | Purpose |
|---|---|
| `/groove:groovebook-publish` | Publish a workflow learning as a PR |
| `/groove:groovebook-review` | Browse and review open learning PRs |

**Config** (`.groove/index.md`)

```
tasks.storage:       <value>   — task store (backlog | none)
tasks.list_limit:    <value>   — max tasks in task-list (default 15)
tasks.analyse_limit: <value>   — max tasks in task-analyse (default 30)
memory.review_days:  <value>   — business days to review at daily start (default 5)
memory path:         .groove/memory/ (hardcoded)
specs path:          .groove/memory/specs/ (hardcoded)
git.memory:          <value>   — memory commit strategy (ignore-all | hybrid | commit-all)
git.tasks:           <value>   — tasks commit strategy (ignore-all | commit-all)
git.hooks:           <value>   — hooks commit strategy (ignore-all | commit-all)
worklog.gate:        <value>   — worklog gate (off | on | strict; default off)
graph.path:          <value>   — relationship graph folder (blank = off)
herdr.enabled:       <value>   — herdr task sessions (on | off; default off)
herdr.max_active:    <value>   — open task workspaces allowed (default 3)
herdr.worktree_root: <value>   — where task worktrees go (default ../)
groovebook:          <value>   — shared learning commons repo (optional)
```

---

## Constraints

- Read `.groove/index.md` and substitute actual configured values into the config block
- If `.groove/index.md` does not exist, show defaults and note that config has not been created yet
- Keep output concise — this is a quick-reference, not a manual
