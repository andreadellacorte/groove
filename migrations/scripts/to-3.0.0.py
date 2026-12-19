#!/usr/bin/env python3
"""groove 2.x → 3.0: the last cleanup of what groove 0.x and 1.x left behind. 3.x's code no longer looks for any of it.

  - 0.x leftovers: groove* skills in .agents/skills/ and .claude/skills/ (copies or links) and their skills-lock.json
    entries, groove's 0.x hook scripts in .groove/hooks/claude/, and their hook commands in .claude/settings.json.
    Other skills, hooks and settings stay.
  - 1.x keys in .groove/index.md: tasks.*, memory.review_days, git.*, herdr.worktree_root.
  - an empty .groove/memory/git/: the 1.0 migration made it, and nothing has used it since 2.0.

beans tasks (.beans.yml, or bean files `*--*.md` in .groove/tasks/) are the user's tasks, so this never converts or
removes them. When it finds any, it stops before changing anything (exit 2): the last 2.x release converts them.

Idempotent: safe to re-run. Reports each change, or "✓ nothing to migrate".
Usage: python3 to-3.0.0.py [--repo DIR] [--dry-run]
Exit 0 done (or nothing to do); 2 beans tasks found, nothing changed.
Python 3.9 compatible, standard library only.
"""
import glob
import json
import os
import re
import shutil
import stat
import sys

GROOVE_SOURCE = "andreadellacorte/groove"
HOOK_SCRIPTS = ["daily-end-reminder.sh", "git-activity-buffer.sh", "block-managed-paths.sh",
                "version-check.sh", "session-capture.sh", "worklog-gate.sh", "context-reprime.sh"]
LEGACY_COMMAND = re.compile(r"\.groove/hooks/claude/|\.agents/skills/groove|groove-utilities-prime")
# Keys groove 2.0 dropped: the task store (always Backlog.md), the git.* strategy (.gitignore's job), the display
# limits and review window (the skills decide), and herdr.worktree_root (a convention).
DROPPED = {"tasks": ["storage", "backend", "list_limit", "analyse_limit"], "memory": ["review_days"],
           "git": ["memory", "tasks", "hooks"], "herdr": ["worktree_root"]}

repo = os.path.abspath(sys.argv[sys.argv.index("--repo") + 1] if "--repo" in sys.argv else os.getcwd())
dry_run = "--dry-run" in sys.argv
done, warnings = [], []


def p(*parts):
    return os.path.join(repo, *parts)


def rel(path):
    """A path in the report, with / on every platform."""
    return os.path.relpath(path, repo).replace(os.sep, "/")


def change(what, act=None):
    """Record a change, and make it unless this is a dry run."""
    if not dry_run and act:
        act()
    done.append(what)


def is_link(path):
    """A symlink, or on Windows a directory junction (what links a folder there without symlink rights), which
    os.path.islink doesn't count before Python 3.12 (#96). Removing it leaves what it points to alone."""
    if os.path.islink(path):
        return True
    try:
        return bool(getattr(os.lstat(path), "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))
    except OSError:
        return False


def writable_retry(func, path, _exc):
    """rmtree's error handler: a read-only file (or folder) can't be deleted on Windows; make it writable and try
    again (#96)."""
    os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
    func(path)


def remove(path):
    if is_link(path):
        try:
            os.remove(path)  # a file symlink, a directory symlink or a junction (Windows removes the link only)
        except OSError:
            os.rmdir(path)
    elif os.path.isfile(path):
        try:
            os.remove(path)
        except PermissionError:
            os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
            os.remove(path)
    elif os.path.isdir(path):
        handler = {"onexc": writable_retry} if sys.version_info >= (3, 12) else {"onerror": writable_retry}
        shutil.rmtree(path, **handler)


def load_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def eol(path):
    """The line ending a file already uses: "\\r\\n" when it has one, else "\\n". A rewrite keeps it, rather than
    Python's default on Windows, which made every line of an LF file show as changed (#96)."""
    try:
        with open(path, "rb") as f:
            return "\r\n" if b"\r\n" in f.read() else "\n"
    except OSError:
        return "\n"


def save_json(path, data):
    with open(path, "w", encoding="utf-8", newline=eol(path)) as f:
        json.dump(data, f, indent=2)
        f.write("\n")


def read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def drop_key(front, section, key):
    """Remove section.key from the frontmatter text, and the section if nothing is left under it. (text, removed?)"""
    m = re.search(r"^" + section + r":[ \t]*\n((?:[ \t]+.*\n)*)", front, re.M)
    line = re.search(r"^[ \t]+" + key + r":.*\n", m.group(1), re.M) if m else None
    if not line:
        return front, False
    body = m.group(1)[:line.start()] + m.group(1)[line.end():]
    return front[:m.start()] + (section + ":\n" + body if re.search(r"\S", body) else "") + front[m.end():], True


def beans_left():
    found = [".beans.yml"] if os.path.exists(p(".beans.yml")) else []
    bean_files = glob.glob(p(".groove", "tasks", "*--*.md"))
    if bean_files:
        found.append("{} bean file(s) in .groove/tasks/".format(len(bean_files)))
    return found


def skills():
    """0.x copied every groove skill into .agents/skills/ and linked it into .claude/skills/."""
    for base in (p(".agents", "skills"), p(".claude", "skills")):
        if not os.path.isdir(base):
            continue
        for name in sorted(os.listdir(base)):
            path = os.path.join(base, name)
            if name.startswith("groove"):
                change("removed " + rel(path), lambda path=path: remove(path))
    lock_path = p("skills-lock.json")
    lock = load_json(lock_path)
    entries = lock.get("skills", lock) if isinstance(lock, dict) else None
    if isinstance(entries, dict):
        gone = [n for n, e in entries.items() if n.startswith("groove")
                and (not isinstance(e, dict) or e.get("source") in (None, GROOVE_SOURCE))]
        if gone:
            def drop():
                for n in gone:
                    del entries[n]
                save_json(lock_path, lock)
            change("dropped {} groove entries from skills-lock.json".format(len(gone)), drop)


def hooks():
    """0.x's hook scripts in .groove/hooks/claude/, and the commands in .claude/settings.json that ran them."""
    settings_path = p(".claude", "settings.json")
    settings = load_json(settings_path)
    if os.path.exists(settings_path) and not isinstance(settings, dict) and read(settings_path).strip():
        warnings.append("left .claude/settings.json alone: it isn't valid JSON. Fix it and run this again to remove "
                        "groove's 0.x hook commands, if it has any")
    elif isinstance(settings, dict) and isinstance(settings.get("hooks"), dict):
        hooks_cfg, removed = settings["hooks"], 0
        for event in list(hooks_cfg):
            kept = []
            for entry in hooks_cfg[event] if isinstance(hooks_cfg[event], list) else []:
                inner = [h for h in entry.get("hooks", []) if not LEGACY_COMMAND.search(str(h.get("command", "")))]
                removed += len(entry.get("hooks", [])) - len(inner)
                if inner:
                    entry["hooks"] = inner
                    kept.append(entry)
            if kept:
                hooks_cfg[event] = kept
            elif isinstance(hooks_cfg[event], list):
                del hooks_cfg[event]
        if removed:
            if not hooks_cfg:
                del settings["hooks"]
            change("removed {} groove 0.x hook command(s) from .claude/settings.json".format(removed),
                   lambda: save_json(settings_path, settings))
    folder = p(".groove", "hooks", "claude")
    for script in HOOK_SCRIPTS:
        path = os.path.join(folder, script)
        if os.path.exists(path):
            change("removed .groove/hooks/claude/" + script, lambda path=path: remove(path))
    if os.path.isdir(folder):
        others = sorted(n for n in os.listdir(folder) if n not in HOOK_SCRIPTS)
        if others:
            warnings.append("kept .groove/hooks/claude/: it holds files groove didn't write ({})".format(
                ", ".join(others)))
        elif not dry_run:
            os.rmdir(folder)


def config():
    path = p(".groove", "index.md")
    text = read(path)
    m = re.match(r"(---[ \t]*\n)(.*?\n)(---[ \t]*(?:\n|$))", text, re.S)
    if not m:
        return
    front, dropped = m.group(2), []
    for section, keys in DROPPED.items():
        for key in keys:
            front, gone = drop_key(front, section, key)
            if gone:
                dropped.append("{}.{}".format(section, key))
    if dropped:
        new = m.group(1) + front + m.group(3) + text[m.end():]

        def write():
            with open(path, "w", encoding="utf-8", newline=eol(path)) as f:
                f.write(new)
        change("removed settings groove 2.0 dropped from .groove/index.md: " + ", ".join(dropped), write)


def memory_git():
    folder = p(".groove", "memory", "git")
    if os.path.isdir(folder) and not os.listdir(folder):
        change("removed the empty .groove/memory/git/", lambda: os.rmdir(folder))


def main():
    beans = beans_left()
    if beans:
        print("✗ this repo still has groove 1.x tasks in beans ({}). groove 3 doesn't convert them, and this migration "
              "never deletes them: convert them with the last 2.x release first (README: upgrading from before 2.0). "
              "Nothing was changed.".format(", ".join(beans)))
        return 2
    skills()
    hooks()
    config()
    memory_git()
    mark = "would: " if dry_run else "✓ "
    lines = [mark + d for d in done] + ["⚠ " + w for w in warnings]
    print("\n".join(lines) if lines else "✓ nothing to migrate")
    return 0


if __name__ == "__main__":
    sys.exit(main())
