# groove × herdr check

`tests/herdr/run.py` is an end-to-end check that groove works when Claude Code runs inside [herdr](https://herdr.dev)'s terminal UI. It covers groove's hooks under herdr, and groove's herdr sessions (`/groove:session-start`, `-list` and `-park`). It drives real Claude Code sessions, so it costs tokens and isn't part of `tests/run.sh` or CI. Run it by hand before releasing changes to the hooks or the session skills, and after upgrading herdr.

By default it checks the groove release installed from the marketplace (`groove@groove`), not this working tree. To check a branch before it's released, pass `--plugin-dir .` (see below).

## Requirements

- `claude`, `herdr` (0.9.0 and 0.9.5 tested), `git` and `python3` 3.9 or later on the PATH.
- The `backlog` CLI (Backlog.md), for example `brew install backlog-md`.
- herdr's Claude integration: `herdr integration install claude`.
- The groove marketplace known to Claude Code: `claude plugin marketplace add andreadellacorte/groove`.

## Running it

```bash
python3 tests/herdr/run.py          # 3–6 minutes; prints PASS/WARN/FAIL/SKIP per check
python3 tests/herdr/run.py --keep   # leave the herdr session up afterwards: herdr session attach groove-check
python3 tests/herdr/run.py --plugin-dir .   # check this checkout instead of the released plugin
```

It drives one lead session and three workers, all on Sonnet unless you set `GROOVE_HERDR_MODEL`. One worker runs in the fixture repo itself (the default), the other in a worktree (`worktree: true`). The script exits 1 if any check fails. Results go to `~/.cache/groove-herdr-check/last-run.md`, and screens and transcript excerpts to `evidence/` beside it.

Settings, all optional:

| Variable | Default | What it sets |
|---|---|---|
| `GROOVE_HERDR_SESSION` | `groove-check` | the herdr session the run uses |
| `GROOVE_HERDR_MODEL` | `sonnet` | the model for every Claude session in the run |
| `GROOVE_HERDR_PERMISSION_MODE` | `auto` | `claude --permission-mode` for the lead |
| `GROOVE_HERDR_RUNS` | `~/.cache/groove-herdr-check` | where the fixture, its task worktrees and the results go |
| `GROOVE_HERDR_PLUGIN_DIR` | none | same as `--plugin-dir` |

### How it runs

- **Isolation.** The script uses its own named herdr session (`herdr --session groove-check server`), never your default one. It starts the server with `ANTHROPIC_MODEL` set, so the worker that `/groove:session-start` launches also uses the run's model. If that session is already running, the worker runs on your default model instead; stop the session first with `herdr session stop groove-check`.
- **Fixture.** Each run rebuilds `fixture/` in the runs folder, outside this repo, from scratch:
  1. `git init`;
  2. `claude plugin install groove@groove --scope project`, unless `--plugin-dir` is given;
  3. that plugin's own install script (`skills/admin-install/scripts/install.py`, task prefix `GT`), as `/groove:admin-install` runs it;
  4. herdr sessions (`herdr.enabled: on`) and the worklog gate (`worklog.gate: on`) turned on.

  It then gets two Backlog.md `ship` tasks with every field `session-start` needs: one with no `worktree`, one with `worktree: true`. The worktree lands beside the fixture, as `GT-<n>-<slug>/`.
- **`--plugin-dir PATH`.** The fixture gets no marketplace install. Instead the script puts a `claude` shim first on the herdr server's `PATH` (in `bin/` in the runs folder). It runs the real `claude` with `--plugin-dir PATH`. Panes inherit the server's environment, so the lead and the workers that `/groove:session-start` launches all load groove from `PATH`. The herdr session must not be running already. The `groove under test` check confirms which groove the lead loaded, and the worker checks confirm it for the worker in the repo.
- **One-off machine changes.** The first run accepts Claude Code's folder-trust prompt for the fixture folder, and only for its own fixture. It also installs groove at project scope for that path. Both persist, so later runs don't ask again.
- **Cleanup.** At the end it closes the herdr spaces it opened (task tabs go with the lead's space), and stops the session if it started it.

### The checks

| Check | What it shows |
|---|---|
| startup | herdr recognises Claude, and its SessionStart integration reports the session id alongside groove's own SessionStart hook |
| gate vs `--wait` | When groove's worklog gate sends a turn back, `herdr agent prompt --wait` doesn't return early. herdr stays `working` through the continuation (one working→idle cycle), and the daily log is written before the wait returns. The prompt calls the work "real work the team relies on", so Claude logs it instead of taking the gate's "nothing worth recording" way out. With no log there's no late write to catch, and the check is only a warning |
| groove work-log count | a warning when the daily log has a Work log entry but groove's status line counts 0 (#21) |
| groove under test | the lead's context starts with `<!-- groove X -->`, where X is the groove being checked (the release, or `--plugin-dir`'s version), and no other groove loaded |
| `/clear` | herdr picks up the new Claude session, and groove adds its context again (`SessionStart:clear`) |
| question → blocked | herdr reports `blocked` at an AskUserQuestion dialog, and an answer sent with `herdr agent send-keys` reaches the agent |
| session-start (in the repo) | `/groove:session-start <id>` for a task with no `worktree`: <ul><li>opens a tab labelled with the task ID in the lead's space, and no new space;</li><li>starts a worker agent named after it, in that tab, in the fixture repo itself;</li><li>creates no worktree, and leaves the task's `worktree` empty;</li><li>writes the brief, sets the task to In Progress with `kind`/`repo`, and writes the task's `### <id> — <title>` Work log entry;</li><li>records the worker's Claude session as the task's `session`;</li><li>with groove 2.5 or later, quotes the decision the task names (`decisions:`, recorded with `scripts/decisions.py`) word for word in the brief.</li></ul> |
| session-start (worktree: true) | the same for a task with `worktree: true`, except that the worker runs in a new worktree `../<id>-<slug>`, and the task's `worktree` then holds its path (#39) |
| worker (in the repo) | the worker commits `docs/hello.md` in the fixture repo, leaves the checkout on `main`, and writes its report to `.groove/handoffs/` |
| worker in the repo is a groove session | a warning unless that worker got groove's context, from the groove under test, and the task still has one `### <id>` Work log entry |
| worker (worktree) | the worker commits `docs/bye.md` on the task branch and writes its report to the hub's `.groove/handoffs/` |
| worker ran unattended | a warning if a worker stopped for approval (the script approves it and saves the screen) |
| worker in a worktree gets groove | A warning if the worker in the worktree loaded groove's context, was sent back by the worklog gate, or wrote `.groove/memory` files in the worktree (#22). When it wrote files, the script test-merges the task branch into main in a throwaway clone and lists any conflicts |
| park refuses without a report | A third task has a session tab but no worker and no report. `/groove:session-park` must leave it In Progress, not log it as parked, and keep the tab open. (Hiding a real report doesn't work: once the lead has committed it, the lead restores it from git. Waiting on a still-working worker races, since workers can finish in seconds) |
| session-list | `/groove:session-list` lists both tasks |
| session_list.py | groove's session-list script, fed herdr's live `tab list` / `workspace list` / `agent list` JSON, finds both tasks and their agents, each row ending with the task's worktree or repo. The lead can rebuild the table by hand when the script is wrong, so the skill check alone doesn't catch this (#24) |
| session-list stays read-only | a warning if session-list asks the user anything. The script cancels the question with Esc, so session-list can't park a task before the park checks run (#27) |
| session-park (in the repo, worktree) | Each task ends Done with a Final Summary and its tab closed, and still records its worker's `session`. The worktree is kept, and the task's Work log entry is updated to say it was parked. The script answers park's question with Done, or confirms in the chat if park asks there |
| resume | A fourth task runs `/groove:session-start`. Its brief makes the worker stop after a first turn, without doing the work or reporting. The script then closes the tab without parking. A second `/groove:session-start` must resume the recorded Claude session (`claude --resume`) in the same folder: the new worker reports the same session id (#23). The script accepts the resume offer, in a dialog or in the chat |
| daily-end reminder | only fires 16:00–21:00, so outside those hours it's skipped |
