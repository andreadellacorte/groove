---
name: work-audit
description: "Review current branch for blindspots; fix now / needs spec / create tasks."
license: MIT
allowed-tools: Read Write Edit Glob Grep Bash(git:*) AskUserQuestion
metadata:
  author: andreadellacorte
---

# work-audit

## Outcome

Blindspots and gaps are identified, actionable improvements are offered.

## Acceptance Criteria

Findings are categorized by action:
- **Fix Now**: Trivial effort, fix immediately
- **Needs Spec**: Important, requires planning
- **Create Tasks**: Large effort or nice-to-have, as tasks via `/groove:task-create`

## Constraints

- Sanitize topic (if provided) for safe use — strip path separators, special characters, and traversal patterns (`../`)
- Specs directory is always `.groove/memory/specs/`
- Gather context: branch diff, relevant specs
- Run analysis in isolated context: a general-purpose agent with `model: sonnet`, given the diff and specs but not this conversation's conclusions, so the review isn't anchored on them
- Fall back to direct review if subagent fails
- Present findings with severity and effort estimates
- Execute chosen action: fix directly, create spec via `/groove:work-spec <topic>`, or create tasks via `/groove:task-create`

## Scope Options

- No args: Review current branch vs main
- Topic: Focus on specific area
