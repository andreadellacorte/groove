---
name: admin-doctor
description: "Run groove's health checks for this repo: plugin and repo versions, leftovers of a 0.x setup, config, the task store and memory folders, project settings, the worklog gate, the graph, and whether AGENTS.md and the identity file load."
license: MIT
allowed-tools: Read Glob Grep Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/doctor.py")
metadata:
  author: andreadellacorte
---

# admin-doctor

## Outcome

Every check is run and reported in one summary, and each `✗` comes with the command or change that fixes it. Doctor only reads; it never changes anything.

## Steps

1. Run `python3 "${CLAUDE_SKILL_DIR}/scripts/doctor.py"` and show its output as it is. Exit 0: nothing is wrong; exit 1: at least one `✗`.
2. For each `✗`, add a sentence on what it means for this repo if the line alone doesn't make it obvious, and offer to run the fix it names. Don't run anything without a yes.

The script checks, in order: git repo and `.groove/index.md`; plugin vs repo version; 0.x leftovers; 1.x settings left in the config; the task store (`backlog.config.yml`, `.groove/tasks/`, no bean files, `backlog` on Claude Code's PATH, `backlog doctor` clean); the memory folders; herdr when it's on; the project settings turning the plugin on, and Claude Code having an install of it for this folder (a project-scope install is tied to its path, so a moved folder loses it); the worklog gate; the graph folder; whether CLAUDE.md imports AGENTS.md; how `.groove/IDENTITY.md` loads; and that the hooks' launcher (`hooks/py`) finds Python 3.9 or later and prints UTF-8.

## Constraints

- Read-only: never edit `CLAUDE.md`, settings or config.
- If the script itself fails (no python3), say so and run the checks above by hand, in the same output shape.
