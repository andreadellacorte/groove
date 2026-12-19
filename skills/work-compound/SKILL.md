---
name: work-compound
description: "Document lessons, update rules/templates/docs. Use to capture learnings after review."
license: MIT
allowed-tools: Read Write Edit Glob Grep Bash(git:*) Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/task.py" *) AskUserQuestion
metadata:
  author: andreadellacorte
---

# work-compound

## Scope

**"This conversation" means the full chat thread** (all messages in the same chat where the user invoked compound). Lessons and compound actions come from work done or decided anywhere in that thread.

**In scope:**
- Work done earlier in the same chat: other skill runs (e.g. /ppp-weekly-report, /groove:work-plan), file or bean edits, decisions, review or planning discussion.
- Any bean or work item the user or the thread refers to as part of the workflow (e.g. the epic or task this compound stage belongs to). Use those to ground lessons and actions.

**Not in scope unless the user asks:** Daily memory, weekly summaries, or other docs (e.g. "compound on the whole day").

**If no other work is visible** in the context when compound runs (e.g. the turn only shows the compound request): **ask** which session or work to compound on (e.g. "I only see the compound request. Which session should I compound on — e.g. the PPP run above, or something else?") instead of concluding "no work discussed."

## Outcome

Lessons, root causes, and fixes are documented. Relevant project files are updated (rules, templates, docs, task bodies). A checklist of compound actions with done/pending status is produced.

## Acceptance Criteria

- Lessons are documented with root cause analysis (not just what went wrong, but why)
- Relevant project files are updated: rules files, templates, docs, task bodies
- Checklist is produced with each action marked done or pending
- If user frustration patterns were detected, they are specifically captured
- "No new lessons" is an explicit acceptable outcome — capture it rather than skipping

## Constraints

- Memory path is always `.groove/memory/`
- **Pending capture**: if `.groove/.cache/pending-capture.md` exists (staged by the `session-capture` Stop hook), read it first and use its commits/working-changes as ground-truth source material for the lessons and the git context — so a forgotten or compacted session is not lost. After the compound stage is recorded, delete `.groove/.cache/pending-capture.md`.
- **Mistakes** are tasks labelled `mistake`. Before the checklist, list the open ones: `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/task.py" list --label mistake --open`. For each, and for any mistake in this thread the user wants on record (create it with `task.py create "<what went wrong>" --type bug --label mistake --desc "Root cause: <why>"`, once they agree): fix the root cause in the file it lives in, then `task.py done <id> --summary "<the fix, and where>"` once the user confirms. Add "mistakes: N fixed at the root" to the checklist. None: skip silently.
- Output goes into existing project files — do not create new files unless necessary
- Always run even if it seems like "nothing to capture" — capture that explicitly
- Compound actions checklist must include why each action matters, not just what it is
- If user showed repeated fixes, confusion, or rework: capture the pattern and its trigger
- Create stage task via `/groove:task-create` with a descriptive title so multiple compounds per day are distinct: `YYYY-MM-DD, Compound — <brief topic>` (topic from the work just closed, e.g. release, feature, or session summary). Do not number stages in task titles.
- A lesson about the workflow itself (agent behaviour, tools, process), not this codebase: put it in today's Work log entry as a `Lesson:` line, in a sentence. `/groove:dream` reads the logs and finds the lessons that recur; it proposes adopting them into AGENTS.md and posting the ones worth sharing to groovehub. Don't ask the user for a topic or a rating.
- Scan the conversation for deferred items: "we'll come back to", "do this later", "next time", "TODO", "skip for now", "won't fix today". If any are found, list them and ask "Capture any of these as promises? (numbers, or enter to skip)". For each one confirmed: `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/task.py" create "<text>" --label promise --status "To Do" --priority deferred`. None: skip silently.
