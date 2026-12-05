# Migration index

Ordered registry of groove's state migrations. `/groove:admin-update` selects every row whose `To` is greater than the repo's `groove-version:` and no greater than the installed plugin version, and runs them in table order. `From` is informational.

Only add a migration when a repo's state must change: `.groove/index.md` keys, the `.groove/` folder structure, `AGENTS.md` sections, or groove's entries in `.claude/settings.json`. Skill renames and wording changes don't need one. Scripts a migration runs live in `scripts/` and are tested in `tests/`.

| From | To | File | Description |
|---|---|---|---|
| 0.1.0 | 1.0.0 | 0.1.0-to-1.0.0.md | Move any 0.x repo to the plugin: remove copied skills, links and hook scripts with their settings entries, keep the worklog gate's mode as `worklog.gate`, rename `tasks.backend`, create missing memory folders, turn the plugin on in project settings. |
| 1.0.0 | 2.0.0 | 1.0.0-to-2.0.0.md | Move tasks from beans to Backlog.md: convert every bean in `.groove/tasks/` (IDs, status, priority, parent tree, body), write `backlog.config.yml`, remove `.beans.yml`. Tasks are always on: repos on `linear`, `github` or `none` get an empty Backlog.md store with a note. Drops `tasks.*`, `memory.review_days`, `git.*` and `herdr.worktree_root`; leaves `.groove/.gitignore` alone. |
