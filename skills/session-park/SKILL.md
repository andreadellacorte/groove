---
name: session-park
description: "Park a herdr task session: read the worker's report, check it against the task's acceptance criteria, log it, set the task's status and close the task's tab. Refuses to park without a report. Use $ARGUMENTS as the task ID. Needs herdr.enabled: on."
license: MIT
allowed-tools: Read Write Edit Glob Grep Bash(git:*) Bash(herdr:*) Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/task.py" *) AskUserQuestion
metadata:
  author: andreadellacorte
---

# session-park

Use $ARGUMENTS as the task ID.

## Outcome

The worker's report is checked against the task's acceptance criteria and linked from today's daily log. The task is Done if every criterion is met, otherwise back to To Do with the report linked. The task's herdr tab is closed. If the task had a worktree, it stays until its branch is merged.

## Acceptance Criteria

- No task is parked without a report: a missing report stops the skill
- Each acceptance criterion is marked met only with evidence in the report
- Today's daily log has a Work log entry pointing at the report
- The report's Lessons are offered to `/groove:work-compound`
- The task's status matches the criteria, and its tab is closed

## Steps

1. **Check.** `herdr.enabled` must be `on` (else explain and stop, as `/groove:session-start` does). Read the task (`python3 "${CLAUDE_PLUGIN_ROOT}/scripts/task.py" show <id>`, which includes `kind`, `repo`, `worktree`). An empty `worktree` means the worker ran in the repo itself.
2. **Find the worker.** `herdr tab list` and `herdr agent list`: the tab labelled with the task ID, in any space, and its agent (named after the task ID in lowercase). A session started by groove before 2.2 is a space of its own instead: the workspace labelled with the task ID in `herdr workspace list`. Note the agent's state (`working`, `blocked`, `idle`, `done`).
3. **Find the report.** The newest of `.groove/handoffs/<task-id>.md`, `<task-id>-2.md`, … written since the session started (the `.brief.md` is not a report). If herdr-dispatch was used inside the task, also check its `collect` deliverable.
   - **No report: refuse to park.** Say so. If the agent is `working`, tell the user to wait. If it's `idle`/`done`, offer to ask it once: `herdr agent prompt <name> "Write your report to <absolute path> now, using the template in your brief. Reply with only the path."` If it's `blocked`, show what it's asking. Stop either way.
4. **Check the report** has the template's sections (Outcome, What changed, Evidence, Open questions, Decisions + reasons, Lessons; template in `${CLAUDE_PLUGIN_ROOT}/skills/task-create/templates/report.md`). Missing sections: ask the worker for a new report rather than editing this one; a report is never edited.
5. **Acceptance criteria.** For each criterion, read the report's Evidence and decide met or not met. For a `ship` task, also check the work landed:
   - with a worktree: the branch has the commits (`git -C <repo> log <branch>`), or the PR exists;
   - in the repo itself: the commits the report lists exist (`git -C <repo> log -1 <sha>`), or the PR exists.

   Don't change the task yet.
6. **Ask the user** with AskUserQuestion (a dialog, so herdr shows this session as waiting), every time this skill runs: a repeated `/groove:session-park` is not agreement. Show the verdict per criterion and the report's Open questions. Options: **Done** (every criterion met, or the user waives one), **Back to To Do**, **Not now**. On **Not now**, stop: nothing about the task, the log or the tab changes.
7. **Status**, as answered. Mark the met criteria (`python3 "${CLAUDE_PLUGIN_ROOT}/scripts/task.py" update <id> --check-ac N`). Done: `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/task.py" done <id> --summary "<Outcome and What changed, with the report's path>"`. Back to To Do: `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/task.py" update <id> --status "To Do" --note "parked, report <path>; open: <criteria not met>"`.
8. **Daily log**, after the status is set. Update the task's Work log entry in `.groove/memory/daily/YYYY-MM-DD.md`, the `### <task-id> — <title>` heading session-start wrote (add it if today's log doesn't have it yet): that it was parked and its new status, the Outcome in one line, the report's path, the branch, commits or PR, and the Open questions. One entry per task, so don't add a second heading.
9. **Lessons.** If the report has Lessons, show them and offer `/groove:work-compound` to capture them. `/groove:memory-retrospective` also reads them from `.groove/handoffs/`.
10. **Close the tab**, after the status is set, and only the one groove created for this task (labelled with its ID). First record the worker's current Claude session in the task's frontmatter: `session: <id>`, from `herdr agent get <name>` (`.result.agent.agent_session.value`). It changes when the worker runs `/clear`, and it's what `/groove:session-start` resumes if the task goes back to To Do. `herdr tab close <tab id>` ends its agent with it (herdr has no command to stop an agent on its own). For a session from before 2.2, close its space instead: `herdr workspace close <workspace id>`. To save the worker's Claude session for a later resume, first send it `/exit` (`herdr agent prompt <name> "/exit"`) and wait until `herdr agent list` no longer lists it. Never `--group` just to get past an error. If the task had a worktree, keep it and its branch; once merged, `git -C <repo> worktree remove <path>`.
11. **Report** the verdict, the new status and what is left (open questions, an unmerged branch).

## Constraints

- Never park without a report, and never write the report for the worker.
- Never edit a report.
- Never mark Done with an unmet criterion unless the user says so; say which criterion was waived in the Final Summary.
- Never close a tab or space groove didn't create for this task.
- Change nothing (criteria, status, log, tab) before the user answers step 6.
