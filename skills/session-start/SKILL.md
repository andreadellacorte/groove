---
name: session-start
description: "Start or resume a herdr session for a groove task: one herdr workspace, worktree and branch per task, named by the task ID, with the brief delivered to a worker agent. Use $ARGUMENTS as a task ID, or `new`. Needs herdr.enabled: on."
license: MIT
allowed-tools: Read Write Edit Glob Grep Bash(git:*) Bash(herdr:*) Bash(backlog:*) Bash(mkdir:*) AskUserQuestion
metadata:
  author: andreadellacorte
---

# session-start

Use $ARGUMENTS as the task ID, or `new` to create the task first.

## Outcome

The task has a live herdr workspace labelled with its ID, running a worker agent in the task's worktree with the brief delivered. The task is In Progress and records its `repo` and `worktree`. The same ID names the task, the herdr workspace, the worktree folder and the branch.

This repo is the hub: the session that runs this skill is the lead. Workers run in other repos' worktrees and don't need groove; the brief and the report pass through this repo's `.groove/handoffs/`.

## Acceptance Criteria

- An existing workspace for the task is focused rather than duplicated
- At most `herdr.max_active` task workspaces are open after this runs
- A `ship` task has a worktree at `<repo>/../<task-id>-<slug>` (beside the repo) on branch `<task-id>-<slug>`
- The worker received the brief and has a report path to write to
- The task is In Progress with `kind`, `repo` and `worktree` set

## Steps

1. **Check.** Read `.groove/index.md`. If `herdr.enabled` isn't `on`: say this skill is part of the optional herdr component, how to turn it on (`/groove:admin-config`, and the herdr section of the README), and stop. If `backlog.config.yml` is missing, run `/groove:admin-install` first. If `HERDR_ENV` isn't set, warn that the lead isn't inside herdr; continue only if `herdr workspace list` works.
2. **Resolve the task.** With `new` or no argument, create it with `/groove:task-create` (status To Do). Read it (`backlog task view <id> --plain`). If `kind` is missing, ask: `ship` (delivers code) or `scout` (produces a report). If the description lacks a Goal or Constraints, or there are no acceptance criteria, ask for them and add them: the task is the brief (`${CLAUDE_PLUGIN_ROOT}/skills/task-create/templates/brief.md`). Ask which repo the work happens in if `repo` isn't set (default: this repo).
3. **Existing session?** `herdr workspace list` (JSON). If a workspace's label matches the task ID (case-insensitive), focus it (see `herdr workspace` for the focus command), report it, and stop. Otherwise, if the task has a `worktree` and herdr has a saved session for it (`herdr session`, restored by herdr's Claude integration), offer to resume it.
4. **WIP limit.** Count workspaces whose label is a task ID. If that count is already `herdr.max_active` (default 3), list them with their tasks and agent states (as `/groove:session-list` does) and ask which to park; run `/groove:session-park <id>` on it before continuing, or stop if the user declines.
5. **Worktree** (`ship` only). Slug: the title in lowercase, words joined by `-`, at most ~40 characters. Path `<repo>/../<task-id>-<slug>`, branch `<task-id>-<slug>`. If the path exists, reuse it; otherwise `git -C <repo> worktree add -b <branch> <path>` from the repo's default branch. A `scout` runs in `<repo>` itself.
6. **Brief.** Render the task into `.groove/handoffs/<task-id>.brief.md` following the brief template, with absolute paths, and paste the report template (`${CLAUDE_PLUGIN_ROOT}/skills/task-create/templates/report.md`) into its "When you are done" section. The report path is `.groove/handoffs/<task-id>.md`, or the next free `<task-id>-N.md` if earlier sessions reported.
7. **Workspace and worker.** Create a herdr workspace with its cwd at the worktree (or repo) and labelled with the task ID; run `herdr workspace` first to confirm the flags of `workspace create`, since the installed binary is the authority. Read the root pane ID from the JSON (`.result.root_pane`). Start the worker there: `herdr agent start <name> --kind claude --pane <root-pane-id>`, where `<name>` is the task ID in lowercase (agent names are `[a-z][a-z0-9_-]{0,31}`); ask which kind if the user prefers another agent. Then deliver the brief: `herdr agent prompt <name> "Read <absolute brief path> and do the task it describes."`. Don't wait for the worker; use `--no-focus` unless the user wants to switch.
8. **Record.** `backlog task edit <id> -s "In Progress"`, then set `kind`, `repo` and `worktree` in the task's frontmatter (format: `${CLAUDE_PLUGIN_ROOT}/skills/task-create/format.md`). In today's daily log, add the task's Work log entry: a `### <task-id> — <title>` heading with a first line saying the session started (workspace, worktree or repo, brief). It is the task's one entry: later steps and `/groove:session-park` update it rather than adding another heading.
9. **Report** the workspace, worktree, branch and agent name, and that `/groove:session-park <task-id>` closes it once the worker reports.

## Constraints

- Never create a second workspace for a task that has one.
- Never close or reuse a workspace, pane or worktree groove didn't create for a task.
- The worker gets the brief file, not a pasted chat summary: the file is the record.
- herdr-dispatch (`npx skills add arronKler/herdr-skills --skill herdr-dispatch`) places workers in the lead's own workspace, so groove doesn't use it to open task sessions. It suits fan-out inside one task: a lead running in the task's workspace can use it to hand parts to more workers.
- Don't run bare `herdr`: it opens the TUI.
