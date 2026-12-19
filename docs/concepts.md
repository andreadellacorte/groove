# How groove and grooveherdr fit together

This page explains the words groove and grooveherdr use and the pieces behind them: what each one is, who makes it, where it lives, and how sessions talk to each other. It's for anyone starting with grooveherdr, or wondering why something happened where it did. Install and day-to-day use are in the [groove README](../README.md) and the [grooveherdr README](../grooveherdr/README.md).

## The words

| Word | What it is |
|---|---|
| **groovespace** | One git repo with groove set up in it: a `.groove/` folder (config, daily logs, decisions, tasks), plus its git worktrees. A session belongs to a groovespace because of its **folder**, not its herdr space. |
| **herdr space** | A group of tabs in [herdr](https://github.com/herdrdev/herdr)'s terminal UI. It's yours to arrange, for example one per area of focus. One groovespace can spread over several spaces, and one space can hold sessions from several groovespaces. |
| **session** | One Claude Code conversation running in a herdr pane. herdr calls it an agent. Its name is its agent name or its tab label. |
| **the grooveherdr** | The Claude Code session that coordinates every groovespace on the machine. It lives in the grooveherdr space, with a chat on the left and the **board** on the right. Its **home** is one groovespace where it keeps its own log. Only it works there. |
| **coordinator** | The session that leads one groovespace: it talks to the grooveherdr, briefs that groovespace's other sessions, and opens workers. Its name is recorded as the groovespace's `roles: coordinator`. A groovespace made with `/grooveherdr:new` starts with one: its first session, its tab named after the groovespace. |
| **worker** | A session working on one task, opened by `/groove:session-start` and named after the task (`gt-0012`). |
| **loop**, **desk** | A session meant to run all the time (kept going by keep-alive), or one with standing jobs (woken by timed prompts). These are recorded as roles too. |

## Who makes what

| Thing | Made by | Lives in |
|---|---|---|
| a groovespace | you: `/groove:admin-install` in a repo, or ask the grooveherdr for a new one (`/grooveherdr:new`) | the repo's `.groove/` |
| herdr spaces | you, except the grooveherdr's own space; `/grooveherdr:new` makes one per new groovespace, with its coordinator | herdr |
| a worker | `/groove:session-start` | a tab in the current space, in the repo (or a worktree, when the task asks for one) |
| any other session | you, or a session you ask ("open a session for the platform work") | a tab where you or it put it |
| roles | you, by asking the grooveherdr ("make the notes tab the coordinator of notes"): `/grooveherdr:roles` | `roles:` in the groovespace's `.groove/index.md` |
| keep-alive and timed prompts | you, by asking the grooveherdr | grooveherdr's settings (`watch.json` in its config folder) |
| moving a session to another space, closing one | you, by asking the grooveherdr ("move week-prep to the planning space"): `/grooveherdr:arrange`, undoable; or herdr's own keys | herdr |
| decisions | `/groove:decision`, your words verbatim | `.groove/memory/decisions.md` |

## The picture

```
┌──────────────────────────────────── one machine ────────────────────────────────────┐
│ herdr                                                                               │
│ ┌───────────── grooveherdr space ─────────────┐                                     │
│ │ chat: the grooveherdr  │ board: every space,│◄── every 2 min: watch.py tick       │
│ │ (a Claude session,     │ session and state  │    (no Claude turn)                 │
│ │  home: one groovespace)│                    │                                     │
│ └────────────┬───────────┴──────────┬─────────┘                                     │
│              │ relays, briefs,      │ wakes, timed prompts, keep-alive              │
│              ▼ upgrades             ▼                                               │
│ ┌─ space "notes" ──────────┐ ┌─ space "notes-planning" ─┐ ┌─ space "app" ─────┐     │
│ │ notes    (coordinator)   │ │ week-prep  (desk)        │ │ app (coordinator) │     │
│ │ gt-0012  (worker)        │ │                          │ │ ap-0003 (worker)  │     │
│ └──────────────────────────┘ └──────────────────────────┘ └───────────────────┘     │
│   └─────── folder ~/Workspace/notes ───────┘               folder ~/Workspace/app   │
│            = groovespace "notes"                           = groovespace "app"      │
└─────────────────────────────────────────────────────────────────────────────────────┘
```

Each groovespace keeps its own record in git:

```
<repo>/.groove/
  index.md              config: worklog gate, commit convention, roles
  memory/daily/         one log per day: Work log entries (the grooveherdr's brief and close go in its home's)
  memory/decisions.md   your decisions, in your words
  memory/dreams/        what /groove:dream found in the record: patterns, ideas, lessons to adopt
  tasks/                Backlog.md tasks (labels such as needs-you)
  IDENTITY.md           optional: who this repo is for, in prose; loaded into each session
```

## What runs where

- **groove's hooks run in every session, separately.** A session loads groove's hooks and session rules when it starts, from the plugin installed for its repo:
  - session start: the rules and the repo's context, and a session's role when `roles:` names it (its tab label or agent name, asked of herdr in the pane), so a coordinator still knows after `/clear` or compaction;
  - before a compaction: the session's prompts saved verbatim (git-ignored), and the summary told to keep tasks in flight, decision IDs and what isn't recorded yet; after it, session start asks the session to record that;
  - stop: the worklog gate, the log capture, the end-of-day reminder.

  It keeps that version until it restarts, `/clear`s, or reloads plugins. After an upgrade, `check_resume.py --reload` (offered by `/grooveherdr:upgrade`) reloads idle sessions without a turn, but groove's opening context stays the old one until `/clear`.
- **The board runs the watch, once per machine.** Every two minutes it checks herdr, the groovespaces and any pull requests you follow, with no Claude turn:
  - it sends due timed prompts;
  - it resumes kept sessions whose heartbeat stopped, and tells you about one that seems stuck;
  - it wakes the grooveherdr (`/grooveherdr:watch act …`) only for what it acts on: a task's worker that finished, an upgrade due, the day's brief or close, a pull request newly failing.

  A tick that comes after the computer slept only records, so nothing starts in a two-second dark wake.
- **The grooveherdr acts on what the board wakes it for, and on what you ask.** It writes one brief in the morning and one close at night across every groovespace (needs-you tasks first), runs upgrades, relays your words, and keeps what's in flight (`watch.py pending`).
- **Dreams happen when things are quiet.** Once a day, when a groovespace's sessions have been idle for half an hour (or after the close), the board wakes the grooveherdr to run `/groove:dream` there. The next brief opens with what it found, and the groovehub tab, next to the chat, holds the drafts waiting for your yes.

## How sessions talk

| From → to | How | Why this way |
|---|---|---|
| you → the grooveherdr | type in its chat | |
| your words → a session | the grooveherdr has herdr type them into that session: "From you, date: > your words / the grooveherdr adds … / Recorded: …" | typed text counts as yours in that session, and the record keeps your exact words |
| a session → the grooveherdr, session ↔ session | Claude Code's session messaging (SendMessage to the session's name) | arrives labelled as that session, never mistaken for you, never typed over your half-written text |
| the board → a session | herdr types the prompt (wakes, timed prompts, keep-alive resumes) | the board is a script, and only Claude itself can send a session message |
| anything that must last | git: daily logs, decisions, tasks | survives restarts, compaction and closed tabs |

Nothing is typed into a session that's busy or has unsent text in its input. The prompt waits for the next tick instead.

## Using it

Talk to the grooveherdr in plain words: "what needs me?", "set up a new groovespace at ~/Workspace/x", "every Friday at 15:00 tell week-prep to plan next week", "keep the outreach tab going", "make the notes tab the coordinator of notes", "brief me at weekends too". The scripts in the grooveherdr README are what it runs for you, and a reference for maintainers.
