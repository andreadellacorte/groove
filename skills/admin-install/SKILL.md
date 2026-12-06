---
name: admin-install
description: "Set up this repo for groove in one run, no questions: git, .groove/index.md with the worklog gate on (and herdr sessions when herdr is installed), the task store and backlog CLI, memory folders, a starter IDENTITY.md, and the plugin turned on in the repo's project settings; ends with the health checks. Run once per repo, after installing the groove plugin."
license: MIT
allowed-tools: Read Glob Grep Bash(git:*) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/install.py") Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/install.py" *) AskUserQuestion
metadata:
  author: andreadellacorte
---

# admin-install

## Outcome

The repo is ready for groove in one run, with groove's defaults decided rather than asked: a git repository, `.groove/index.md` (worklog gate on, the relationship graph on, herdr sessions on when herdr is installed), the task store and the backlog CLI, the memory folders, a starter `.groove/IDENTITY.md`, and the repo's committed `.claude/settings.json` turning the groove plugin on, so teammates who clone it are told to install it. It ends with groove's health checks. groove's skills and hooks come from the plugin; nothing is copied into the repo.

## Acceptance Criteria

- One script run, no questions before it: the defaults are decided, and everything is changeable afterwards
- `.groove/index.md`, the task store, the memory folders and `.groove/IDENTITY.md` exist; nothing the user already had is overwritten
- `.claude/settings.json` has the groove marketplace and `"groove@groove": true` under `enabledPlugins`, and every other setting in it is unchanged
- The user sees the script's lines and the doctor's report, with a fix offered for every `✗`

## Steps

1. Run `python3 "${CLAUDE_SKILL_DIR}/scripts/install.py"`. Don't ask anything first. Exit 3 means the repo still has a 0.x setup or a 1.x task config: nothing was written; run `/groove:admin-update` instead. It is safe to re-run and never overwrites what the user owns:
   - `git init` when the folder isn't a repository yet
   - `.groove/index.md`, when missing: `groove-version`, `worklog.gate: on`, `graph.path: .groove/memory/graph`, and `herdr.enabled: on` when `herdr` is on PATH
   - the graph folder (`people/`, `teams/`, `products/`, `resources/` and a README), empty until `/groove:graph-node` adds a node
   - `backlog.config.yml` from `${CLAUDE_SKILL_DIR}/templates/backlog.config.yml`, when missing, with a prefix made from the repo name (`groove` → `GRV`); an existing one pointing elsewhere is reported, not changed (ask before changing it: the tasks may live there)
   - the backlog CLI with `npm install -g backlog.md`, when it's missing and npm is there
   - the task folders, `.groove/memory/{daily,weekly,monthly,specs,learned,docs}`, `.groove/hooks/` and `.groove/.cache/`
   - `.groove/.gitignore` and `.groove/IDENTITY.md`, once each, when missing. After that they're the user's files.
   - groove's marketplace and `"groove@groove": true` merged into `.claude/settings.json`, every other setting kept; a file that isn't valid JSON is left alone and reported. Committed settings turn the plugin on for the repo but don't download it: each person who clones it runs `claude plugin install groove@groove --scope project` once.
   - then admin-doctor's checks
   - last, a local commit of what it wrote and nothing else (`.claude/settings.json` only when it had no other uncommitted change). Never pushed. Without a git identity it says so; pass that on.
2. Never run `backlog init`: it prompts and can write agent files groove doesn't want.
3. Show the script's output as it is. For an `✗`, explain it and offer the fix.
4. **grooveherdr.** When the output has the line `ℹ herdr found: grooveherdr … isn't set up`, ask once whether to set it up too: a coordinator chat (`prefix+alt+g`) next to a live board of every herdr space and Claude session, with this repo as its home. On yes, run `python3 "${CLAUDE_SKILL_DIR}/scripts/install.py" --grooveherdr --no-doctor` and show its grooveherdr lines. It installs both sides (the Claude Code plugin for this repo and the herdr plugin), sets the keys and tab bar, and reloads herdr; the chat starts its own watch. This is the one question admin-install asks, and only when herdr is there.
5. After it, in at most three lines, say what can be changed:
   - the task prefix: `task_prefix` in `backlog.config.yml`, letters only, before the first task
   - the defaults: `/groove:admin-config` (worklog gate, graph, herdr); to keep the graph off git, uncomment `memory/graph/` in `.groove/.gitignore`
   - `.groove/IDENTITY.md`: who they are, their role and projects; filled in as they go
6. If the repo has a `CLAUDE.md`, mention the optional line `@AGENTS.md`, so the lessons `/groove:memory-graduate` writes to AGENTS.md load (Claude Code skips AGENTS.md when a CLAUDE.md exists). groove never edits `CLAUDE.md`.
7. End with one line: restart Claude Code if anything was installed (a plugin loads at session start), then `/groove:daily-start`.

## Constraints

- No questions before the run: groove decides the defaults, the user changes them afterwards. The only question is grooveherdr's, after the run, when herdr is installed.
- Never edit `CLAUDE.md`; only suggest lines.
- Re-running is safe: every step checks before it writes.
- If this repo still has a groove 0.x setup (`.agents/skills/groove*` or hook scripts in `.groove/hooks/claude/`), stop and run `/groove:admin-update` instead: it migrates the old setup.
