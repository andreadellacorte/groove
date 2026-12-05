---
name: task-install
description: "Set up the Backlog.md task store: check the backlog CLI and write backlog.config.yml."
license: MIT
allowed-tools: Read Write Edit Glob Grep Bash(git:*) Bash(backlog:*) Bash(mkdir:*) AskUserQuestion
metadata:
  author: andreadellacorte
---

# task-install

## Outcome

The Backlog.md task store is ready: `backlog.config.yml` at the git root points Backlog.md at `.groove/tasks/`, the folders exist, and the `backlog` CLI is on PATH (or the user knows how to install it). No-op if `tasks.storage: none`.

## Acceptance Criteria

- `backlog.config.yml` exists at the git root with `backlog_directory: ".groove/tasks"` and groove's statuses, priorities and types
- `.groove/tasks/tasks/` and `.groove/tasks/archive/tasks/` exist
- The user sees the `backlog --version` output, or the install link if it isn't installed
- No-op if `tasks.storage: none`

## Constraints

- Read `tasks.storage` from `.groove/index.md`. Valid values are `backlog` and `none`. If it is missing or invalid, ask with **`AskUserQuestion`** (`backlog` or `none`) and update `.groove/index.md` before continuing. If it holds any other value (a groove 1.x task store), stop: the repo is behind, run `/groove:admin-update`.
- If `tasks.storage: none`, print a friendly no-op message and exit.
- **Config:** if `backlog.config.yml` does not exist at the git root, write it from `${CLAUDE_PLUGIN_ROOT}/skills/task-install/templates/backlog.config.yml`, without its comment lines:
  - `[PROJECT_NAME]`: the repo name (last path component of `git remote get-url origin`, without `.git`; else the folder name)
  - `[PREFIX]`: letters only, uppercase. Propose a short form of the repo name (e.g. `groove` → `GRV`) and let the user change it. Backlog.md refuses digits and dashes in the prefix.
  - Don't run `backlog init`: it prompts, and it can write agent instruction files groove doesn't want. groove writes the config itself.
- If `backlog.config.yml` exists, check `backlog_directory` is `.groove/tasks`; if not, report it and ask before changing it (tasks may already live elsewhere).
- Create `.groove/tasks/tasks/` and `.groove/tasks/archive/tasks/` if missing.
- **CLI:** groove depends on Backlog.md's file format, not its CLI, but skills use `backlog` where it helps. Check with `backlog --version`. If it's missing, don't embed install commands: point to the official instructions at [MrLesk/Backlog.md](https://github.com/MrLesk/Backlog.md) (npm `backlog.md` or Homebrew) and say that skills fall back to reading and writing the task files directly until it's installed.
- Hooks and skills run with Claude Code's PATH, not a project shell's.
- Report the config path, the prefix, and the CLI version.
