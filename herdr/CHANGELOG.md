# Changelog: groove-herdr

groove-herdr is the optional second plugin in the groove repo (`herdr/`). Its version lives in `herdr/.claude-plugin/plugin.json` and `herdr/herdr-plugin.toml`, and they must match.

## [Unreleased]

## [0.1.0] - unreleased

### ✨ New

- **Groovespace discovery** (`scripts/groovespaces.py`) from herdr's live panes, herdr's saved session, Claude Code's history and a registry. Worktrees belong to their main repo. For each groovespace it reports the groove version, the plugin installed and available, tasks, today's log and the herdr agents by state.
- **`/groove-herdr:groovemaster`:** a status across groovespaces, what needs you, and routing a message to any agent.
- **`/groove-herdr:upgrade <groovespace>`:**
  - preflight, then an idle gate, then a checkpoint where you approve;
  - the plugin update, then `/groove:admin-update` in a fresh herdr pane, then a commit;
  - an optional herdr restart (`scripts/restart_herdr.py`), with `verify` (`scripts/check_resume.py`) afterwards.
- **herdr plugin** (`herdr-plugin.toml`): a groovespaces popup and an action to open it.
