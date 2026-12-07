---
name: daily-end
description: "End the workday: write the daily log (and the weekly or monthly roll-up when due), review tasks, run the end hook. Use when wrapping up the day, or to write or update today's log."
license: MIT
allowed-tools: Bash(git:*) Bash(find:*) Bash(rm:*) Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/task.py" *) Read Write Edit Glob Grep AskUserQuestion
metadata:
  author: andreadellacorte
---

# daily-end

## Outcome

The workday is wrapped up: git changes are analysed, memory files are written in order, tasks are analysed, and the end hook is executed if present.

## Acceptance Criteria

- Daily memory file written at `.groove/memory/daily/YYYY-MM-DD.md`
- Weekly memory file written if today is the last weekday of the week
- Monthly memory file written if today is the last weekday of the month
- Tasks are analysed and summary is included in daily memory

## Constraints

- Memory path is always `.groove/memory/`
- Run `/groove:task-list today` for the board and what got done today
- Memory, in this order:
  1. The daily log (below)
  2. `/groove:memory-rollup week` on the last weekday of the week, or when asked
  3. `/groove:memory-rollup month` on the last weekday of the month, or when asked
- **Daily log** at `.groove/memory/daily/YYYY-MM-DD.md`. It may exist from daily start: append the closeout sections from `${CLAUDE_SKILL_DIR}/templates/daily.md` after what's there, never overwrite.
  - The `## Work log` entries written during the day are the main source for "Done today": summarise them, and use the day's Done tasks and `git log --since=midnight` / `git diff --stat` to catch what they missed. Never rewrite or delete Work log entries.
  - If `.groove/.cache/pending-capture.md` exists (staged by the session-capture hook), use it as the draft for "Done today" and "Git", and delete it once the log is written.
  - A Done task with no Final Summary: ask for one before writing its bullet. A vague entry ("worked on stuff"): ask before writing it.
  - Fill Learnings and Open / Next; they are what the next daily start reads.
- Last weekday detection: use local calendar date; handle gracefully if run on weekend
- **herdr sessions** (only when `herdr.enabled: on`): before the memory steps, list the task tabs still open (`/groove:session-list`) and offer to park each one with `/groove:session-park <id>`. Tabs left open are named in the daily memory as still running.
- Do NOT modify tasks during end, except through a park the user chose above
- **Spec health check**: after all memory steps and before the end hook, check the specs directory at `.groove/memory/specs/`:
  - Glob all `*.md` files in the specs directory (including subdirectories)
  - For each spec file, check if it has been modified in the last 30 days: run `find .groove/memory/specs/ -name "*.md" -mtime +30` — any files returned are stale candidates
  - If stale specs found: report as a brief advisory (do not block):
    ```
    ⚠ Stale spec(s) — not modified in 30+ days:
      - <filename> (last modified: <date>)
      ...
    Consider archiving, updating, or deleting specs that are no longer active.
    ```
  - If no stale specs or specs directory is empty: skip silently
- After the spec health check, prompt for a session rating (optional):
  - Ask: "Rate today's session (1–5) — how well did the compound loop serve you? (press enter to skip)"
  - If the user provides a rating (1–5): append a line to `.groove/memory/learned/signals.md` in format:
    ```
    | YYYY-MM-DD | <rating>/5 | <one-sentence note if user adds one, otherwise blank> |
    ```
    If `signals.md` does not exist, create it first:
    ```markdown
    # Session Signals

    | Date | Rating | Note |
    |---|---|---|
    ```
  - If the user presses enter or provides no rating: skip silently
- After the session rating, prompt for workflow insights (optional):
  - Ask: "Any workflow insights from today to capture in learned memory? Name a topic (e.g. `patterns`, `tools`) or press enter to skip."
  - If the user provides a topic and content: append to `.groove/memory/learned/<topic>.md` under a `## YYYY-MM-DD` heading; create the file with a `# <Topic>` heading if it does not exist; create the dated heading if not already present
  - If the user presses enter or provides no content: skip silently — do not nag
- If today is Friday (last working day of week) or the last weekday of the month: after the workflow insights prompt, print a one-line suggestion (do not block or prompt further):
  ```
  💡 End of week — consider running /groove:memory-retrospective week for a trend summary.
  ```
  (Substitute `month` and "End of month" on the last weekday of the month.)
- After all standard steps: check if `.groove/hooks/end.md` exists
  - If it exists: read the `## Actions` section and execute each item in order; report completion per item
  - If it does not exist: skip silently
