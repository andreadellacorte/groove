# Relationship graph

A git-tracked graph of the people, teams, products and resources your work touches, and how they relate. It is plain markdown: typed edges in frontmatter for Claude to query, and `[[wiki-links]]` in the body for context. Claude reads it to answer questions like "who owns X", "who does Y report to" or "what depends on Z", and draws diagrams on demand with `/groove:graph-render`. The files are the source of truth; diagrams are disposable.

## Layout

```
people/      one file per person
teams/       teams, orgs, groups
products/    products, services, systems
resources/   docs, repos, dashboards, tickets: external things you reference
```

Tasks stay in groove's task store (`.groove/tasks/`). A node points at them with `tasks: [ID, ...]`.

## Node format

Each node is `<id>.md`. The id is kebab-case, unique across the whole graph, and is what other nodes link to.

```yaml
---
id: sam-rivera
type: person            # person | team | product | resource
title: Sam Rivera
role: Staff Engineer    # optional, free text
status: active          # active | former
reports_to: [jo-chen]
member_of: [platform-team]
owns: [billing-service]
related_to: [payments-runbook]
tasks: [PRJ-12]
tags: [backend]
---

Free-text notes. Link inline with [[platform-team]].
```

Edge keys: `reports_to`, `manages`, `member_of`, `owns`, `depends_on`, `peer_of`, `related_to`. Each is a list of node ids. Keep only the keys that apply. State an edge once, from whichever side is natural; the inverse is implied (`reports_to` means the other node manages this one, `owns` means owned by, `member_of` means has member).

## Conventions

- One fact per edge; nuance goes in the body.
- If you're unsure which node an id means (two people with the same name), say so in the body rather than guess.
- One node per durable thing. Something that recurs, like a hiring loop or a vendor review, gets one node, not one per instance.
- The graph can hold sensitive notes about people. It's committed unless a `.gitignore` excludes it (`.groove/.gitignore` for a graph under `.groove/memory/`). Keep the repo private if you commit it.
