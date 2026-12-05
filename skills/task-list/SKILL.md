---
name: task-list
description: "Show the task board from Backlog.md: what's in progress, what's ready next, what's blocked. With a period (today, week, or a date), also what got done in it, with each Done task's Final Summary. Use to see where work stands, or to feed a daily log."
license: MIT
allowed-tools: Read Glob Grep Bash(git:*) Bash(backlog:*) Bash("${CLAUDE_SKILL_DIR}/scripts/list-tasks-by-priority.sh" *)
metadata:
  author: andreadellacorte
---

# task-list

`$ARGUMENTS`: nothing for the board; `today`, `week` or a date (`2026-12-01`) to add what was done since then.

## Outcome

A view of the tasks that fits a glance: In Progress first, then the next ready ones, then the blocked ones. With a period, the tasks Done in it follow, each with its Final Summary, so daily-end can write its log from them.

## Constraints

- Open tasks: `"${CLAUDE_SKILL_DIR}/scripts/list-tasks-by-priority.sh"`, every open task highest priority first. Each has `id`, `title`, `status`, `priority`, `type`, `labels`, `parentTaskId`, `dependencies` and `isReady` (all dependencies Done). Blocked = `isReady: false`; name what it waits on.
- Show every In Progress task, then the next few ready ones by priority (as many as fit a glance, usually 5–10), then the blocked ones; end with "and N more" for what you left out. The top of the queue matters more than a full list.
- Show `draft` tasks separately, after the rest. Leave out the Groove Memory tree (the milestone, its epics and the promises and mistakes under them); `/groove:memory-promises --list` shows those.
- Milestones and epics: show progress as "X of Y done", counting children by `parentTaskId`.
- With a period: `backlog task list -s Done --json`, keep those whose `updatedDate` is in it, and read each one's Final Summary (`backlog task view <id> --plain`, or the file). Mark scrapped ones. A Done task with no Final Summary is listed as missing one, not left out.
- If the script exits 127 (no CLI), read `.groove/tasks/tasks/*.md` instead (format in `${CLAUDE_PLUGIN_ROOT}/skills/task-create/format.md`) and say the CLI is missing (`/groove:admin-install`).
- Read-only: never change a task.
