---
name: admin-update
description: "Bring this repo's groove state up to the installed plugin version by running pending migrations. groove 3 moves repos on 2.x; a repo below 2.0 goes through the last 2.x release first. The plugin itself updates through Claude Code."
license: MIT
allowed-tools: Read Write Edit Glob Grep Bash(git:*) Bash(mkdir:*) Bash(rm:*) Bash(rmdir:*) Bash(python3:*) AskUserQuestion
metadata:
  author: andreadellacorte
---

# admin-update

## Outcome

`groove-version` in `.groove/index.md` matches the installed plugin's version, and every migration between the two has been applied to this repo's state.

The plugin's own files (skills, hooks) are updated by Claude Code, not by this skill: through marketplace auto-update, or `claude plugin update groove@groove` followed by `/reload-plugins`.

## Steps

1. Installed version: read `version` from `${CLAUDE_PLUGIN_ROOT}/.claude-plugin/plugin.json`.
2. If `.groove/index.md` does not exist: say so and suggest `/groove:admin-install`. Stop.
3. Repo version: read `groove-version:` from `.groove/index.md`. If it is missing or below `2.0.0`, stop and change nothing: say the repo is on groove <version> (0.x when it's missing), that groove 3 moves only repos on 2.x, and show the steps under "upgrading from before 2.0" in `${CLAUDE_PLUGIN_ROOT}/README.md` (open it with the Read tool).
4. Read `${CLAUDE_PLUGIN_ROOT}/migrations/index.md`. Pending migrations are the rows whose `To` is greater than the repo version and no greater than the installed version, in table order.
5. For each pending migration:
   a. Report "Applying <from> → <to>: <description>"
   b. Read `${CLAUDE_PLUGIN_ROOT}/migrations/<file>` and carry it out
   c. Set `groove-version:` in `.groove/index.md` to its `To` version
   d. Report "✓ <from> → <to> applied"
6. If `groove-version:` is still below the installed version once the pending migrations are done (or none were pending), set it to the installed version: the releases in between changed no repo state. Say so.
7. Report the result. If any migration changed `.claude/settings.json` or removed hooks, tell the user to restart Claude Code.

## Constraints

- Read files with the Read tool, not `cat` or `grep` in Bash: those commands aren't among this skill's tools, so each one asks for permission.
- Apply every pending migration in order; never skip one.
- Update `groove-version:` after each migration, not only at the end.
- If a migration fails or its steps say to stop, stop and report it and the version reached.
- Migrations are idempotent, so a re-run after a partial failure is safe.
- Migrations only change repo state: `.groove/`, groove's own entries in `.claude/settings.json`, and leftovers of older groove versions.
