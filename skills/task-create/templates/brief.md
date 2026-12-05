# Brief template

A brief is what a worker needs to do a task without asking. The task itself is the brief: its description holds the first sections below, and its Acceptance Criteria are Backlog.md's. `/groove:session-start` renders the task into `.groove/handoffs/<task-id>.brief.md` with this layout, so a worker in another repo needs neither groove nor Backlog.md.

```markdown
# Brief: <task-id> — <title>

Kind: <ship | scout>
Repo: <absolute path of the repo>
Worktree: <absolute path of the worktree> (branch <task-id>-<slug>)   ← ship only

## Goal
What "done" means, in one or two sentences.

## Constraints
What not to touch, how to work, limits on scope, tests to run.

## Acceptance criteria
- [ ] #1 …
- [ ] #2 …

## Context
Links, specs, earlier reports (`.groove/handoffs/…`), anything the worker should read first.

## When you are done
- ship: commit on the branch; open a PR only if the Constraints say so, otherwise leave the branch for a local merge.
- scout: change no files outside the report.
- Write your report to <absolute path>/.groove/handoffs/<task-id>.md, once, using the report template below. Don't edit it afterwards. Reply in the chat with only the report's path.

<report template from report.md>
```

- **ship** delivers code: a PR or a branch for a local merge. It always runs in its own worktree.
- **scout** produces a report (research, an investigation, a review). It runs in the repo itself and changes nothing but the report.
