---
name: graph-install
description: "Turn on the relationship graph: set graph.path in .groove/index.md and create the node folders and README. `/groove:admin-install` turns it on in new repos; this turns it on in a repo set up without it."
license: MIT
allowed-tools: Read Write Edit Glob Bash(mkdir:*) AskUserQuestion
metadata:
  author: andreadellacorte
---

# graph-install

## Outcome

The relationship graph is on: `graph.path` is set in `.groove/index.md`, and that folder holds `people/`, `teams/`, `products/`, `resources/` and a `README.md` describing the node format. Other graph skills, prime and the worklog gate read `graph.path` to know the graph exists.

## Acceptance Criteria

- `.groove/index.md` has a `graph:` section with `path: <path>`, and every other key in the file is unchanged
- `<path>/people/`, `<path>/teams/`, `<path>/products/` and `<path>/resources/` exist
- `<path>/README.md` exists
- Re-running is safe: existing nodes and an existing README are never overwritten

## Steps

1. Read `.groove/index.md`. If `graph.path` is already set and the folder exists, report `✓ graph already on at <path>` and exit.
2. Path: use the argument if one was given (e.g. `/groove:graph-install graph/`). Otherwise ask, with `.groove/memory/graph` as the default.
3. Create the folders: `mkdir -p <path>/people <path>/teams <path>/products <path>/resources`
4. If `<path>/README.md` does not exist, Read `${CLAUDE_SKILL_DIR}/templates/README.md` and Write its content to `<path>/README.md`. Don't shell out to `cp`: this skill isn't allowed to run it.
5. Add to the frontmatter of `.groove/index.md`, editing in place (never regenerate the file):
   ```yaml
   graph:
     path: <path>
   ```
6. Report:
   ```
   ✓ graph on at <path> (people/, teams/, products/, resources/, README.md)
   ✓ graph.path written to .groove/index.md
   ```
   Then one line on git: the graph is committed like any other file unless a `.gitignore` says otherwise (under `.groove/memory/`, check `.groove/.gitignore`).

## Constraints

- Turning the graph off is manual: remove `graph:` from `.groove/index.md`. Never delete nodes.
- No migration exists or is needed: an install without `graph.path` simply has no graph.
