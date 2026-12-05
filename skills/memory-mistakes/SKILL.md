---
name: memory-mistakes
description: "Log a workflow mistake, fix its root cause, and graduate the lesson to learned memory. Use when the agent makes an error you want to prevent recurring."
license: MIT
allowed-tools: Read Write Edit Glob Grep Bash(git:*) Bash(backlog:*) AskUserQuestion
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

Read `tasks.storage` from `.groove/index.md`. Incidents are tasks in Backlog.md. If `tasks.storage: none`, tell the user to run `/groove:task-config backlog` and `/groove:task-install` first.

Incidents are stored as bugs under a shared "Groove Memory" milestone → "Mistakes" epic.

### Ensure parent hierarchy

Before any operation, resolve or create the parent epic (titles must match exactly; never create duplicates):

1. **Groove Memory** milestone: `backlog task list --type milestone --search "Groove Memory" --json` — use the task titled exactly "Groove Memory"; otherwise `backlog task create "Groove Memory" --type milestone -s "To Do" --plain` and capture the new ID
2. **Mistakes** epic under it: `backlog task list --type epic --parent <milestone-id> --json` — use the one titled "Mistakes"; otherwise `backlog task create "Mistakes" --type epic -p <milestone-id> -s "To Do" --plain` and capture the new ID

### `--list`

1. Resolve `<parent-id>`
2. `backlog task list --parent <parent-id> --type bug -s "In Progress" --json`
3. Display as numbered list: `1. [<id>] <title>`
4. If empty: print "No open incidents."

### Log and resolve an incident

1. Resolve `<parent-id>`
2. Get description from $ARGUMENTS or ask: "What mistake did I make?"
3. Ask: "Root cause — why did it happen?" (propose from context; user confirms)
4. Ask: "What fix should be applied?" (propose; user confirms)
5. `backlog task create "<description>" --type bug -p <parent-id> -s "In Progress" -d "Root cause: <cause>" --plain`
6. Apply the fix immediately (edit the relevant file)
7. Ask: "Which learned topic? (e.g. `anti-patterns`, `tools`)" — suggest based on root cause
8. Append lesson to `.groove/memory/learned/<topic>.md` under `## YYYY-MM-DD` heading
9. `backlog task edit <id> --final-summary "<fix applied> → learned/<topic>.md" -s Done --plain`
10. Report: "Incident resolved → learned/<topic>.md"

## Constraints

- Read `tasks.storage` from `.groove/index.md`; memory path is always `.groove/memory/`
- Requires `tasks.storage: backlog` — if `none`, prompt the user to set it up
- Without the `backlog` CLI, read and write the task files (`${CLAUDE_PLUGIN_ROOT}/skills/task-create/format.md`)
- Never auto-create incidents without user confirmation
- Root cause is required before resolving — do not skip the audit step
- Parent hierarchy is idempotent — always check before creating
- If the fix targets one of groove's own skills: they come from the plugin and can't be edited here; redirect the fix to `learned/anti-patterns.md`
