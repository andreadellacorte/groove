---
name: groove-utilities-graph-render
description: "Draw part of the relationship graph as a Mermaid diagram: around one node, by type, or by tag. Read-only."
license: MIT
allowed-tools: Read Write Glob Grep
metadata:
  author: andreadellacorte
---

<!-- groove:managed — do not edit; changes will be overwritten by groove update -->

# groove-utilities-graph-render

## Outcome

A Mermaid `flowchart` of the requested part of the graph, built from the nodes' frontmatter edges, shown in the reply (or written to a file when asked). The graph itself is not changed.

## Acceptance Criteria

- Every node in scope appears once, labelled with its `title`
- Every edge between nodes in scope appears, labelled with its edge key
- Nothing outside the requested scope is drawn, except as a single "+N more" note per node at the edge of the scope

## Steps

1. Read `graph.path` from `.groove/index.md`. If it is not set: report `graph is off — run /groove-utilities-graph-install` and exit.
2. Scope, from the arguments:
   - a node id, with optional depth (default 1): that node and everything within that many edges, in either direction
   - `type:<type>` or `tag:<tag>`: all matching nodes and the edges between them
   - nothing: the whole graph; if it has more than 60 nodes, ask for a scope instead
3. Read the frontmatter of the nodes in scope. Edges come from the edge keys (`reports_to`, `manages`, `member_of`, `owns`, `depends_on`, `peer_of`, `related_to`); `tasks` and `tags` are not drawn.
4. Build `flowchart LR`: one node per id with its title as the label, shaped by type (person `([title])`, team `[[title]]`, product `[title]`, resource `>title]`), and one arrow per edge labelled with the key, e.g. `sam_rivera -- owns --> billing_service`. Mermaid ids use `_` in place of `-`.
5. Show the diagram in a ```mermaid block. If `--out <file>` was given, write it there too.
6. List ids referenced in edges that have no node file.

## Constraints

- Read-only for graph files: never edit nodes.
- Draw only stated edges; don't add inverses as separate arrows.
