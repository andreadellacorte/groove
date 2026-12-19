---
name: onboard
description: "Generate a GROOVE.md onboarding guide for contributors to a groove-enabled project. Explains the compound loop, commands, and conventions."
license: MIT
allowed-tools: Read Write Edit Glob AskUserQuestion
metadata:
  author: andreadellacorte
---

# onboard

Generate a `GROOVE.md` file at the project root — a concise onboarding guide for contributors joining a project that uses groove. Also optionally appends a groove section to `CONTRIBUTING.md` if it exists.

## Outcome

New contributors understand how groove works in this project: which commands to run, where logs live, and what the compound loop expects of them.

## Acceptance Criteria

- `GROOVE.md` exists at the project root with project-specific config values substituted
- If `CONTRIBUTING.md` exists, it contains a "## Using groove" section linking to `GROOVE.md`
- Content reflects actual configured values

## Steps

1. Read `.groove/index.md`; memory is always `.groove/memory/`, specs is always `.groove/memory/specs/`
2. Ask: "Any project-specific context to include? (e.g. which tasks to pick up, team conventions) — enter to skip"
3. Write `GROOVE.md` from the template below, substituting live config values
4. If `CONTRIBUTING.md` exists and does not already contain `<!-- groove:onboard -->`:
   - Append the following section:
     ```markdown
     <!-- groove:onboard -->
     ## Using groove
     This project uses [groove](https://github.com/andreadellacorte/groove) for AI-assisted engineering workflow. See [GROOVE.md](./GROOVE.md) for setup and commands.
     <!-- groove:onboard:end -->
     ```
5. Report: "GROOVE.md written" and whether CONTRIBUTING.md was updated

## GROOVE.md template

```markdown
# Groove Workflow

This project uses [groove](https://github.com/andreadellacorte/groove) — an AI-assisted engineering workflow companion.

## Quick start

```bash
claude plugin marketplace add andreadellacorte/groove
claude plugin install groove@groove --scope project
# restart Claude Code, then:
/groove:admin-install
```

groove adds its context at the start of every session, and again after `/clear` and compaction. Before a compaction, it saves the session's prompts word for word in `.groove/.cache/compacted/` and tells the summary to keep the tasks in flight and anything not yet recorded.

## Daily workflow

```
/groove:daily-start     — review yesterday, load tasks, set agenda
/groove:daily-end       — write memory, commit logs
```

## Compound loop (for any feature or fix)

```
/groove:work-brainstorm — clarify scope
/groove:work-plan       — research and plan
/groove:work-exec       — implement
/groove:work-review     — evaluate output
/groove:work-compound   — capture lessons
```

## Config

| Key | Value |
|---|---|
| Tasks | `.groove/tasks/`, changed with `scripts/task.py` |
| Memory path | `.groove/memory/` |
| Specs path | `.groove/memory/specs/` |

## Conventions

- Stage tasks are named `YYYY-MM-DD, <Stage>` — no numbers
- A task is marked Done only with a Final Summary of what changed
- Archive is always user-triggered — never automatic

## Where things live

- **Config**: `.groove/index.md`
- **Daily logs**: `.groove/memory/daily/`
- **Dreams** (patterns, ideas and lessons from the record): `.groove/memory/dreams/`
- **Specs**: `.groove/memory/specs/`
- **Hooks**: `.groove/hooks/` (start.md, end.md)

<custom-context>
</custom-context>
```

## Constraints

- Read `.groove/index.md` and substitute all placeholder values before writing
- If `GROOVE.md` already exists: ask "GROOVE.md exists — overwrite, update, or skip?" before touching it
- The `<custom-context>` block is replaced with user-provided context or removed if none
- Do not create `CONTRIBUTING.md` if it doesn't exist — only append to existing files
- `GROOVE.md` should be short enough to read in 2 minutes
