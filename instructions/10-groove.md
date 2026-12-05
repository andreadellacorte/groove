# groove

This repo uses groove, which keeps the record of the work in `.groove/`: config in `.groove/index.md`, logs and notes in `.groove/memory/`, tasks as Backlog.md files in `.groove/tasks/`. Where the repo's own CLAUDE.md differs from these notes, follow the repo.

- Day: `/groove:daily-start` in the morning, `/groove:daily-end` to close the day.
- Work: brainstorm, plan, exec, review, compound (`/groove:work-*`). On real work, don't skip plan and review; that's where most of the value is.
- Tasks: `/groove:task-create` and `/groove:task-list`; change them with `backlog task edit` (see `${CLAUDE_PLUGIN_ROOT}/skills/task-create/format.md`). Mark a task Done only with a Final Summary of what changed, and only once the user confirms. Stage tasks are titled "YYYY-MM-DD, <Stage>". Archive only when the user asks.
- Memory: `.groove/memory/daily/YYYY-MM-DD.md` (one per working day), `weekly/`, `monthly/`, `specs/`, `docs/`, `learned/`. Lessons that should apply to every session are graduated into AGENTS.md with `/groove:memory-graduate`.
- Ask before anything that leaves this machine: pushing, opening a PR, publishing.
