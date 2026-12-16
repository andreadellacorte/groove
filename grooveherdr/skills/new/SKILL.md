---
name: new
description: "Set up a new groovespace in one go: make the folder, git init, a git identity the user picks, groove installed and set up for it (committed), listed on the board, and a herdr space with a Claude session. Use for 'set up a new groovespace at ~/Workspace/x', 'start a new repo for y with groove', 'new space for z'."
license: MIT
allowed-tools: Bash(python3:*) Bash(herdr:*) AskUserQuestion
metadata:
  author: andreadellacorte
---

# new

Arguments given: $ARGUMENTS

They're the folder for the new groovespace, and optionally a label for its herdr space.

## Outcome

A new groovespace, ready to work in:
- the folder, a git repository with a git identity the user picked;
- groove installed for it and set up by groove's own install, then committed locally;
- listed on the board;
- a herdr space labelled after it, with a Claude session started there;
- the default shape, unless the user asks for a bare one (`--bare`): that session is the groovespace's **coordinator**. Its tab is named after the groovespace, its first turn introduces it (what it's for and what to ask it), `.groove/IDENTITY.md` has a Coordinator section, and `roles: coordinator` records it.
  - **Loops and desks come later, by request.** "This session should run all the time" sets keep-alive and the `loops` role. "Every Friday at 15:00, plan next week" sets a timed prompt (`--days fri`) and the `desks` role.

Anything the user has to answer themselves, such as Claude's question whether to trust the folder, is left to them, and they're told where.

## Steps

1. **The folder.** Take it from the arguments. If it's only a name, put it next to the grooveherdr's home (`<parent of the home>/<name>`) and say where. If nothing is given, ask.
2. **Run** `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/newspace.py" <folder>` (add `--label <name>` when the user gave one). Every step checks before it acts, so running it again finishes what an earlier run couldn't.
   - Exit 2: it refused, for example the home folder, the grooveherdr's home, a folder inside another groovespace, or a temp folder. Say why, in its words, and ask for another folder.
   - Exit 3: the folder has no git identity. Go to step 3.
   - Exit 1: a step failed. Show the `✗` line and what to do about it.
3. **Identity** (exit 3 only). Ask with AskUserQuestion which identity this groovespace should commit as. Offer each identity the script listed, showing the name, the email and the repo it came from, plus "Another one" and "None for now". Never pick one for the user: work and personal repos can sit side by side, and the nearest repo may hold the wrong one.
   - A listed one: run the script again with `--identity-from <that repo>`. It goes into this repo's own git config, never the global one.
   - Another one: ask for the name and email, run `git -C <folder> config user.name "<name>"` and `git -C <folder> config user.email "<email>"`, then run the script again.
   - None for now: run it again with `--no-identity`. groove's files stay staged and nothing is committed. Running `/groove:admin-install` in that folder after an identity is set makes the commit.
4. **Report** in a few lines: where the folder is, what it commits as, the groove version it got, and the space and its coordinator session (which will introduce itself once Claude's trust question is answered). The shape is written only once a session was started: with herdr missing, `--no-space` or a space that couldn't be made, the `ℹ shape:` line says how to make a session the coordinator later. A line that says "not committed" means there's no git identity yet: say so, and that running `/groove:admin-install` in that folder after setting one commits everything.
   - When the output has an `ℹ trust:` line, tell the user plainly: Claude in the new space is asking whether to trust the folder; that's their call; answer it in that space. Never answer it for them: no `herdr agent send-keys`, `pane send-keys` or `agent prompt` into that session.
   - Offer to switch to the space (`herdr workspace focus <id>`, the id from `herdr workspace list`), but don't switch on your own.

## Constraints

- Never accept Claude's folder-trust question, or any other question in the new session, for the user.
- Never set or copy a git identity the user didn't pick, and never set one globally.
- One space per groovespace: when a space already runs in the folder, the script makes no second one.
- Don't create groovespaces in temp or cache folders. They aren't kept, and the board leaves them out.
