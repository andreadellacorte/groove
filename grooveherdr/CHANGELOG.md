# Changelog: grooveherdr

grooveherdr is the optional second plugin in the groove repo (`herdr/`). Its version lives in `herdr/.claude-plugin/plugin.json` and `herdr/herdr-plugin.toml`, and they must match.

## [Unreleased]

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
