# groove

This repo uses groove, which keeps the record of the work in `.groove/`: config in `.groove/index.md`, logs and notes in `.groove/memory/`, tasks in the configured backend. Where the repo's own CLAUDE.md differs from these notes, follow the repo.

- Day: `/groove:daily-start` in the morning, `/groove:daily-end` to close the day.
- Work: brainstorm, plan, exec, review, compound (`/groove:work-*`). On real work, don't skip plan and review; that's where most of the value is.
- Tasks: create and change them with the `/groove:task-*` skills, which know the backend. Mark a task completed only with a "Summary of Changes" in its body. Stage tasks are titled "YYYY-MM-DD, <Stage>". Archive only when the user asks.
- Memory: `.groove/memory/daily/YYYY-MM-DD.md` (one per working day), `weekly/`, `monthly/`, `git/`, `specs/`, `docs/`, `learned/`. Lessons that should apply to every session are graduated into AGENTS.md with `/groove:memory-graduate`.
- Ask before anything that leaves this machine: pushing, opening a PR, publishing.
