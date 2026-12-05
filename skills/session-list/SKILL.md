---
name: session-list
description: "Show groove tasks next to their herdr workspaces and agent states, and flag the mismatches: workspaces with no task, In Progress tasks with no workspace. Needs herdr.enabled: on."
license: MIT
allowed-tools: Read Glob Grep Bash(git:*) Bash(herdr:*) Bash(backlog:*)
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
2. `herdr workspace list` and `herdr agent list` (both JSON). A task workspace is one whose label matches a task ID (the `task_prefix` in `backlog.config.yml`, a dash, then the ID); its agent is the one in that workspace.
3. Open tasks: `backlog task list --exclude-status Done --json`, plus `kind`, `repo` and `worktree` from each task file's frontmatter.
4. Print:

   ```
   Sessions (2 of 3 open)
   GRV-0042  ship   working  Add the retry guard        ../api-GRV-0042-retry-guard
   GRV-0051  scout  idle     Survey the queue options   report ✓
   ⚠ workspace GRV-0007 has no open task
   ⚠ GRV-0048 is In Progress with a worktree but no workspace — /groove:session-start GRV-0048 to resume, or park it
   ```

   An `idle`/`done` agent with a report is ready for `/groove:session-park`; a `blocked` one needs an answer in its pane.
5. Over `herdr.max_active`: say so and suggest which to park (oldest idle first).

## Constraints

- Read only.
- Don't run bare `herdr`: it opens the TUI.
