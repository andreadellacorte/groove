---
name: decision
description: "Record a decision the user makes, in their own words, so it can be quoted by its ID instead of restated: \"record this decision\", \"we decided…\", \"from now on…\", \"we're doing X instead, for now\". Also lists decisions, records a deviation (doing something else for now, with a review date) and reviews one. Use $ARGUMENTS as what the user decided, or `list`, `due`, `show D-x`."
license: MIT
allowed-tools: Read Glob Grep Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/decisions.py" *) Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/task.py" *) AskUserQuestion
metadata:
  author: andreadellacorte
---

# decision

Use $ARGUMENTS as what the user decided, or `list`, `due`, `show <D-x>`.

## Outcome

The decision is in `.groove/memory/decisions.md` in the user's own words, verbatim and dated, with an ID (`D-0007`). Everything that carries it on refers to that ID: a task's `decisions:`, a brief, a message to another session. Then nothing gets lost in paraphrase on the way to the agent doing the work.

## Steps

1. **The user's words, exactly.** Take the decision as the user said it in this conversation: their sentence or sentences, verbatim, not a summary, not cleaned up. If they only agreed to something you proposed ("yes, do that"), quote what they agreed to as you put it, and add their reply: the record must show what was decided and that they said yes. If it isn't clear what they decided, ask before recording.
2. **Does it replace an earlier one?** Run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/decisions.py" list`. If one of the active decisions covers the same thing, it's superseded: ask the user if you're not sure.
3. **Record it:** `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/decisions.py" add --title "<a few words>" --said "<the user's words>" [--by "<their name>"] [--supersedes D-x] [--source "<where it was said: a log entry, an issue, a message>"]`. It prints the new ID.
4. **Point the work at it.** For a task that carries it out, `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/task.py" update <task> --set decisions=D-0007` (more than one: `D-0007,D-0003`); `/groove:session-start` quotes those decisions in the worker's brief, verbatim. In today's Work log entry, refer to the decision by ID.
5. **Say it back** in one line: the ID, the title, what it supersedes.

## Deviations

When the work goes another way than a decision says, on purpose and for now (a workaround, a pause), record it under the decision with a date to look at it again: `decisions.py deviate D-x --what "<what's done differently, and why>" --review YYYY-MM-DD`. Ask the user for the review date if they didn't give one.

- `due`: `decisions.py due` lists the deviations whose review date has come. For each, ask the user: back to the decision (`decisions.py review D-x --close "<what happened>"`), keep it for longer (`--next YYYY-MM-DD`), or record a new decision that supersedes the old one.

## Constraints

- Never paraphrase, shorten or tidy the user's words in `--said`; put your own explanation in `--title` or in the Work log, never in the quote.
- Never record your own proposal as the user's decision. If they haven't decided, it isn't a decision.
- Quote decisions by ID everywhere else; don't copy them out in your own words. To show one: `decisions.py show D-x`.
- Never edit a recorded decision's words. A change of mind is a new decision that supersedes it.
