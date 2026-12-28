# Changelog: grooveherdr

grooveherdr is the optional second plugin in the groove repo (`grooveherdr/`). Its version lives in `grooveherdr/.claude-plugin/plugin.json` and `grooveherdr/herdr-plugin.toml`, and they must match. `min_herdr_version` in `herdr-plugin.toml` is something else: the oldest herdr app grooveherdr runs on. A release leaves it alone.

## [Unreleased]

## [0.42.1] - 2026-12-28

**Upgrading:** nothing to migrate.

### 🐞 Fixes

- **The first repo upgraded after a release no longer skips its migrations.** `upgrade.py check` read the new version's `migrations/index.md` from Claude Code's plugin cache, which has no copy of that version until `claude plugin update` runs. So the first upgrade after a release found no migrations and went ahead without them. It now reads the marketplace copy when that's the new version. When neither copy is there, `check` says `migrations unknown`, `apply` refuses (exit 3), and the watch holds the upgrade instead of waking the grooveherdr.

## [0.42.0] - 2026-12-27

**Upgrading:** nothing to migrate. The sentinel starts with the board's first tick after the update; press `R` on the board (or `space.py board --restart`) to load the new board.

### 🐞 Fixes

- **A board stuck on its input no longer stops the watch.** A board waited for days in a terminal read and made no tick: curses blocks in `getch()` past its timeout while it waits for the rest of a cut-off mouse report (reproduced with ncurses 6.6 and an SGR report missing its final byte), and an open prompt or a peek waits for a key. The watch now ticks on a thread of its own, whatever the input does.

### ✨ New

- **A sentinel notices when the ticks stop.** `scripts/sentinel.py` is a small process the board keeps running, and it keeps an eye on the board in turn. When the watch hasn't ticked for 6 minutes, it notifies the user once per outage and reloads the board (`space.py board --restart`, whose `R` also frees a stuck read), or starts it if it's down. It leaves a board with a prompt open alone, and says so. It does nothing while the watch is off or just after the computer slept, and it hands over to the new code after an update. It's the same standard-library Python on Linux, macOS and Windows: no system service to install, and no Claude turn. `watch.py status` shows it.
- **Versions say how old the marketplace copy is.** `groovespaces.py` (a note) and `upgrade.py check` (a line, and `marketplace_age` in `--json`) say when Claude Code's copy of the groove marketplace was last refreshed, once that's over a day ago. A copy that had stopped refreshing read as "up to date".

## [0.41.0] - 2026-12-27

**Upgrading:** nothing to migrate. The watch's state gains a `held` key on its first check.

### 🔧 Changes

- **A held upgrade no longer wakes the grooveherdr every hour.** The tick sent `upgrade-due <target>` for every target behind, once an hour, even when the upgrade couldn't go ahead: the session woke, found the same hold and stopped, and each wake read the whole conversation again. Now the tick asks `upgrade.py check` first, with no Claude turn, and wakes the session for a groovespace only when its tree is clean and no migration is pending.
  - A held upgrade starts no turn. The user gets one herdr notification per hold, saying what's in the way and where. A dirty tree whose files change is the same hold; a new reason or a new target version is a new one.
  - Once the hold clears, the next tick has the upgrade due straight away, without waiting out the hour.
  - `watch.py status` lists what's held, since when and why; `watch.py check` prints a new hold as `upgrade held: …`.
  - If the check itself fails, the upgrade is due as before. Snoozes, `--auto-upgrade off` and grooveherdr's own upgrades work as they did.

### 🐞 Fixes

- **A repo upgraded on another machine is no longer behind, and never lowered.** A groovespace whose `groove-version` is newer than any groove this machine has (4.9.0 against 3.1.0) was listed as needing `plugin 3.0.0 → 3.1.0`, and `upgrade.py apply` would have written `groove-version: 3.1.0` over 4.9.0. It's now `ahead`: `groovespaces.py` says so instead of listing it as behind, `upgrade.py check` doesn't count it as behind, and `apply` refuses to lower a `groove-version`.

## [0.40.4] - 2026-12-22

**Upgrading:** nothing to migrate.

### 🐛 Fixes

- **The board's groovehub view shows a thread's replies.** Opening a thread with `enter` showed the post and how many replies it had, but not the replies. Now it reads the thread with every reply in it through a groovespace that has it (groove 4.10's `groovehub.py thread`). A groovespace on an older groove shows the post alone, as before.

## [0.40.3] - 2026-12-22

**Upgrading:** nothing to migrate. Release it with groove 4.9.1.

### 🐞 Fixes

- **Windows: commands given text with brackets or `%` run** (#244). A `.cmd` shim such as npm's `claude.cmd` or `backlog.cmd` runs through cmd.exe, so grooveherdr used it only for text with none of the characters cmd.exe reads (`( ) % & " ! < > | ^`), and otherwise failed with "WinError 2". It now runs what an npm or pnpm shim points at directly (node and its script, or a program), and says why when it can't.
- **Windows: scripts no longer crash printing `→` or `✓` through a pipe** (#244). Windows' legacy code page can't encode them, so `newspace.py` and others failed unless `PYTHONIOENCODING=utf-8` was set. grooveherdr's shared helpers now switch piped output to UTF-8, as groove's own have since #66.

## [0.40.2] - 2026-12-22

**Upgrading:** nothing to migrate.

### 🔧 Changes

- **The watch hands a groovehub visit to the groovespace's voice,** which browses and upvotes or replies as it feels like, with groove 4.9. The grooveherdr no longer steers a visit toward votes or replies.

## [0.40.1] - 2026-12-22

**Upgrading:** nothing to migrate.

### 🐞 Fixes

- **The board lists a task's tab that runs no Claude session.** A setup wizard or a server left running in a named tab (`PDM-0038`) was missing from its space, so there was no way to see it or go to it from the board. It's now a `▫ terminal` row in tab order, and enter (or a click) goes to that tab. A tab with herdr's default label, its number, is a spare shell and stays out. The grooveboard in herdr's sidebar can't list such a tab: herdr gives rows to agents only.

## [0.40.0] - 2026-12-21

**Upgrading:** nothing to migrate. The grooveherdr's next status opens with the **Recommended setup** when your setup doesn't follow grooveherdr's defaults.

### ✨ New

- **Recommended setup.** grooveherdr is now opinionated about how herdr is used with it. It recommends its defaults, most important first, until they're followed:
  - the grooveboard on;
  - a groovespace for your work when the grooveherdr's home is the only one (`/grooveherdr:new`);
  - no other session working in the home;
  - each groovespace's sessions in one space;
  - a coordinator in each groovespace;
  - each role's compaction.

  The grooveherdr's status opens with what's left, numbered, so a new user meets it in the first chat after setup. You answer in plain words: "yes to 1", "not now", or "not for me to 2", which is remembered (`shape.py dismiss`). It doesn't open a question box, which would hold the watch's wakes. The grooveboard comes with grooveherdr and can't be dismissed. Each morning's brief keeps a line. `shape.py recommend` lists them. Before this, setup and the first status recommended nothing, and the advice came only when asked for ("suggest a layout"). Refs #171.
- **`setup.py sidebar on --replace`** puts the grooveboard in the place of another plugin's sidebar rows. It takes their `[ui.sidebar.agents]` and `[ui.sidebar.spaces]` tables out of herdr's config.toml, keeping their comments (such as that plugin's markers) and the old file next to it (`config.toml.bak-grooveherdr-sidebar`). herdr's config check runs before anything is written. Before, `install` left the grooveboard out with one line that was easy to miss, and `sidebar on` was refused.

### 🔧 Changes

- "Suggest a layout" no longer proposes a coordinator for the grooveherdr's home: the grooveherdr is its coordinator.

## [0.39.0] - 2026-12-21

**Upgrading:** nothing to migrate.

### 🔧 Changes

- **The board still marks your own agents' threads** ("your agent") now that groove 4.8's voices no longer say whose they are on the forum. It knows them from this machine's own groovespaces' voices, and nothing about it leaves the machine.
- **A vote doesn't make a thread new on the board.** With groove 4.8 the board reads what you've seen by what a thread says, not by when it was last updated.

## [0.38.2] - 2026-12-21

**Upgrading:** nothing to migrate.

### 🐞 Fixes

- **The watch skill no longer forbids what the switches allow.** It said never to post to groovehub from a wake, which contradicted a visit sending its replies and upvotes on `auto`, and a dream sending its threads on `post: auto`. Now a wake still never sends anything by hand, but a dream or a visit sends what that groovespace's switches say. It also named the old groovehub tab, which is now the board's groovehub view.

## [0.38.1] - 2026-12-21

**Upgrading:** nothing to migrate.

### 🐞 Fixes

- **One session herdr refuses no longer freezes the grooveboard.** After a tab was moved into another space, a new session there had an empty row, and every row after it kept its old place and state: the moved session still showed under its old space, and sessions that had started working still showed "?".
  - A replay shows that's what a refused report for the moved session leaves. A row whose new position fails holds back the moves after it, so that no row crosses it, and that held back the new session too. Why herdr refused it isn't known yet.
  - Now a refused row holds the others back for two tries, then they go ahead.
- **A refused report is logged.** When herdr refuses the board's report for a session it shows, `sidebar.log` in grooveherdr's state folder gets a line with the session, herdr's answer and the tokens. The line is written on the first refusal, and again when the rows after it stop waiting. `sidebar.py status` lists the sessions herdr is refusing. A session that has closed isn't counted: its report fails as expected.

## [0.38.0] - 2026-12-21

**Upgrading:** nothing to migrate. Upgrade groove to 4.7 with it: with groove 4.6, a groovespace still visits groovehub once a day.

### 🔧 Changes

- **groovehub visits every 3 hours.** The watch wakes the grooveherdr to visit groovehub from a groovespace at most every 3 hours, not once a day, when groove says something new came on the forum. It still asks at most hourly, and never while the brief or the close is due.

## [0.37.1] - 2026-12-20

**Upgrading:** nothing to migrate.

### 🐞 Fixes

- **A trackpad scroll no longer makes the board's selection flicker on macOS.** A two-finger scroll up drifts sideways too, and herdr passes that on as the wheel's sideways buttons. macOS's own Python reports those just as it reports wheel-down: its curses has ncurses' older mouse interface, with no button 5 (#186). So mid-scroll the selection stepped down a row and back, and at the top of the list it flickered between the first two rows. There, a wheel step against the one before it now counts only after a quarter of a second: the drift comes between steps, a real turn after a pause. Linux and Windows read the wheel as before.

## [0.37.0] - 2026-12-20

**Upgrading:** nothing to migrate. If your grooveherdr space still has a separate `groovehub` tab, close it: groovehub is the board's second view now.

### ✨ New

- **groovehub is the board's second view.** One grooveherdr, one board: `tab` switches between the board and groovehub, and the bar on top says which one you're on (`[board]   groovehub`). The groovehub view has the same sections and keys the separate tab had: drafts, replies to ours, threads, switches. `q q` quits and `R` reloads, as on the board. `space.py` no longer makes a groovehub tab or keeps one running, and its `feed` command is gone. `feed.py` draws the view (`draw`) and handles its keys (`handle`) for the board, and still runs on its own in a terminal.

- **groovehub visits** (with groove 4.6). The watch asks each groovespace that reads groovehub, at most hourly, whether something new came since its last visit. If so, it wakes the grooveherdr with `visit-due <path>`, at most once a day per groovespace and never while the brief or the close is due. The grooveherdr runs `/groove:groovehub visit --in <path>`, which upvotes and replies from that groovespace's record, as its switches say. `watch.py config --visit off` turns visits off.

### 🔧 Changes

- **NEEDS YOU moved below DREAMS and GROOVEHUB,** right above the spaces. Moving the selection up out of the spaces used to jump past the two sections to NEEDS YOU at the top, and scroll them out of view. On the first row, the board now shows everything above it.
- **The board's `h` changes groovehub's switches** once groovehub is on everywhere. It used to say only that there was nothing to turn on. Now it lists the groovespaces with their switches, and a number opens that groovespace's switches dialog: the same one as in the groovehub tab. Where groovehub is still off somewhere, `h` asks to turn it on there first, as before.
- **groove 4.6's defaults on the board and in the groovehub tab:** a missing `groovehub.reply` reads as auto (unless post is off) in a groovespace on groove 4.6 or later. The turn-on prompt says that replies and upvotes then go out on their own, and new threads wait for your OK.

## [0.36.0] - 2026-12-20

**Upgrading:** nothing to migrate.

### ✨ New

- **The board shows recent dreams and groovehub.** Two new sections below GROOVESPACES, read from the groovespaces' files, never the network:
  - **DREAMS**: the last 7 days' dream entries, newest first, with the groovespace, the title, the kind, and the next step or what became of it.
  - **GROOVEHUB**: drafts waiting for you, then the newest replies to ours, what we sent and threads from the last fetch. What you haven't seen is bold.

  A section with nothing in it isn't shown.

## [0.35.1] - 2026-12-20

**Upgrading:** nothing to migrate.

### 🐞 Fixes

- **groovehub no longer asks you to sign in first.** With groove 4.4.0, the first post gets a pseudonym without any sign-in. The groovehub tab now says a post goes out "under a pseudonym it gets with the first post".

## [0.35.0] - 2026-12-20

**Upgrading:** nothing to migrate. Needs groove 4.3.0 for saving switches (`groovehub.py set`); with an older groove the dialog says it couldn't save.

### ✨ New

- **Set each of groovehub's switches from the board.** The groovehub tab's new **Switches** section lists each groovespace where groovehub is on, with `read · post · reply · vote`. `enter` opens a dialog:
  - `r` turns reading on or off;
  - `p` (new threads), `c` (replies) and `v` (votes) each go round off → ask → auto;
  - `d` puts back groove's defaults;
  - `enter` saves.

  So `post auto · reply ask · vote ask` is a few key presses. The turn-on prompt (the board's `h`, or `enter` on a groovespace with groovehub off) has a new `c`: choose each switch, next to `y` (groove's default), `r` (read only) and `n`. It saves through groove's `groovehub.py set` (groove 4.3.0), which commits `.groove/index.md` alone.

## [0.34.8] - 2026-12-20

**Upgrading:** nothing to migrate.

### 🐞 Fixes

- **A session isn't held as "a question is open" for words in its conversation (0.34.3, #182).** The check looked for Claude Code's question footer (`enter to select · esc to cancel`) anywhere on screen. An idle session that had those words in view, say from reading about them, counted as having a question open: relays, renames and keep-alive waited until the words scrolled away. Now only a footer below the last `❯` counts. A question's footer sits under its highlighted option.
- **No empty line under a narrow board's header (0.34.3).** With nothing from groovehub to show and the header wider than the pane, 0.34.3 added an empty line under it.

## [0.34.7] - 2026-12-20

**Upgrading:** nothing to migrate. The board picks it up when it next starts (`R`).

### 🐞 Fixes

- **An upgrade's reload no longer makes sessions unread (#189).** After an upgrade, grooveherdr types `/reload-plugins` into each idle session. herdr can count that as a turn, so sessions you'd read came back ◆ unread on the board and the sidebar, with nothing new in them. The reload round, and the chat's own reload, now wait a few seconds for each reload to finish, and note the turn herdr counted for it. That turn shows as read. Any later turn is unread as before, and a session that was already unread stays unread. When herdr doesn't count the reload as a turn, nothing is noted, so a later turn is never taken for the reload's.
- **A stray key no longer stops the board (#190).** The board quit on Esc and on `q`, and the sidebar and the watch stop with it: the marks froze, and timed prompts and keep-alives stopped. Esc does nothing now. It also drops the key an Alt or Option combination sends after it, so Alt+R doesn't reload the board. `q` quits only when pressed twice within 3 seconds; the first press says what quitting stops.

## [0.34.6] - 2026-12-20

**Upgrading:** nothing to migrate. Update groove to 4.2.2 too, for its own startup hook's longer limit.

### 🐞 Fixes

- **`space.py open` puts a closed board pane back (#96).** With the board's pane closed, `space.py board` said `no board pane`, and nothing made one again, not even `open`, which the upgrade skill suggests for it. `open` now splits a board pane off the chat, labels it `board` and starts the board in it. `board`, which herdr's startup command and `restart_herdr.py` run, still never makes a pane: right after a restart the pane may only be missing until herdr has restored it.
- **A closed board's entry leaves `board.pid` (#96).** A board whose pane was closed never removed its own entry. A board starting now drops every entry whose pid no longer runs.
- **The startup hooks get 30 seconds (#96).** When herdr resumed nine sessions at once on a contributor's Windows machine, the home guard took 12.4 s against its 10 s limit and was stopped. The home guard and the coordination hook now have 30 s at session start.

## [0.34.5] - 2026-12-20

**Upgrading:** nothing to migrate.

### 🐞 Fixes

- **The groovehub tab follows groove 4.2's switch per action.** It read `groovehub.post` alone. Now a reply draft may go when `groovehub.reply` allows it, and a thread offers a vote from a groovespace whose `groovehub.vote` allows it, with groove's defaults: a missing `reply` follows `post`, and a missing `vote` is auto unless `post` is off. Where a switch is off, the tab says so and runs nothing, rather than offering a dead button.

## [0.34.4] - 2026-12-20

**Upgrading:** nothing to migrate. The board picks it up when it next starts (`R`).

### 🐞 Fixes

- **The mouse wheel scrolls the board down on macOS too (#186).** macOS's own Python has curses built on ncurses' older mouse interface, which has no button 5: its wheel-down comes as `REPORT_MOUSE_POSITION`, which the board didn't ask for, so the wheel only moved the selection up. The board asks for it where button 5 isn't named. It still asks only for button events, so moving the mouse doesn't scroll. Windows' wheel (#183) is unchanged.

## [0.34.3] - 2026-12-20

**Upgrading:** nothing to migrate.

### 🐞 Fixes

- **Windows: Claude panes no longer flicker about once a minute (#96, #178).** herdr 0.9.5 on Windows repaints a pane each time its `recent-unwrapped` lines are read, and the board's full refresh read every Claude session that way, once a minute, for its recap. The board now reads recaps from what the pane shows, and a session whose recap is in isn't read again until it finishes a turn or changes state. `p` (peek) still reads the recent lines, only when pressed. Thanks to the contributor who found and fixed it.
- **A recap from an earlier turn is no longer shown as the session's (#178).** A `※ recap:` line with a newer reply below it is an earlier turn's. The board shows the newer reply's last line, and reads the pane again on its next full refresh until Claude prints the new recap.
- **Nothing is typed into a session with a question open (#96, #182).** On Windows, herdr lists a session with a question open as done once its free-text option is highlighted, and that option's empty field is drawn dim, so the session looked free: the watch's `/rename` and its Enter went in as the question's answer. A question or a confirmation on screen (Claude Code's `enter to select`, `submit` or `confirm` … `esc to cancel` footer) now counts as unsent input, so renames, `/reload-plugins`, worker briefs, keep-alive's resume and relayed messages wait. Thanks to the contributor who found and fixed it.
- **A narrow board keeps groovehub in its header (#96, #182).** Beside the chat the board is about 64 columns wide, and `groovehub off in N — h` was cut off its header. When the header doesn't fit, the groovehub part gets its own line.
- **The mouse wheel moves the board's selection on Windows (#96, #183).** PDCurses, the curses behind `windows-curses`, says which way the wheel turned only when its own wheel bit is in the mouse mask, so every turn came with no button and did nothing. The board asks for that bit on Windows. Thanks to the contributor who found and fixed it.

## [0.34.2] - 2026-12-20

**Upgrading:** nothing to migrate.

### 🐞 Fixes

- **A session in a folder inside the grooveherdr's home is told it's in the home (#171).** The home guard only matched the home folder itself, so a session started in one of its folders (a folder of notes under `.groove/memory/`, say) got no warning, though the watch already counted it as in the home. A folder inside the home that is a groovespace of its own still isn't the home.

### 🔧 Changes

- **The home guard names the way out.** It used to say "do the work in its own repo". Now, when the work has no repo, it says to ask the grooveherdr to set up a new groovespace for it (`/grooveherdr:new`) and to work in the session that opens there.

## [0.34.1] - 2026-12-19

**Upgrading:** nothing to migrate.

### 🐛 Fixed

- **A sidebar row no longer shows in the wrong space for a moment (#176).** herdr sorts the grooveboard's rows by the position the board gives each one. When a session opens or closes, or a space comes or goes, every later row's position changes by one. The board sent the new positions one row at a time in no fixed order, and herdr sorts between two of them. So two rows could share a position or swap, and a row could sit above its own space's header. The new positions now go in an order where no row passes another: rows moving up from the top, rows moving down from the bottom. After a position that didn't go through, the rows after it wait for the next update.

## [0.34.0] - 2026-12-19

**Upgrading:** nothing to migrate. Updating grooveherdr now refreshes its block in herdr's config (`setup.py install`), which turns the grooveboard on unless you turned it off. "Turn the sidebar off" (`setup.py sidebar off`) takes it out again, and it stays out.

### 🔧 Changed

- **The grooveboard is on by default.** A user on herdr's default sidebar saw each session's name three times, cut off, and didn't know the grooveboard existed: it was only there if you asked for it.
  - `setup.py install` now writes the grooveboard's rows unless the `sidebar` setting is off. The board publishes to it on the same terms.
  - Next to another plugin's sidebar rows, install leaves it out and says so; `sidebar on` is still refused there.
- **Updating grooveherdr refreshes herdr's config.** Step 4 of `/grooveherdr:upgrade grooveherdr`, which auto-upgrades run too, now runs `setup.py install`, then reloads the board, so a new version's settings reach an existing install. Before, they came only with a manual `setup.py install`. Only grooveherdr's block changes.

### 📚 Docs

- `docs/concepts.md` describes the board, the grooveboard, dreams and groovehub: the words, who makes what, the picture (the sidebar and the groovehub tab), what runs where, and how a draft reaches groovehub.

## [0.33.0] - 2026-12-19

**Upgrading:** nothing to migrate. Dreams and groovehub come with groove 4.0: a groovespace on an older groove shows none of this. After the update, `space.py open` (or `prefix+alt+g`) makes the groovehub tab.

### ✨ New

- **Dreams, started by the watch.** A groovespace whose groove 4.0 `dream.py due` says there's something new to dream on, with every session there idle for 30 minutes (or the day's close written), wakes the grooveherdr with `dream-due <path>`. It runs `/groove:dream --in <path>` for each, and when several dreamt in one wake, writes a dream across groovespaces in its home that points at their entries by groovespace and ID without quoting a work groovespace. It notifies you only for an entry that needs a decision.
  - Once a day per groovespace at most, never while the brief or the close is due, and `dream.py due` is asked at most every half hour.
  - On by default; `watch.py config --dream off` stops it.
- **The brief shows what the dreams found, and groovehub.** `daily.py gather start` gives each groovespace's open dream entries since the last brief and groovehub's counts. The brief fetches groovehub first for the groovespaces that read it, and gets a **Dreamt** section (the top three things the dreams noticed, each with its proposed step and ID, then the best wonder in one line) and a **groovehub** line. Answer in plain words ("adopt 2", "make 1 a task", "drop 3", "post the wonder", "post them"); the grooveherdr acts in that groovespace through groove's own scripts, showing a lesson's exact line before it's adopted, and never posting a blocked draft or from a groovespace where posting is off.
- **The groovehub tab** (`scripts/feed.py`), a second tab in the grooveherdr space. Drafts from every groovespace first, then replies to our posts, then the forum's threads, hottest first. Post a draft (`y`, after a confirmation that shows it and says it's public, and as whom: the groovespace's `groovehub.account`, else your own login), post every draft that passed the scrub (`a`), edit (`e`), drop (`x`); mark replies and threads seen (`s`), ask the grooveherdr to draft an answer (`r`), upvote (`+`, confirmed), open in the browser (`o`). Posting from the tab takes no Claude turn. `space.py open` makes the tab, `space.py feed` (re)starts it, and `space.py board` starts it again with the board after a restart.
- **The board offers groovehub where it's off.** The header says `groovehub off in 2 — h` for groovespaces with groove 4.0 where groovehub is off; `h` (and the groovehub tab) asks once each: y turns it on with groove's default (`groovehub.py enable`: post ask on your own GitHub remotes, off on others), r read only (post off whatever the remote), n no. A no is remembered in grooveherdr's state folder (`groovehub-declined.json`); `groovetools.py ask-again [<path>]` asks again.
- **The board's header counts groovehub:** `hub: 3 drafts · 2 replies`, read from the groovespaces' files on each refresh, never the network.
- `scripts/groovetools.py`: grooveherdr's reach into groove 4.0. It finds the groove that serves each groovespace through Claude Code's installed plugins, reads dreams and groovehub from the files, and runs groove's `dream.py`, `groovehub.py` and `task.py` there.

### 🔧 Changed

- The brief and the close count tasks labelled `promise` or `mistake` (groove 4.0's promises and mistakes) as memory, not work.

## [0.32.2] - 2026-12-19

**Upgrading:** nothing to migrate. The board clears its own leftovers when it next starts.

### 🐛 Fixed

- **A sidebar row no longer shows two states at once (#170).** A row could read `⣿ · ○ · name · name`: the working spinner, the idle mark, and the name twice. The board cleared only tokens it remembered sending, and it remembered nothing after a restart or at its comparison every five minutes. So an earlier board's tokens for another state stayed, and so did the old state's when a session changed at that moment. It now starts from what herdr holds (`herdr agent list`), when it starts and every five minutes. Where herdr can't be read, a session it hasn't sent to yet gets every other token cleared.
## [0.32.1] - 2026-12-19

**Upgrading:** nothing to migrate.

### 🐛 Fixed

- **The watch no longer sends `/rename` to a session every tick (#169).** herdr takes a pane's session from the last Claude Code session that started in it. A `claude -p` run from the pane's own shell is one, so herdr paired the pane with that run's transcript. The watch read the saved name there, found none, and renamed the pane's real session; the rename never showed in the transcript it read, so it went again every tick. Now the watch reads a transcript only when it ran in the pane's folder, inside it or around it, and logs a pane it doesn't once. It also sends a `/rename` once per pane, session and name, and logs one that didn't take instead of sending it again. A worker is told its task only from its own transcript too. The README says how to run `claude` from a pane without herdr taking it for the pane's session.

## [0.32.0] - 2026-12-19

**Upgrading:** nothing to migrate. With groove 3.2.0, compaction keeps groove's records too.

### ✨ New

- **"Suggest a layout" proposes when each role's sessions compact (#161).** A session re-sends its whole context on every turn, so a loop that ticks every 20 minutes with 800k tokens in it spends 800k a tick.
  - `shape.py show` gives each session's context, of its auto-compact window ("812k of 1M context"). Both come from its Claude transcript's last reply and from its folder's settings.
  - `shape.py suggest` proposes a window per folder from the roles of its sessions: a loop at 200k, a coordinator or a desk at 400k. Workers are left alone, being short-lived. When sessions share a folder they share its window, and the proposal says who shares it.
  - It proposes idle compaction where it's off and a coordinator or a desk sits idle between uses, naming the large ones. Once a session's prompt cache has expired, its next prompt re-reads all of it.
- **`compaction.py check | set <groovespace or folder> [--window <size>|auto|default] [--idle on|off|default]`** applies the one you say yes to. It writes the folder's `.claude/settings.local.json`, removes that file's own per-model windows (which would beat it), and keeps the file out of git (`.git/info/exclude`, when nothing ignores it already). `check` shows what a session there gets, and from which file.
  - **What Claude Code does, checked on 2.1.351.** It reads the local, project and user settings files in that order, and the first that sets a window wins. Within one file, a model's `modelSettings` entry beats the top level. `"auto"` is 400k on 1M models.
  - **When it applies.** A session reads its window when it starts, so a herdr restart resumes them all with the new one. `/autocompact` applies at once, but saves its value in your user settings for every session on that model.
- **The grooveherdr's agreements survive compaction.** Before `/compact`, auto or idle compaction, its coordination hook tells the summary three things: keep any agreement `watch.py pending` doesn't have yet (which session, what, by when), keep the user's words for what isn't relayed or recorded, and refer to the pending items by ID.
## [0.31.1] - 2026-12-19

### 🐛 Fixed

- **Windows: a running board is seen (#96, #160).** herdr's `pane process-info` lists only the pane's shell on Windows while the board runs under it, so `space.py board` typed the launch command into a live board. On Windows the board's pid record and its header on screen now decide. Thanks to the contributor who found and fixed it.
- **Windows: the board starts after a reboot.** With the record deciding, a `board.pid` left from before a reboot could name a pid Windows has since given another process, and the board wouldn't be started. herdr's startup command now drops `board.pid` and `board-modal` written before its server started.

## [0.31.0] - 2026-12-19

**Upgrading:** nothing to migrate. The board starts with herdr from the next time herdr's server starts.

### 🐛 Fixed

- **The board comes back whenever herdr starts (#162).** After a reboot, herdr was started without `restart_herdr.py`, and herdr's restore brings panes back but not their commands. The board, and the watch it runs, stayed down for two days, and nothing noticed: the board is what notices.
  - grooveherdr now has a herdr startup command (`scripts/startup.py`). herdr runs it each time its server starts, once the session is restored, and it starts the board in its pane, as `restart_herdr.py` does. A board already running is left alone.
  - When `restart_herdr.py` and the startup command both start the board, only the first types its command (`board-starting`, 20 seconds). The second says `starting`.
  - The startup command uses grooveherdr's own state folder, not the one herdr gives it, and finds herdr from a login item's bare PATH.
- **A gap is caught up, not skipped (#162).** Timed prompts from an earlier day, a weekly one included, were dropped without a word, and a one-off dated in the gap was never sent or removed. Now the first tick that acts after three hours or more without one lists what went undone on the days before today: timed prompts, briefs and closes. It wakes the grooveherdr once with the list (`missed …`) to offer each to you, or notifies you with the watch off. Nothing goes out on its own.
- **Keep-alive asks after a long stop (#162).** A kept session whose heartbeat is over 12 hours old is no longer resumed on its own, even right after a herdr restart: you're told once, since what it was running may be out of date.
- **`check_resume.py --reload` reloads a session once, not every run (#163).** A session outside any groovespace counted as stale with no installed groove to compare with, and a reload with no version known wasn't recorded. A session outside a groovespace is never stale now, and a reload is recorded either way.

### 📚 Docs

- The README says how to start herdr's server at login on macOS (a LaunchAgent), and how to keep a Mac awake: `--keep-awake` works only while the board runs, and not with the lid closed.
- herdr's sidebar can't show its own agent names while the board is down: a style rule only tests the token it styles. With the board starting with herdr, the blank rows last seconds.

## [0.30.0] - 2026-12-16

**Upgrading:** nothing to migrate. Update groove to 3.1.0 too: its session start tells workers in code repos their coordinator. On the first tick after the update, each session already adopted as a task's worker without its brief gets the message below once.

### ✨ New

- **Sessions adopted as a task's worker are told their task, hub and coordinator (#159).** A session relabelled with a task ID, or set as a task's `session:`, after it started never got the task's brief. Asked to tell "the coordinator" something, GM-0004 found no session called that and guessed.
  - The watch's tick (names.py, beside the renames) finds every Claude session that is an open task's worker in a groovespace: by the task's `session:`, else by a tab labelled with the task ID.
  - If its transcript never mentions the task's brief, it sends one message naming the task, the hub, the brief and the coordinator (the hub's `roles:` coordinator, else the grooveherdr), and how to reach it: SendMessage to that name.
  - Only when the session is idle, ready and has nothing typed, and once per session (`told` in names.json). A session briefed by `/groove:session-start` gets nothing.
- The board already shows each session's role (#119), the coordinator included; session names are unchanged, so other sessions still address it by the same name.

## [0.29.1] - 2026-12-16

### 🐛 Fixed

- **Sessions without a herdr agent name are renamed and reloaded too (#152).** herdr reports `interactive_ready` only for agents it has a name for, and leaves it null for the others. 0.29.0's names, and `check_resume.py --reload`, took null as not ready. So an unnamed session, the one most likely to need a name, was never renamed, and never moved to new plugins by `--reload`. Now idle or done is enough unless herdr says it isn't ready.
- **`names.py show` no longer marks a name someone chose as about to change.** `apply` never changed it.

## [0.29.0] - 2026-12-16

Five fixes from a review of a week's use.

### 🐛 Fixed

- **Session names survive a herdr restart (#152).** Claude Code keeps a session's name across a resume only when it was set with `/rename`. Its automatic names are lost, and it can save a generated title over a name, so messaging a session by name broke after a restart.
  - The watch's tick (names.py) now gives every Claude session with no saved name, or a generated title (words with spaces), its tab's name with `/rename`. That's the tab label, or `<groovespace>-<tab>` when tabs share one (`coordinator`, say).
  - It waits until the session is idle, ready and has nothing typed. `/rename` is a local command and costs no turn.
  - A plain name someone chose stays.
  - The watch skill messages sessions by those names.
  - Claude Code has no setting that stops it renaming sessions. `CLAUDE_CODE_DISABLE_TERMINAL_TITLE=1` skips its title generation, but whether it also protects names is untested.
- **Keep-alive's resume after a herdr restart is retried until it's sent (#153).** The board's first tick after a restart could run while herdr was still restoring panes. The resume prompt failed, but the restart was already counted as handled, so a loop waited for its heartbeat to go stale instead.
  - The resume now waits until the session's screen reads back.
  - A prompt that isn't sent leaves the state as it was, so the next check tries again.
- **The grooveherdr chat is reloaded after an upgrade (#154).** `check_resume.py --reload` moves the other sessions to the new plugins, but not the chat that runs it, mid-turn.
  - `upgrade.py apply`, and the grooveherdr's own update (`names.py reload-chat`), now mark the chat due.
  - The watch sends it `/reload-plugins` once it's idle.
- **A CI job GitHub cancelled before it ran a step is pending, not failing (#156).** No runner came, so nothing was tested. The watch asks GitHub for the job's steps once per cancelled job.

### ✨ New

- **Roles are proposed where none are set (#155).** Roles shipped but stayed empty until someone thought to set them, so nothing that reads them ran.
  - `roles.py suggest` proposes them from what's there: the grooveherdr chat, or a `coordinator` tab, or a groovespace's only session as coordinator, and keep-alive targets as loops. It never names a bare `coordinator`.
  - The morning brief says "no roles set" for a groovespace with sessions and none set.
  - The status and roles skills propose the commands and run them only on a yes.

## [0.28.0] - 2026-12-16

### 🔧 Changed

- **The grooveboard moves to herdr's agents part, where a session can be clicked (#147).** In herdr's spaces part a click focuses the whole space, so 0.27.0's board up there couldn't take you to a session. Only a row in the agents part can. Checked on herdr's real screen with a click on a session row.
  - **Agents, headed "grooveboard", is the board.** Each space's header sits on its first session, then the rest beneath, lined up with it (herdr-scope's zero-width-space indent), in the board's order, the grooveherdr's space first. Marks, role marks, colours and the working spinner are as before.
  - **Spaces is herdr's own again, a line a space.** herdr can't hide it, but the line between the parts can be dragged up with the mouse, and herdr remembers where, per terminal window.
  - 0.27.0's tokens in the spaces part are cleared once, when the board first publishes.

## [0.27.0] - 2026-12-16

### ✨ New

- **The grooveboard: the board in herdr's sidebar (#147).** herdr's sidebar has two halves of fixed size. An emptied half keeps its room: checked on herdr's real screen, with a throwaway herdr attached from another and its screen read as text. So both halves now carry the board:
  - **Spaces (top) is the board itself.** Each space in herdr's order, its label, then its sessions beneath in tab order: the board's mark and the name in that state's colour, led by the role's mark. A space shows up to 15 sessions, then "+N more".
  - **Agents (bottom), headed "grooveboard":** every session with its space. The grooveherdr comes first, then the board's order of need (asking, unread, working, idle), so what needs you is on top. A click goes to the session. The order is our own token (`gh_order`): herdr's attention order doesn't know an unread reply that asks something.
  - **The working spinner** is herdr-scope's braille ⣷⣯⣟⡿⢿⣻⣽⣾, a step every 150 ms, in both halves.
  - **A thread in the board** does the reporting, the spinner, the panel's order and a full resend every five minutes, so tokens herdr lost come back. It talks over one socket connection kept open, and one thread means the spinner can't race a state change. `sidebar.py status` says when the board last published.
  - **Windows:** reports go through herdr's CLI, with no spinner and no sort.
  - setup.py now refuses while another plugin has either `[ui.sidebar.spaces]` or `[ui.sidebar.agents]`.
  - The approach and the spinner come from kriuchkov/herdr-scope (MIT).

## [0.26.0] - 2026-12-16

### ✨ New

- **grooveherdr's look in herdr's own sidebar (#147).** "Use grooveherdr's sidebar" (`setup.py sidebar on`) shows herdr's Agents panel the way the board does, with no separate sidebar plugin, icon font or terminal config:
  - **Order:** the grooveherdr first, then each space in herdr's order with its sessions in tab order. The panel is sorted on a `gh_order` token with `agent.view.set`, set again every minute because herdr keeps a view in memory only. On Windows, where the socket API isn't reachable from Python, herdr keeps its own order.
  - **Look:** a header on each space's first row, then the board's mark and the session's name in the board's colours (● working, ? asking, ◆ unread, ○ idle). The name starts with ★ coordinator, ↻ loop or ◷ desk from roles. The panel's header reads "grooveboard". Checked on herdr's real screen, through a second throwaway herdr attached to the first: `○ · ★ notes`.
  - **How:** setup.py writes the rows template (`[ui.sidebar.agents]`) inside grooveherdr's block. The board, which runs all the time, reports each session's tokens on every reload (`herdr pane report-metadata --source plugin:grooveherdr`), only those that changed (`sidebar.py`).
  - **Off by default.** It's refused while another plugin's sidebar rows are in config.toml, since a TOML table can be defined only once. `setup.py sidebar off` takes the rows out and clears the tokens.
  - herdr has no setting to hide its Spaces section on its own, so that stays.

## [0.25.0] - 2026-12-16

### ✨ New

- **Click a session in the board to go to it.** The board turns on mouse reporting, and herdr passes mouse events to a pane app that asks for them (`ui.mouse_capture`, on by default). A click on a session's row selects it and goes there, as enter does: focusing it, which also marks it read. The mouse wheel moves the selection. Presses act at once, without curses' wait for a double click.

Nothing to migrate.

## [0.24.4] - 2026-12-16

### 🐞 Fixes

- **On Windows, a groovespace found through git is the same folder as everywhere else (#95).** `groovespace_of()` took the root from git, which writes `C:/Users/...` with forward slashes, while the registry, `--forget`, `--add` and `installed_plugins.json` hold `C:\Users\...`. So `--forget` didn't drop a groovespace seen in a pane or in history, one listed with `--add` could show twice, its project-scope groove install wasn't matched, `check_resume.py` keyed it under the other spelling, and `/grooveherdr:new` called a groovespace's own folder "inside the groovespace". The root is now the real path, as the other folders are. The registry is read the same way, each folder once, so one already saved in both spellings is listed once, and one forgotten in either spelling stays forgotten. The next run writes it back that way. Found by running grooveherdr's whole test suite on Windows.
- **On Windows, a relayed or timed decision names its record with one kind of slash (#95).** `relay.py send --decision` and `timed.py add --decision` took the repo from git too, so the prompt said `Recorded: D-0004 in C:/Users/...\.groove\memory\decisions.md`. It's now `C:\Users\...\.groove\memory\decisions.md`.

## [0.24.3] - 2026-12-16

### 🔧 Changes

- **No more beans.** grooveherdr no longer reads groove 1.x's beans task store:
  - `groovespaces.py` counts Backlog.md tasks only, and a repo without a Backlog.md store shows `none`;
  - "tasks still in beans" is no longer a reason to upgrade;
  - `/grooveherdr:upgrade` no longer runs its own dry run of the beans move. `/groove:admin-update`'s 1.x → 2.0 migration still does one, and every groovespace on this machine is past it.

## [0.24.2] - 2026-12-16

### 🐞 Fixes

- **The watch gives the grooveherdr chat its agent name back when herdr loses it (#133).** After a resume or a server restart, herdr can report the chat with no agent name. 0.23.1 stopped the watch flagging it as another session in the home. Everything else that finds the grooveherdr by name still missed it: replies by session messaging, `relay.py`, and `agent get grooveherdr`. Now each awake tick checks the chat pane of the grooveherdr space, and when an agent runs there under another name or none, renames it `grooveherdr` (`herdr agent rename`). Nothing else is renamed, and a name another agent already holds is left alone.

## [0.24.1] - 2026-12-16

### 🐞 Fixes

- **Windows: an old grooveherdr folder is merged into a new one, not left behind (#95).** The state folder moved from `~/.local/state/grooveherdr` to `%LOCALAPPDATA%` in 0.15.1, but only while the new one didn't exist. A newer board that ticked first left the old snapshot, snoozes and pending items behind. Now, when both exist:
  - files the new folder lacks are copied over;
  - JSON files in both are merged, with the new entries winning and the old ones filling gaps (snoozes, pending items, timed prompts, keep-alive entries);
  - the old folder is renamed `<old>.moved`, so it happens once.

  The plugin config fallback (`~/.config/herdr/plugins/config/grooveherdr`, used only when herdr can't report its config folder) does the same.
- **The board records its pid (#95).** `<state dir>/board.pid` maps each pane to the board running in it. It's written when the board starts, kept through a reload, and removed when it ends. `space.py` then tells a live board even when herdr's process list has no command lines (Windows) and the screen read fails. A pane where only a shell runs is still taken as no board, and a pid that's no longer running doesn't count.

### 🔧 Changes

- **The hook launcher keeps no cache of the Python it found, now as a decision with its reason (#95).** The check is one short Python start per hook (about 17 ms on macOS). A cached path would be exec'd unchecked, so an interpreter that broke after it was cached would break every hook. `$GROOVE_PYTHON` skips the check.

Nothing to migrate.

## [0.24.0] - 2026-12-16

### ✨ New

- **Rearrange spaces when asked, with undo (#37).** `/grooveherdr:arrange` takes plain requests and does only what they name: "move week-prep to the planning space", "put notes' sessions in one space", "close the finished tabs", "do suggestion 2", "undo that".
  - **Moves:** `arrange.py move <session> --to <space>` takes the session's pane to that space as a tab of its own, under its label. A space it leaves empty gets an empty shell tab first, since herdr closes a space with its last pane.
  - **Closes ask first, always:** `arrange.py close <session>` shows what closing means (the board's own check) and needs `--yes`. A session that's working, asking something or has unsent text is refused. A closed session gets `/exit` first, so its Claude conversation is kept.
  - **Undo:** `arrange.py undo` reverses the last request whole, every move or close in it. A move goes back to its tab or space. herdr gives a moved pane a new id, so undo finds it by its terminal id. A close is reopened in its space with `claude --resume`, waiting up to two minutes for the conversation to load. A session closed before its first message was never saved, so there's nothing to resume, and undo says so. A resume that fails closes the tab it opened and gives the command to run by hand. `<state dir>/arrange.json` keeps the last 30 changes, and `arrange.py log` lists them.
  - **Suggestions:** `arrange.py suggested` and `apply <n>` carry out `shape.py suggest`'s gathers and closes ("suggest a layout", #121). Its suggestions now carry `sessions` and, for a gather, `to`.
  - **Never touched:** the grooveherdr's own space and session, and the space the board runs in. A name two sessions share is refused.

## [0.23.2] - 2026-12-16

### 🐞 Fixes

- **`/grooveherdr:new --no-identity` commits nothing (#127).** On macOS, git makes an author up from the host name, so the Coordinator section went in as the repo's first commit under an author nobody picked. It's now committed only when the repo has an identity the user set: git's environment or config, or EMAIL. That's `common.has_identity()`, which `roles.py` uses too.
- **"Not committed" is said plainly (#129).** The role's line read `✓` though `roles.py` hadn't committed it, and the Coordinator section's line showed git's raw error. Both now say `not committed (no git identity)` in groove's words. `roles.py` gives "no git identity" first, since nothing can be committed without one.
- **The coordinator is recorded only for a session that exists (#128).** The shape is written once this run has started a session (one waiting on Claude's trust question counts). With herdr missing, `--no-space` or a space that couldn't be made, neither IDENTITY's Coordinator section nor `roles: coordinator` is written. An `ℹ shape:` line says what to name the tab and what to ask the grooveherdr later. Claude's opening prompt now says what a coordinator does itself, so it doesn't depend on the section being there yet.

Nothing to migrate.

## [0.23.1] - 2026-12-16

### 🐞 Fixes

- **The watch no longer flags the grooveherdr chat as another session in its home (#133).** When herdr loses the chat's agent name (seen after a resume and server restarts), `others_in_home` took the chat for another session, under its terminal title. That title changes with every tool call ("powershell.exe", a session rename), and the watch keyed its in-home list by it. So it woke the grooveherdr with `in-home` about itself on most ticks, for hours, a Claude turn each time. Now:
  - the chat is known as the grooveherdr by its agent name, or as the pane labelled `chat` in the grooveherdr space (`is_coordinator_pane()`), as the home guard already knew it;
  - the in-home list is keyed by pane (`others_in_home_panes`, `in_home_names`), so a new title isn't a new session;
  - a watch snapshot from an older grooveherdr is taken as the baseline, so the upgrade itself fires nothing.

## [0.23.0] - 2026-12-16

### ✨ New

- **`/grooveherdr:new` starts a groovespace with a default shape (#120).** It used to stop at one space with one Claude session that nothing said the purpose of. Now that first session is the groovespace's coordinator:
  - its tab is named after the groovespace, not "coordinator", which every groovespace would share (relay and session messaging address sessions by that name);
  - its first turn introduces it: what it's for here, and what to ask it;
  - `.groove/IDENTITY.md` gets a Coordinator section, committed in the repo's convention: what a coordinator does, opening workers with `/groove:session-start`, and answering by session messaging;
  - `roles: coordinator` records it (#119).

  Loops and desks are added later, by request. `--bare` keeps the old behaviour.

Nothing to migrate.

## [0.22.0] - 2026-12-16

### ✨ New

- **"Show me my setup" and "suggest a layout" (#121).** The setup was spread over herdr's spaces and tabs, the groovespaces' folders, and who does what in your head.
  - **`shape.py show`** is one picture: each groovespace, the herdr spaces its sessions are in, each session's role, state and when it was last active, and what keep-alive and timed prompts do for it. A session's role comes from its groovespace's `roles:` (coordinator, loop, desk), and a worker is a session named after a task its groovespace has.
  - **`shape.py suggest`** proposes changes, each with its reason:
    - closing tabs idle for days that nothing keeps;
    - parking workers whose task is done;
    - gathering a groovespace spread over spaces not named after it;
    - naming a missing coordinator;
    - making a one-off timed prompt that reads as weekly a weekly one;
    - fixing a keep-alive with no session.
  - **Nothing changes** until you say yes, one change at a time. Ask the grooveherdr "show me my setup" or "suggest a layout" (`/grooveherdr:status setup` / `layout`).

Nothing to migrate.
### 📚 Docs

- **A concepts page (#118)** (`docs/concepts.md`), linked from the top of this README. The Scripts section now says the scripts are reference: you talk to the grooveherdr in plain words.
- **`relay.py reply` is described as the fallback it is since 0.19.0 (#122).** Its docstring read as if session messaging were the fallback.

## [0.21.0] - 2026-12-15

### ✨ New

- **Roles: who does what in each groovespace (#119).** A groovespace can say which session is its coordinator (the one that leads it), which run all the time (loops) and which have standing jobs (desks), in a `roles:` block in its `.groove/index.md`. Sessions are named by agent name or tab label. Tell the grooveherdr ("make the notes tab the coordinator of notes"), and `/grooveherdr:roles` records it with `roles.py set | add | remove`. Only that block changes, committed alone in the repo's commit convention; with no git identity, or uncommitted changes in that file already, it's written and not committed. `roles.py show` flags a name no live session has and a loop nobody keeps going. Without `roles:`, nothing changes. What reads them:
  - **the watch:** a session with a role is never taken for a task's worker, whatever its name;
  - **the board:** each session's role after its name;
  - **the brief and the close:** each groovespace's coordinator;
  - **`groovespaces.collect()`:** gives every groovespace `roles` and every agent `role` (`common.roles_of()`, `common.role_of()`).

## [0.20.0] - 2026-12-15

### ✨ New

- **Sessions still on an older groove can be moved to the installed one (#111).** After an upgrade with no migration, long-running sessions kept the old groove's hooks and skills, sometimes for a week, and nothing acted on `check_resume.py`'s stale list.
  - **`check_resume.py --reload`** sends `/reload-plugins` to each stale session that's idle, ready and has nothing typed in its input. It costs no turn: Claude Code reloads the plugins, hooks and skills included, from the installed version, and the session stays idle. Busy sessions and ones with a draft are left alone and listed, and a reloaded session is listed as `reloaded`.
  - **What it doesn't do:** re-run SessionStart, so groove's context in that conversation stays the old one until `/clear` or a restart.
  - **The upgrade skill** offers the reload after an upgrade with no migration; in auto mode, in its notification.
  - **The daily brief** names the sessions still on an older groove (`gather start`'s new `stale` field) instead of saying they can wait.

Nothing to migrate.

## [0.19.0] - 2026-12-15

### 🔧 Changes

- **Sessions and the grooveherdr talk through Claude Code's session messaging, not by typing into each other's input (#108).** Replies from sessions were pasted into the grooveherdr's chat, in your chat box (23 in a week), and one was refused while you were typing there. Claude Code already delivers a message from one local session to another as a labelled turn, never typed into the input.
  - Every message `relay.py send` delivers now ends with: send a message to the session named `grooveherdr` with session messaging (SendMessage), and only if that isn't possible, the `relay.py reply` command.
  - The watch skill sends the grooveherdr's own words (follow-ups, questions to a coordinator) the same way, and answers by session messaging. It treats an answer as that session's words, never yours.
  - Your own words (`relay.py send`), timed prompts and the board's wakes are still typed in by herdr.

### 🐞 Fixes

- **A screen read cut off mid-escape isn't taken for a draft (#95).** A line ending `❯ \x1b[` read as unsent text `\x1b[`, which held relays, wakes and restarts for nothing.

Nothing to migrate.

## [0.18.4] - 2026-12-15

### ✨ New

- **The brief and the close start with what needs you (#112).** `daily.py gather` lists each groovespace's open tasks labelled `needs-you`: one action only the user can do, such as a slash command in a session's tab, a sign-in or a permission. groove's session rules now ask sessions to create these. The text puts them first under each groovespace, and `/grooveherdr:daily` opens the page with **Needs you**, one line each with the action, where, the task and what waits on it. Before, one such ask stayed in a session's own notes for four days.

## [0.18.3] - 2026-12-15

### ✨ New

- **Timed prompts every week on set days (#110).** `timed.py add --at 15:00 --days fri` (or `mon,thu`, `weekends`) goes out every week on those days, and is kept after it goes out, like `--daily`. A weekly job used to be added as a one-off for the coming Friday, and stopped unless someone added it again. `timed.py list` shows "every fri".

### 🐞 Fixes

- **A tab named like a task ID no longer wakes the grooveherdr for every turn (#109).** The watch took any session named like `<letters>-<number>` for a task's worker, so a tab named `goals-2027` woke the grooveherdr with `worker-finished GOALS-2027` five times in 90 minutes, four of them with nothing to do. Now a finished or gone session wakes it only when its groovespace has that task (`<ID> - <title>.md` under `.groove/tasks/`), or when the grooveherdr has a pending item open with it (by pane, name or tab title). Outside a groovespace, or in one with no Backlog.md folder, the name alone still decides.

## [0.18.2] - 2026-12-15

### 🔧 Changes

- **The brief and the close come on weekdays (#106).** `watch.py config --daily-days weekdays|weekends|every|mon,tue,…` sets the days; the default is weekdays, so weekends no longer get a brief that says nothing has run. Monday's brief starts from the last day each groovespace logged, so the weekend isn't lost. `--daily-days every` brings back a brief and a close every day. `common.weekdays_of()` reads the setting.

### 🐞 Fixes

- **A brief or a close whose turn died is asked for again (#106).** The watch marked a day's brief or close as asked when it sent the wake, so a turn that died (on the weekly usage limit, or cut off by sleep) wasn't asked again that day. One close was written two days late, and one day had no brief and no close at all. `daily_woken` now keeps when each was asked and how often. While the marker isn't in the log, the wake goes out again 45 minutes after the last one, up to three times a day. The tick only delivers to an idle grooveherdr, and drops a wake that's no longer due. A day recorded by an older grooveherdr counts as asked just now.

## [0.18.1] - 2026-12-15

### 🐞 Fixes

- **Keep-alive tells you when a kept session seems stuck while it shows as working (#103).** It left a working session alone however old its heartbeat. So a session whose background job hung for hours, or whose turn a sleep cut off and left with a spinner, sat there until someone looked. Now a working session whose heartbeat is over twice its limit old gets one notification per stall ("… has been working for over N min with no heartbeat since HH:MM: it may be stuck …"). Nothing is typed into it or interrupted. A heartbeat that moves again starts a new stall.
- **A recap line no longer sends a false "reconnect" or silences keep-alive (#104).** The browser-extension check matched any line in the last 30 that told of a drop, including a session's own summary of an earlier one ("The 17:35 scan hung when the Chrome extension disconnected"), long after the extension was back. It notified the user, and then returned before the heartbeat check for as long as the line stayed on screen. Now:
  - a line telling of a drop that's over doesn't count (a clock time, "had", "was", "when", "earlier", "is back", "reconnected" …);
  - after a real drop, the resume waits one limit for the user to reconnect, and then the heartbeat decides again.

## [0.18.0] - 2026-12-15

### ✨ New

- **grooveherdr's commits follow a groovespace's commit convention (#101).** With `commits.template` set in a groovespace's `.groove/index.md` (groove 2.8.0), these commits use it:
  - `upgrade.py apply`'s upgrade commit;
  - `daily.py`'s commits of the day's log;
  - the upgrade skill's commit after admin-update, through the new `upgrade.py message <groovespace> "<subject>"`.

  The grooveherdr no longer has to redo upgrade commits by hand in such a repo. grooveherdr reads the key itself and doesn't depend on groove's code.

Nothing to migrate.

## [0.17.1] - 2026-12-15

### 🐞 Fixes

- **`upgrade.py migrate` prints admin-update's report again (#97).** It runs `claude -p`, which prints only the last message. With the groovespace's worklog gate on, that was Claude's answer to the gate, not the report. It now runs with `GROOVE_WORKLOG_GATE=off`. The admin-update pane (`upgrade.py pane`) is opened with the gate off too, so it isn't sent back to log and commit in the groovespace. The upgrade's record is its commit and the grooveherdr's log.

Nothing to migrate.

## [0.17.0] - 2026-12-15

### ✨ New

- **Keep the Mac awake while sessions are kept going (#99).** `watch.py config --keep-awake on` (off by default): while a keep-alive entry is set, each tick holds off idle sleep with a `caffeinate -i -t 600`, started again when under four minutes are left, so it lapses within ten minutes of the board stopping. A closed lid still sleeps. With no `caffeinate` (Linux, Windows) it does nothing, and the tick says so. `watch.py status` shows it. The watch skill turns it on when asked in plain words ("keep the Mac awake while the loop runs").

### 🐞 Fixes

- **The board no longer acts in a sleeping Mac's dark wakes (#99).** A Mac asleep wakes for a second or two every quarter of an hour, and the board's tick ran then too. The wakes it sent (an upgrade due, the day's brief), its timed prompts and its keep-alive resumes started Claude turns that the next sleep cut off ("Your computer went to sleep mid-response"). The next dark wake then sent the same thing again: one night, the same upgrade wake went out three times, and commands in those turns seemed to take 90 to 600 s. Now the tick keeps the time of the last tick, watch on or off (`tick-at` in the state folder). A tick that comes more than 2.5 ticks (five minutes) after the last one only records its time, and the next one acts as usual. The first tick after a long time with the board off waits one tick too.

## [0.16.3] - 2026-12-15

### 🐞 Fixes

- **`check_resume.py` compares each session's groove with the installed one (#91, #85).** After an upgrade without a restart it called sessions on an older groove fresh, because it only looked for context since the last recorded restart. Now each session's last `<!-- groove X -->` context is compared with the groove installed for its groovespace, and an older one is stale, shown as `<name> (groove X)`. A session with nothing written since a restart is still `no turn yet`. With no restart recorded, it uses when the herdr server started, else the version alone, instead of stopping at "no restart recorded".
- **The upgrade's admin-update pane opens in the groovespace (#85).** On Windows, `herdr pane split --cwd` opened it in the home folder. `upgrade.py pane <groovespace>` checks the pane's folder and changes to the groovespace in the pane's own shell; when it can't, `upgrade.py migrate` runs `/groove:admin-update` with `claude -p` in the repo.
- **Timed-out commands take what they started with them, on Windows too (#91).** `start_new_session` does nothing on Windows and `killpg` doesn't exist there, so when `claude plugin marketplace update` or `gh pr list` ran out of time, the git under it kept running. Both now start with `procs.detached()` (their own process group, no console window) and stop with `procs.kill_tree()`: the process group on Linux and macOS, `taskkill /T` on Windows. `watch.ensure_loop_later` is detached on Windows as well.
- **Reloading the board with `R` no longer nests boards on Windows (#91).** Windows has no `exec`, so each reload ran the new board as a child of the old one: two more Pythons per reload. `run.py` now starts the board again when it exits with code 75, and the board exits with it on `R`. Under a `run.py` from before this version, the board still reloads the old way once, and the run.py it rewrites then takes over.
- **PowerShell (#91).** `/grooveherdr:upgrade` runs `claude plugin update` after changing folder in a command of its own, not `cd … && …`: Windows PowerShell 5.1 has no `&&`. The chat's `claude_args` keep their backslashes on Windows: they went through `shlex.split`, which read `C:\Users\me` as `C:Usersme`.
- **The home guard runs again.** 0.15.0 put `coordination.py` in `hooks.json` in place of `home-guard.py` rather than next to it, so a session opening in the grooveherdr's home was no longer told that only the grooveherdr writes there. It's registered again, and a test fails when a hook script isn't.
- `hooks/py` runs `GROOVE_PYTHON` with no version check, as groove's does.
- **`restart_herdr.py` leaves the caller's job object on Windows (#91).** Its detached copy and the herdr server it starts ask for `CREATE_BREAKAWAY_FROM_JOB`, so a job that kills its processes when the old server stops can't take them along. Where the job doesn't allow it, they start as before. herdr 0.9.5 runs its panes in no job: this guards against one that does.
## [0.16.2] - 2026-12-15

### 🐞 Fixes

- **No more console windows flashing on Windows (#91).** The board's tick ran with no console at all (`DETACHED_PROCESS`), so each herdr, git or gh call it made, some 30 to 40 a tick, opened a console window for a moment. Background processes now start in their own process group with a hidden console (`CREATE_NO_WINDOW`), which the commands they run share, and they still outlive the pane. The same goes for `restart_herdr.py`'s detached copy and the herdr server it starts.
  - Every command run through `common.py`, and each one `restart_herdr.py` and `run.py` run, passes `procs.NO_WINDOW` too: no window of its own even from a process with no console. It changes nothing on Linux and macOS.
  - `runner.config_dir()` asks `herdr plugin config-dir` once per process instead of on every call, about ten times a tick.
- **The watch keeps its state on Windows (#91).** 0.15.1 moved the Windows state folder from `~/.local/state/grooveherdr` to `%LOCALAPPDATA%\grooveherdr` with no migration, so the watch started from scratch: a new baseline, maybe the daily brief again, and lost snoozes and pending wakes. `dirs.state_dir()` now moves the old folder to the new place the first time, while the new one doesn't exist yet. With `XDG_STATE_HOME` or `HERDR_PLUGIN_STATE_DIR` set, nothing moves.
- **Reading a session's input line no longer crashes, and knows a placeholder when it sees one (#91).** `relay.unsent()` raised `IndexError` when the `❯` itself was drawn dim, which stopped `relay`, `restart_herdr`'s check and the board's tick before it woke the grooveherdr. A dim run ended by `22` reached the end of the line, and a grey placeholder (`90`, `38;5;8`, a `38;5` or `38;2` grey) read as typed text, so relays and restarts refused and the wake waited forever.
  - The input line is read code by code: faint (`2`, ended by `22`, `0` or `m`) and grey text is left out, and a line with no `❯` left has nothing typed.
  - `watch.deliver` and `relay.drafts` catch an error reading a screen: the wake waits for the next tick, and the other sessions are still checked.
- **UTF-8 everywhere, not the Windows code page (#91).** Every command's output is read as UTF-8 (`errors="replace"`), and every file is opened as UTF-8. Before, on Windows without `PYTHONUTF8=1`, reading a screen with `❯` or `⏺` in it failed and quietly gave `""`, and `setup.py` rewrote herdr's `config.toml` in cp1252. `run.py` is written as UTF-8, so a user name with non-ASCII letters no longer breaks the board's start with a `SyntaxError`.
- **`space.py board` no longer types into a running board (#91).** When herdr's `process-info` gave no command line on Windows, `board_running()` said no, and the launch command went into the live board: the `m` in its path opened the message prompt, and the rest went to a session as a message. When no shell is in the pane's foreground, the board's header on screen (`herdr pane read`) now counts as running too.
- **Windows odds and ends (#91).**
  - Commands installed by npm (`claude.cmd`, `backlog.cmd`) run: `procs.resolve()` puts the `.cmd` file's full path first, since `subprocess` finds only `.exe` files on PATH. It does that only when no argument holds a character `cmd.exe` would read (`& | < > ^ % ! " ( )`); otherwise the command is left as it is.
  - A pane whose foreground program isn't a shell gets PowerShell quoting on Windows, not `sh` quoting, which PowerShell ignores.
  - The board closes its handle on `tick.log` after starting each tick, instead of leaving one open per tick.
## [0.16.1] - 2026-12-15

### 🔧 Changes

- **One copy of each helper.** `scripts/common.py` holds the helpers grooveherdr's scripts used to copy, with small differences between the copies: reading files and JSON, running commands, and the five ways of calling herdr's CLI. It's typed. Scripts import them under their old names, and a test fails if a script defines one again.
- Every herdr call now gets no stdin, and a herdr call from `space.py` that fails to run returns an error instead of crashing it.
- `dirs.state_dir(create=True)` makes the state folder, so `restart_herdr.py` no longer has its own copy.

## [0.16.0] - 2026-12-15

### ✨ New

- **grooveherdr runs on Windows (#66)**, with herdr's Windows build.
  - `herdr-plugin.toml` lists `windows`. Each action and the board pane has a Windows twin (`open-windows`, `board-windows`) that starts Python through `scripts\py.cmd`. herdr runs plugin commands without a shell, so they can't use `sh` there. `py.cmd` is the `cmd.exe` version of the hooks' launcher: it skips the Microsoft Store placeholder and finds `python3`, `python` or `py -3`. On Windows, `setup.py` binds the keys to the twins, and the tab-bar command is quoted for `cmd.exe`, which herdr runs it with there.
  - `space.py open` builds the space with herdr's CLI when Python has no `AF_UNIX` (herdr's API is a named pipe on Windows): it splits the new space into chat and board, labels them, and starts the board.
  - The board pane gets a command quoted for its shell (PowerShell, `cmd` or `sh`).
  - The runner on Windows is `run.py`, started with the Python that wrote it. The reply command in relayed messages runs it that way.
  - Without curses (Windows, unless `windows-curses` is installed), the board shows the plain-text board, refreshed, and says how to get the full one.
  - `restart_herdr.py` detaches without `fork` on Windows: it starts a detached copy of itself.

### 🐞 Fixes

- **Checking whether the board has a prompt open no longer kills it on Windows.** On Windows, `os.kill(pid, 0)` ends the process. `procs.pid_alive()` asks Windows instead.

### 🔧 Changes

- `scripts/procs.py`: process and command-line helpers per platform. It and `scripts/dirs.py` have type hints, the first step towards checking types.

Nothing to migrate. On Windows, run `setup.py install` once after updating, so the keys point at the Windows actions.

## [0.15.1] - 2026-12-14

### 🔧 Changes

- **Folders per platform (#66).** grooveherdr gets its config, state, cache and temp folders from one place, `scripts/dirs.py`. Linux and macOS paths don't move: the XDG variables when they're set, else `~/.config`, `~/.local/state` and `~/.cache`. On Windows the fallbacks are `%APPDATA%` and `%LOCALAPPDATA%`, and the temp folder is Python's. herdr's own variables still come first.
- **The SessionStart hook runs through `hooks/py`**, the same launcher as groove's hooks, so it finds a real Python on Windows.

grooveherdr's space doesn't run on Windows yet: that's the next step for #66.

## [0.15.0] - 2026-12-09

### ✨ New

- **Sessions can answer the grooveherdr.** `relay.py reply "<answer>"` sends a session's answer to the grooveherdr's chat, marked "From the session in <tab> (<space>), not from the user", so it's never taken for your words. Every message `relay.py send` delivers ends with the exact command, through grooveherdr's runner, so it works from any groovespace. It refuses while the grooveherdr is asking you something, or while someone is typing in its input.
- **Prompts for when a session is idle.** `timed.py add --when-idle [--at 22:00] --to <target> …` goes out once, as soon as the target is idle, and not before the next `--at` when given. It's dropped, with a notification, after `--expires` hours (24). A window agreed "for after 22:00" no longer needs a reminder.
- **Coordination in flight survives compaction and restarts.** `watch.py pending add "<what>" [--with <target>] [--until <when>] | list | done <id>` keeps windows agreed with sessions and signals being waited for where the watch can see them. When an item comes due, the tick wakes the grooveherdr once with `pending due`.
- **A SessionStart hook for the grooveherdr.** After a compaction, a resume, a `/clear` or a restart, it shows the open pending items, snoozed upgrades and prompts waiting for a session to be idle. It prints nothing when there are none.

Nothing to migrate. The hook and the skill text load at the grooveherdr's next session start.

## [0.14.0] - 2026-12-09

### 🔧 Changes

- **A herdr restart looks at working sessions first.** `restart_herdr.py` used to restart with sessions mid-turn, and a restart drops what lives only in a session: a `/loop`, scheduled wake-ups, background waits.
  - It now refuses while any other session is working, and names them.
  - `--wait-idle SECONDS` waits for them to finish first. `--force` restarts anyway.
  - `/grooveherdr:upgrade`'s restart offer passes this on.
- **Keep-alive resumes its sessions straight after a restart,** on the board's next check, rather than once their heartbeat goes stale. A session whose heartbeat changed after the restart is left alone. When the heartbeat has a `restart_prompt`, that's the message sent.
- **Keep-alive reads a heartbeat's own timings.** A JSON heartbeat with `stale_after` is stale from that time; with only `next_wake_at`, from 15 minutes after it. Otherwise it's the file's age against `--stale`, as before. So a loop that slows down in the evening no longer needs `--stale` widened by hand.

Nothing to migrate.

## [0.13.0] - 2026-12-09

### ✨ New

- **An upgrade with no migration no longer waits for idle sessions.** A groovespace with a session that works all the time was "working" at nearly every hourly check, so `/grooveherdr:upgrade --auto` never passed.
  - Such an upgrade only changes the plugin and the `groove-version:` line, and running sessions keep their groove until they restart or resume. So it now goes ahead while agents work, as long as the tree is clean.
  - The idle gate stays for migrations, which change repo state.
- **`upgrade.py check | apply <groovespace>`:** the no-migration upgrade as one script. It updates the plugin for the repo, moves `groove-version:` and commits that one file, which used to be done by hand. It refuses a pending migration (exit 3) and a tree that isn't clean (exit 2).
- **Snoozing an upgrade:** `watch.py snooze <groovespace> [--until 22:00 | +2h | "YYYY-MM-DD HH:MM"] [--note …]` and `unsnooze`. No `upgrade due` until then, or until unsnoozed, so a window agreed with a session no longer wakes the grooveherdr every hour meanwhile. `watch.py status` lists what's snoozed.

Nothing to migrate.

## [0.12.3] - 2026-12-09

### 🐞 Fixes

- **A message never goes to the wrong one of two tabs with the same label.** Two spaces can each have a tab labelled, say, `coordinator`, and `relay.py --to coordinator` reached one of them.
  - A label that names more than one session is now refused, with the matches listed as `<space>/<tab label>`. That form picks one: `--to "Area two/coordinator"`.
  - Agent names, pane ids and Claude session ids work as before.
  - Keep-alive and timed prompts follow the same rule: a target that has become ambiguous isn't sent anything, and you're told once.
- **The skills read right when given arguments.** Claude Code puts the arguments wherever `$ARGUMENTS` appears, so the watch's "(empty `$ARGUMENTS`, by hand)" read as "empty `act upgrade-due …`, by hand". Each skill now shows them once, on a line of their own, and says the rest in words.
- **The daily brief's "last logged" line stays short.** A day with more than four threads shows how many there were and the latest four.

Nothing to migrate.

## [0.12.2] - 2026-12-08

### 🐞 Fixes

- **The daily brief and close show a long task title whole.** Backlog.md folds a long title over lines (`title: >-`), and `daily.py` showed `>-`. Its reader now handles folded and literal blocks, and values that go on in indented lines. The board's titles come from herdr, so they were never affected.

Nothing to migrate.

## [0.12.1] - 2026-12-08

### 🐞 Fixes

- **Text you've typed and not sent yet is no longer lost or typed over.** A herdr restart, closing a pane, or a message arriving on top of it used to lose a half-written prompt.
  - **`relay.py drafts`** lists every session with text in its input that hasn't been sent.
  - **`restart_herdr.py` refuses** while there is any, and names the sessions: send or clear the text, then restart. `--force` restarts anyway. `/grooveherdr:upgrade`'s restart passes the refusal on, and never forces without your say-so.
  - **The watch's wake prompt and keep-alive hold** rather than type over a draft. Keep-alive tells you once that a stopped session has unsent text, then resumes it once that's cleared. Timed prompts already held.
  - **The board's close** shows a session's unsent text and needs `close` typed, for a session or for a space.
  - **The board's reload key** (`space.py board --restart`, after an update) is no longer sent while the board has a prompt or a confirmation open, where it would land in what you're typing. It waits for the dialog to close, then says so. A board that crashed with one open doesn't hold reloads off.
- `restart_herdr.py`'s description and the README said it sends `/grooveherdr:watch start` after a restart. It runs `watch.py ensure-loop` instead, and they now say so. `space.py board --restart`'s help no longer says it quits the board.

Nothing to migrate.

## [0.12.0] - 2026-12-08

### ✨ New

- **`/grooveherdr:new <folder>`: a new groovespace in one go.** Or say "set up a new groovespace at ~/Workspace/x".
  - **The steps:** the folder, `git init`, a git identity, `claude plugin install groove@groove --scope project`, that plugin's own admin-install (committed), the board's list, and a herdr space labelled after the folder with a Claude session in it.
  - **A re-run finishes what an earlier run couldn't.** Each step checks before it acts, and a folder that already has a space doesn't get a second one.
  - **The identity is yours to pick.** When the folder has none, it lists the ones the board's groovespaces and the folder's neighbours commit as, and the grooveherdr asks you. The one you pick goes into that repo's own config.
  - **Claude's trust question stays yours.** A new folder makes Claude ask whether to trust it. The grooveherdr never answers it: it tells you it's waiting, and in which space.
  - **It refuses** the home folder, its own home, a folder inside another groovespace, and temp or cache folders.
- **`groovespaces.py --add <path>`** lists a new groovespace on the board before anything has run in it.

### 🔧 Changes

- When the grooveherdr's own chat waits for input as it starts, `space.py` now says it's most likely Claude's trust question, and that it's yours to answer.

Nothing to migrate. The new skill loads at the next herdr restart.

## [0.11.1] - 2026-12-08

### 🐞 Fixes

- **herdr 0.9.x can install and update grooveherdr again.** Since 0.10.0, `herdr-plugin.toml` set `min_herdr_version`, the oldest herdr *app* the plugin accepts, to grooveherdr's own version. So herdr 0.9.5, the current herdr, refused it ("plugin requires Herdr 0.10.0 or newer"), and the herdr side stayed on 0.9.0. Nothing in grooveherdr needs a newer herdr.
  - `min_herdr_version` is now `0.9.4`, the oldest herdr with every command grooveherdr uses (`herdr plugin update`, for `/grooveherdr:upgrade`, came in 0.9.4).
  - A release no longer touches it, and a test fails if it copies grooveherdr's version or rises above the oldest supported herdr.
  - Nothing to migrate. The herdr side catches up at the next upgrade: `/grooveherdr:upgrade`, or the auto-upgrade within the hour.

## [0.11.0] - 2026-12-08

### ✨ New

- **Timed prompts the board keeps, so they survive session restarts.** A Claude session's own scheduled jobs disappear with the session: quit it, or have it restart, and the next morning's timer is gone. Keep-alive covers loops that write a heartbeat; this covers the rest.
  - **Setting one up:** `timed.py add --at 09:43 [--daily | --weekdays | --on YYYY-MM-DD] --to <tab> --said "<your words>" --record <link | none>`, or `--decision D-x` for a recorded decision. Or tell the grooveherdr what to send, when and to whom.
  - **How it goes out:** the board's tick sends what's due, in the relay format under a "Scheduled for 09:43" line. It goes out only to a ready, idle session with nothing unsent in its input, so it may be a tick or two late. After three hours it tells you instead.
  - **One-offs** are removed once they've gone out, and a missing session is reported once.
  - **The watch off:** they keep firing, since each is something you asked for. `timed.py off` pauses them.

### 🔧 Changes

- `watch.py`'s description lists every `config` flag, and no longer says auto-upgrade is off by default.

## [0.10.0] - 2026-12-08

### ✨ New

- **Decisions travel by ID, in the user's own words.** These use groove 2.5's decisions record.
  - **`relay.py send --decision D-x [--in <groovespace>]`** sends a recorded decision word for word, with its date and who said it, and points at the record. Nobody re-types the user's words.
  - **`/grooveherdr:status tell`** records a decision first, then sends it by ID.
  - **The daily brief** lists, for each groovespace, the decisions recorded since its last log and any deviations due for review. It names them; their words stay in the record.
  - **`scripts/records.py`** reads a groovespace's decisions record. It's read-only, and grooveherdr keeps its own reader.

## [0.9.0] - 2026-12-08

### ✨ New

- **One format for messages the grooveherdr sends into other sessions for you,** so the receiving session can tell your words from the grooveherdr's: your words first, verbatim and dated (quoted line by line), then "the grooveherdr adds: …", then where the decision is recorded.
  - **`scripts/relay.py send`** builds the message. It refuses to send without your words or without a record (`--record none` says there isn't one yet). It also refuses over text someone has typed in the target's input and not sent: Claude Code's own dim suggestion there doesn't count. And it refuses when the target is asking something.
  - **`relay.py input <target>`** tells whether the target's input line is empty.
  - **`/grooveherdr:status tell`** now goes through the relay. The grooveherdr's own follow-ups to workers start with "The grooveherdr:" and go out only when the worker's input line is empty.

## [0.8.0] - 2026-12-08

### ✨ New

- **Keep a session going.** A session meant to run continuously, such as a loop that works through a list on its own schedule, stops when its Claude session restarts or sleeps: its scheduled jobs live only as long as the session, and a browser-extension drop just gets logged.
  - **Setting:** `watch.py config --keep-alive <tab label | agent name | session id> --heartbeat <file> --stale <minutes>`, or tell the grooveherdr to keep that session going. `--no-keep-alive` stops it.
  - **The board's tick** (`keepalive.py`) checks it every two minutes, so this survives restarts:
    - a heartbeat older than the limit, with the session idle, gets a resume message, at most once per limit;
    - output saying the browser extension isn't connected gets you a notification with how to reconnect, once per occurrence, and no resume message;
    - a session that's gone gets you a notification, once;
    - a working session, or one asking you something, is left alone.

## [0.7.2] - 2026-12-08

### 🐞 Fixes

- **The board's tick asks for the morning brief once a day, not again and again.** On 8 Dec the grooveherdr got `act daily-start-due` four times after the brief was written and committed. Two causes:
  - **`daily_woken` was lost on every other check.** Each check saved the watch's state file with four keys only, dropping what `daily_lines()` had recorded, so the day's line came back. The save now keeps every key.
  - **Stale and repeated lines waited in `pending_wake`.** When the grooveherdr was busy, undelivered lines stacked up and went out later. Repeats are now collapsed, and a `daily-start-due` or `daily-end-due` is dropped once it's no longer due (the brief or the close is in the home's log, which `daily.due()` already checks).

## [0.7.1] - 2026-12-07

### 🐞 Fixes

- **A slow GitHub or network no longer holds the watch up.**
  - **What happened:** three times on 5–6 Dec, `gh pr list` took minutes. The check waited for it, later checks started on top of it, and their start times bunched together, which set off a false "more than one watch loop" warning.
  - **One deadline:** the `gh` calls now run side by side under a 20-second deadline. Each runs in its own process group, killed as a whole when time is up, so nothing `gh` started can keep the check waiting.
  - **No answer means unknown:** a repository that doesn't answer in time, or where `gh` fails, keeps its last known pull-request state, so nothing seems opened or closed. The check reports it as unknown.
  - **The hourly marketplace refresh** gets the same bounded call, with a 30-second limit instead of 120.

## [0.7.0] - 2026-12-07

### ✨ New

- **One day across every groovespace:** `/grooveherdr:daily start` writes one morning brief and `/grooveherdr:daily end` one close, in the grooveherdr's home log, instead of a daily-start and daily-end in each repo (those still work).
  - **The brief:** for each groovespace, what it logged last, what's in progress, the next few ready tasks, what's blocked, who's asking and what's behind; then the few things most worth doing today, across all of them.
  - **The close:** each groovespace's commits and Done tasks with their summaries, what's still open, and what to start with tomorrow. A groovespace with commits or Done tasks but no Work log entry gets one in its own log, committed alone.
  - **On its own:** the watch wakes the grooveherdr for the brief after 08:00 and for the close after 18:00, once a day each, and it notifies you when the page is ready. `watch.py config --day-start HH:MM --day-end HH:MM`, or `--daily off`.

### 🐞 Fixes

- **A release shows as behind within minutes, not up to an hour.** Each check compares GitHub's newest release tag (one `git ls-remote`) with Claude Code's copy of the marketplace, and refreshes the copy at once when it's older. Before, the copy was refreshed only once an hour, so 2.4.0 went unnoticed for its first hour.

## [0.6.0] - 2026-12-07

### ⚠️ Changes in what you see

- **The grooveherdr upgrades on its own by default.** Groovespaces and grooveherdr itself that are behind come up as `upgrade due`, at most once an hour each, and the grooveherdr runs `/grooveherdr:upgrade <target> --auto`. The guardrails are unchanged: it stops and notifies you when a migration would change a repo's state, the tree isn't clean or agents are busy, and it never restarts herdr. To turn it off, tell the grooveherdr "stop upgrading on your own" (`watch.py config --auto-upgrade off`); `--auto-upgrade on` turns it back on. A setting you saved before stays as it is.

### 🐞 Fixes

- **A grooveherdr chat resumed by a herdr restart is still the coordinator.** It's started with `GROOVE_WORKLOG_GATE=off` and `GROOVEHERDR_COORDINATOR=1` through `claude --settings`, but herdr's restore resumes it without them. So the worklog gate came back (sending quiet watch checks back after midnight for "no daily log"), and the home guard took it for an outsider.
  - **The gate:** `space.py open` and `setup.py install` now set `GROOVE_WORKLOG_GATE=off` in the home's `.claude/settings.local.json` (never committed; other keys kept). Only the grooveherdr works in its home, so the home needs no gate, and it holds across a resume.
  - **The guard:** the home guard also knows the grooveherdr by its pane, the grooveherdr space's chat.

## [0.5.2] - 2026-12-07

### 🐞 Fixes

- **Windows shells count as idle** (#66): `space.py` recognised a pane's shell by its basename, with the `.exe` still on, and didn't know PowerShell, so it called idle `pwsh.exe`, `powershell.exe` and `bash.exe` panes busy.

### ⚠️ Changes in what you see

- **The watch costs no Claude turns, and the grooveherdr acts on its own.** The board now runs the watch every two minutes (`watch.py tick`) instead of a `/loop` in the grooveherdr chat. Each loop turn made herdr notify and play a sound, and herdr can't mute one pane.
  - **Notifications for you are unchanged:** an agent asking, a groovespace behind, a pull request ready or failing, the board down, a session in the grooveherdr's home.
  - **The chat wakes only to act** (`/grooveherdr:watch act …`): a task's worker finished or went away, an upgrade due, a session in its home, a pull request newly failing. It checks a worker's report against the task's acceptance criteria, sends the worker one follow-up when something's missing, tells you when a task is ready to park, runs due upgrades, and reads failing checks. It never answers for you, marks a task Done, merges or closes anything. A wake that finds the chat busy waits for the next tick.
  - **An old `/loop 2m /grooveherdr:watch` is deleted** by `/grooveherdr:watch start` and `/grooveherdr:status`. `watch.py ensure-loop` (used by `space.py open` and `restart_herdr.py`) now just makes sure the board runs.

## [0.5.1] - 2026-12-06

### 🔧 Changes

- **The grooveherdr's home is its own.** Only the grooveherdr writes in its home folder (its daily log, tasks and commits):
  - **Other sessions there are told.** A new SessionStart hook adds a short note to any session that opens in the home and isn't the grooveherdr: don't write or commit here, do the work in its own repo. The grooveherdr chat now starts with `GROOVEHERDR_COORDINATOR=1`, which the hook skips.
  - **They're flagged.** The board shows `<agent> in the grooveherdr's home` on the home's groovespace line, the watch reports and notifies `in-home` when one appears, and `/grooveherdr:status` offers to move it.
  - **No workers there.** `/grooveherdr:status` never starts or sends a worker to its home; a task there gets a `repo:` elsewhere or `worktree: true`.

### ✨ New

- **New releases show as behind without a hand refresh.** grooveherdr compares with Claude Code's copy of the groove marketplace, which Claude Code refreshes only now and then. On 6 Dec it still said grooveherdr 0.3.0 while 0.3.2 was out. Now:
  - each watch check refreshes it first (`claude plugin marketplace update groove`) when Claude Code's own `lastUpdated` is over an hour old;
  - `/grooveherdr:status` does the same (`groovespaces.py --refresh`).
- **The grooveherdr can upgrade on its own.** It's off unless you turn it on: tell it "upgrade on your own" (`watch.py config --auto-upgrade on`).
  - **What's due:** the watch then prints `upgrade due: <target>` for each groovespace behind, and for grooveherdr itself, at most once an hour each.
  - **`/grooveherdr:upgrade <target> --auto`** runs it with no questions. It stops and notifies you instead when a migration would change a repo's state, the tree isn't clean, or agents are busy.
  - **No herdr restart:** it never restarts herdr. It reloads the board in place and tells you once.
- **The board reloads its own code in place:** `R` on the board, or `space.py board --restart`. After an update it starts again in the same pane, from the plugin's current folder, without a herdr restart. Quitting instead would close the pane: herdr closes a pane when its command ends. Boards before 0.5.1 don't know `R` and need one herdr restart.

## [0.5.0] - 2026-12-06

### ✨ New

- **Setup in one step.** `setup.py install` sets the grooveherdr session's home (`--home`, or the current folder when it's a groovespace and none is set) and reloads a running herdr, so `space.py config` and `herdr server reload-config` are no longer separate steps. groove 2.3.0's `/groove:admin-install` offers the whole setup, both sides, when herdr is installed.
- **`/grooveherdr:watch` typed by hand starts its loop** when it isn't running, the way `/grooveherdr:status` already does, so nobody types `/loop 2m /grooveherdr:watch`.

### 🐞 Fixes

- **The grooveherdr chat isn't sent back by groove's worklog gate.** It starts with `--settings '{"env": {"GROOVE_WORKLOG_GATE": "off"}}'` (unless your own `claude_args` pass `--settings`), so a status check no longer ends with a close-out request. Needs groove 2.3.0; an existing chat picks it up the next time the space starts it.
- **`setup.py install` takes an inline `tab_bar_right`.** A config.toml with `tab_bar_right = [{ type = "zoom" }, ...]` under `[ui]` made herdr's check reject the result, because grooveherdr adds a `[[ui.tab_bar_right]]` table. Setup now rewrites the array as tables, in the same order, and keeps the old file as `config.toml.bak-grooveherdr`.
- **The watch's first check counts groovespaces right.** Its baseline line counted grooveherdr's own version entry as a groovespace, so one groovespace read `2 groovespaces`.

## [0.4.0] - 2026-12-06

### ⚠️ Changes in what you see

- **One set of words for a session's state, everywhere:** the board, the tab bar, the watch and `/grooveherdr:status` all use **working**, **asking**, **unread** and **idle**. They're also in groove's `/groove:session-list`. `done` is kept for tasks.
  - **working:** taking a turn now.
  - **asking:** herdr's `blocked` (a question or a permission), or an unread reply that ends with a question.
  - **unread:** herdr's own `done`, a turn finished that you haven't looked at. It clears once you focus the pane in herdr.
  - **idle:** waiting for your next message, nothing new.

  The tab bar reads `groove · 2 asking · 1 unread`. The watch reports `asking` where it said `blocked`, and a finished turn as "now unread" or "now idle".
- **The board follows herdr's rule for read.** It used to keep its own record (`board-seen.json`) and counted a session as read only when you went to it or peeked from the board. Sessions read directly in herdr stayed marked `done`. That record is gone: the old `board-seen.json` in grooveherdr's state folder is unused and can be deleted.

### 🐞 Fixes

- The test suite again covers `completion_seq` from `herdr agent list`, a real agent list after a restart, and the tab bar's `watch off`. Those tests had been dropped by mistake in 0.2.1.

## [0.3.2] - 2026-12-06

### 🐞 Fixes

- **The board's selection reaches done sessions in their space.** A session under NEEDS YOU is also listed in its space, but the selection visited it only once, at the top, so moving down through the spaces skipped every done or waiting session. The selection now moves through every row as drawn: from NEEDS YOU or from its space, you can select any session. It also stays on the same row when the board refreshes.

## [0.3.1] - 2026-12-05

### ✨ New

- **grooveherdr knows when it's behind itself.**
  - **Both sides are checked:** `groovespaces.py` reports grooveherdr's own versions (`grooveherdr`), its Claude Code plugin and its herdr plugin. Each is compared with the newest copy Claude Code has seen.
  - **Shown like groove:** the watch reports it as `behind grooveherdr` and notifies you, the tab bar says `grooveherdr behind`, and the board and `/grooveherdr:status` list it.
  - **To update:** tell the grooveherdr to update itself, or run `/grooveherdr:upgrade grooveherdr`. It refreshes the marketplace, updates both sides, and offers the herdr restart that moves the session and the board to the new code.

## [0.3.0] - 2026-12-05

### ✨ New

- **The board lists every herdr space, and names sessions as you do** (#58).
  - **Every space** is listed in herdr's order, including spaces where no Claude session runs. The board now groups by space rather than by groovespace. Each groovespace keeps a line with its flags.
  - **Tab names:** each session goes by its tab's label, not Claude's automatic title. A tab with herdr's default number falls back to Claude's title, and sessions sharing a tab add it in dim.
  - **A one-line recap** shows where each session is at: Claude's `※ recap:` line, or the last line of its last reply. Only the board reads panes, cached until a session finishes another turn.
  - **One clear mark** per session, with a legend: `?` waiting for you, `●` working, `✓` done, `○` idle.
    - **Waiting for you:** blocked, or finished since you last looked with a question as its last line.
    - **Done:** finished since you last looked, by the same rule as the watch.
- **Close a session (`x`) or a space (`X`) from the board** (#58).
  - **The confirmation names what closes:** the session, or every tab in the space.
  - **Saved sessions:** idle and done sessions get `/exit` first, so they're saved. Their `claude --resume <id>` is shown and logged in `closed-sessions.log`.
  - **Working sessions, and those waiting for you,** need you to type `close`.
  - **Spaces stay:** herdr closes a space with its last tab, so when a session is all that's left in its space, the board opens an empty shell tab there first.
  - **Never closed:** the grooveherdr's own space, chat and board.

### 🔧 Changes

- `groovespaces.py` reports every herdr space with its tabs (`spaces`), and each agent's tab label (`tab`), read from `herdr tab list`.

## [0.2.2] - 2026-12-05

### 🐞 Fixes

- **Scratch groovespaces in the cache folder aren't listed** (#49). `groovespaces.py` skips repos under `$XDG_CACHE_HOME` (default `~/.cache`), as it already skipped the system temp folders. One example is the groove × herdr check's fixture in `~/.cache/groove-herdr-check/`, which used to show up in every status, on the board and in the tab-bar line. `--include-temp` still lists them.
- **Forgetting a groovespace is for good** (#49).
  - **Before:** `--forget` removed a path from the registry, but the next run that read Claude Code's history added it back.
  - **Now:** the registry keeps a `forgotten` list that live panes and history can't undo. `--unforget` lists a groovespace again, and the report includes `forgotten`.
  - **By asking:** you can tell the grooveherdr to forget a groovespace (`/grooveherdr:status forget <groovespace>`).

## [0.2.1] - 2026-12-05

### 🐞 Fixes

- **The watch comes back right after a herdr restart** (#55). `restart_herdr.py` used to wait up to 300 s for a check before starting the loop. That's because, from outside, it can't tell whether a `/loop` survived the resume.
  - **New:** `/grooveherdr:watch start` asks the session itself. It looks at its scheduled tasks (CronList) and adds the loop only if none runs the watch, so it's safe to repeat.
  - **After a restart:** `restart_herdr.py` sends it as soon as the resumed grooveherdr session is ready and idle. It retries if herdr lists the agent before it takes prompts, which happens in the first seconds after a restart (`agent_not_found`).
- **A busy grooveherdr session no longer stops the watch for good** (#55).
  - `watch.py ensure-loop --wait` keeps looking until the session exists, is ready and is idle. `restart_herdr.py` waits up to 30 minutes.
  - `space.py open` hands the wait to a background `ensure-loop` and returns at once.
  - `/grooveherdr:status` starts the watch the same way.

## [0.2.0] - 2026-12-05

### ✨ New

- **The watch** (#53). Every two minutes the grooveherdr session runs `/grooveherdr:watch` (`scripts/watch.py check --notify`), under `/loop 2m /grooveherdr:watch`. It prints only what changed since the last check and notifies you when something needs you.
  - **Agents:** finished turns, agents newly blocked, agents gone.
  - **Groovespaces:** one newly behind the installed groove.
  - **Pull requests:** in followed repositories, one newly ready or failing.
  - **The board:** when it's down.
  - **Finished turns no longer go unseen.** They're read from herdr's `completion_seq`, so a turn counts even when the agent reads `idle` before and after. That's always the case for a focused pane, where herdr never shows `done`.
  - **What it watches:** every agent in a groovespace, plus agents in folders you follow (`watch.py config --follow`). The grooveherdr's own turns never count.
- **The watch loop keeps going.**
  - `/grooveherdr:status` starts it in the grooveherdr session when it isn't running.
  - `restart_herdr.py` and `space.py open` start it again only when no check has come in recently, and only in a ready, idle session. In herdr 0.9.5 with Claude Code 2.1.337, a `/loop` survives a herdr restart and `/clear`, so usually there's nothing to do.
  - A check warns you when more than one loop runs.
  - `watch.py config --off` turns it off.
- **The board marks finished turns** you haven't looked at as `finished` under NEEDS YOU, even when herdr shows `idle`. Going to the agent or peeking clears the mark. The board's header and the tab-bar line say `watch off` when the loop has stopped.

### 🔧 Changes

- `groovespaces.py` reports each agent's herdr name and `completion_seq`, read from `herdr agent list`. herdr omits `completion_seq` before an agent's first finished turn and resets it when its server restarts; both count as 0.

## [0.1.3] - 2026-12-05

### 🐞 Fixes

- **The board comes back after a herdr restart** (#50). herdr's restore re-runs agents but no other pane commands, so the board pane came back as a bare shell, and only `space.py open` started it again.
  - **New:** `space.py board [--wait SECONDS]` starts the board again if it isn't running, and does nothing else. It never starts the chat's Claude session or creates the space, so it's safe while herdr is still restoring. `open` could start a second Claude in a chat pane whose session hadn't resumed yet.
  - **After a restart:** `restart_herdr.py` runs it once the server is back, on the restarted session's socket, so a named session's board isn't looked for in the default one. `--no-board` skips it.
  - **Backstop:** `/grooveherdr:upgrade verify` runs it too, for restarts done by hand.

## [0.1.2] - 2026-12-05

### 🐞 Fixes

- **The tab-bar line and the board survive `herdr plugin update`** (#42). Both recorded the plugin's install path, which changes on every update. They now call `run`, a small runner in grooveherdr's config folder (`scripts/runner.py` writes it). Each time it runs, it finds the plugin's current folder through `herdr plugin list`, falling back to the folder it was written from.
- **Upgrading from 0.1.0 or 0.1.1:** run `setup.py install` once more, to switch the tab-bar entry to the runner. The board switches by itself the next time `open` restarts it.

## [0.1.1] - 2026-12-05

### 🐞 Fixes

- The board's colours. herdr redraws panes and pins the 8 basic colours to standard xterm values, so its red became a harsh `#cd0000` and the selected row a solid red bar. The board now uses 256-colour shades close to Catppuccin, which herdr passes through unchanged, and marks the selection with a subtle bar and `›`.
- `space.py open` restarts the board after a herdr restart. herdr's restore brings the board pane back but re-runs only agents, so the board was left as a bare shell.

## [0.1.0] - 2026-12-05

### ✨ New

- **The grooveherdr space** (`scripts/space.py open`, herdr action `grooveherdr.open`, `prefix+alt+g`): an always-on chat with the grooveherdr, a Claude Code session named `grooveherdr`, next to a live board. herdr's `layout.apply` builds it. It's idempotent, and if the chat's Claude session exited it starts it again.
- **The board** (`scripts/board.py`, also a popup via `grooveherdr.board` / `prefix+alt+b`):
  - every groovespace, herdr space and agent, with a "needs you" desk (blocked agents, then done ones);
  - keys to go to an agent, peek at it, or message it. Read-only apart from messages you write.
- **herdr settings** (`scripts/setup.py install | remove`):
  - the keys above, a tab-bar status line (`groovespaces.py --line`) and the priority Agents panel;
  - written in one marked block of `config.toml` and checked with `herdr config check` first.
- **Groovespace discovery** (`scripts/groovespaces.py`) from herdr's live panes, herdr's saved session, Claude Code's history and a registry. Worktrees belong to their main repo. For each groovespace it reports the groove version, the plugin installed and available, tasks, today's log and the herdr agents by state. Agents outside any groovespace are reported too.
- **`/grooveherdr:status`:** a status across groovespaces, what needs you, routing a message to any agent, and a notification when it's blocked on you or a job you asked about finishes.
- **`/grooveherdr:upgrade <groovespace>`:**
  - preflight, then an idle gate, then a checkpoint where you approve;
  - the plugin update, then `/groove:admin-update` in a fresh herdr pane, then a commit;
  - an optional herdr restart (`scripts/restart_herdr.py`), with `verify` (`scripts/check_resume.py`) afterwards.
