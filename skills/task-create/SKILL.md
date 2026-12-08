---
name: task-create
description: "Create a new task in groove's task store (.groove/tasks/)."
license: MIT
allowed-tools: Read Write Edit Glob Grep Bash(git:*) Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/task.py" *) AskUserQuestion
metadata:
  author: andreadellacorte
---

# task-create

## Outcome

A task is created with a title, type, status, optional parent, and (for non-trivial tasks) a rich body. The task ID is returned. This skill is the single source of truth for how tasks are created: other skills that need a task (work stages, daily, promises, mistakes, sessions) follow it rather than defining their own rules.

## Acceptance Criteria

- The task exists in `.groove/tasks/tasks/` with all required fields
- Task ID is shown to user after creation
- Non-trivial tasks (feature work, bugs, plans, stage tasks) have a description and acceptance criteria — never an empty body for real work
- Parent is set when context suggests one (e.g. a stage task under a work epic)

## Constraints

- If `backlog.config.yml` is missing at the git root, run `/groove:admin-install` first.
- If title not provided in arguments, ask for title and type before proceeding.
- Infer the parent from context (open tasks, recent work) and confirm with the user if ambiguous.
- Default status is `In Progress` (not `To Do`): tasks are created when work is being done. Promises and parked work use `To Do`.
- Never create a task as `Done`.
- **Create it with** `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/task.py" create "<title>" --type <type> [--status "To Do"] [--parent <parent-id>] [--priority <p>] --desc "<description>" --ac "<criterion>" [--ac …] [--label <l>]… [--set kind=ship --set repo=<path>]`. It prints the new ID. For a multi-line description with `##` headings, write it to a file in your scratch folder and pass `--desc-file <path>` instead of `--desc`. The default status is In Progress.
- **Body:** for any non-trivial task, the description has **Context** (what work or session this belongs to), **Goal** (what "done" means) and **Links** (CHANGELOG, specs, learned files) as `##` headings, and the concrete conditions go in the task's acceptance criteria (`--ac`, one per criterion), not in the description. Omit a section only if it truly does not apply.
- **Type:** `task`, `bug`, `feature`, `epic` or `milestone`. Stage and bookend tasks ("YYYY-MM-DD, Compound — topic") use `task`.
- **groove fields** (set with `--set KEY=VALUE` on `create` or `update`):
  - `kind: ship | scout` — `ship` delivers code (a PR or a local merge), `scout` produces a report. Set it for work dispatched to a session (`/groove:session-start`); plain tasks don't need it.
  - `repo` — where the work happens; `/groove:session-start` asks for it.
  - `worktree` — leave it out and a session runs in the repo itself. `true` asks `/groove:session-start` for a git worktree, for parallel code changes that need isolating; it then records the worktree's path.
  - `link` — URL of an external issue. groove never syncs it.
  - `session` — the worker's Claude session id. `/groove:session-start` and `/groove:session-park` set it, so a later session can resume.
  - `decisions` — the user's decisions this task carries out, by ID (`--set decisions=D-0003,D-0007`; see `/groove:decision`). The worker's brief quotes them word for word.
- **Briefs:** a task that will go to a worker (`kind` set, or `/groove:session-start`) is its brief: its description needs **Goal**, **Constraints** and **Context**, and its acceptance criteria must be checkable from a report. Layout in `${CLAUDE_PLUGIN_ROOT}/skills/task-create/templates/brief.md`; the worker's report follows `${CLAUDE_PLUGIN_ROOT}/skills/task-create/templates/report.md`. Both work without herdr: any agent can be handed the brief and asked for the report.
- **Hierarchy:** set the parent when the task is part of a larger unit. If the caller gives none, infer it when possible.
- Always echo the created task ID and title back to the user.
