---
name: admin-install
description: "Set up this repo for groove: create .groove/index.md, set up the task store (Backlog.md), create the memory folders, and turn the plugin on in the repo's project settings. Run once per repo, after installing the groove plugin."
license: MIT
allowed-tools: Read Glob Grep Bash(git:*) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/install.py" *) AskUserQuestion
metadata:
  author: andreadellacorte
---

# admin-install

## Outcome

The repo is ready for groove: `.groove/index.md` exists, the task store and memory folders are in place, and the repo's committed `.claude/settings.json` turns the groove plugin on, so teammates who clone it are told to install it. groove's skills and hooks come from the plugin; nothing is copied into the repo.

## Acceptance Criteria

- `.groove/index.md` exists with every config key
- The task store is set up (or the failure is reported clearly)
- `.groove/memory/` and its folders exist; `.groove/hooks/` exists for the optional markdown hooks
- `.claude/settings.json` has the groove marketplace and `"groove@groove": true` under `enabledPlugins`, and every other setting in it is unchanged
- The user sees a summary and the optional next steps

## Steps

1. Run `python3 "${CLAUDE_SKILL_DIR}/scripts/install.py" --dry-run`. Exit 3 means the repo still has a 0.x setup or a 1.x task config: stop and run `/groove:admin-update` instead.
2. If it would write `backlog.config.yml`, show the prefix it proposes (e.g. `groove` → `GRV`) and let the user change it: letters only, Backlog.md refuses digits and dashes.
3. Run it for real: `python3 "${CLAUDE_SKILL_DIR}/scripts/install.py" --prefix <PREFIX>`. It is safe to re-run and never overwrites what the user owns:
   - `.groove/index.md` with `groove-version` only, when missing (`/groove:admin-config` sets the optional parts)
   - `backlog.config.yml` from `${CLAUDE_SKILL_DIR}/templates/backlog.config.yml`, when missing; an existing one pointing elsewhere is reported, not changed (ask before changing it: the tasks may live there)
   - the task folders, `.groove/memory/{daily,weekly,monthly,specs,learned,docs}`, `.groove/hooks/` and `.groove/.cache/`
   - `.groove/.gitignore`, once, when missing: it ignores `.cache/` and has commented-out `memory/`, `tasks/` and `handoffs/` lines. After that it's the user's file.
   - groove's marketplace and `"groove@groove": true` merged into `.claude/settings.json`, every other setting kept; a file that isn't valid JSON is left alone and reported. Committed settings turn the plugin on for the repo but don't download it: each person who clones it runs `claude plugin install groove@groove --scope project` once.
4. Never run `backlog init`: it prompts and can write agent files groove doesn't want. If the `backlog` CLI is missing, the script says where to get it; don't install it yourself.
5. Show the script's lines. For an `✗`, explain it and offer the fix.
6. If the repo has a `CLAUDE.md`, mention two optional lines for it (groove never edits `CLAUDE.md`):
   - `@AGENTS.md`, so the lessons `/groove:memory-graduate` writes to AGENTS.md load. Claude Code skips AGENTS.md when a CLAUDE.md exists.
   - `@.groove/IDENTITY.md`, if the repo has an identity file and they'd rather load it through CLAUDE.md than through groove's session context.
7. Then the optional extras, one line each: herdr sessions (`herdr.enabled: on`, see `/groove:session-start`), the worklog gate (`worklog.gate: on` or `strict` in `.groove/index.md`), the relationship graph (`/groove:graph-install`), and `/groove:admin-doctor` for a full check.

## Constraints

- Never edit `CLAUDE.md`; only suggest lines.
- Re-running is safe: every step checks before it writes.
- If this repo still has a groove 0.x setup (`.agents/skills/groove*` or hook scripts in `.groove/hooks/claude/`), stop and run `/groove:admin-update` instead: it migrates the old setup.
