---
name: admin-install
description: "Set up this repo for groove: create .groove/index.md, set up the task store (Backlog.md), create the memory folders, and turn the plugin on in the repo's project settings. Run once per repo, after installing the groove plugin."
license: MIT
allowed-tools: Read Write Edit Glob Grep Bash(git:*) Bash(backlog:*) Bash(mkdir:*) AskUserQuestion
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

1. If `.groove/index.md` does not exist, run `/groove:admin-config --defaults`.
2. **Task store** (Backlog.md). groove always tracks tasks.
   - If `.groove/index.md` still has a `tasks.storage` key, the repo is behind: stop and run `/groove:admin-update`.
   - If `backlog.config.yml` doesn't exist at the git root, write it from `${CLAUDE_SKILL_DIR}/templates/backlog.config.yml` without its comment lines. `[PROJECT_NAME]` is the repo name (from `git remote get-url origin`, else the folder name). `[PREFIX]` is letters only, uppercase: propose a short form of the repo name (`groove` → `GRV`) and let the user change it; Backlog.md refuses digits and dashes. Don't run `backlog init`: it prompts and can write agent files groove doesn't want.
   - If it exists with a `backlog_directory` other than `.groove/tasks`, report it and ask before changing it: the tasks may live there.
   - Create `.groove/tasks/tasks/` and `.groove/tasks/archive/tasks/`.
   - Check `backlog --version`. If it's missing, point to [MrLesk/Backlog.md](https://github.com/MrLesk/Backlog.md) (npm `backlog.md` or Homebrew) rather than running an install, and say skills read and write the task files directly until then. Hooks and skills see Claude Code's PATH, not a project shell's.
3. **Memory folders:** `mkdir -p .groove/memory/{daily,weekly,monthly,specs,learned,docs}`.
4. Create `.groove/hooks/` and `.groove/.cache/` if missing. `.groove/.cache/` holds hook scratch files.
   If `.groove/.gitignore` doesn't exist, write it once; if it exists, leave it exactly as it is. After this it's the user's file: groove never rewrites it.
   ```
   # groove commits everything below .groove/ except its scratch cache.
   # Uncomment a line to keep that part on this machine only.
   .cache/
   # memory/
   # tasks/
   # handoffs/
   ```
5. Project settings. Read `.claude/settings.json` (default `{}`), add the entries below if they are missing, and write it back without touching anything else. If the plugin was installed with `--scope project`, Claude Code has usually written them already.
   ```json
   {
     "extraKnownMarketplaces": {
       "groove": { "source": { "source": "github", "repo": "andreadellacorte/groove" }, "autoUpdate": true }
     },
     "enabledPlugins": { "groove@groove": true }
   }
   ```
   Committed settings turn the plugin on for the repo but don't download it: each person who clones the repo runs `claude plugin install groove@groove --scope project` once.
6. If the repo has a `CLAUDE.md`, mention two optional lines for it (groove never edits `CLAUDE.md`):
   - `@AGENTS.md`, so the lessons `/groove:memory-graduate` writes to AGENTS.md load. Claude Code skips AGENTS.md when a CLAUDE.md exists.
   - `@.groove/IDENTITY.md`, if the repo has an identity file and they'd rather load it through CLAUDE.md than through groove's session context.
7. Report:
   ```
   ✓ config: .groove/index.md
   ✓ task store (backlog.config.yml, prefix GRV, backlog 1.57.4)
   ✓ memory folders
   ✓ project settings: groove plugin on for this repo
   ```
   Then the optional extras, one line each: herdr sessions (`herdr.enabled: on`, see `/groove:session-start`), the worklog gate (`worklog.gate: on` or `strict` in `.groove/index.md`), the relationship graph (`/groove:graph-install`), and `/groove:admin-doctor` for a full check.

## Constraints

- Never edit `CLAUDE.md`; only suggest lines.
- Re-running is safe: every step checks before it writes.
- If this repo still has a groove 0.x setup (`.agents/skills/groove*` or hook scripts in `.groove/hooks/claude/`), stop and run `/groove:admin-update` instead: it migrates the old setup.
