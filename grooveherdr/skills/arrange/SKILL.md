---
name: arrange
description: "Rearrange the user's herdr spaces when they ask, with undo: move a session to another space, close one that's finished, do what 'suggest a layout' proposed, and undo the last of these. Use for 'move week-prep to the planning space', 'put notes' sessions in one space', 'close the finished tabs', 'do suggestion 2', 'undo that'."
license: MIT
allowed-tools: Bash(python3:*) AskUserQuestion
metadata:
  author: andreadellacorte
---

# arrange

Arguments given: $ARGUMENTS

They're what the user wants changed, in their words.

## Outcome

The spaces arranged the way the user asked, and nothing else touched. Every change can be undone ("undo that"): a move goes back, and a closed session is reopened where it was, resuming its Claude conversation.

## Steps

1. **Name what's asked.** Turn the request into sessions and spaces. A session is a tab label, `<space>/<tab label>`, an agent name or a pane id. A space is its label. When the user refers to a proposal ("do suggestion 2", "do what you suggested"), list them with `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/arrange.py" suggested`, and use its numbers. Never take in sessions or spaces the request doesn't name.
2. **Moves:** `arrange.py move <session> --to <space>`, one per session. The request is the go-ahead. A proposed gather is `arrange.py apply <n>`. A space a move leaves empty keeps an empty shell tab, so it doesn't vanish. Say so, and offer to close that space from the board (`X`) if the user wants it gone.
3. **Closes ask first, every time.** Run `arrange.py close <session>`, or `arrange.py apply <n>` for a proposed close, without `--yes`. It prints what closing means and exits 3. Show that to the user and ask with AskUserQuestion. On yes, run it again with `--yes`. A session that's working, asking something or has unsent text is refused: say why, and leave it.
4. **Undo:** `arrange.py undo` reverses the user's last request, every move or close it made. Run it again for the one before. `arrange.py log` shows what can be undone.
5. **Report** in a line or two: what moved or closed, and that "undo that" reverses it.

## Constraints

- Never move or close the grooveherdr's own space or session, or anything in the space the board runs in. The script refuses these anyway.
- Only what the request names. Tidying beyond it is a suggestion (`/grooveherdr:status layout`), not an action.
- `arrange.py` refuses a name two sessions share: ask which one (`<space>/<tab label>`).
