---
name: daily
description: "The day across every groovespace: `start` writes one morning brief (what each groovespace logged last, what's in progress, ready next and blocked, who's asking) and `end` one close (commits, tasks Done with their summaries, what's still open), in the grooveherdr's home log. `end` also logs the day in a groovespace that had activity but no Work log entry. The board's watch runs both on its own (`daily-start-due`, `daily-end-due`); use it by hand too ('start my day', 'close the day')."
license: MIT
allowed-tools: Bash(python3:*) Bash(herdr:*) Read Write
metadata:
  author: andreadellacorte
---

# daily

Arguments given: $ARGUMENTS

They're `start` or `end` (none: `start` before noon, `end` after).

## Outcome

One brief in the morning and one close at night, across every groovespace, in the grooveherdr's home log (`.groove/memory/daily/<today>.md` there). The user reads one page instead of one per repo. groove's `/groove:daily-start` and `/groove:daily-end` still work in each repo for anyone who wants them.

## Steps

1. **Gather.** Run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/daily.py" gather <start|end>`. It reads every groovespace's tasks, logs, commits and herdr agents. Nothing is written yet.
2. **Write the page** to a file in your scratch folder, in plain markdown, short enough to read in a minute. No `#` heading: it goes under the log's own. Versions and "behind" only as `gather` reports them:
   - **both:** when any groovespace has `needs you` (tasks labelled `needs-you`: one action only the user can do, such as a slash command in a session's tab or a sign-in), open the page with **Needs you**, one line each: the action, where, the groovespace and task ID, and what waits on it. They take a minute and unblock work, so they come before everything else.
   - **start:** a line per groovespace that has something going on (skip the quiet ones in one closing line), then **Today**: the two to five things most worth doing across all of them, in order, each with its groovespace and task ID. Put anything asking or behind first. Say what you'll do yourself (follow-ups, upgrades) and what needs the user. Name the sessions `stale` lists, those still running an older groove, rather than saying they can wait for the next restart; offer `check_resume.py --reload` for the idle ones.
   - **end:** what got done, per groovespace (each Done task with its summary, and the commits that aren't tasks), then **Open**: what's still in progress, what's waiting on the user, uncommitted work. End with the one thing to start with tomorrow.
3. **end only: fill the gaps.** Run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/daily.py" fill`. A groovespace with commits or Done tasks today but no Work log entry gets one in its own log, committed alone. Mention each in the close.
4. **Write it.** `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/daily.py" write <start|end> --file <your file>`. It goes in the home's log once a day each (a second run says `already written today`) and is committed alone.
5. **Tell the user** in two or three lines: the top of the page, and where it is. Woken by the watch (`act daily-…-due`), also notify them: `herdr notification show "grooveherdr" --body "<brief|close> ready: <first item>" --sound done`.

## Constraints

- Never change tasks, mark anything Done, or write a groovespace's log beyond step 3's gap entry.
- Report what the records say; don't guess what happened in a repo with no log or commits.
- Keep the page short: what's worth the user's attention, not every task.
