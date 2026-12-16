---
name: roles
description: "Who does what in each groovespace: which session is its coordinator (the one that leads it), which run all the time (loops) and which have standing jobs (desks). Show them, or record one. The watch, the board and the brief read them. Use for 'who's the coordinator of notes?', 'make the notes tab the coordinator of notes', 'the outreach tab runs all the time', 'week-prep is a desk', 'it's not a loop any more'."
license: MIT
allowed-tools: Bash(python3:*) SendMessage ListAgents
metadata:
  author: andreadellacorte
---

# roles

Arguments given: $ARGUMENTS

They're empty (show), or what the user wants recorded, in their words.

## Outcome

Each groovespace's roles kept in its own `.groove/index.md` (`roles:`), so they travel with the repo:
- **coordinator:** the one session that leads the groovespace;
- **loops:** sessions meant to run all the time;
- **desks:** sessions with standing jobs, usually woken by timed prompts.

Workers need no role: `/groove:session-start` names them after their task. A session is named by its agent name or tab label, or `<space>/<tab label>` when two spaces share a label.

## Steps

1. **Show.** Run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/roles.py" show`. Say it in a few lines, and mention any `⚠`:
   - a name no live session has: renamed or closed?
   - a loop that isn't kept going: offer `/grooveherdr:watch config --keep-alive`.
2. **Record what the user asked**, one call each:
   - `roles.py set <groovespace> coordinator <session>`;
   - `roles.py add <groovespace> loop|desk <session>`;
   - `roles.py remove <groovespace> <session>`.
   
   A session has one role at a time. Setting a new one moves it.
3. **Never guess a role.** Record only what the user said. `roles.py suggest` proposes roles for groovespaces that have none (the grooveherdr chat or a `coordinator` tab as coordinator, keep-alive targets as loops): show its commands and wait for a yes. Suggest one in a line ("the notes tab looks like this groovespace's lead: make it the coordinator?") and wait for a yes.
4. **Tell the session.** Send it its new role by session messaging (SendMessage to its `ListAgents` name), in one or two lines: what it is now, and that it's recorded in that groovespace's `.groove/index.md`. A coordinator also hears that it answers the grooveherdr and opens workers with `/groove:session-start`.
5. **Report** what was written and whether it was committed. "Not committed" says why: no git identity, or uncommitted changes in that file already.

## Constraints

- Only `.groove/index.md`'s `roles:` block changes, committed alone in the groovespace's commit convention. Never touch other keys.
- Name a coordinator after its groovespace or its job, never `coordinator`: every groovespace would then have one, and relay and session messaging would find several.
