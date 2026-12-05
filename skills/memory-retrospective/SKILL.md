---
name: memory-retrospective
description: "Is the workflow compounding? Numbers first (lessons captured vs graduated, daily-log coverage and streak, roll-up freshness, ratings, tasks and commits), then the patterns behind them: recurring mistakes, top learnings, session lessons. Use for weekly or monthly reflection, or for a quick dashboard."
license: MIT
allowed-tools: Read Glob Grep Bash(git:*) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/stats.py" *)
context: fork
agent: general-purpose
model: sonnet
background: false
metadata:
  author: andreadellacorte
---

# memory-retrospective

`$ARGUMENTS`: `week` (default), `month` or `all`. Add `--stats` for the numbers alone.

## Outcome

A retrospective for the period, in the conversation: the dashboard from `stats.py`, then what's behind it (recurring mistakes, top learnings, session lessons) and one sentence on the trend. No files are written.

## Steps

1. **Numbers.** Run `python3 "${CLAUDE_SKILL_DIR}/scripts/stats.py" <period>` and show its output as it is. It covers the compound funnel, adherence (daily logs over the last 5 business days, streak, roll-ups, ratings with a sparkline) and velocity (tasks, commits). Exit 1 means there's no `.groove/`: say so and stop. With `--stats`, stop here.

2. **Mistakes.** In the task files (`.groove/tasks/tasks/*.md` and `.groove/tasks/archive/tasks/*.md`, format in `${CLAUDE_PLUGIN_ROOT}/skills/task-create/format.md`), the incidents are the tasks whose `parent_task_id` is the epic titled `Mistakes`. Resolved = `Done` with `updated_date` in the period; the Final Summary says what was fixed. Group them by root cause and name the patterns that recur. None: "No incidents recorded yet".

3. **Learnings.** From `.groove/memory/learned/*.md` (not `signals.md`), the `## YYYY-MM-DD` entries in the period, grouped by topic (the file name), with the most recent bullet of each.

4. **Session lessons.** The `## Lessons` bullets of the reports in `.groove/handoffs/*.md` dated in the period (written by herdr sessions, see `/groove:session-park`); group them with the learnings. Skip quietly without the folder.

5. **Print:**

   ```
   <stats.py output>

   ### Mistakes
   <N> resolved | <N> open
   - <root cause pattern> (<N>)

   ### Learnings
   <N> entries across <M> topics
   - <topic> (<N>): <most recent bullet>

   ### Trend
   <one sentence, e.g. "Steady week: logs every day, one incident fixed at the root, 3 patterns captured, none graduated yet.">
   ```

## Constraints

- Read-only.
- A missing source is a one-line note, not an error. Skip malformed rows and entries without a valid date.
