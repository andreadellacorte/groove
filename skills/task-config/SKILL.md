---
name: task-config
description: "Show or change where groove keeps tasks: backlog (Backlog.md) or none."
license: MIT
allowed-tools: Read Write Edit Glob Grep AskUserQuestion
metadata:
  author: andreadellacorte
---

# task-config

## Outcome

The current `tasks.storage` value is shown, or updated from the arguments. If it changed to `backlog`, the user is told to run `/groove:task-install`.

## Acceptance Criteria

- Current `tasks.storage` value is displayed with no arguments
- The value is updated in `.groove/index.md` frontmatter when a new one is given
- User is reminded to run `/groove:task-install` after switching to `backlog`

## Constraints

- Read and write the `.groove/index.md` frontmatter key `tasks.storage` only.
- Valid values: `backlog` (Backlog.md files in `.groove/tasks/`) and `none` (task skills do nothing).
- Reject any other value. If the file still holds a task store groove 1.x supported, say the repo is behind and suggest `/groove:admin-update`.
- If `.groove/index.md` does not exist, create it from `${CLAUDE_PLUGIN_ROOT}/skills/admin-config/templates/index.md` with defaults.
- Do not modify any other keys in `.groove/index.md`.
