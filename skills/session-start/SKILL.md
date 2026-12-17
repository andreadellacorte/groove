---
name: session-start
description: "Start or resume a herdr session for a groove task: a tab labelled with the task ID in the current herdr space, running a worker agent in the repo itself (or in a git worktree when the task asks for one), with the brief delivered. Use $ARGUMENTS as a task ID, or `new`, optionally followed by the space to open the tab in. Needs herdr.enabled: on."
license: MIT
allowed-tools: Read Write Edit Glob Grep Bash(git:*) Bash(herdr:*) Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/task.py" *) Bash(python3 "${CLAUDE_PLUGIN_ROOT}/lib/groove.py" coordinator *) Bash(mkdir:*) AskUserQuestion
metadata:
  author: andreadellacorte
---

# session-start

Use $ARGUMENTS as the task ID, or `new` to create the task first. Anything after it names the herdr space for the tab (a space's label); without it, the tab goes in the lead's current space.

## Outcome

The task has a herdr tab labelled with its ID, in the lead's current space or the one named, running a worker agent with the brief delivered. No herdr space is created. The worker runs in the repo itself, unless the task asks for a worktree. The task is In Progress and records its `kind`, `repo`, `worktree` (a path, or empty) and `session` (the worker's Claude session, so a later run can resume it).

This repo is the hub: the session that runs this skill is the lead. The brief and the report pass through this repo's `.groove/handoffs/`. A worker in the hub's own checkout is an ordinary groove session there: it gets groove's context and logs in the daily log like any other thread. A worker anywhere else (a worktree, a code repo, another groove repo) is a worker: its record belongs in the hub, and it reports to the hub's coordinator.

**Worktrees are opt-in, per task.** A task gets one only when its `worktree` is `true` (or already a path). The coordinator sets that: the grooveherdr, or the lead running this skill. It doesn't ask the user, and it says why in one line. For now the guidance is that a worktree is for parallel code changes in a code repo that need isolating, such as a branch of their own or a PR. Notes repos and single-threaded work stay in the checkout. `kind` doesn't decide it.

## Acceptance Criteria

- An existing tab for the task is focused rather than duplicated (also a task's own space, from groove before 2.2)
- At most `herdr.max_active` task tabs are open after this runs
- Without a worktree, the worker runs in `<repo>` itself and the task's `worktree` is empty
- With `worktree: true`, the worker runs in a worktree at `<repo>/../<task-id>-<slug>` on branch `<task-id>-<slug>`, and the task's `worktree` holds that path
- The tab is in an existing space, and no space is created
- The worker received the brief and has a report path to write to
- The task is In Progress with `kind`, `repo` and `worktree` set before the worker starts, and `session` once it has
- A task with a `session` from an earlier run is resumed in that session, in the folder it ran in, when the user agrees

## Steps

1. **Check.** Read `.groove/index.md`. If `herdr.enabled` isn't `on`: say this skill is part of the optional herdr component, how to turn it on (`/groove:admin-config`, and the herdr section of the README), and stop. If `backlog.config.yml` is missing, run `/groove:admin-install` first. If `HERDR_ENV` isn't set, the lead isn't inside herdr: warn, continue only if `herdr tab list` works, and ask which space the tab goes in.
2. **Resolve the task.** With `new` or no argument, create it with `/groove:task-create` (status To Do). Read it (`python3 "${CLAUDE_PLUGIN_ROOT}/scripts/task.py" show <id>`). If `kind` is missing, ask: `ship` (delivers code) or `scout` (produces a report). If the description lacks a Goal or Constraints, or there are no acceptance criteria, ask for them and add them: the task is the brief (`${CLAUDE_PLUGIN_ROOT}/skills/task-create/templates/brief.md`). Ask which repo the work happens in if `repo` isn't set (default: this repo). If `worktree` isn't set, decide as the coordinator (see Worktrees above): set `worktree: true` only when the work needs isolating, and say why.
3. **Existing session?** `herdr tab list` (JSON, every space). If a tab's label matches the task ID (case-insensitive), focus it (`herdr tab focus <tab_id>`), report it, and stop. Do the same for a space labelled with the task ID in `herdr workspace list`: groove before 2.2 gave each task its own space (`herdr workspace focus`). Otherwise, if the task has a `session` (the worker's Claude session id, recorded by an earlier session-start or session-park) and the folder it ran in still exists (its `worktree` path, else its `repo`), offer to resume it. If that worker already wrote its report (step 6's report path exists), there's nothing to resume: say so and suggest `/groove:session-park <task-id>` instead. On yes, steps 5–8 run in that same folder, because `claude --resume` finds a session by its folder. Step 8 then starts the worker with `-- --resume <session>`, and sends `Continue the task in <absolute brief path>.` instead of the brief prompt. herdr itself keeps no record of past Claude sessions: `herdr session` is about herdr's own servers, and only live panes report a Claude session.
4. **WIP limit.** Count the tabs labelled with a task ID, plus any task spaces from before 2.2. If that count is already `herdr.max_active` (default 3), list them with their tasks and agent states (as `/groove:session-list` does) and ask which to park. Run `/groove:session-park <id>` on it before continuing, or stop if the user declines.
5. **Where it runs.** In `<repo>` itself, unless the task's `worktree` is `true` or a path:
   - a path: reuse it if it exists, otherwise treat it as `true`;
   - `true`: slug is the title in lowercase, words joined by `-`, at most ~40 characters. Path `<repo>/../<task-id>-<slug>`, branch `<task-id>-<slug>`. If the path exists, reuse it; otherwise `git -C <repo> worktree add -b <branch> <path>` from the repo's default branch.
6. **Brief.** Render the task into `.groove/handoffs/<task-id>.brief.md` following the brief template, with absolute paths. Keep the Worktree line only when there is one. Fill the Coordinator line from `python3 "${CLAUDE_PLUGIN_ROOT}/lib/groove.py" coordinator <this repo>` (the hub's `roles:` coordinator, else the grooveherdr). If the task names decisions (`decisions: [D-0003, …]`), put each in the brief's Context word for word, as `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/decisions.py" show <id>` prints it: the worker must read the user's own words, never a summary of them. Paste the report template (`${CLAUDE_PLUGIN_ROOT}/skills/task-create/templates/report.md`) into its "When you are done" section. The report path is `.groove/handoffs/<task-id>.md`, or the next free `<task-id>-N.md` if earlier sessions reported.
7. **Record**, before the worker starts, so it finds its task In Progress and its Work log entry already there.
   - Run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/task.py" update <id> --status "In Progress" --set kind=<kind> --set repo=<repo> --set worktree=<path>`. `worktree` is the worktree's absolute path, or empty (`--set worktree=`) when the task runs in the repo itself.
   - In today's daily log, add the task's Work log entry: a `### <task-id> — <title>` heading with a first line saying the session started (the tab and its space, the worktree and branch or the repo, the brief). It is the task's one entry. The worker, `/groove:session-park` and later steps update it rather than adding another heading.
8. **Tab and worker.** The space is the lead's own (`$HERDR_WORKSPACE_ID`), or the one named in $ARGUMENTS: match its label in `herdr workspace list`, case-insensitive, and ask if none or several match. Never create a space. Create the tab with `herdr tab create --workspace <space id> --cwd <worktree or repo> --label <task-id> --no-focus`; unless the worker runs in this repo itself (a worktree, or another repo, with or without `.groove/`), add `--env GROOVE_WORKER=<task-id> --env GROOVE_HUB=<this repo's absolute path>`, so groove's hooks stand down in the worker: it gets a short worker note naming its brief and its coordinator instead of groove's context, and no worklog gate. Run `herdr tab create --help` first, since the installed binary is the authority on its flags. Read the tab's pane ID from the JSON (`.result.root_pane.pane_id`). Start the worker there: `herdr agent start <name> --kind claude --pane <pane-id>`, where `<name>` is the task ID in lowercase (agent names are `[a-z][a-z0-9_-]{0,31}`); add `-- --resume <session>` when resuming (step 3). Ask which kind if the user prefers another agent. Then deliver the brief: `herdr agent prompt <name> "Read <absolute brief path> and do the task it describes."`. Then record the worker's Claude session: `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/task.py" update <task-id> --set session=<id>`, from `herdr agent get <name>` (`.result.agent.agent_session.value`). If herdr hasn't reported it yet, look again a few seconds later. Don't wait for the worker. Switch to the tab (`herdr tab focus`) only if the user wants to. If the tab or the worker can't be started, close the tab, set the task back to To Do with a note, say so in its Work log entry, and tell the user why.
9. **Report** the tab and its space, where the worker runs (the worktree and branch, or the repo), the agent name, and that `/groove:session-park <task-id>` closes it once the worker reports.

## Constraints

- Never create a herdr space for a task: the tab goes in an existing space.
- Never create a second tab for a task that has one.
- Never close or reuse a tab, pane or worktree groove didn't create for a task.
- Without a worktree, the worker shares the checkout with other sessions: the brief tells it to stay on the current branch.
- The worker gets the brief file, not a pasted chat summary: the file is the record.
- herdr-dispatch (`npx skills add arronKler/herdr-skills --skill herdr-dispatch`) places workers next to the lead without groove's task labels, so groove doesn't use it to open task sessions. It suits fan-out inside one task: a lead running in the task's tab can use it to hand parts to more workers.
- Don't run bare `herdr`: it opens the TUI.
