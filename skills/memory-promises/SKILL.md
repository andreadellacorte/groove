---
name: memory-promises
description: "Capture and resolve deferred items from a session ('we'll come back to that'). Use $ARGUMENTS as the promise text, or --list / --resolve N."
license: MIT
allowed-tools: Read Write Edit Glob Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/task.py" *) AskUserQuestion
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

Promises are groove tasks. If `backlog.config.yml` is missing at the git root, run `/groove:admin-install` first.

Promises are stored as tasks under a shared "Groove Memory" milestone → "Promises" epic hierarchy. This keeps them organised and out of the main work task list.

### Ensure parent hierarchy

Before any operation, get the parent epic: `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/task.py" container promises` prints the Promises epic's ID, creating the "Groove Memory" milestone and the epic under it if they're missing (never duplicates).

Use that ID as `<parent-id>` for all promise tasks.

### `--list`

1. Resolve `<parent-id>` (see above)
2. `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/task.py" list --parent <parent-id> --status "To Do" --json`
3. Display as numbered list: `1. [<id>] <title>` — position number for `--resolve N`, task ID in brackets
4. If empty: print "No open promises."

### `--resolve <N>`

1. Resolve `<parent-id>`; run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/task.py" list --parent <parent-id> --status "To Do" --json`
2. Find the Nth item; if not found: print "No open promise #N" and exit
3. `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/task.py" done <id> --summary "Resolved YYYY-MM-DD"`
4. Confirm: "Promise #N resolved."

### Default — add a promise

1. Resolve `<parent-id>` (see above)
2. Get promise text from $ARGUMENTS if provided; otherwise ask: "What's being deferred?"
3. Optionally ask: "Any context? (enter to skip)"
4. `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/task.py" create "<text>" --type task --parent <parent-id> --status "To Do" --priority deferred`, adding `--desc "<context>"` if context was given
6. Confirm: "Promise captured: [<id>] <text>"

## Constraints

- Never auto-capture promises without user confirmation — always explicit
- Milestone/epic parent hierarchy is idempotent — always check before creating; never create duplicates
- `To Do` is open, `Done` is resolved; `--priority deferred` signals not active work
- Do not resolve all promises automatically; resolve one at a time unless user asks for `--resolve-all`
- `--resolve-all` requires confirmation: "Resolve all N open promises?" before proceeding
