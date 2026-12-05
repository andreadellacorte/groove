---
name: task-archive
description: "Archive Done tasks in Backlog.md, moving them off the board into .groove/tasks/archive/."
license: MIT
allowed-tools: Read Write Edit Glob Grep Bash(git:*) Bash(backlog:*) AskUserQuestion
metadata:
  author: andreadellacorte
---

# task-archive

## Outcome

Done tasks (finished and scrapped) are archived: moved to `.groove/tasks/archive/tasks/`, keeping their IDs and links. The count is reported.

## Acceptance Criteria

- Every selected Done task is archived
- User sees what will be archived and confirms first
- Count of archived tasks is reported

## Constraints

- Read `tasks.storage` from `.groove/index.md`. If `none`, no-op with a friendly message.
- List candidates with `backlog task list -s Done --json`. With arguments (task IDs, or e.g. `scrapped`), archive only those.
- Leave out the Groove Memory containers (the "Groove Memory" milestone and its "Promises" and "Mistakes" epics) even if Done.
- Show the list (ID, title, `scrapped` or not) and ask for confirmation before archiving.
- Archive one by one: `backlog task archive <id>`. (`backlog cleanup` needs an interactive terminal; don't use it.)
- Without the CLI: move each file from `.groove/tasks/tasks/` to `.groove/tasks/archive/tasks/`.
- Never run automatically during daily end — only when the user asks.
- Report the count archived.
