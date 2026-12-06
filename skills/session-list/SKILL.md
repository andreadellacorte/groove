---
name: session-list
description: "Show groove tasks next to their herdr tabs and agent states, and flag the mismatches: task tabs with no open task, In Progress tasks that had a session but have no tab. Needs herdr.enabled: on."
license: MIT
allowed-tools: Read Glob Grep Bash(herdr:*) Bash(mktemp:*) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/session_list.py" *)
metadata:
  author: andreadellacorte
---

# session-list

## Outcome

One table joins tasks, herdr tabs and agent states, with problems flagged. Nothing is changed.

## Acceptance Criteria

- Every task tab is listed with its task, kind, agent state, space, whether a report exists, and where it runs (its worktree, or the repo)
- Tabs labelled with a task ID that has no open task are flagged
- In Progress tasks that had a session (a brief, a worktree or a recorded `session`) but have no tab are flagged, saying whether session-start can resume it
- The count is compared to `herdr.max_active`

## Steps

1. If `herdr.enabled` isn't `on`, say so and stop.
2. Save `herdr tab list`, `herdr workspace list` and `herdr agent list` (all JSON) to three temp files, then run `python3 "${CLAUDE_SKILL_DIR}/scripts/session_list.py" --tabs <tabs.json> --workspaces <ws.json> --agents <agents.json>`. It joins them with the task files. A task session is a tab labelled with a task ID, in any space, and its agent is the one in that tab. groove before 2.2 gave each task its own space, so a workspace labelled with a task ID counts too. If herdr's syntax differs from these commands, check `herdr --help` (never bare `herdr`) and adapt; the script only needs the JSON.
3. If the script exits 2 (it couldn't read herdr's JSON), build the table by hand from the same sources.
4. Show its output, which looks like:

   ```
   Sessions (2 of 3 open)
   GRV-0042  ship   working  Add the retry guard                Platform         /code/GRV-0042-retry-guard
   GRV-0051  scout  idle     Survey the queue options           Platform         report ✓  /code/notes
   ⚠ tab GRV-0007 has no open task
   ⚠ GRV-0048 is In Progress and had a session, but has no tab — /groove:session-start GRV-0048 to resume it, or park it
   ```

   The last column is the task's worktree, or its repo when it runs in the repo itself. Say what the list means and which command deals with it, without running it: an `idle` or `unread` agent with a report is ready for `/groove:session-park <id>`; an `asking` one needs an answer in its pane (`herdr agent focus <pane>`). The states are working, asking (herdr's blocked), unread (herdr's done: a turn finished that nobody has looked at) and idle; `done` is for tasks.
5. Over `herdr.max_active`: say so and suggest which to park (oldest idle first).

## Constraints

- Read only: never park, start, close or change anything, and don't offer to (no question with an action in it). To act on what the list shows, tell the user which command to run.
- Don't run bare `herdr`: it opens the TUI.
