---
name: graph-render
description: "Draw part of the relationship graph as a Mermaid diagram: around one node, by type, or by tag. Read-only."
license: MIT
allowed-tools: Read Write Glob Grep Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/graph_render.py" *)
metadata:
  author: andreadellacorte
---

# graph-render

## Outcome

A Mermaid `flowchart` of the requested part of the graph, built from the nodes' frontmatter edges, shown in the reply (or written to a file when asked). The graph itself is not changed.

## Acceptance Criteria

- Every node in scope appears once, labelled with its `title`
- Every edge between nodes in scope appears, labelled with its edge key
- Nothing outside the requested scope is drawn, except as a single "+N more" note per node at the edge of the scope

## Steps

1. Run `python3 "${CLAUDE_SKILL_DIR}/scripts/graph_render.py" [<id> [--depth N] | type:<type> | tag:<tag>]` with the user's scope (nothing for the whole graph).
   - Exit 1: the graph is off (suggest `/groove:graph-install`) or the node doesn't exist (suggest the closest ids from the graph folder).
   - Exit 3: the whole graph has more than 60 nodes; ask for a scope and run it again.
2. Show its output: a ```mermaid block (nodes shaped by type, one arrow per stated edge, a "+N more" note per node with edges leaving the scope), then any ids that edges reference but have no node file.
3. If `--out <file>` was given, write the mermaid block there too.

## Constraints

- Read-only for graph files: never edit nodes.
- Draw only stated edges; don't add inverses as separate arrows.
