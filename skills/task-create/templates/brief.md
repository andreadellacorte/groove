# Brief template

A brief is what a worker needs to do a task without asking. The task itself is the brief: its description holds the first sections below, and its acceptance criteria are the task's own. `/groove:session-start` renders the task into `.groove/handoffs/<task-id>.brief.md` with this layout, so a worker in another repo needs neither groove nor its task tool.

```markdown
# Brief: <task-id> — <title>

Kind: <ship | scout>
Repo: <absolute path of the repo>
Worktree: <absolute path of the worktree> (branch <task-id>-<slug>)   ← only when the task has a worktree
Coordinator: the session `<name>`: message it by Claude Code session messaging (SendMessage to that name). Ask it, not another session, when you're stuck or done.

## Goal
What "done" means, in one or two sentences.

## Constraints
What not to touch, how to work, limits on scope, tests to run.

## Acceptance criteria
- [ ] #1 …
- [ ] #2 …

## Context
Links, specs, earlier reports (`.groove/handoffs/…`), anything the worker should read first.
The decisions this task carries out (its `decisions:`), each quoted word for word from `.groove/memory/decisions.md`:
the user's words, not a summary.

## When you are done
- ship, in a worktree: commit on the branch; open a PR only if the Constraints say so, otherwise leave the branch for a local merge.
- ship, in the repo itself: other sessions share this checkout. Stay on the current branch: don't check out, create or switch branches, and don't stash or reset. Push only if the Constraints say so. If they ask for a PR or a branch of its own, don't make one here: stop, and say in your report that the task needs `worktree: true`.
- scout: change no files outside the report.
- Any commit in a checkout other sessions share (the repo itself, or the hub's `.groove/`): commit only the files you changed (`git add <path>`, never `git add -A`).
- If the repo uses groove, log your work under the task's existing `### <task-id> — <title>` Work log entry in today's daily log; don't add another heading.
- Write your report to <absolute path>/.groove/handoffs/<task-id>.md, once, using the report template below. Don't edit it afterwards. Reply in the chat with only the report's path.

<report template from report.md>
```

- **ship** delivers code: commits, a PR, or a branch for a local merge.
- **scout** produces a report (research, an investigation, a review) and changes nothing but the report.

Either runs in the repo itself unless the task asks for a worktree (`worktree: true`). The coordinator sets that for parallel code changes that need isolating, such as a branch of their own or a PR.
