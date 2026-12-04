---
name: groove-admin-claude-hooks
description: "Install groove's Claude Code native shell hooks into .claude/settings.json. Enables deterministic session-end reminders, git activity capture, automatic session-capture drafts, managed-path protection, and an opt-in worklog gate."
license: MIT
allowed-tools: Read Write Edit Glob Bash(git:*) Bash(mkdir:*) Bash(chmod:*) AskUserQuestion
metadata:
  author: andreadellacorte
---

<!-- groove:managed — do not edit; changes will be overwritten by groove update -->

# groove-admin-claude-hooks

Install groove's Claude Code native shell hooks. These run outside the model — deterministic, unconditional — and complement groove's advisory markdown hooks (`.groove/hooks/start.md`, `end.md`).

Use `--disable <hook>` to remove a specific hook. Use `--list` to show current status.

## Outcome

Selected hooks are registered in `.claude/settings.json` and shell scripts are written to `.groove/hooks/claude/`. Hooks fire automatically on Claude Code lifecycle events without any model involvement.

## Available hooks

| Name | Event | Matcher | What it does |
|---|---|---|---|
| `daily-end-reminder` | `Stop` | — | If hour is 16–21 local time and `.groove/index.md` exists, prints a reminder to run `/groove-daily-end` |
| `git-activity-buffer` | `PostToolUse` | `Bash` | If the Bash command contains `git commit`, appends a timestamped line to `.groove/.cache/git-activity-buffer.txt` |
| `block-managed-paths` | `PreToolUse` | `Write`, `Edit`, `Bash` | Blocks writes to `.agents/skills/groove*` and `.claude/skills/groove*` (exit 2). For Bash it string-matches redirects and in-place edits (`>`, `>>`, `tee`, `sed -i`, `perl -i`) aimed at those paths; `cp`, `mv` and Python writes still get through |
| `context-reprime` | `SessionStart` | `startup\|compact` | Runs the prime script directly — ensures full workflow context is loaded after every session start and compaction |
| `version-check` | `PostToolUse` | — | Checks for a new groove version once per hour; calls `groove-utilities-check` |
| `session-capture` | `Stop` | — | If there is git activity this session (commits since midnight, working changes, or buffered commits), stages a capture draft to `.groove/.cache/pending-capture.md` for next-session review. Silent. |
| `worklog-gate` (opt-in) | `Stop` | — | Sends the turn back once when work isn't tracked: a session of 5+ tool calls that hasn't touched today's Work log, or uncommitted `.groove/` files that groove's `git.*` strategy commits. Tells Claude to log the thread, update the task and commit. With `STRICT=1` at the top of the script, any uncommitted file triggers it. Doesn't check tasks. Prime adds the "keep track as you go" rule when it is installed. |

## Steps

### `--list`

Read `.claude/settings.json` if it exists. Report which groove hooks are registered and which scripts exist in `.groove/hooks/claude/`. Exit.

### `--disable <hook>`

Remove the named hook's entry from `.claude/settings.json` (leave the script in place). Report removed / not found. Exit.

### Default (install)

1. Ask which hooks to enable (default: all six standard hooks; `worklog-gate` is opt-in and only installed when named):
   ```
   Which hooks to install? (all / comma-separated: daily-end-reminder, git-activity-buffer, block-managed-paths, context-reprime, version-check, session-capture)
   Press enter for all. Add worklog-gate to also install the opt-in worklog gate (e.g. "all, worklog-gate").
   ```

2. Read `.claude/settings.json` if it exists; parse as JSON (default `{}`). Never discard existing non-groove entries.

3. Create `.groove/hooks/claude/` directory if absent. Make each script executable (`chmod +x`).

4. For each selected hook: write the shell script and merge the hook entry into `.claude/settings.json`.

5. Write `.claude/settings.json` with the merged result.

6. Report summary:
   ```
   ✓ daily-end-reminder  — Stop hook → .groove/hooks/claude/daily-end-reminder.sh
   ✓ git-activity-buffer — PostToolUse/Bash hook → .groove/hooks/claude/git-activity-buffer.sh
   ✓ block-managed-paths — PreToolUse/Write+Edit+Bash hook → .groove/hooks/claude/block-managed-paths.sh
   ✓ context-reprime     — SessionStart hook → groove-utilities-prime.sh
   ✓ version-check       — PostToolUse hook → .groove/hooks/claude/version-check.sh
   ✓ session-capture     — Stop hook → .groove/hooks/claude/session-capture.sh
   ✓ worklog-gate        — Stop hook → .groove/hooks/claude/worklog-gate.sh (only if selected)
   ✓ .claude/settings.json updated
   ```

## Shell script templates

Write these verbatim to `.groove/hooks/claude/`. Never overwrite an existing script without showing a diff and confirming.

### `daily-end-reminder.sh`

```bash
#!/usr/bin/env bash
# groove: Stop hook — remind about /groove-daily-end during work hours
hour=$(date +%H)
if [ -f "$CLAUDE_PROJECT_DIR/.groove/index.md" ] && [ "$hour" -ge 16 ] && [ "$hour" -le 21 ]; then
  echo "groove: end of work hours — consider running /groove-daily-end"
fi
```

### `git-activity-buffer.sh`

```bash
#!/usr/bin/env bash
# groove: PostToolUse/Bash hook — buffer git commits for memory log
input=$(cat)
command=$(echo "$input" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('tool_input',{}).get('command',''))" 2>/dev/null)
if echo "$command" | grep -q "git commit"; then
  # sed -E, not grep -P: BSD grep (macOS) has no -P, so every message logged as <no message>.
  # Takes the first line of -m "..." (or -am "..."), only on the line that runs commit, so multi-line messages work.
  msg=$(printf '%s\n' "$command" | sed -nE 's/.*commit[^;&|]*[[:space:]]-[a-zA-Z]*m[[:space:]]+"([^"]*).*/\1/p' | head -1)
  case "$msg" in '$('*) msg="" ;; esac  # -m "$(cat <<EOF ...)" has no inline text
  # Otherwise use git's own "[branch abc1234] subject" line; absent if the commit failed or ran with -q
  [ -z "$msg" ] && msg=$(echo "$input" | python3 -c "import sys,json; r=json.load(sys.stdin).get('tool_response') or {}; print(r.get('stdout','') if isinstance(r,dict) else r)" 2>/dev/null | sed -nE 's/^\[[^]]+ [0-9a-f]{7,}\] (.*)/\1/p' | head -1)
  mkdir -p "$CLAUDE_PROJECT_DIR/.groove/.cache"
  echo "$(date '+%Y-%m-%d %H:%M') | ${msg:-<no message>}" >> "$CLAUDE_PROJECT_DIR/.groove/.cache/git-activity-buffer.txt"
fi
```

### `block-managed-paths.sh`

```bash
#!/usr/bin/env bash
# groove: PreToolUse hook (Write, Edit, Bash) — block edits to groove-managed skill files
# Managed paths: .agents/skills/groove* and .claude/skills/groove* (symlinks into .agents/skills/).
# Write/Edit get an absolute file_path, so it is made relative to the project root before matching.
# Bash is a string match on redirects and in-place edits (>, >>, tee, sed -i, perl -i) whose target
# is a managed path. It is not a sandbox: python open(), cp and mv still get through.
# Exit 2 blocks the tool call and shows the message to Claude; any other exit code does not block.
input=$(cat)
hit=$(printf '%s' "$input" | ROOT="${CLAUDE_PROJECT_DIR:-$PWD}" python3 -c '
import sys, json, os, re
d = json.load(sys.stdin)
ti = d.get("tool_input") or {}
root = os.environ["ROOT"].rstrip("/") + "/"
managed = r"(\.agents|\.claude)/skills/groove"
path = ti.get("file_path") or ti.get("notebook_path") or ""
if path:
    rel = path[len(root):] if path.startswith(root) else path
    if re.match(managed, rel):
        print(rel)
    sys.exit(0)
cmd = ti.get("command") or ""
# Heredoc bodies are data, not commands: drop them so text that merely mentions a managed path passes.
lines, kept, i = cmd.split("\n"), [], 0
while i < len(lines):
    kept.append(lines[i])
    delims = re.findall(r"(?<!<)<<-?(?!<)\s*[\"\x27]?(\w+)", lines[i])
    i += 1
    for delim in delims:
        while i < len(lines) and lines[i].strip() != delim:
            i += 1
        i += 1
cmd = "\n".join(kept)
prefix = r"[\"\x27]?(\$CLAUDE_PROJECT_DIR/|\$\{CLAUDE_PROJECT_DIR\}/|\./|" + re.escape(root) + r")?"
patterns = (
    r"(>>?|\btee(\s+-a)?)\s*" + prefix + managed,
    r"\b(sed|perl)\b[^;&|]*\s-[a-zA-Z]*i[^;&|]*" + managed,
)
if any(re.search(p, cmd) for p in patterns):
    print(cmd.splitlines()[0][:120] if cmd else "")
' 2>/dev/null)
if [ -n "$hit" ]; then
  echo "groove: blocked — '$hit' writes to a groove-managed skill. These files are replaced by groove update; change them upstream in groove instead." >&2
  exit 2
fi
exit 0
```

### `version-check.sh`

```bash
#!/usr/bin/env bash
# groove: PostToolUse hook — check for new groove version (once per hour)
CACHE="$CLAUDE_PROJECT_DIR/.groove/.cache/last-version-check-ts"
mkdir -p "$CLAUDE_PROJECT_DIR/.groove/.cache"
now=$(date +%s)
if [ -f "$CACHE" ]; then
  last=$(cat "$CACHE")
  diff=$((now - last))
  [ "$diff" -lt 3600 ] && exit 0
fi
echo "$now" > "$CACHE"
bash "$CLAUDE_PROJECT_DIR/.agents/skills/groove-utilities-check/scripts/check.sh" 2>/dev/null || true
```

### `session-capture.sh`

```bash
#!/usr/bin/env bash
# groove: Stop hook — stage a session capture draft from git activity for next-session review
ROOT="${CLAUDE_PROJECT_DIR:-$PWD}"
[ -f "$ROOT/.groove/index.md" ] || exit 0
command -v git >/dev/null 2>&1 || exit 0
git -C "$ROOT" rev-parse --git-dir >/dev/null 2>&1 || exit 0

CACHE="$ROOT/.groove/.cache"
PENDING="$CACHE/pending-capture.md"
BUFFER="$CACHE/git-activity-buffer.txt"

commits=$(git -C "$ROOT" log --since=midnight --oneline 2>/dev/null)
# status --short, not diff --stat HEAD: the latter misses untracked (new) files
changes=$(git -C "$ROOT" status --short 2>/dev/null)
buffered=""
[ -s "$BUFFER" ] && buffered=$(cat "$BUFFER")

# No activity → clear any stale draft and stay silent.
if [ -z "$commits" ] && [ -z "$changes" ] && [ -z "$buffered" ]; then
  rm -f "$PENDING"
  exit 0
fi

mkdir -p "$CACHE"
{
  echo "# Pending capture — $(date '+%Y-%m-%d %H:%M')"
  echo
  echo "## Commits since midnight"
  echo "${commits:-(none)}"
  echo
  echo "## Working changes"
  echo "${changes:-(none)}"
  if [ -n "$buffered" ]; then
    echo
    echo "## Buffered commit messages"
    echo "$buffered"
  fi
} > "$PENDING"
```

### `worklog-gate.sh` (opt-in)

```bash
#!/usr/bin/env bash
# groove: Stop hook (opt-in) — keep track of work as it happens
# Sends the turn back once when work isn't tracked, and tells Claude how to close out:
# log it in today's Work log, update the task, commit if groove's git strategy says so.
# It checks the daily log and uncommitted groove files; it does not check tasks.
# Settings: this script is yours once installed, so edit these two lines to taste.
MIN_TOOL_CALLS=5   # sessions with fewer tool calls never trigger the daily-log check
STRICT=0           # 1 = any uncommitted file in the repo triggers the gate (notes repos); 0 = only .groove/ files
ROOT="${CLAUDE_PROJECT_DIR:-$PWD}"
[ -f "$ROOT/.groove/index.md" ] || exit 0
git -C "$ROOT" rev-parse --git-dir >/dev/null 2>&1 || exit 0
cat | python3 -c '
import json, os, re, subprocess, sys
from datetime import date, datetime
root, min_calls, strict = sys.argv[1], int(sys.argv[2]), sys.argv[3] == "1"
try: d = json.load(sys.stdin)
except Exception: d = {}
if d.get("stop_hook_active"): sys.exit(0)   # loop guard: already sent back once this turn
cfg = open(os.path.join(root, ".groove/index.md")).read()
def git_key(k, default):
    m = re.search(r"^git:\s*\n((?:[ \t]+.*\n?)*)", cfg, re.M)
    v = re.search(rf"^[ \t]+{k}:[ \t]*([\w-]+)", m.group(1), re.M) if m else None
    return v.group(1) if v else default
mem, tasks = git_key("memory", "ignore-all"), git_key("tasks", "ignore-all")
g = re.search(r"^graph:\s*\n[ \t]+path:[ \t]*(\S+)", cfg, re.M)
graph = g.group(1).strip("/") if g else ""
reasons = []
status = subprocess.run(["git", "-C", root, "status", "--porcelain", "-uall"], capture_output=True, text=True).stdout.splitlines()  # -uall: list files inside untracked folders
paths = [l[3:] for l in status if not l.endswith(".DS_Store")]
if not strict:
    keep = []
    for p in paths:
        if p.startswith(".groove/memory/") and mem == "commit-all": keep.append(p)
        elif p.startswith(".groove/memory/") and mem == "hybrid" and not p.startswith(".groove/memory/sessions/"): keep.append(p)
        elif p.startswith(".groove/tasks/") and tasks == "commit-all": keep.append(p)
        elif graph and not graph.startswith(".groove/") and p.startswith(graph + "/") and mem != "ignore-all": keep.append(p)
    paths = keep
if paths:
    reasons.append(f"{len(paths)} uncommitted path(s): " + " ".join(paths[:8]))
today = date.today().isoformat()
log = os.path.join(root, ".groove/memory/daily", today + ".md")
tp = d.get("transcript_path") or ""
if tp and os.path.exists(tp):
    calls, started = 0, None
    with open(tp) as f:
        for line in f:
            calls += line.count("\"type\":\"tool_use\"")
            if started is None and "\"timestamp\"" in line:
                try: started = datetime.fromisoformat(json.loads(line)["timestamp"].replace("Z", "+00:00")).timestamp()
                except Exception: pass
    if calls >= min_calls:
        if not os.path.exists(log):
            reasons.append(f"no daily log for {today} yet")
        elif started and os.path.getmtime(log) < started:
            reasons.append("today'"'"'s Work log has no entry from this session")
if not reasons: sys.exit(0)
commit = mem != "ignore-all" or tasks == "commit-all" or strict
steps = [f"(1) add or update this thread'"'"'s entry under ## Work log in .groove/memory/daily/{today}.md (create the file and section if missing): what was done and for whom, artefacts (paths, links), decisions, and what is still open. One entry per thread of work; update it when the thread continues",
         "(2) update or create the matching task" + (f", and add or update a node in {graph}/ for any new person, team, product or resource (/groove-utilities-graph-node)" if graph else "")]
if commit: steps.append("(3) commit locally in logical chunks; never push")
print(json.dumps({"decision": "block", "reason":
    f"groove worklog-gate: work is not tracked yet ({'"'"'; '"'"'.join(reasons)}). Close out: " + "; ".join(steps) +
    ". This gate does not check tasks. If the session did nothing worth recording, say so in one line and stop."}))
' "$ROOT" "$MIN_TOOL_CALLS" "$STRICT"
```

## `.claude/settings.json` entries

Merge these into the `hooks` key. Preserve all other keys.

```json
{
  "hooks": {
    "Stop": [
      {
        "hooks": [
          { "type": "command", "command": "bash $CLAUDE_PROJECT_DIR/.groove/hooks/claude/daily-end-reminder.sh" }
        ]
      },
      {
        "hooks": [
          { "type": "command", "command": "bash $CLAUDE_PROJECT_DIR/.groove/hooks/claude/session-capture.sh" }
        ]
      }
    ],
    "PostToolUse": [
      {
        "matcher": "Bash",
        "hooks": [
          { "type": "command", "command": "bash $CLAUDE_PROJECT_DIR/.groove/hooks/claude/git-activity-buffer.sh" }
        ]
      },
      {
        "hooks": [
          { "type": "command", "command": "bash $CLAUDE_PROJECT_DIR/.groove/hooks/claude/version-check.sh" }
        ]
      }
    ],
    "PreToolUse": [
      {
        "matcher": "Write",
        "hooks": [
          { "type": "command", "command": "bash $CLAUDE_PROJECT_DIR/.groove/hooks/claude/block-managed-paths.sh" }
        ]
      },
      {
        "matcher": "Edit",
        "hooks": [
          { "type": "command", "command": "bash $CLAUDE_PROJECT_DIR/.groove/hooks/claude/block-managed-paths.sh" }
        ]
      },
      {
        "matcher": "Bash",
        "hooks": [
          { "type": "command", "command": "bash $CLAUDE_PROJECT_DIR/.groove/hooks/claude/block-managed-paths.sh" }
        ]
      }
    ],
    "SessionStart": [
      {
        "matcher": "startup|clear|compact",
        "hooks": [
          {
            "type": "command",
            "command": "bash $CLAUDE_PROJECT_DIR/.agents/skills/groove-utilities-prime/scripts/groove-utilities-prime.sh"
          }
        ]
      }
    ]
  }
}
```

For the opt-in `worklog-gate`, append one more `Stop` entry:

```json
{
  "hooks": [
    { "type": "command", "command": "bash $CLAUDE_PROJECT_DIR/.groove/hooks/claude/worklog-gate.sh" }
  ]
}
```

When merging, make groove's entries match the template, treating each entry as event + matcher + command:

- A (matcher, command) pair from the template that isn't registered under that event: add it. A command the template registers under several matchers on purpose (`block-managed-paths` under `Write`, `Edit` and `Bash`) gets one entry per matcher, so re-running adds only the missing ones.
- A groove command registered under the same event with a matcher the template no longer uses (for example SessionStart `startup|compact` when the template says `startup|clear|compact`): update that entry's matcher instead of adding a second entry.
- Never add duplicates, and never change or remove entries whose command isn't one of groove's.

## Constraints

- Never overwrite non-groove entries in `.claude/settings.json`
- Never overwrite an existing script without diff + confirmation
- Scripts use `python3` to parse JSON stdin — if python3 is absent, skip that hook and warn
- `block-managed-paths` is aggressive: if it causes false positives the user can disable it with `--disable block-managed-paths`
- After install: remind the user that hooks take effect on the next Claude Code session restart
- `.groove/hooks/claude/` follows the `git.hooks` git strategy from `.groove/index.md`
