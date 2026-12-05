---
name: session-park
description: "Park a herdr task session: read the worker's report, check it against the task's acceptance criteria, log it, set the task's status and close the workspace. Refuses to park without a report. Use $ARGUMENTS as the task ID. Needs herdr.enabled: on."
license: MIT
allowed-tools: Read Write Edit Glob Grep Bash(git:*) Bash(herdr:*) Bash(backlog:*) AskUserQuestion
metadata:
  author: andreadellacorte
---

# session-park

Use $ARGUMENTS as the task ID.

## Outcome

The worker's report is checked against the task's acceptance criteria and linked from today's daily log. The task is Done if every criterion is met, otherwise back to To Do with the report linked. The herdr workspace is closed. The worktree stays until its branch is merged.

## Acceptance Criteria

- No task is parked without a report: a missing report stops the skill
- Each acceptance criterion is marked met only with evidence in the report
- Today's daily log has a Work log entry pointing at the report
- The report's Lessons are offered to `/groove:work-compound`
- The task's status matches the criteria, and its workspace is closed

## Steps

1. **Check.** `herdr.enabled` must be `on` (else explain and stop, as `/groove:session-start` does). Read the task (`backlog task view <id> --plain`, plus its frontmatter for `kind`, `repo`, `worktree`).
2. **Find the worker.** `herdr workspace list` and `herdr agent list`: the workspace labelled with the task ID and its agent (named after the task ID in lowercase). Note its state (`working`, `blocked`, `idle`, `done`).
3. **Find the report.** The newest of `.groove/handoffs/<task-id>.md`, `<task-id>-2.md`, … written since the session started (the `.brief.md` is not a report). If herdr-dispatch was used inside the task, also check its `collect` deliverable.
   - **No report: refuse to park.** Say so. If the agent is `working`, tell the user to wait. If it's `idle`/`done`, offer to ask it once: `herdr agent prompt <name> "Write your report to <absolute path> now, using the template in your brief. Reply with only the path."` If it's `blocked`, show what it's asking. Stop either way.
4. **Check the report** has the template's sections (Outcome, What changed, Evidence, Open questions, Decisions + reasons, Lessons; template in `${CLAUDE_PLUGIN_ROOT}/skills/task-create/templates/report.md`). Missing sections: ask the worker for a new report rather than editing this one; a report is never edited.
5. **Acceptance criteria.** For each criterion, read the report's Evidence. Mark it met (`backlog task edit <id> --check-ac N`) only when the evidence shows it; for a `ship` task, also check the branch has the commits or the PR exists (`git -C <repo> log <branch>`). Show the user the verdict per criterion and let them overrule it.
6. **Daily log.** Update the task's Work log entry in `.groove/memory/daily/YYYY-MM-DD.md`, the `### <task-id> — <title>` heading session-start wrote (add it if today's log doesn't have it yet): that it was parked, the Outcome in one line, the report's path, the branch or PR, and the Open questions. One entry per task, so don't add a second heading.
7. **Lessons.** If the report has Lessons, show them and offer `/groove:work-compound` to capture them. `/groove:memory-retrospective` also reads them from `.groove/handoffs/`.
8. **Status.** Every criterion met and the user agrees: `backlog task edit <id> --final-summary "<Outcome and What changed, with the report's path>" -s Done`. Otherwise: `backlog task edit <id> -s "To Do" --append-notes "YYYY-MM-DD: parked, report <path>; open: <criteria not met>"`.
9. **Close the workspace** groove created for this task (the one labelled with its ID): stop the agent if it's still there, then close the workspace (see `herdr workspace` for the close command; never `--group` just to get past an error). Keep the worktree and branch; once merged, `git -C <repo> worktree remove <path>`.
10. **Report** the verdict, the new status and what is left (open questions, the unmerged branch).

## Constraints

- Never park without a report, and never write the report for the worker.
- Never edit a report.
- Never mark Done with an unmet criterion unless the user says so; say which criterion was waived in the Final Summary.
- Never close a workspace groove didn't create for this task.
