#!/usr/bin/env python3
"""Draw part of the relationship graph as a Mermaid flowchart. Read-only.

Usage:
  graph_render.py                     the whole graph (exit 3 when it has more than 60 nodes: ask for a scope)
  graph_render.py <id> [--depth N]    a node and everything within N edges, either direction (default 1)
  graph_render.py type:<type>         every node of that type, and the edges between them
  graph_render.py tag:<tag>           every node with that tag, and the edges between them

Prints a ```mermaid block, then a line per referenced id with no node file.
Exit 1 when the graph is off or the node doesn't exist.
"""
import argparse
import os
import re
import sys
from collections import deque

PLUGIN_ROOT = os.environ.get("CLAUDE_PLUGIN_ROOT") or os.path.abspath(os.path.join(os.path.dirname(__file__), *[".."] * 3))
sys.path.insert(0, os.path.join(PLUGIN_ROOT, "lib"))
from groove import config, frontmatter, get, project_root, read  # noqa: E402

EDGES = ["reports_to", "manages", "member_of", "owns", "depends_on", "peer_of", "related_to"]
SHAPES = {"person": "([{}])", "team": "[[{}]]", "product": "[{}]", "resource": ">{}]"}
WHOLE_GRAPH_LIMIT = 60


def load(folder):
    nodes = {}
    for d, _, files in os.walk(folder):
        for f in sorted(files):
            if f.endswith(".md") and f != "README.md":
                fm = frontmatter(read(os.path.join(d, f)))
                nid = str(fm.get("id") or f[:-3])
                fm["edges"] = [(k, str(t)) for k in EDGES
                               for t in (fm.get(k) if isinstance(fm.get(k), list) else [fm[k]] if fm.get(k) else [])]
                nodes[nid] = fm
    return nodes


def as_list(v):
    return v if isinstance(v, list) else [v] if v else []


def scope(nodes, target, depth):
    if target is None:
        return set(nodes)
    if target.startswith("type:"):
        return {n for n, fm in nodes.items() if fm.get("type") == target[5:]}
    if target.startswith("tag:"):
        return {n for n, fm in nodes.items() if target[4:] in as_list(fm.get("tags"))}
    neighbours = {n: set() for n in nodes}
    for n, fm in nodes.items():
        for _, t in fm["edges"]:
            neighbours[n].add(t)
            neighbours.setdefault(t, set()).add(n)
    seen, queue = {target}, deque([(target, 0)])
    while queue:
        n, d = queue.popleft()
        if d < depth:
            for m in neighbours.get(n, ()):
                if m not in seen:
                    seen.add(m)
                    queue.append((m, d + 1))
    return seen


def mermaid_id(n):
    return re.sub(r"[^\w]", "_", n)


def label(text):
    return '"{}"'.format(str(text).replace('"', "'"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("target", nargs="?")
    ap.add_argument("--depth", type=int, default=1)
    a = ap.parse_args()
    root = project_root()
    path = get(config(root), "graph.path")
    if not path:
        sys.exit("graph is off — run /groove:graph-install")
    nodes = load(os.path.join(root, path))
    if a.target and ":" not in a.target and a.target not in nodes:
        sys.exit("no node {} in {}".format(a.target, path))
    if a.target is None and len(nodes) > WHOLE_GRAPH_LIMIT:
        print("The graph has {} nodes; give a node id, type:<type> or tag:<tag>.".format(len(nodes)))
        sys.exit(3)
    keep = scope(nodes, a.target, a.depth)

    lines, missing, more = ["flowchart LR"], set(), {}
    for n in sorted(keep):
        fm = nodes.get(n)
        if fm is None:
            missing.add(n)
            continue
        lines.append("  {}{}".format(mermaid_id(n), SHAPES.get(fm.get("type"), "[{}]").format(label(fm.get("title") or n))))
    for n in sorted(keep):
        for key, t in nodes.get(n, {}).get("edges", []):
            if t in keep:
                lines.append("  {} -- {} --> {}".format(mermaid_id(n), key, mermaid_id(t)))
            else:
                more[n] = more.get(n, 0) + 1
            if t not in nodes:
                missing.add(t)
    for n, count in sorted(more.items()):
        if n in nodes:
            lines.append("  {0}_more({1}) -.- {0}".format(mermaid_id(n), label("+{} more".format(count))))
    print("```mermaid\n" + "\n".join(lines) + "\n```")
    for n in sorted(missing):
        print("no node file for {}".format(n))


if __name__ == "__main__":
    main()
