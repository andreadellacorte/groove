---
name: memory-promises
description: "Capture and resolve deferred items from a session ('we'll come back to that'). Use $ARGUMENTS as the promise text, or --list / --resolve N."
license: MIT
allowed-tools: Read Write Edit Glob Bash(backlog:*) AskUserQuestion
metadata:
  author: andreadellacorte
---

# memory-promises

Use $ARGUMENTS as the promise text if provided, or a flag:
- `--list`: show all open promises
- `--resolve <N>`: mark promise N as resolved

## Outcome

Deferred items from a session are captured before they are forgotten, or existing open promises are reviewed and resolved.

## Acceptance Criteria

- New promise captured with date and optional context
- `--list` shows all open promises clearly numbered
- `--resolve N` marks promise N as resolved

## Task store

Read `tasks.storage` from `.groove/index.md`. Promises are tasks in Backlog.md. If `tasks.storage: none`, tell the user to run `/groove:task-config backlog` and `/groove:task-install` first.

Promises are stored as tasks under a shared "Groove Memory" milestone → "Promises" epic hierarchy. This keeps them organised and out of the main work task list.

### Ensure parent hierarchy

Before any operation, resolve or create the parent epic (titles must match exactly; never create duplicates):

1. **Groove Memory** milestone: `backlog task list --type milestone --search "Groove Memory" --json` — use the task titled exactly "Groove Memory"; otherwise `backlog task create "Groove Memory" --type milestone -s "To Do" --plain` and capture the new ID
2. **Promises** epic under it: `backlog task list --type epic --parent <milestone-id> --json` — use the one titled "Promises"; otherwise `backlog task create "Promises" --type epic -p <milestone-id> -s "To Do" --plain` and capture the new ID

Use the Promises epic ID as `<parent-id>` for all promise tasks.

### `--list`

1. Resolve `<parent-id>` (see above)
2. `backlog task list --parent <parent-id> -s "To Do" --json`
3. Display as numbered list: `1. [<id>] <title>` — position number for `--resolve N`, task ID in brackets
4. If empty: print "No open promises."

### `--resolve <N>`

1. Resolve `<parent-id>`; run `backlog task list --parent <parent-id> -s "To Do" --json`
2. Find the Nth item; if not found: print "No open promise #N" and exit
3. `backlog task edit <id> -s Done --final-summary "Resolved YYYY-MM-DD" --plain`
4. Confirm: "Promise #N resolved."

### Default — add a promise

1. Resolve `<parent-id>` (see above)
2. Get promise text from $ARGUMENTS if provided; otherwise ask: "What's being deferred?"
3. Optionally ask: "Any context? (enter to skip)"
4. `backlog task create "<text>" --type task -p <parent-id> -s "To Do" --priority deferred --plain`, adding `-d "<context>"` if context was given
6. Confirm: "Promise captured: [<id>] <text>"

## Constraints

- Read `tasks.storage` from `.groove/index.md` at the start of every invocation
- Requires `tasks.storage: backlog` — if `none`, prompt the user to set it up
- Never auto-capture promises without user confirmation — always explicit
- Milestone/epic parent hierarchy is idempotent — always check before creating; never create duplicates
- `To Do` is open, `Done` is resolved; `--priority deferred` signals not active work
- Without the `backlog` CLI, read and write the task files (`${CLAUDE_PLUGIN_ROOT}/skills/task-create/format.md`)
- Do not resolve all promises automatically; resolve one at a time unless user asks for `--resolve-all`
- `--resolve-all` requires confirmation: "Resolve all N open promises?" before proceeding
