# grooveherdr

groove across [herdr](https://herdr.dev)'s terminal UI: one herdr, several **groovespaces**, and the **grooveherdr**, a Claude Code session that coordinates them. It's an optional second plugin in the groove repo. groove works without it; grooveherdr needs groove and herdr 0.9 or later.

- **groovespace:** one repo with `.groove/`, with its git worktrees. herdr spaces stay what you use them for (areas of focus, for example). Which groovespace a pane belongs to comes from its folder.
- **the grooveherdr space:** an always-on chat with the grooveherdr on the left, and a live **board** of every groovespace, herdr space and agent on the right. From the board you check in with any agent directly.

The plan and what comes next are in [groove#41](https://github.com/andreadellacorte/groove/issues/41).

## Install

```bash
# Claude Code side, which gives the grooveherdr session its skills, in the folder it runs in:
claude plugin marketplace add andreadellacorte/groove        # once
claude plugin install grooveherdr@groove --scope project

# herdr side, which gives the space, the board and the keys:
herdr plugin install andreadellacorte/groove/grooveherdr      # from a checkout: herdr plugin link /path/to/groove/grooveherdr
python3 <plugin folder>/scripts/space.py config --home <folder for the grooveherdr session>   # ideally a groovespace
python3 <plugin folder>/scripts/setup.py install              # keys, tab-bar status, priority agents panel
herdr server reload-config
```

`herdr plugin list` shows the plugin folder. `setup.py remove` takes the settings out again; they sit between marker lines in `~/.config/herdr/config.toml`.

The tab-bar entry and the board don't record that folder, which changes on every `herdr plugin update`. They call `run` in grooveherdr's config folder, which finds the plugin each time. After updating from 0.1.0 or 0.1.1, run `setup.py install` once more.

## Using it

| | |
|---|---|
| `prefix+alt+g` | open the grooveherdr space (created the first time; after that it's focused) |
| `prefix+alt+b` | the board as a popup, from any space |
| tab bar | `groove · 2 blocked · 1 done · oi behind`: what needs you, refreshed every minute |
| Agents panel | sorted by priority, so agents that need you come first |
| `prefix+o` | jump to the source of the grooveherdr's last notification (herdr's default key) |

On the board: `↑↓` select, `enter` go to the agent, `p` peek at its last lines, `m` send it a message, `g` go to the grooveherdr chat, `r` refresh, `q` quit. The board is read-only apart from `m`.

## Commands (in the grooveherdr session)

| command | what it does |
|---|---|
| `/grooveherdr:status` | every groovespace: groove version, tasks, today's log, its agents by state, and what needs you. `tell <agent> <message>` routes a message to any agent. Notifies you when it's blocked on you or a job you asked about finishes |
| `/grooveherdr:upgrade <groovespace>` | bring a groovespace to the newest installed groove, in order: preflight (clean tree, a dry run of the migration); wait until its agents are idle; ask you; update its plugin; run `/groove:admin-update` in a fresh pane; commit. Then offer the herdr restart that resumes its live sessions on the new version. `verify` checks afterwards |

## Scripts

They're also usable on their own, in Python 3.9 with the standard library:

- `scripts/groovespaces.py [--json | --line]` finds groovespaces in herdr's live panes, herdr's saved session, Claude Code's history and its registry (`~/.local/state/grooveherdr/groovespaces.json`). Repos under the system temp folders are skipped unless `--include-temp`; `--forget <path>` drops one.
- `scripts/board.py [--once]`: the board. `--once` prints it as text.
- `scripts/space.py open | board | config | layout` keeps the grooveherdr space. herdr's `layout.apply` builds it, and running it again never duplicates it. `board [--wait SECONDS]` only starts the board again if it isn't running: it never touches the chat or creates the space, so it's safe while herdr is still restoring.
- `scripts/runner.py` writes `run` into grooveherdr's config folder: `run <script.py> [args]` runs a script from wherever herdr installed the plugin now.
- `scripts/setup.py show | install | remove` writes the herdr settings above. They're checked with `herdr config check` before anything is written.
- `scripts/restart_herdr.py [--no-board] [--dry-run]` restarts the herdr server it runs in, from inside it. It detaches, stops the server and starts it headless, and herdr's restore resumes the panes. herdr re-runs only agents, so it then starts the board again (`space.py board`, on the restarted session). Attached windows close; run `herdr` to attach again.
- `scripts/check_resume.py` runs after a restart and sorts each groovespace's Claude agents into `fresh` (groove's context arrived on resume), `no turn yet` (Claude Code writes a resumed session's hook entries with its next turn) or `stale`. Getting `fresh` needs groove 2.1.1 or later.
