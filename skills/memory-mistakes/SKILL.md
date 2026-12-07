---
name: memory-mistakes
description: "Log a workflow mistake, fix its root cause, and graduate the lesson to learned memory. Use when the agent makes an error you want to prevent recurring."
license: MIT
allowed-tools: Read Write Edit Glob Grep Bash(git:*) Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/task.py" *) AskUserQuestion
metadata:
  author: andreadellacorte
---

# memory-mistakes

Use $ARGUMENTS as the mistake description if provided (e.g. `--list` to show open incidents only).

## Outcome

The workflow mistake is logged, its root cause is fixed in the relevant memory or learned file, and the lesson is graduated to `.groove/memory/learned/<topic>.md`. The incident is closed.

## Acceptance Criteria

- Incident is recorded with root cause and fix
- Permanent fix applied to `.groove/memory/learned/<topic>.md`
- Incident marked resolved

## Task store

Incidents are groove tasks. If `backlog.config.yml` is missing at the git root, run `/groove:admin-install` first.

Incidents are stored as bugs under a shared "Groove Memory" milestone → "Mistakes" epic.

### Ensure parent hierarchy

Before any operation, get the parent epic: `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/task.py" container mistakes` prints the Mistakes epic's ID (`<parent-id>`), creating the "Groove Memory" milestone and the epic under it if they're missing (never duplicates).

### `--list`

1. Resolve `<parent-id>`
2. `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/task.py" list --parent <parent-id> --type bug --status "In Progress" --json`
3. Display as numbered list: `1. [<id>] <title>`
4. If empty: print "No open incidents."

### Log and resolve an incident

1. Resolve `<parent-id>`
2. Get description from $ARGUMENTS or ask: "What mistake did I make?"
3. Ask: "Root cause — why did it happen?" (propose from context; user confirms)
4. Ask: "What fix should be applied?" (propose; user confirms)
5. `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/task.py" create "<description>" --type bug --parent <parent-id> --status "In Progress" --desc "Root cause: <cause>"`
6. Apply the fix immediately (edit the relevant file)
7. Ask: "Which learned topic? (e.g. `anti-patterns`, `tools`)" — suggest based on root cause
8. Append lesson to `.groove/memory/learned/<topic>.md` under `## YYYY-MM-DD` heading
9. `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/task.py" done <id> --summary "<fix applied> → learned/<topic>.md"`
10. Report: "Incident resolved → learned/<topic>.md"

## Constraints

- Memory path is always `.groove/memory/`
- Never auto-create incidents without user confirmation
- Root cause is required before resolving — do not skip the audit step
- Parent hierarchy is idempotent — always check before creating
- If the fix targets one of groove's own skills: they come from the plugin and can't be edited here; redirect the fix to `learned/anti-patterns.md`
