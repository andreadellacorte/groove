---
name: watch
description: "One check of grooveherdr's watch: what changed since the last check across every groovespace and the agents it follows (turns finished even while herdr shows idle, sessions newly asking, groovespaces newly behind, pull requests newly ready or failing, the board down), told to the user only when it matters. Meant to run under `/loop 2m /grooveherdr:watch` in the grooveherdr session. `start` makes sure that loop runs (when asked to keep watch, and after a herdr restart); `config` sets what it follows."
license: MIT
allowed-tools: Bash(python3:*) Bash(herdr:*)
metadata:
  author: andreadellacorte
---

# watch

Use $ARGUMENTS: empty for one check; `start` to make sure the loop runs; `config <flags>` to change what it follows; `status` for the loop's state.

## Outcome

The user hears about what changed since the last check, once, and only what needs them or what they asked to follow. A check with nothing new costs one command and one line.

## Steps

0. **`start`** (from the user, from `/grooveherdr:status`, or sent by grooveherdr after a herdr restart): list your scheduled tasks with CronList.
   - **One runs `/grooveherdr:watch`:** the watch is on; say so in one line. More than one: delete the extras with CronDelete.
   - **None does:** start it with the loop skill and `2m /grooveherdr:watch` (the same as typing `/loop 2m /grooveherdr:watch`), and say so in one line.

   Then stop. The loop's first run does the first check.

   **Empty `$ARGUMENTS`, typed by hand:** run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/watch.py" status --json` first. If `here` is true, `enabled` is true and `loop` isn't `running`, do the CronList check above (start the loop only if no scheduled task runs `/grooveherdr:watch`), say so in one line, then carry on with the check. Nobody has to type `/loop`.
1. **Check.** Run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/watch.py" check --notify`. It compares herdr's agents, the groovespaces and any followed pull requests with the last check, saves the new snapshot, and posts a herdr notification for an agent newly blocked, a groovespace newly behind, a pull request newly ready or failing, or the board down. It never reports this session's own turns.
2. **Nothing new** (`no change`, or a `baseline` on the first run): reply with that one line and stop. No other commands.
3. **For each change, one line**, most urgent first:
   - `asking`: a session is blocked on a question or a permission. Say where it is, and `herdr agent focus <pane>` to answer it. Never answer for the user. The script has notified them.
   - Use the same words as the board for a session's state: working, asking, unread (finished a turn the user hasn't looked at), idle. `done` is for tasks only.
   - `finished` by a followed agent: read its last lines (`herdr agent read <pane> --source recent-unwrapped --lines 40`). If it ends with a report, a question, or something the user asked to hear about, say what in one or two lines and notify them: `herdr notification show "grooveherdr" --body "<what> · <where>" --sound request`. If it's routine, one line.
   - `finished` by another agent: one line, without reading its pane, unless it's work the user asked you to watch.
   - `behind`: `/grooveherdr:upgrade <groovespace>`. For `behind grooveherdr`, grooveherdr itself is out of date: `/grooveherdr:upgrade grooveherdr`. With auto-upgrade on, an `upgrade due` line follows; act on that instead.
   - `upgrade due: <target>` (auto-upgrade is on): run `/grooveherdr:upgrade <target> --auto` yourself, then report its outcome in one line. It asks nothing, notifies the user when something needs them, and never restarts herdr. The script prints each target at most once an hour, so a target that couldn't be upgraded now comes back later.
   - `pr-ready`, `pr-failing`, `pr-new`, `pr-closed`: the pull request and what it means. Merging is the user's call.
   - `board`: `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/space.py" board` starts it again; run it.
   - `gone`: one line.
4. **A ⚠ line about more than one loop:** list your scheduled tasks with CronList. Only if more than one runs `/grooveherdr:watch`, delete the extras with CronDelete and say so in one line. Otherwise the checks came close together for another reason, such as checks run by hand: say nothing about it.
5. **`config`**: pass the flags to `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/watch.py" config` and show the result. `--follow <folder>` watches agents outside any groovespace whose folder is under it; `--repo <owner/name>` watches that repository's pull requests (needs `gh`); `--off` stops `ensure-loop` and `/grooveherdr:status` from starting the loop; `--auto-upgrade on` lets you upgrade groovespaces and grooveherdr on your own ("upgrade on your own", "keep things up to date"), `off` turns that off. Folders and repositories stay in the user's own config folder.

## Constraints

- Read-only apart from notifications and `space.py board`: never answer, stop, merge, restart or close anything.
- Notify only on what the script reports as new, so a lasting state notifies once.
- Keep quiet checks quiet: one line, no extra commands.
- Don't run bare `herdr`: it opens the TUI.
