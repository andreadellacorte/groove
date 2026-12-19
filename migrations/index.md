# Migration index

Ordered registry of groove's state migrations. `/groove:admin-update` selects every row whose `To` is greater than the repo's `groove-version:` and no greater than the installed plugin version, and runs them in table order. `From` is informational.

groove 3 moves only repos on 2.x. The migrations from 0.x and 1.x went with 3.0: a repo below 2.0 is brought to 2.x with the last 2.x release first (README: upgrading from before 2.0).

Only add a migration when a repo's state must change: `.groove/index.md` keys, the `.groove/` folder structure, `AGENTS.md` sections, or groove's entries in `.claude/settings.json`. Skill renames and wording changes don't need one. Scripts a migration runs live in `scripts/` and are tested in `tests/`.

| From | To | File | Description |
|---|---|---|---|
| 2.0.0 | 3.0.0 | 2.0.0-to-3.0.0.md | The last cleanup of what groove 0.x and 1.x left behind: `groove*` skills copied into `.agents/skills/` or `.claude/skills/` and their `skills-lock.json` entries, 0.x hook scripts in `.groove/hooks/claude/` and their commands in `.claude/settings.json`, the keys 2.0 dropped, and an empty `.groove/memory/git/`. Stops, changing nothing, when the repo still has beans tasks. |
| 3.0.0 | 4.0.0 | 3.0.0-to-4.0.0.md | groovebook becomes groovehub: the `groovebook:` key becomes a `groovehub:` block with read on and post off. The tasks under the Groove Memory milestone's Promises and Mistakes epics get the label `promise` or `mistake`. |
