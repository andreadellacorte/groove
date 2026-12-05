#!/usr/bin/env python3
"""Move a repo's tasks from beans to Backlog.md (groove 1.x → 2.0).

Dry run by default: prints what it would do and changes nothing. Pass --apply to convert.
Idempotent: once converted, a second run reports "nothing to migrate".

  - every bean under the beans path (`.beans.yml` → beans.path) becomes a Backlog.md task in
    .groove/tasks/tasks/ (archived beans go to .groove/tasks/archive/tasks/)
  - IDs are kept when the beans prefix is letters plus a dash (GRV-a1b2 stays GRV-a1b2); otherwise
    each ID gets a prefix, the map is written to .groove/memory/migrations/beans-to-backlog.md and
    references in memory and graph files are rewritten
  - status, priority, type, tags, parent, blocking, order and dates are kept; the body's
    Acceptance Criteria, Progress and Summary of Changes / Reasons for Scrapping sections move
    into Backlog.md's sections, everything else stays in the description
  - writes backlog.config.yml at the repo root and creates the task folders, in every repo: tasks are
    always on in 2.0
  - removes the settings 2.0 dropped (tasks.*, memory.review_days, git.*, herdr.worktree_root) and
    leaves .groove/.gitignore exactly as it is
  - removes the bean files and .beans.yml only after every task was written
  - tasks.storage linear or github: nothing is imported; the user gets a note

Usage: python3 to-2.0.0.py [--repo DIR] [--apply]
Python 3.9 compatible, standard library only.
"""
import json
import os
import re
import sys
from datetime import datetime, timezone

repo = os.getcwd()
if "--repo" in sys.argv:
    repo = sys.argv[sys.argv.index("--repo") + 1]
APPLY = "--apply" in sys.argv
PLUGIN_ROOT = os.environ.get("CLAUDE_PLUGIN_ROOT") or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TEMPLATE = os.path.join(PLUGIN_ROOT, "skills", "admin-install", "templates", "backlog.config.yml")
TASKS_DIR = ".groove/tasks"
BACKLOG_DIRS = {"tasks", "drafts", "docs", "decisions", "milestones"}  # Backlog.md's own folders
STATUS = {"todo": ("To Do", None), "in-progress": ("In Progress", None), "completed": ("Done", None),
          "scrapped": ("Done", "scrapped"), "draft": ("To Do", "draft")}
NOTES = {"progress"}
SUMMARY = {"summary of changes", "reasons for scrapping"}

changes, warnings = [], []


def p(*parts):
    return os.path.join(repo, *parts)


def read(path, default=""):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except Exception:
        return default


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


# ---- a small YAML reader: enough for beans' flat front matter and .beans.yml -------------------

def scalar(v):
    v = v.strip()
    if not v or v in ("~", "null"):
        return ""
    if v.startswith('"'):
        try:
            return json.loads(v)
        except Exception:
            return v.strip('"')
    if v.startswith("'"):
        return v[1:-1].replace("''", "'") if v.endswith("'") and len(v) > 1 else v[1:]
    return re.sub(r"\s+#.*$", "", v)


def parse_yaml(text):
    """Top-level keys, with nested maps one level deep and block or flow lists."""
    out, key, sub = {}, None, None
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip())
        item = re.match(r"^\s*-\s*(.*)$", line)
        if item and key is not None:
            target = out[key] if sub is None else out[key][sub]
            if not isinstance(target, list):
                target = []
                if sub is None:
                    out[key] = target
                else:
                    out[key][sub] = target
            target.append(scalar(item.group(1)))
            continue
        m = re.match(r"^\s*([\w.-]+):\s*(.*)$", line)
        if not m:
            continue
        k, v = m.group(1), m.group(2)
        if indent == 0:
            key, sub = k, None
            out[k] = flow(v) if v.strip() else {}
        elif isinstance(out.get(key), dict):
            sub = k
            out[key][k] = flow(v) if v.strip() else []
    return {k: ([] if v == {} else v) for k, v in out.items()}


def flow(v):
    v = v.strip()
    if v.startswith("[") and v.endswith("]"):
        return [scalar(x) for x in v[1:-1].split(",") if x.strip()]
    return scalar(v)


def front_matter(text):
    m = re.match(r"---[ \t]*\n(.*?)\n---[ \t]*(?:\n|$)", text, re.S)
    if not m:
        return None, text
    return m.group(1), text[m.end():]


# ---- beans ------------------------------------------------------------------------------------

def bean_id(fm_text, fields, filename, prefix):
    m = re.search(r"^#\s*(\S+)\s*$", fm_text, re.M)
    if m:
        return m.group(1)
    if fields.get("id"):
        return fields["id"]
    name = filename[:-3]
    if "--" in name:
        return name.split("--", 1)[0]
    if "." in name:
        return name.split(".", 1)[0]
    if prefix and name.startswith(prefix):
        return prefix + name[len(prefix):].split("-", 1)[0]
    return name.split("-", 1)[0]


def find_beans(root, prefix):
    found = []
    for d, dirs, files in os.walk(root):
        rel = os.path.relpath(d, root)
        top = rel.split(os.sep)[0]
        dirs[:] = sorted(x for x in dirs if not x.startswith("."))
        if rel == ".":
            dirs[:] = [x for x in dirs if x not in BACKLOG_DIRS]
        elif rel == "archive":
            dirs[:] = [x for x in dirs if x not in BACKLOG_DIRS]
        if top in BACKLOG_DIRS:
            continue
        for f in sorted(files):
            if not f.endswith(".md"):
                continue
            path = os.path.join(d, f)
            fm_text, body = front_matter(read(path))
            if fm_text is None:
                continue
            fields = parse_yaml(fm_text)
            if "title" not in fields or "status" not in fields:
                continue
            found.append({
                "path": path, "fields": fields, "body": body.strip("\n"),
                "id": bean_id(fm_text, fields, f, prefix),
                "archived": top == "archive",
                "mtime": os.path.getmtime(path),
            })
    return found


def iso(value, fallback):
    """beans timestamps (RFC 3339, maybe with nanoseconds or an offset) as UTC seconds."""
    m = re.match(r"(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}(?::\d{2})?)(?:\.\d+)?\s*(Z|[+-]\d{2}:?\d{2})?$", str(value).strip())
    if not m:
        return datetime.fromtimestamp(fallback, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if fallback else ""
    t = m.group(2) if m.group(2).count(":") == 2 else m.group(2) + ":00"
    off = (m.group(3) or "Z").replace("Z", "+00:00")
    if re.match(r"[+-]\d{4}$", off):
        off = off[:3] + ":" + off[3:]
    dt = datetime.strptime(m.group(1) + "T" + t + off.replace(":", ""), "%Y-%m-%dT%H:%M:%S%z")
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def split_sections(body):
    """Level-2 sections outside code fences: [(heading or None, text)]."""
    sections, heading, lines, fence = [], None, [], False
    for line in body.splitlines():
        if line.lstrip().startswith("```"):
            fence = not fence
        m = None if fence else re.match(r"^##\s+(.+?)\s*#*\s*$", line)
        if m:
            sections.append((heading, "\n".join(lines)))
            heading, lines = m.group(1), []
        else:
            lines.append(line)
    sections.append((heading, "\n".join(lines)))
    return sections


def convert_body(body):
    desc, ac, notes, summary = [], [], [], []
    for heading, text in split_sections(body):
        name = (heading or "").strip().lower().rstrip(":")
        if name == "acceptance criteria":
            for line in text.splitlines():
                m = re.match(r"^\s*[-*]\s+(?:\[([ xX])\]\s*)?(.+)$", line)
                if m:
                    ac.append((m.group(1) in ("x", "X"), m.group(2).strip()))
                elif line.strip():
                    ac.append((False, line.strip()))
        elif name in NOTES:
            notes.append(text.strip("\n"))
        elif name in SUMMARY:
            text = text.strip("\n")
            summary.append(text if name == "summary of changes" else "**{}**\n\n{}".format(heading.strip(), text))
        else:
            desc.append(text.strip("\n") if heading is None else "## {}\n{}".format(heading, text.rstrip("\n")))
    out = []

    def section(title, marker, parts):
        content = "\n\n".join(x for x in parts if x.strip()).strip("\n")
        if content:
            out.append("## {}\n\n<!-- SECTION:{}:BEGIN -->\n{}\n<!-- SECTION:{}:END -->".format(title, marker, content, marker))

    section("Description", "DESCRIPTION", desc)
    if ac:
        items = ["- [{}] #{} {}".format("x" if done else " ", i, text) for i, (done, text) in enumerate(ac, 1)]
        out.append("## Acceptance Criteria\n<!-- AC:BEGIN -->\n" + "\n".join(items) + "\n<!-- AC:END -->")
    section("Implementation Notes", "NOTES", notes)
    section("Final Summary", "FINAL_SUMMARY", summary)
    return "\n\n".join(out)


def q(s):
    return "'" + str(s).replace("'", "''") + "'"


def yaml_list(key, items):
    return "{}: []".format(key) if not items else "{}:\n".format(key) + "\n".join("  - " + q(x) for x in items)


def slug(title):
    s = re.sub(r"[^\w]+", "-", title, flags=re.U).strip("-")
    return s[:60].rstrip("-") or "task"


def as_list(v):
    if isinstance(v, list):
        return [x for x in v if x]
    return [v] if v else []


# ---- the migration ----------------------------------------------------------------------------

def storage_of(cfg):
    m = re.search(r"^tasks:[ \t]*\n((?:[ \t]+.*\n?)*)", cfg, re.M)
    v = re.search(r"^[ \t]+(?:storage|backend):[ \t]*(\S+)", m.group(1), re.M) if m else None
    return v.group(1) if v else ""


# Keys groove 2.0 dropped: tasks.storage (tasks are always Backlog.md), the git.* strategy (.gitignore's
# job), the display limits and review window (the skills decide), and herdr.worktree_root (a convention now).
DROPPED = {"tasks": ["storage", "backend", "list_limit", "analyse_limit"], "memory": ["review_days"],
           "git": ["memory", "tasks", "hooks"], "herdr": ["worktree_root"]}


def drop_key(cfg, section, key):
    """Remove section.key, and the section header if nothing is left under it. Returns (cfg, removed value)."""
    m = re.search(r"^" + section + r":[ \t]*\n((?:[ \t]+.*\n)*)", cfg, re.M)
    if not m:
        return cfg, None
    line = re.search(r"^[ \t]+" + key + r":[ \t]*(.*)\n", m.group(1), re.M)
    if not line:
        return cfg, None
    body = m.group(1)[:line.start()] + m.group(1)[line.end():]
    head = cfg[:m.start()] + (section + ":\n" + body if re.search(r"\S", body) else "")
    return head + cfg[m.end():], line.group(1).split("#")[0].strip()


def graph_path(cfg):
    m = re.search(r"^graph:[ \t]*\n((?:[ \t]+.*\n?)*)", cfg, re.M)
    v = re.search(r"^[ \t]+path:[ \t]*(\S+)", m.group(1), re.M) if m else None
    return v.group(1) if v else ""


def main():
    index_path = p(".groove", "index.md")
    cfg = read(index_path)
    if not cfg:
        print("✓ nothing to migrate (no .groove/index.md)")
        return 0
    storage = storage_of(cfg)
    new_cfg = cfg

    dropped = []
    for section, keys in DROPPED.items():
        for key in keys:
            new_cfg, value = drop_key(new_cfg, section, key)
            if value is not None:
                dropped.append("{}.{}".format(section, key))
    if dropped:
        changes.append("removed settings groove 2.0 dropped: " + ", ".join(dropped))
    if storage in ("linear", "github"):
        warnings.append("groove 2.0 keeps tasks only in Backlog.md. Nothing was imported from {}: see "
                        "\"Importing from Linear or GitHub\" in migrations/1.0.0-to-2.0.0.md.".format(storage))
    elif storage == "none":
        warnings.append("tasks were off in this repo; groove 2.0 always tracks them, so the task store is set up "
                        "(empty).")

    beans_cfg = parse_yaml(read(p(".beans.yml")))
    b = beans_cfg.get("beans") if isinstance(beans_cfg.get("beans"), dict) else {}
    beans_path = p(b.get("path") or ".beans")
    old_prefix = b.get("prefix") or ""
    beans = find_beans(beans_path, old_prefix) if os.path.isdir(beans_path) else []
    migrate_beans(beans, old_prefix, new_cfg, beans_path)

    # .groove/.gitignore is the user's file now: groove never rewrites it. Only say what may be worth adding.
    gi = read(p(".groove", ".gitignore"))
    if re.search(r"^/?tasks/?\s*$", gi, re.M) and not re.search(r"^/?handoffs/?\s*$", gi, re.M):
        warnings.append(".groove/.gitignore ignores tasks/ but not handoffs/, where herdr session briefs and "
                        "reports go; add handoffs/ if they should stay local too.")
    buffer = p(".groove", ".cache", "git-activity-buffer.txt")
    if os.path.exists(buffer):
        changes.append("removed .groove/.cache/git-activity-buffer.txt (its hook is gone)")
        if APPLY:
            os.remove(buffer)

    if new_cfg != cfg:
        if APPLY:
            write(index_path, new_cfg)
    for w in warnings:
        print("⚠ " + w)
    if not changes:
        print("✓ nothing to migrate")
        return 0
    head = "" if APPLY else "Dry run — nothing changed. Re-run with --apply to do this:\n"
    print(head + "\n".join(("✓ " if APPLY else "  would: ") + c for c in changes))
    return 0


def migrate_beans(beans, old_prefix, cfg, beans_path):
    letters = re.sub(r"[^A-Za-z]", "", old_prefix).upper()
    keep_ids = bool(re.match(r"^[A-Za-z]+-$", old_prefix))
    prefix = letters or re.sub(r"[^A-Za-z]", "", os.path.basename(os.path.abspath(repo))).upper() or "TASK"

    id_map = {}
    for bean in beans:
        old = bean["id"]
        if keep_ids and old.lower().startswith(old_prefix.lower()):
            id_map[old] = prefix + "-" + old[len(old_prefix):]
        else:
            rest = old[len(old_prefix):] if old_prefix and old.startswith(old_prefix) else old
            id_map[old] = prefix + "-" + re.sub(r"[^A-Za-z0-9.]", "", rest)
    lookup = {k.lower(): v for k, v in id_map.items()}

    def new_id(x):
        return lookup.get(str(x).lower(), str(x))

    # blocking (on the blocker) becomes a dependency of the blocked task
    deps = {bean["id"]: [new_id(x) for x in as_list(bean["fields"].get("blocked_by"))] for bean in beans}
    for bean in beans:
        for target in as_list(bean["fields"].get("blocking")):
            for other in beans:
                if other["id"].lower() == str(target).lower() and new_id(bean["id"]) not in deps[other["id"]]:
                    deps[other["id"]].append(new_id(bean["id"]))
    ordered = sorted((bn for bn in beans if bn["fields"].get("order")), key=lambda bn: str(bn["fields"]["order"]))
    ordinal = {bn["id"]: (i + 1) * 1000 for i, bn in enumerate(ordered)}

    types = set()
    written, kept, counts = [], [], {}
    for bean in beans:
        f = bean["fields"]
        nid = new_id(bean["id"])
        status, label = STATUS.get(str(f.get("status", "")).lower(), ("To Do", None))
        labels = as_list(f.get("tags"))
        extra = label or (None if str(f.get("status", "")).lower() in STATUS else str(f.get("status") or ""))
        if extra and extra not in labels:
            labels.append(extra)
        counts[status if not label else label] = counts.get(status if not label else label, 0) + 1
        lines = ["---", "id: " + nid, "title: " + q(f.get("title", "")), "status: " + status, "assignee: []",
                 "created_date: " + q(iso(f.get("created_at", ""), bean["mtime"]))]
        if f.get("updated_at"):
            lines.append("updated_date: " + q(iso(f["updated_at"], bean["mtime"])))
        lines += [yaml_list("labels", labels), yaml_list("dependencies", deps[bean["id"]])]
        if f.get("parent"):
            lines.append("parent_task_id: " + new_id(f["parent"]))
        if f.get("type"):
            lines.append("type: " + str(f["type"]))
            types.add(str(f["type"]))
        if f.get("priority"):
            lines.append("priority: " + str(f["priority"]))
        if bean["id"] in ordinal:
            lines.append("ordinal: {}".format(ordinal[bean["id"]]))
        lines.append("---")
        body = rewrite(convert_body(bean["body"]), id_map) if bean["body"].strip() else ""
        text = "\n".join(lines) + "\n" + ("\n" + body + "\n" if body else "")
        folder = os.path.join(TASKS_DIR, "archive", "tasks") if bean["archived"] else os.path.join(TASKS_DIR, "tasks")
        dest = p(folder, "{} - {}.md".format(nid.lower(), slug(str(f.get("title", "")))))
        existing = [x for x in os.listdir(p(folder)) if x.lower().startswith(nid.lower() + " - ")] if os.path.isdir(p(folder)) else []
        if existing:
            kept.append(nid)
            continue
        written.append((dest, text, bean))

    config_path = p("backlog.config.yml")
    if not os.path.exists(config_path):
        template = read(TEMPLATE)
        if not template:
            raise SystemExit("✗ can't read the Backlog.md config template at " + TEMPLATE)
        name = os.path.basename(os.path.abspath(repo))
        template = "".join(line for line in template.splitlines(True) if not line.startswith("#"))
        config = template.replace("[PROJECT_NAME]", name).replace("[PREFIX]", prefix)
        missing = sorted(types - set(re.findall(r'"([^"]+)"', re.search(r"^types:.*$", config, re.M).group(0))))
        if missing:
            config = re.sub(r"^(types: \[.*)\]$", lambda m: m.group(1) + "".join(', "{}"'.format(t) for t in missing) + "]",
                            config, count=1, flags=re.M)
        changes.append("wrote backlog.config.yml (tasks in {}, prefix {})".format(TASKS_DIR, prefix))
        if APPLY:
            write(config_path, config)
            for folder in ("tasks", os.path.join("archive", "tasks")):
                os.makedirs(p(TASKS_DIR, folder), exist_ok=True)

    if written:
        summary = ", ".join("{} {}".format(n, s) for s, n in sorted(counts.items()))
        archived = sum(1 for _, _, bn in written if bn["archived"])
        changes.append("converted {} beans to Backlog.md tasks ({}{})".format(
            len(written), summary, ", {} archived".format(archived) if archived else ""))
    if kept:
        changes.append("kept {} tasks that already exist in Backlog.md: {}".format(len(kept), ", ".join(kept)))

    moved = {k: v for k, v in id_map.items() if k != v and k.upper() != v.upper()}
    if APPLY:
        for dest, text, _ in written:
            write(dest, text)
    if moved:
        changes.append("gave {} beans new IDs (map in .groove/memory/migrations/beans-to-backlog.md)".format(len(moved)))
        if APPLY:
            rows = "\n".join("| {} | {} |".format(k, v) for k, v in sorted(moved.items()))
            write(p(".groove", "memory", "migrations", "beans-to-backlog.md"),
                  "# beans → Backlog.md task IDs\n\nWritten by the groove 2.0 migration on {}.\n\n| beans | Backlog.md |\n|---|---|\n{}\n"
                  .format(datetime.now(timezone.utc).strftime("%Y-%m-%d"), rows))
        rewrite_references(moved, cfg)

    # Remove the beans store only now, after every task was written.
    for bean in beans:
        if APPLY:
            os.remove(bean["path"])
    if beans:
        changes.append("removed {} bean files".format(len(beans)))
    if APPLY:
        for d, _, _ in sorted(os.walk(p(TASKS_DIR, "archive")), key=lambda x: -len(x[0])):
            if d != p(TASKS_DIR, "archive", "tasks") and os.path.isdir(d) and not os.listdir(d) \
                    and os.path.relpath(d, p(TASKS_DIR, "archive")) not in BACKLOG_DIRS:
                os.rmdir(d)
    if APPLY and os.path.abspath(beans_path) != os.path.abspath(p(TASKS_DIR)) and os.path.isdir(beans_path):
        for d, _, _ in sorted(os.walk(beans_path), key=lambda x: -len(x[0])):
            if not os.listdir(d):
                os.rmdir(d)
    if os.path.exists(p(".beans.yml")):
        changes.append("removed .beans.yml")
        if APPLY:
            os.remove(p(".beans.yml"))


def safe_to_rewrite(old):
    # A bare beans ID like "test" could be an ordinary word: rewrite only IDs with a prefix or a digit.
    return "-" in old or any(c.isdigit() for c in old)


def rewrite(text, id_map):
    for old, new in id_map.items():
        if old != new and safe_to_rewrite(old):
            text = re.sub(r"(?<![\w-])" + re.escape(old) + r"(?![\w])", new, text)
    return text


def rewrite_references(moved, cfg):
    roots = [p(".groove", "memory")]
    if graph_path(cfg):
        roots.append(p(graph_path(cfg)))
    touched = 0
    for root in roots:
        for d, _, files in os.walk(root):
            for f in files:
                path = os.path.join(d, f)
                if not f.endswith(".md") or path.endswith("beans-to-backlog.md"):
                    continue
                text = read(path)
                new = rewrite(text, moved)
                if new != text:
                    touched += 1
                    if APPLY:
                        write(path, new)
    if touched:
        changes.append("rewrote task IDs in {} memory/graph files".format(touched))
    skipped = sorted(k for k in moved if not safe_to_rewrite(k))
    if skipped:
        warnings.append("IDs without a prefix or digit weren't rewritten in memory files (they could be ordinary "
                        "words): " + ", ".join(skipped))


if __name__ == "__main__":
    sys.exit(main())
