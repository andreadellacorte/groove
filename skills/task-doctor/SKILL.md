---
name: task-doctor
description: "Check the Backlog.md task store: config, folders, CLI and the task files."
license: MIT
allowed-tools: Read Glob Grep Bash(git:*) Bash(backlog:*) Bash(command:*)
metadata:
  author: andreadellacorte
---

# task-doctor

## Outcome

The user knows whether the task store is configured, readable and healthy. Each failure comes with a fix.

## Acceptance Criteria

- Each check is reported with ✓ or ✗
- Each failure includes a specific remediation command
- Checks cover config, folders, the CLI and the task files

## Checks (run in order)

1. `.groove/index.md` exists at the git root
2. `tasks.storage` is `backlog` or `none`. Any other value, or the old `tasks.backend` key: ✗ the repo is behind.
3. If `tasks.storage: none`: report one green line and stop.
4. `backlog.config.yml` exists at the git root and has `backlog_directory: ".groove/tasks"`
5. `.groove/tasks/tasks/` exists
6. Nothing left from groove 1.x: no 1.x task files (`*--*.md`) directly in `.groove/tasks/`
7. `backlog --version` works (ℹ, not ✗, when missing: skills fall back to the files)
8. If the CLI is there: `backlog doctor` reports no duplicate IDs or dependency cycles

## Remediation hints

| Failure | Remediation |
|---|---|
| `.groove/index.md` missing | `/groove:admin-install` |
| storage is a 1.x value | `/groove:admin-update` |
| `backlog.config.yml` or folders missing | `/groove:task-install` |
| 1.x task files left over | `/groove:admin-update` (runs the 2.0 migration) |
| CLI missing | `/groove:task-install` (links the install instructions) |
| duplicate IDs or cycles | `backlog doctor`, then `backlog doctor --fix` after reading what it would change |

## Constraints

- Report all checks even if an early one fails.
- Do not fix anything: report and suggest only.
