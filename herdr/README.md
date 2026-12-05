# groove-herdr

groove across [herdr](https://herdr.dev): one herdr, several **groovespaces**, a lead session per groovespace, and a **groovemaster** coordinating them. It's an optional second plugin in the groove repo. groove works without it; groove-herdr needs groove and herdr.

- **groovespace:** one repo with `.groove/`, with its git worktrees. herdr spaces stay what you use them for (areas of focus, for example). Which groovespace a pane belongs to comes from its folder.
- **groovemaster:** a Claude Code session that sees every groovespace through herdr and groove's files, and coordinates them.

This first version gives the groovemaster what it needs to see everything and to upgrade a groovespace. Leads and moving groove's herdr session skills over come next; see [groove#28](https://github.com/andreadellacorte/groove/issues/28).

## Install

Claude Code side, which gives the groovemaster its skills:

```bash
claude plugin marketplace add andreadellacorte/groove      # once, if you have groove already it's there
claude plugin install groove-herdr@groove --scope project   # in the folder the groovemaster runs in
```

herdr side, which gives you a groovespaces popup:

```bash
herdr plugin install andreadellacorte/groove/herdr           # or, from a checkout: herdr plugin link /path/to/groove/herdr
```

Bind the popup to a key in `~/.config/herdr/config.toml`, then reload with `herdr server reload-config`:

```toml
[[keys.command]]
key = "prefix+alt+g"
type = "plugin_action"
command = "groove-herdr.groovespaces"
description = "groovespaces"
```

## Commands

| command | what it does |
|---|---|
| `/groove-herdr:groovemaster` | every groovespace: groove version, tasks, today's log, its herdr agents by state, and what needs you. `tell <agent> <message>` routes a message to an agent in any groovespace |
| `/groove-herdr:upgrade <groovespace>` | bring a groovespace to the newest installed groove, in order: preflight (clean tree, a dry run of the migration); wait until its agents are idle; ask you; update its plugin; run `/groove:admin-update` in a fresh pane; commit. Then offer the herdr restart that resumes its live sessions on the new version. `verify` checks afterwards |

## Scripts

They're also usable on their own, in Python 3.9 with the standard library:

- `scripts/groovespaces.py [--json]` finds groovespaces in herdr's live panes, herdr's saved session, Claude Code's history and its registry (`~/.local/state/groove-herdr/groovespaces.json`). Repos under the system temp folders are skipped unless `--include-temp`; `--forget <path>` drops one.
- `scripts/restart_herdr.py [--dry-run]` restarts the herdr server it runs in, from inside it. It detaches, stops the server and starts it headless, and herdr's restore resumes the panes. Attached windows close; run `herdr` to attach again.
- `scripts/check_resume.py` runs after a restart and reports, per groovespace, how many Claude agents got groove's context again on resume. That needs groove 2.1.1 or later, which adds its context on resume.
