# Report template

A worker writes its report once, at `.groove/handoffs/<task-id>.md` in the hub repo (the one that keeps `.groove/`), and never edits it. A later session on the same task writes `<task-id>-2.md`, `-3.md`, … `/groove:session-park` refuses to park a task without one.

Why: agents tend to explain their reasoning in the chat, which is lost when the pane closes. The report makes the write-back part of the work.

```markdown
# Report: <task-id> — <title>

Date: YYYY-MM-DD
Agent: <kind and model, if known>

## Outcome
Done / partly done / not done, in one or two sentences.

## What changed
Files, branches, commits, PRs. For a scout: what was looked at.

## Evidence
Per acceptance criterion: `#N met | not met — <how you know: test output, link, command>`.

## Open questions
What the lead or the user must decide. "None" if none.

## Decisions + reasons
Choices made on the way and why.

## Lessons
Surprises worth remembering: environment quirks, invariants, approaches that failed. "None" if none.
