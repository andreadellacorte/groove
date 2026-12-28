---
name: upgrade
description: "Bring a groovespace (a repo with .groove/) to the newest installed groove: preflight, wait until its herdr agents are idle, ask the user, update the plugin for that repo, run /groove:admin-update in a fresh herdr pane, commit, then offer the herdr restart that moves its live sessions to the new version. Takes the groovespace's name or path; `verify` after a restart; `grooveherdr` to update grooveherdr itself, on both its Claude Code and herdr sides. `--auto` (from the watch, with auto-upgrade on) asks nothing and never restarts herdr."
license: MIT
allowed-tools: Read Glob Grep Bash(python3:*) Bash(herdr:*) Bash(git:*) Bash(claude plugin:*) AskUserQuestion
metadata:
  author: andreadellacorte
---

# upgrade

Arguments given: $ARGUMENTS

They name the groovespace (its name or path). `verify` (alone or with a name) checks the result after the herdr restart. `grooveherdr` updates grooveherdr itself (see the end); so does a plain request like "update grooveherdr". `--auto` runs it on the grooveherdr's own (see "Auto mode").

## Outcome

The groovespace runs the newest groove installed on this machine: its plugin is updated for that repo, its repo state is migrated by `/groove:admin-update` when a migration is due, the change is committed, and, once the user agrees, herdr has been restarted so its live sessions resume on the new version with groove's new context.
- **No migration due:** only the plugin and the `groove-version:` line change, and running sessions keep their groove until they restart or resume. So it doesn't wait for idle agents. `upgrade.py apply` does it in one step.
- **A migration due:** it changes repo state, so nothing happens while one of the groovespace's agents is working, and nothing changes until the user says yes.

## Steps

1. **Find it.** Run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/groovespaces.py" --json` and pick the groovespace by name or path. Note `groove_version`, `plugin_installed`, `plugin_available`, `plugin_available_path`, `agents` and `agents_detail`. If `needs_upgrade` is empty, say it's up to date and stop. Warn if `HERDR_ENV` isn't set: without herdr, this skill can update the repo but can't watch its agents or run step 6 in a pane.
2. **Preflight.**
   - Run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/upgrade.py" check <path> --json`: `clean`, `migrations` (the rows `/groove:admin-update` would run) and `target`.
   - The tree must be clean (`clean`). Otherwise list the files (`dirty`) and stop: an upgrade lands as one commit on a clean tree.
   - **No migration** (`migrations` is empty): skip the idle gate. Ask as in step 4, then run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/upgrade.py" apply <path>` in place of steps 5–7. It updates the plugin for the repo, moves `groove-version:` and commits that one file. Then offer the reload (below), and go on to step 8. Its exit codes: 0 done, 1 a step failed (show its line), 2 the tree isn't clean, 3 a migration is due after all (follow the steps below).
   - Check that the new version adds groove's context on resume: `<plugin_available_path>/hooks/hooks.json`'s SessionStart matcher contains `resume`. If it doesn't, sessions resumed by a herdr restart keep the old rules; say so in step 4, and plan `/clear` in those sessions instead of a restart.
3. **Idle gate** (only when a migration is due). Every agent in `agents_detail` must be `idle` or `done`. For any that is `working`, `blocked` or `unknown`, list it (space, title) and wait for it with `herdr agent wait <pane> --until idle --until done --timeout 600000`. A `blocked` agent needs the user: show where it is and stop. Never interrupt or answer an agent.
4. **Ask the user** with AskUserQuestion, so a lead running in herdr shows as blocked until they decide. Show:
   - the groovespace, the version change (repo state and plugin), the preflight `would:` lines;
   - how many sessions run there: they keep the old groove until they restart or resume.

   Options: upgrade now, or not now (stop).
5. **Update the plugin for that repo:** change into `<path>` with its own command, then run `claude plugin update groove@groove --scope project` (`--scope user` if that is where it's installed). Not `cd <path> && …`: Windows PowerShell 5.1 has no `&&`. Run groovespaces.py again: `plugin_installed` must now be the new version.
6. **Migrate the repo state** in a fresh pane, so the new plugin's skills run:
   - open the pane next to this one, in the groovespace: `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/upgrade.py" pane <path>`, and note the `pane` ID it prints. It checks the pane really is in `<path>` (on Windows herdr opened panes in the home folder) and changes to it in the pane's shell if not. The pane runs with groove's worklog gate off (`GROOVE_WORKLOG_GATE=off`): the upgrade's record is its commit and your log, not a Work log entry in that groovespace;
   - if it exits 4 (`cwd_ok` false: it couldn't, and closed the pane), skip the pane and run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/upgrade.py" migrate <path>` instead, which runs `/groove:admin-update` with `claude -p` in the repo, also with the worklog gate off (with it on, the output was Claude's answer to the gate instead of the report); read its output as the report below, then go to step 7;
   - start Claude there: `herdr agent start upgrade-<name> --kind claude --pane <pane id>`, using the name in lowercase, letters, digits and dashes only;
   - run `herdr agent prompt upgrade-<name> "/groove:admin-update" --wait --timeout 900000`. Whenever you wait for this agent again, wait for both finished states: `herdr agent wait upgrade-<name> --until idle --until done --until blocked --timeout 900000`. `done` and `idle` both mean it has finished; waiting for `idle` alone never returns once it is `done`.
   - When it comes back `blocked`, read the question (`herdr agent read upgrade-<name> --source recent-unwrapped --lines 60`). If it's admin-update asking to apply the migration the user approved in step 4, choose the option that applies it with `herdr agent send-keys` (arrow keys, then `enter`) and wait again. Any other question goes to the user.
   - When it is idle, read its last report. It must say every pending migration was applied.
7. **Check and commit.**
   - `groove-version:` in `<path>/.groove/index.md` is the new version.
   - If the tree isn't clean (the upgrade session may have committed already), commit everything with the message `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/upgrade.py" message <path> "chore: groove <old> → <new> (admin-update)"` prints: the groovespace's commit convention (`commits.template` in its index.md), or that subject as it is. Never push.
   - Then close the pane you opened in step 6, and only that one: `herdr pane close <pane id>`.
8. **Offer the restart.** Live sessions in the groovespace still run the old groove. A herdr restart resumes them on the new one; herdr restores every space, tab and pane.
   - Ask with AskUserQuestion. Options:
     - **"I'll restart herdr myself":** they quit herdr, run `herdr server stop`, then `herdr`. herdr's restore doesn't re-run the grooveherdr board, so `verify` starts it again.
     - **"Restart it for me now":** run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/restart_herdr.py"`. This session stops with the server and comes back resumed, and the script starts the grooveherdr board again. Attached herdr windows close; the user runs `herdr` to attach again. If it refuses, tell the user why, in its words, and which sessions. Sessions working: a restart would stop them mid-turn and drop what lives only in them (a `/loop`, scheduled wake-ups, background waits). Offer to wait for them (`--wait-idle 900`), or to restart anyway. Text typed and not sent yet: offer the restart again once they've sent or cleared it. Never pass `--force` unless the user says to cut those turns short or drop that text. Sessions kept going with keep-alive are resumed on the board's next check after the restart.
     - **"Later".**
   - Before restarting, write today's daily-log entry for the upgrade (the version change, the commit) in the groovespace this session runs in, with "after the restart: `/grooveherdr:upgrade verify`" as its open item.
9. **`verify`**, after the restart:
   - `herdr status`: the server is the version expected;
   - `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/space.py" board`: the grooveherdr board is `running`, or it was down and is now `restarted` (`starting`: another start, such as herdr's own at a restart, is under way). Say which. It never touches the chat or creates the space. `no board pane` (the board's pane was closed) or `busy` means the space needs a look; suggest `space.py open`, which puts a closed board pane back;
   - groovespaces.py: `needs_upgrade` is empty for the groovespace;
   - `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/check_resume.py"`: its Claude agents are `fresh` (groove's new context arrived on resume), `no turn yet`, or `stale`. A resumed session writes its hook entries only with its next turn, so `no turn yet` is normal. `stale` means its last groove context is older than the groove installed for its groovespace (shown as `<name> (groove X)`), or it worked since the restart without the new context; list those and suggest `/clear` in each. It also works after a restart done by hand (it falls back to when the herdr server started) and after an upgrade without a restart.

## Reloading sessions on the old groove

After an upgrade with no migration, sessions running in that groovespace keep the old groove's hooks and skills until they reload. Run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/check_resume.py"` and look at its `STALE` list.
- **Offer** to reload them (AskUserQuestion; in auto mode, in the notification, so the user can say "reload them"). On yes: `check_resume.py --reload`.
- **What it does:** it sends `/reload-plugins` to each stale session that's idle and ready, with nothing typed in its input, and leaves the rest, saying why. It costs no turn: Claude Code reloads the plugins, hooks and skills included, from the installed version, and the session stays idle.
- **What it doesn't do:** re-run SessionStart, so groove's context in that conversation stays the old one until `/clear` (which drops the conversation) or a herdr restart. Say so.

## Auto mode (`--auto`)

The watch's `upgrade due` lines ask for this, with auto-upgrade on: the default, unless the user turned it off (`watch.py config --auto-upgrade off`, or "stop upgrading on your own"). It's the same steps with no questions, and stricter about when to stop:

- **No migration due, a clean tree:** run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/upgrade.py" apply <groovespace>` straight away, even while its agents work: a session that runs all the time would otherwise never pass. Log it in today's daily log, and notify once that it's done, naming the sessions still on the old groove (below) and offering to reload the idle ones.
- **The watch checks first.** It wakes you for a groovespace only when `upgrade.py check` finds a clean tree and no migration; a held one starts no turn, and the watch notifies the user once per hold. The checks below still apply: the tree can change between the tick and your turn, and the user can run `--auto` by hand.
- **Stop and notify instead of upgrading a groovespace** (`herdr notification show "grooveherdr" --body "<what needs deciding> · <groovespace>" --sound request`):
  - when its tree isn't clean;
  - when `upgrade.py check` lists a migration. A migration changes repo state, which the user decides, so it waits for them and for idle agents.
  - when it says `migrations unknown`: no copy of the new version's migrations is on this machine yet, so "no migration" can't be said. Run `claude plugin marketplace update groove` and check again; if it's still unknown, it's the interactive upgrade's.
- **A window agreed with a session** (a groovespace whose session works all the time, and says it can stop at, say, 22:00): snooze the target so the watch stops asking every hour: `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/watch.py" snooze <groovespace> --until 22:00 --note "<what was agreed>"`. Without `--until`, it stays snoozed until that session says it's ready; then run `watch.py unsnooze <groovespace>` and upgrade. `watch.py status` lists what's snoozed.
- **Never restart herdr** (step 8). Instead:
  - log the upgrade in today's daily log as step 8 says, with the open item "loaded at the next herdr restart (or /clear in each session)";
  - notify the user once, with what was upgraded, so they can restart herdr when it suits them.
- **For grooveherdr itself:** steps 1, 3 and 4 below, without step 2's question.
  - Then start the board again from the new plugin, without a herdr restart: `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/space.py" board --restart --wait 120`. If it says the board has a prompt open, the user is typing there: leave it, and say the board picks up the new code with its next reload (`R`) or restart.
  - This session reloads its plugins once it's idle: `upgrade.py apply` marks it, and the watch sends it `/reload-plugins` (`names.py`). Its groove context stays the old one until a herdr restart.

## Updating grooveherdr itself (`grooveherdr`)

grooveherdr has two sides that update separately: the Claude Code plugin (this session's skills) and the herdr plugin (the space, the board, the keys).

1. **Check.** Run `claude plugin marketplace update groove`, so the newest release is known. Then run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/groovespaces.py" --json` and read `grooveherdr`: `installed` and `available` on each side, `projects` (the folders the Claude Code side is installed for), `behind`. If nothing is behind, say so and stop.
2. **Ask** with AskUserQuestion. Show the version change on each side. Updating is safe while agents work, because neither side touches them.
3. **Claude Code side:** for each folder in `projects`, change into it with its own command, then run `claude plugin update grooveherdr@groove --scope project` (`--scope user` if that's where it's installed). Not `cd <folder> && …`: Windows PowerShell 5.1 has no `&&`.
4. **herdr side:** `herdr plugin update grooveherdr -y`. Then:
   - `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/setup.py" install`: grooveherdr's block in herdr's config gets this version's settings (keys, the tab bar, the grooveboard unless the user turned it off). Nothing outside the block changes. Say in one line what it reports, and if it left the grooveboard out because of another plugin's sidebar rows, say so.
   - `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/space.py" board --restart`: the board runs the new code, and fills in the grooveboard.
   - `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/names.py" reload-chat`: the watch sends this session `/reload-plugins` once it's idle, so its skills are the new ones without a restart.
5. **Pick it up.** Run groovespaces.py again: `behind` must be empty.
   - **This session** gets the new skills from the watch's `/reload-plugins` once it's idle, and **the board** was reloaded in step 4. A herdr restart moves the rest.
   - **Offer the restart** as in step 8, with the same rules. Until then, say that the new version takes effect after it.

## Constraints

- One groovespace per run. Never touch its files outside what `/groove:admin-update` and the commit in step 7 do.
- Never stop, close or interrupt an agent or pane this skill didn't start; the only pane it closes is the one from step 6.
- Never restart herdr without the user's yes in step 8.
- Never push.
- Don't run bare `herdr`: it opens the TUI.
