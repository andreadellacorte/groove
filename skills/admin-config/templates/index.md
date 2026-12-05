# .groove/index.md Template

Scaffold this file at `.groove/index.md` (relative to git root) on first run of any groove skill.

```markdown
---
groove-version: <installed plugin version>
groovebook: andreadellacorte/groovebook
tasks:
  storage: backlog
  list_limit: 15
  analyse_limit: 30
memory:
  review_days: 5
git:
  memory: ignore-all
  tasks: ignore-all
  hooks: commit-all
---
```

**Config keys:**

| Key | Default | Values | Purpose |
|---|---|---|---|
| `groove-version` | installed version | semver string | The groove version this repo's state was last migrated to; `/groove:admin-update` moves it forward |
| `groovebook` | `andreadellacorte/groovebook` | `<owner>/<repo>` or blank | Shared learning commons repo; enables `groovebook-publish` and `groovebook-review`. Blank = disabled. |
| `tasks.storage` | `backlog` | `backlog \| none` | Where tasks live: Backlog.md files in `.groove/tasks/` (configured by `backlog.config.yml` at the git root), or none |
| `tasks.list_limit` | `15` | positive integer | Maximum tasks shown by `/groove:task-list` |
| `tasks.analyse_limit` | `30` | positive integer | Maximum tasks shown by `/groove:task-analyse` |
| `memory.review_days` | `5` | positive integer | Number of recent business days (Mon–Fri) reviewed at startup, including memory file status and git activity |
| `git.memory` | `ignore-all` | `ignore-all \| hybrid \| commit-all` | Git strategy for memory logs |
| `git.tasks` | `ignore-all` | `ignore-all \| commit-all` | Git strategy for task files in `.groove/tasks/` |
| `git.hooks` | `commit-all` | `ignore-all \| commit-all` | Git strategy for the markdown hooks in `.groove/hooks/` |
| `worklog.gate` | `off` | `off \| on \| strict` | The worklog gate Stop hook; `strict` counts any uncommitted file in the repo |
| `graph.path` | blank (off) | folder path | Relationship graph folder; set by `/groove:graph-install` |
| `herdr.enabled` | `off` | `on \| off` | The herdr session component: `/groove:session-start`, `-park`, `-list` |
| `herdr.max_active` | `3` | positive integer | Cap on open task workspaces (the WIP limit) |
| `herdr.worktree_root` | `../` | path relative to the repo | Where task worktrees are created |

**Hardcoded paths** (not configurable):

| Path | Purpose |
|---|---|
| `.groove/memory/` | Base path for memory log files |
| `.groove/memory/specs/` | Where specs are saved and read |
