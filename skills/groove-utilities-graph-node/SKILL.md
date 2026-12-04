---
name: groove-utilities-graph-node
description: "Add or update a node in the relationship graph (a person, team, product or resource) and its edges. Use when a new person, team, product or resource comes up, or a relationship changes."
license: MIT
allowed-tools: Read Write Edit Glob Grep AskUserQuestion
metadata:
  author: andreadellacorte
---

<!-- groove:managed — do not edit; changes will be overwritten by groove update -->

# groove-utilities-graph-node

## Outcome

The graph has one node for the thing described, with its typed edges, in the format of `<graph.path>/README.md`. An existing node is updated rather than duplicated.

## Acceptance Criteria

- The node file is `<graph.path>/<type folder>/<id>.md` with frontmatter `id`, `type`, `title`, and only the edge keys that apply
- No duplicate node: an existing node for the same thing was found and updated
- Edges are merged, never duplicated, and existing edges are kept unless the user asked to remove them
- Ids referenced in edges that have no node yet are reported

## Steps

1. Read `graph.path` from `.groove/index.md`. If it is not set: report `graph is off — run /groove-utilities-graph-install` and exit.
2. Read `<graph.path>/README.md` for the node format and edge keys.
3. From the arguments or the conversation, work out the type (`person`, `team`, `product`, `resource`), the title, and the relationships.
4. Look for an existing node: Grep `id:` and `title:` across the graph for the name, case-insensitive. One match: update it. Several plausible matches: ask which one. None: create a node.
5. New node: id is the title in kebab-case; if that id exists for something else, add a short qualifier (e.g. `sam-rivera-finance`). Write the frontmatter, then a body with whatever context was given, linking other nodes with `[[id]]`.
6. Existing node: merge the new edges into the lists, keep everything else, and append new context to the body. Change `status` (e.g. to `former`) only when told.
7. Report the file path, the edges added, and any referenced ids that have no node yet, with a one-line offer to create them.

## Constraints

- Tasks go in the task backend, not the graph; link them with `tasks: [ID]`.
- Drop empty edge keys. One fact per edge; nuance in the body.
- Never guess between two people with the same name; ask, or note the doubt in the body.
- Keep notes about people factual. The graph may be committed and read by others.
