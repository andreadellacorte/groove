---
name: task-list
description: "Show the task board: what's in progress, what's ready next, what's blocked. With a period (today, week, or a date), also what got done in it, with each Done task's Final Summary. Use to see where work stands, or to feed a daily log."
license: MIT
allowed-tools: Read Glob Grep Bash(git:*) Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/task.py" *)
metadata:
  author: andreadellacorte
---

# task-list

`$ARGUMENTS`: nothing for the board; `today`, `week` or a date (`2026-12-01`) to add what was done since then.

## Outcome

A view of the tasks that fits a glance: In Progress first, then the next ready ones, then the blocked ones. With a period, the tasks Done in it follow, each with its Final Summary, so daily-end can write its log from them.

## Constraints

- Open tasks: `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/task.py" list --open --json`, every open task highest priority first. Each has `id`, `title`, `status`, `priority`, `type`, `labels`, `parent`, `dependencies` and `is_ready` (all dependencies Done). Blocked = `is_ready: false`; name what it waits on.
- Show every In Progress task, then the next few ready ones by priority (as many as fit a glance, usually 5–10), then the blocked ones; end with "and N more" for what you left out. The top of the queue matters more than a full list.
- Show `draft` tasks separately, after the rest. Leave out promises and mistakes (tasks labelled `promise` or `mistake`, and the Groove Memory milestone and epics that held them before groove 4.0): `task.py list --label promise --open` shows those.
- Milestones and epics: show progress as "X of Y done", counting children by `parent`.
- With a period: `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/task.py" list --done-since <first day> --json` (add `--archived` for archived ones); each has its `final_summary`. Mark scrapped ones (label `scrapped`). A Done task with no Final Summary is listed as missing one, not left out.
- Read-only: never change a task.
