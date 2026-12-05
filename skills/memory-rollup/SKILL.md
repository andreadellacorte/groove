---
name: memory-rollup
description: "Roll the daily logs up into a weekly (YYYY-Www) or monthly (YYYY-MM) memory log: themes, key outcomes, learnings. daily-end runs it on the last weekday of the week or month; use it directly to write or refresh one."
license: MIT
allowed-tools: Read Write Edit Glob Grep Bash(git:*)
context: fork
agent: general-purpose
model: sonnet
background: false
metadata:
  author: andreadellacorte
---

# memory-rollup

`$ARGUMENTS`: `week` or `month`, optionally followed by the period (`2026-W49`, `2026-12`). Default: the current one.

## Outcome

`.groove/memory/weekly/YYYY-Www.md` (ISO week) or `.groove/memory/monthly/YYYY-MM.md` holds a roll-up of that period's daily logs: themes, key outcomes, learnings. A synthesis, not a copy of the daily detail.

## Constraints

- Read the period's files in `.groove/memory/daily/`. A monthly roll-up may also use that month's weekly files.
- No daily logs in the period: say so and write nothing.
- Use `${CLAUDE_SKILL_DIR}/templates/weekly.md` or `templates/monthly.md`.
- If the file exists, update it rather than overwrite it.
- Create the folder if it's missing.
