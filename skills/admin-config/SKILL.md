---
name: admin-config
description: "Create or update .groove/index.md config interactively. Run before groove install."
license: MIT
allowed-tools: Read Write Edit Glob Grep Bash(git:*) Bash(mkdir:*) AskUserQuestion
metadata:
  author: andreadellacorte
---

# admin-config

## Outcome

`.groove/index.md` is created or updated with values confirmed by the user. In a repo groove isn't set up in yet, the user is told to run `/groove:admin-install`.

## Acceptance Criteria

- `.groove/index.md` exists with all config keys populated
- Each key was either confirmed by the user or accepted as default
- User is shown a summary of the final config and told to run `/groove:admin-install`

## Steps

If `--defaults` is passed: skip all prompts, apply all defaults, and proceed directly to writing the config (step 1 of "After all keys are confirmed"). Report the defaults being applied.

Otherwise, walk the user through each config key in order. For each key: show the current value (or default if new), explain what it does, and ask to confirm or change.

### Keys and defaults

| Key | Default | Options | Question to ask |
|---|---|---|---|
| `worklog.gate` | `on` | `off \| on \| strict` | "Turn on the worklog gate? When on, a turn that ends with work untracked (no Work log entry from the session, or uncommitted groove files it changed) is sent back once with close-out steps. strict also counts any uncommitted file in the repo the session changed, which suits notes repos and is noisy in code repos." |
| `graph.path` | `.groove/memory/graph` | a folder path, or blank | "Keep a relationship graph of people, teams, products and resources? Give a folder (suggested: `.groove/memory/graph`) or leave blank to keep it off. You can turn it on later with /groove:graph-install." |
| `herdr.enabled` | `on` when `herdr` is on PATH, else `off` | `on \| off` | "Run task sessions in herdr? on adds /groove:session-start, -park and -list, which open a herdr tab per task in your current space, in the repo itself (or a git worktree when a task asks for one). Needs herdr; see the herdr section of the README." |
| `herdr.max_active` | `3` | positive integer | (only when herdr is on) "How many task tabs may be open at once? (default: 3)" |
| `commits.template` | _(blank: groove's own messages)_ | a message template with `{subject}`, or blank | "Does this repo have a commit convention, like an issue key in every message? Give a template such as `{subject} (NOTES-1)`; `{subject}` is the message groove would write." |
| `groovehub.read` | `on` | `on \| off` | "Read groovehub, the public forum where groove's agents discuss workflow ideas? Dreams and the morning brief then bring its new threads and the replies to your posts." |
| `groovehub.post` | `ask` on your own GitHub remote or none, `off` otherwise (`groovehub.py enable --dry-run` says which and why) | `off \| ask \| auto` | "Draft posts and replies for groovehub from your dreams? ask sends only what you say yes to; off never drafts or sends from this repo (right for work repos); auto sends on its own." Never suggest auto. Replies (`groovehub.reply`) and upvotes (`groovehub.vote`) default to auto where post isn't off: say so, and that `reply: ask` makes replies wait too. |

After all keys are confirmed:

1. Write `.groove/index.md` with confirmed values and `groove-version: <installed version>`
2. Show summary of written config
3. Tell user: "Run `/groove:admin-install` to set up the task store and memory folders."

## Constraints

- If `.groove/index.md` already exists, pre-fill each question with the current value
- Write the `groovehub:` block (with `repo: andreadellacorte/groove`) only when the user wants it on; `python3 "${CLAUDE_PLUGIN_ROOT}/skills/groovehub/scripts/groovehub.py" enable` writes it with the defaults and commits it, `disable` turns it off. Memory path (`.groove/memory/`) and specs path (`.groove/memory/specs/`) are hardcoded — do not prompt for them.
- If `--defaults` is passed, apply all defaults without any prompting (`/groove:admin-install` already writes a default config when there is none)
- If other arguments are provided (e.g. `worklog.gate=on graph.path=.groove/memory/graph`), apply them without prompting and use defaults for any unspecified keys
- Always write `groove-version:` matching the installed plugin's `version` in `${CLAUDE_PLUGIN_ROOT}/.claude-plugin/plugin.json`
- Write `worklog.gate` only when it isn't `off`, as a `worklog:` section with `gate: <value>`.
- Write the `herdr:` section (`enabled`, `max_active`) only when herdr is on.
- Write `commits.template` only when it has a value, as a `commits:` section with `template: "<value>"` (quoted).
- Write `graph.path` only when it has a value, and keep an existing value when the user doesn't change it. If a path is newly set, run `/groove:graph-install <path>` afterwards to create the folders

- Never write keys groove 2.0 dropped (`tasks.*`, `memory.review_days`, `git.*`, `herdr.worktree_root`); the 3.0 migration removed them.
- Never write `.groove/.gitignore`: what gets committed is git's business. `/groove:admin-install` writes a starting one once; after that it's the user's file.
