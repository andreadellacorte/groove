---
name: task-list
description: "List open tasks from Backlog.md. Use to see current task status."
license: MIT
allowed-tools: Read Glob Grep Bash(git:*) Bash(backlog:*) Bash("${CLAUDE_SKILL_DIR}/scripts/list-tasks-by-priority.sh" *)
metadata:
  author: andreadellacorte
---

# task-list

## Outcome

A view of open tasks is shown: in progress first, then ready, then blocked. Output suits daily start.

## Acceptance Criteria

- Tasks are grouped: In Progress, ready (To Do with nothing to wait on), blocked
- Blocked tasks show what they wait on
- In-progress tasks are listed first
- Concise enough to scan at a glance

## Constraints

- Read `tasks.storage` and `tasks.list_limit` (default 15) from `.groove/index.md`. If storage is `none`, print a friendly no-op message and exit.
- Run `"${CLAUDE_SKILL_DIR}/scripts/list-tasks-by-priority.sh" <LIMIT>`. Each task in its JSON has `id`, `title`, `status`, `priority`, `type`, `labels`, `parentTaskId`, `dependencies` and `isReady` (all dependencies Done). Blocked = `isReady: false`; name the dependencies.
- Show tasks with the `draft` label separately, after the rest, and leave out the Groove Memory tree (`milestone`/`epic` containers and the promises under "Promises"; `/groove:memory-promises --list` shows those).
- If the script exits 127 (no CLI), read `.groove/tasks/tasks/*.md` frontmatter instead (format in `${CLAUDE_PLUGIN_ROOT}/skills/task-create/format.md`) and say the CLI is missing (`/groove:task-install`).
- Do not modify any tasks.
