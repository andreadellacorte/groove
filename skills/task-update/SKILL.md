---
name: task-update
description: "Update an existing task in Backlog.md: status, progress notes, acceptance criteria, final summary."
license: MIT
allowed-tools: Read Write Edit Glob Grep Bash(git:*) Bash(backlog:*) AskUserQuestion
metadata:
  author: andreadellacorte
---

# task-update

## Outcome

A task's status, body or metadata is updated. Progress notes are appended without overwriting. A task is marked Done only with a Final Summary (the summary of changes, or the reasons for scrapping).

## Acceptance Criteria

- Specified fields are updated
- Existing content is preserved; progress is appended
- Done tasks have a Final Summary; scrapped tasks also carry the `scrapped` label
- User confirms before a task is marked Done or scrapped

## Constraints

- Read `tasks.storage` from `.groove/index.md`. If `none`, no-op with a friendly message.
- Never mark a task Done without a Final Summary; ask the user for one if the task has none.
- User must explicitly confirm completion — do not auto-complete.
- **CLI** (`backlog task edit <id> … --plain`):
  - status: `-s "To Do" | "In Progress" | "Done"`
  - progress: `--append-notes "YYYY-MM-DD: <note>"` (one dated line per note)
  - acceptance criteria: `--check-ac <n>`, `--ac "<new criterion>"`
  - finishing: `--final-summary "<what changed and why>" -s Done`
  - scrapping: `--final-summary "Scrapped: <reasons>" --add-label scrapped -s Done`
  - labels and dependencies: `--add-label`, `--remove-label`, `--dep <ids>`
- **groove fields** (`kind`, `repo`, `worktree`, `link`): Backlog.md has no flags for them; edit the frontmatter in the task file. Backlog.md keeps them on later edits.
- **Without the CLI:** edit the file as described in `${CLAUDE_PLUGIN_ROOT}/skills/task-create/format.md`, and set `updated_date`.
