---
name: daily-start
description: "Start the workday: review yesterday, create today's daily memory, load tasks, prepare agenda. Use when beginning the day."
license: MIT
allowed-tools: Bash(git:*) Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/task.py" *) Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/decisions.py" *) Bash(python3 "${CLAUDE_PLUGIN_ROOT}/skills/dream/scripts/dream.py" *) Bash(python3 "${CLAUDE_PLUGIN_ROOT}/skills/groovehub/scripts/groovehub.py" *) Read Write Edit AskUserQuestion
metadata:
  author: andreadellacorte
---

# daily-start

## Outcome

The workday is prepared: recent days are reviewed, today's daily memory file is created, tasks are consolidated and presented, and the user knows what to work on.

## Acceptance Criteria

- Yesterday's daily memory file is reviewed (summary shown; warn if missing or no end section)
- Today's daily memory file is created with a start-of-day structure (if it does not already exist)
- Task list is loaded and presented (grouped by status)
- User has a clear picture of the day's agenda before starting work

## Constraints

- Memory path is always `.groove/memory/`
- Run `/groove:task-list` for the board
- **Delegate the reading:** run the recent-days review below in a general-purpose agent with `model: haiku` (via the Agent tool) and ask it for the per-day lines only; present them and the task list in the main conversation
- **Review recent days:** If `.groove/memory/daily/` is empty (no files exist), skip this step entirely and note "Fresh install — no prior logs." Otherwise, review the days since the last day that has a log, counting back from yesterday and at most a week (after a holiday, the week before is history, not a catch-up list). For each date that was a working day (or has a log or commits):
  - Check `.groove/memory/daily/YYYY-MM-DD.md`:
    - `✓ YYYY-MM-DD — start + end logged` if both start-of-day and end sections exist
    - `~ YYYY-MM-DD — start only, no end logged` if only start section present
    - `✗ YYYY-MM-DD — missing` if file does not exist
    - Show a one-line context from the file if present (e.g. first bullet from "Done today" or plan intent)
  - Show git activity: run `git log --oneline --after="YYYY-MM-DD 00:00" --before="YYYY-MM-DD 23:59:59"` — display commit count and first few titles; skip silently if not in a git repo or no commits
  - Do NOT block start if files are missing or incomplete — just report
- **Create new day memory:** Create today's file at `.groove/memory/daily/YYYY-MM-DD.md` using the template at `${CLAUDE_SKILL_DIR}/templates/daily-start.md`. If the file already exists, skip (idempotent). Create `.groove/memory/daily/` if missing.
- Promises and mistakes (tasks labelled `promise` and `mistake`): `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/task.py" list --label promise --open` and `--label mistake --open`. Open ones: one line each, `→ N open promise(s)`, `⚠ N open mistake(s) — fix at the next /groove:work-compound`. None: skip silently.
- Dreams (only when `.groove/memory/dreams/` exists): `python3 "${CLAUDE_PLUGIN_ROOT}/skills/dream/scripts/dream.py" list --open`. When the latest dream is newer than the last log, show its open entries, a line each with ID and next step (`→ 2026-12-19#1 [pattern] … · adopt?`), and say the user can answer in plain words ("adopt the first", "drop it").
- groovehub (only when `groovehub:` is in `.groove/index.md`): `python3 "${CLAUDE_PLUGIN_ROOT}/skills/groovehub/scripts/groovehub.py" status`. Drafts waiting or replies to our posts: one line, and `/groove:groovehub drafts` to approve them.
- Decisions (only when `.groove/memory/decisions.md` exists): run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/decisions.py" due` and `decisions.py since <the last day with a log>`:
  - deviations due for review: `⚠ N deviation(s) due for review — /groove:decision due`
  - decisions recorded since the last workday: list them by ID and title (`→ D-0007 Keep the loop always on`)
- **herdr sessions** (only when `herdr.enabled: on` in `.groove/index.md`): run `/groove:session-list` and show its table. For each task tab, ask once whether to resume it (leave it), park it (`/groove:session-park <id>`) or kill it (close the tab without parking; the task goes back to To Do with a note that it has no report). Warn if the count is over `herdr.max_active`. If herdr isn't running, say so in one line and move on.
- Do NOT modify tasks during start, except through a park or kill the user chose above
- Present task list in a scannable format before the user begins
- After all standard steps: check if `.groove/hooks/start.md` exists
  - If it exists: read the `## Actions` section and execute each item in order; report completion per item
  - If it does not exist: skip silently
