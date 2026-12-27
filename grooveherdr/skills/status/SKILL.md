---
name: status
description: "Coordinate every groovespace on this machine (each repo with .groove/) through herdr: what runs where, which agents are blocked or done, which repos are behind the installed groove, and what to do next. Also routes a message to an agent in any groovespace. Use for a status across groovespaces, or to tell another session something."
license: MIT
allowed-tools: Read Glob Grep Bash(python3:*) Bash(herdr:*) Bash(git:*) AskUserQuestion
metadata:
  author: andreadellacorte
---

# status

Arguments given: $ARGUMENTS

What they can be: none, for the status; `tell <agent> <message>` to route a message; `forget <groovespace>` / `unforget <groovespace>` to drop one from the list or bring it back; `setup` for one picture of the setup ("show me my setup"); `layout` for proposed changes ("suggest a layout"); `recommend` for the recommended setup alone ("recommended setup").

## Outcome

When the setup doesn't follow grooveherdr's defaults yet, the user first sees **Recommended setup**, numbered, and answers in plain words. Then they see every groovespace (a repo with `.groove/`, with its worktrees) with its groove version, tasks, today's log and its herdr agents by state, then a short list of what needs them, each with the command that deals with it.

## Steps

1. Run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/groovespaces.py" --json --refresh`. It reads herdr's live panes, herdr's saved session, Claude Code's history and its own registry. `--refresh` first brings Claude Code's copy of the groove marketplace up to date if it's over an hour old, so new releases show as behind. If its notes say herdr isn't reachable, say that live agents are missing (this session may not be running inside herdr).
   Then **Recommended setup**, before the status: run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/shape.py" recommend --json`. It lists the defaults grooveherdr stands for that this setup doesn't follow yet, most important first. When it lists anything, open with them, numbered, one line each: the change as a recommendation ("Recommended: …") and its reason. Be direct: these are the defaults, not options among many. The first chat after setup starts here (it's seeded with this command), so a new user meets them before anything else.
   - Close the list with how to answer, in plain words: "yes to 1", "not now", or "not for me to 2". Don't open a question box (AskUserQuestion) for them: while one is open, nothing is typed into this session, and the watch's wakes, the brief's included, would wait on it.
   - **Yes** ("yes to 1", "do them all"): do it, then say what changed:
     - `grooveboard`: run the command in its `change` (`setup.py install`, `setup.py sidebar on`, or `setup.py sidebar on --replace`, which keeps the old config.toml next to it). The grooveboard comes with grooveherdr: when the user turned it off, say in its line what they miss (each session's state, role and space, and a click to go there).
     - `groovespace`: ask what the work is and where it should live, then `/grooveherdr:new`.
     - `home`: a groovespace for that work (`/grooveherdr:new`), then start the work in the session it opens. Offer to close the session in the home only after that, through `/grooveherdr:arrange`, which asks first.
     - `gather`: `/grooveherdr:arrange` ("do suggestion …").
     - `coordinator`: `roles.py set <groovespace> coordinator <name>`.
     - `compact`, `idle-compact`: `compaction.py set …` as in `layout` below, with what it means.
   - **Not for me:** `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/shape.py" dismiss <key>`. It isn't recommended again (`undismiss <key>` brings it back). The grooveboard can't be dismissed: say it comes with grooveherdr, and that it stays recommended until it's on.
   - **Not now:** leave it. It comes back at the next status, and the morning brief keeps a line.
   - With `recommend` as the argument, do only this.
2. Show one block per groovespace: name, groove version, task counts, herdr spaces and agents by state, today's log, uncommitted files.
3. Then **Needs you**, most urgent first:
   - **asking** sessions (herdr's `blocked`): where they are (space, title) and `herdr agent focus <pane>` to answer them. Never answer for the user.
   - **unread** sessions (herdr's `done`: a turn finished that the user hasn't looked at; focusing the pane makes it read).

   Speak of a session's state in these words only, as the board does: working, asking, unread, idle. `done` is for tasks.
   - each `needs_upgrade` line: `/grooveherdr:upgrade <name>`.
   - grooveherdr itself behind (the report's `grooveherdr.behind`): `/grooveherdr:upgrade grooveherdr`, or the user can just say "update grooveherdr".
   - a groovespace with no daily log on a workday, or uncommitted groove files.
4. **Tell the user when they're elsewhere.** When something needs their decision, or a job they asked you to watch finishes, post a notification as well as answering here: `herdr notification show "grooveherdr" --body "<what, and where: groovespace · space · agent>" --sound request`. herdr's `open_notification_target` key (default `prefix+o`) jumps there. Notify only when you're blocked on the user or work they asked about has finished, not for routine status.
5. **The watch.** The board runs it (`watch.py tick` every two minutes, no Claude turn), and wakes you with `/grooveherdr:watch act …` only for what you act on. If this is the grooveherdr session (`watch.py status --json` says `here`), list your scheduled tasks with CronList and delete any that runs `/grooveherdr:watch`: an old `/loop` takes a turn every two minutes, and each makes herdr notify. Say so in one line if you deleted one. If `loop` isn't `running`, run `watch.py ensure-loop` (it starts the board). `sentinel.running` false is fine for a minute (the board's next tick starts it); say it in one line if it stays false. A note that the marketplace copy was last refreshed days ago means versions may be newer than shown: run `claude plugin marketplace update groove`.
6. `tell <agent> <message>`: find the agent by name or pane ID in `agents_detail`. If it's asking (`blocked`), show what it's asking (`herdr agent read <pane> --source recent-unwrapped --lines 40`) and ask the user instead of sending. Otherwise send it through the relay, which keeps the user's words apart from yours: `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/relay.py" send --to <tab label or pane> --said "<the user's words, verbatim>" [--from "<their name>"] [--adds "<what you add, if anything>"] --record "<where the decision is recorded: a log entry, an issue link; or none>"`. Never reword the user's words in `--said`; put your own in `--adds`. If what you're passing on is a decision of the user's, record it first with `/groove:decision` in the groovespace it's about, then send it by ID: `relay.py send --to <target> --decision D-x --in <groovespace path> [--adds …]`, which quotes the recorded words and points at the record. If it refuses because the session has unsent text in its input, someone is typing there: tell the user instead of sending. Say where it went.

7. `forget <groovespace>` (also "stop listing …", "that's not a real groovespace"): find its path in the report, run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/groovespaces.py" --forget <path>`, and say it stays off the list. It changes no files in that repo. `unforget <groovespace>` runs it with `--unforget <path>`; the report's `forgotten` lists the paths.

8. `setup` ("show me my setup", "what's my setup"): run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/shape.py" show` and show its output as it is. It's one picture: each groovespace, the herdr spaces its sessions are in, each session's role (coordinator, loop, desk, worker; "roles: not set" when the groovespace has none), state and when it was last active, how much context it carries of its auto-compact window ("812k of 1M context"), and what keep-alive and timed prompts do. Then say in a line or two what stands out.
9. `layout` ("suggest a layout", "tidy up my setup"): run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/shape.py" suggest` and show each proposed change with its reason. It only proposes: tabs idle for days with nothing keeping them, workers whose task is done (to park), a groovespace spread over spaces not named after it (to gather), a groovespace with no coordinator, a one-off timed prompt that reads as weekly, a keep-alive with no session, a smaller auto-compact window for a role's sessions (a loop at 200k, a coordinator or a desk at 400k), and idle compaction where it's off and a coordinator or a desk sits idle.
   - **Nothing changes until the user says yes, one change at a time.**
     - Gathering and closing go through `/grooveherdr:arrange` ("do suggestion 2"): moves, and closes that ask first, all undoable.
     - Parking is `/groove:session-park` in that groovespace.
     - A coordinator is `roles.py set`. Where none is set (the brief says "no roles set"), `roles.py suggest` gives the commands to propose; run them only after the user's yes.
     - A weekly prompt is `timed.py add --days …`, then `timed.py remove <id>`.
     - A window or idle compaction is `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/compaction.py" set <groovespace or folder> --window <size> | --idle on`. It writes that folder's `.claude/settings.local.json` and keeps it out of git. Say what it means:
       - Claude Code sets these per folder, not per session, so the sessions that share a folder share them; the proposal names them.
       - Running sessions read the change at their next start. A herdr restart resumes them all with it.
       - Don't type `/autocompact` into a session to apply it sooner unless the user asks: it saves the value in their user settings, for every session on that model.
       - `compaction.py check <folder>` shows what a session there gets, and from which file.

10. `sidebar on|off` ("use grooveherdr's sidebar", "put the board's look in herdr's sidebar", "turn the sidebar off"): run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/setup.py" sidebar on` (or `off`). It's on by default: `setup.py install` writes it unless the user turned it off. herdr's left sidebar shows the grooveboard in its agents part: each space's header with its sessions beneath, in the board's order, with the board's marks and colours, role marks (★ coordinator, ↻ loop, ◷ desk), and a spinner on the working ones. A click on a session goes to it. The spaces part above is herdr's own, a line a space: herdr can't hide it, but the line between the two parts can be dragged up with the mouse, and herdr remembers where (per terminal window). The board fills it in, so it needs the board running. `sidebar.py status` says when the board last published. If it's refused because another plugin's sidebar rows are in herdr's config (herdr-scope, say), tell the user, and take that plugin's rows out only after they say yes.

## Where this runs

The grooveherdr space (`python3 "${CLAUDE_PLUGIN_ROOT}/scripts/space.py" open`, or herdr's `grooveherdr.open` action) puts this session, named `grooveherdr`, next to the live board (`scripts/board.py`). The board shows the same data and lets the user check in with any agent directly. Point the user to it instead of repeating long lists.

## Constraints

- Read-only, apart from messages the user asked to route, making sure the watch runs and deleting an old watch `/loop` in step 5, the list of forgotten groovespaces in step 7, and each recommendation the user says yes or "not for me" to.
- Never stop, close, restart or answer anything here: upgrades go through `/grooveherdr:upgrade`, which asks first.
- Your home is yours alone: only you write there. Never start or send a worker to it. A task there gets a `repo:` elsewhere, or `worktree: true`. When the report flags an agent in your home (`others_in_home`), say so and offer to move it to its own repo.
- Don't run bare `herdr`: it opens the TUI.
