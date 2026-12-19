# groove's task adapter: Backlog.md

Skills, rules and docs change tasks only through `scripts/task.py` (`list`, `show`, `create`, `update`, `done`, `scrap`, `archive`; `--help` has the flags). This note is for the proxy and for reading a task file by hand: it's the one place, with `task.py`, that knows the tool. groove depends on this file format, not on the `backlog` CLI: `task.py` uses the CLI when it's on PATH and edits these files when it isn't.

- Config: `backlog.config.yml` at the git root (`backlog_directory: ".groove/tasks"`, `task_prefix`, statuses, priorities, types).
- Open tasks: `.groove/tasks/tasks/<id lowercase> - <Title-slug>.md`. Archived: `.groove/tasks/archive/tasks/`.
- A new ID is the prefix, a dash and the next number after the highest numeric ID, zero-padded to `zero_padded_ids` (e.g. `GRV-0043`). A subtask made with `backlog task create -p GRV-0042` gets `GRV-0042.01`; a hand-written child can keep its own ID and set `parent_task_id`.

```markdown
---
id: GRV-0042
title: 'Add the retry guard'
status: In Progress            # To Do | In Progress | Done
assignee: []
created_date: '2026-12-05T10:00:00Z'
updated_date: '2026-12-05T11:00:00Z'
labels: []                     # groove uses scrapped, draft, needs-you, promise, mistake
dependencies: []               # task IDs this one waits on
parent_task_id: GRV-0040       # optional
type: feature                  # task | bug | feature | epic | milestone
priority: normal               # critical | high | normal | low | deferred
kind: ship                     # groove: ship (delivers code) | scout (produces a report); optional
repo: ../api                   # groove: where the work happens; optional
worktree: /code/GRV-0042-retry-guard   # groove: true asks /groove:session-start for one, which then records its absolute path; empty: the repo itself; optional
link: https://github.com/org/api/issues/12    # groove: external issue, never synced; optional
session: 3f9c2a1e-…            # groove: the worker's Claude session id, for a resume; session-start and session-park set it; optional
decisions: [D-0003]            # groove: the user's decisions this task carries out (.groove/memory/decisions.md); its brief quotes them; optional
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
## Goal
...
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 the guard rejects a retry after 3 attempts
<!-- AC:END -->

## Implementation Notes

<!-- SECTION:NOTES:BEGIN -->
- 2026-12-05: progress note
<!-- SECTION:NOTES:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
What changed and why.
<!-- SECTION:FINAL_SUMMARY:END -->
```

Backlog.md keeps keys it doesn't know (`kind`, `repo`, `worktree`, `link`, `session`, `decisions`) when it edits a task. Leave out empty sections. Quote titles with single quotes, doubling any `'` inside.

Scrapped work is `Done` with the label `scrapped` and a Final Summary that gives the reasons.

A promise (something deferred: "we'll come back to that") is a task labelled `promise`, `To Do`, priority `deferred`. A mistake (a workflow error to fix at its root) is a bug labelled `mistake`, its root cause in the description and the fix in its Final Summary. Before groove 4.0 they lived under the Groove Memory milestone's Promises and Mistakes epics; the 4.0 migration labels those.

## Changing a task

With the CLI, `backlog task edit <id> … --plain`:

- status: `-s "To Do" | "In Progress" | "Done"`
- progress: `--append-notes "YYYY-MM-DD: <note>"`, one dated line per note; never overwrite earlier notes
- acceptance criteria: `--check-ac <n>`, `--ac "<new criterion>"`
- finishing: `--final-summary "<what changed and why>" -s Done`
- scrapping: `--final-summary "Scrapped: <reasons>" --add-label scrapped -s Done`
- labels and dependencies: `--add-label`, `--remove-label`, `--dep <ids>`

Never mark a task Done without a Final Summary, and not before the user confirms. Backlog.md has no flags for groove's fields (`kind`, `repo`, `worktree`, `link`, `session`, `decisions`): edit them in the file. Without the CLI, edit the file and set `updated_date`.

## Archiving

Only when the user asks, never as part of the day's close. Archive Done tasks one by one with `backlog task archive <id>` (`backlog cleanup` needs an interactive terminal), or move the file to `.groove/tasks/archive/tasks/`.
