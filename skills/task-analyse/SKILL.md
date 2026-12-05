---
name: task-analyse
description: "Analyse task status and distribution in Backlog.md."
license: MIT
allowed-tools: Read Glob Grep Bash(git:*) Bash(backlog:*) Bash("${CLAUDE_PLUGIN_ROOT}/skills/task-list/scripts/list-tasks-by-priority.sh" *)
context: fork
agent: general-purpose
model: haiku
background: false
metadata:
  author: andreadellacorte
---

# task-analyse

## Outcome

Tasks are summarised by status. Milestones and epics show progress. Done tasks carry enough resolution detail for daily memory bullets. Output suits daily end and daily memory.

## Acceptance Criteria

- Tasks grouped: In Progress, ready, blocked, Done, scrapped (Done with the `scrapped` label)
- Milestones/epics show progress (X of Y child tasks Done)
- Done tasks include their Final Summary, not just the title
- Enough detail to write daily memory bullets without re-reading tasks

## Constraints

- Read `tasks.storage` and `tasks.analyse_limit` (default 30) from `.groove/index.md`. If `none`, no-op with a friendly message.
- Open tasks: `"${CLAUDE_PLUGIN_ROOT}/skills/task-list/scripts/list-tasks-by-priority.sh" <LIMIT>`.
- Done tasks: `backlog task list -s Done --json`; for each one updated in the period (`updatedAt`), read its Final Summary with `backlog task view <id> --plain` (or from the file).
- Progress for containers: count children by `parentTaskId`.
- If a Done task has no Final Summary, say it is missing — don't omit the task.
- Without the CLI, read the task files (format in `${CLAUDE_PLUGIN_ROOT}/skills/task-create/format.md`).
- Scannable markdown: a header per group, a bullet per task.
