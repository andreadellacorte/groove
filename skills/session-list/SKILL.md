---
name: session-list
description: "Show groove tasks next to their herdr workspaces and agent states, and flag the mismatches: workspaces with no task, In Progress tasks with no workspace. Needs herdr.enabled: on."
license: MIT
allowed-tools: Read Glob Grep Bash(herdr:*) Bash(mktemp:*) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/session_list.py" *)
metadata:
  author: andreadellacorte
---

# session-list

## Outcome

One table joins tasks, herdr workspaces and agent states, with problems flagged. Nothing is changed.

## Acceptance Criteria

- Every task workspace is listed with its task, kind, agent state and whether a report exists
- Workspaces labelled like a task ID with no matching open task are flagged
- In Progress tasks with a `worktree` but no workspace are flagged
- The count is compared to `herdr.max_active`

## Steps

1. If `herdr.enabled` isn't `on`, say so and stop.
2. Save `herdr workspace list` and `herdr agent list` (both JSON) to two temp files, then run `python3 "${CLAUDE_SKILL_DIR}/scripts/session_list.py" --workspaces <ws.json> --agents <agents.json>`. It joins them with the task files: a task workspace is one whose label is a task ID, and its agent is the one in that workspace. If herdr's syntax differs from these commands, check `herdr --help` (never bare `herdr`) and adapt; the script only needs the JSON.
3. If the script exits 2 (it couldn't read herdr's JSON), build the table by hand from the same sources.
4. Show its output, which looks like:

   ```
   Sessions (2 of 3 open)
   GRV-0042  ship   working  Add the retry guard        ../api-GRV-0042-retry-guard
   GRV-0051  scout  idle     Survey the queue options   report ✓
   ⚠ workspace GRV-0007 has no open task
   ⚠ GRV-0048 is In Progress with a worktree but no workspace — /groove:session-start GRV-0048 to resume, or park it
   ```

   Say what the list means and which command deals with it, without running it: an `idle`/`done` agent with a report is ready for `/groove:session-park <id>`; a `blocked` one needs an answer in its pane (`herdr agent focus <pane>`).
5. Over `herdr.max_active`: say so and suggest which to park (oldest idle first).

## Constraints

- Read only: never park, start, close or change anything, and don't offer to (no question with an action in it). To act on what the list shows, tell the user which command to run.
- Don't run bare `herdr`: it opens the TUI.
