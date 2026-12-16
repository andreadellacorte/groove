#!/usr/bin/env python3
"""Move a repo from a groove 0.x setup (copied skills and hook scripts) to the 1.0 plugin.

Idempotent: safe to re-run. Removes only what groove created and reports each change.
Usage: python3 to-1.0.0.py [--repo DIR] [--remove-cursor-hooks] [--check]
  --check  change nothing: list what's left of a 0.x setup (lib/groove.py's legacy_setup(), the check session start
           and admin-doctor use) and exit 1 when there is any, 0 when there's none. /groove:admin-update runs it
           rather than globbing in the shell: under zsh a glob that matches nothing fails the whole command.
Python 3.9 compatible, standard library only.
"""
import json
import os
import re
import shutil
import sys

COMPANIONS = {"find-skills", "agent-browser", "pdf-to-markdown"}
GROOVE_SOURCE = "andreadellacorte/groove"
HOOK_SCRIPTS = ["daily-end-reminder.sh", "git-activity-buffer.sh", "block-managed-paths.sh",
                "version-check.sh", "session-capture.sh", "worklog-gate.sh", "context-reprime.sh"]
LEGACY_COMMAND = re.compile(r"\.groove/hooks/claude/|\.agents/skills/groove|groove-utilities-prime")
MEMORY_DIRS = ["daily", "weekly", "monthly", "git", "specs", "learned", "docs"]

repo = os.getcwd()
if "--repo" in sys.argv:
    repo = sys.argv[sys.argv.index("--repo") + 1]
remove_cursor_hooks = "--remove-cursor-hooks" in sys.argv
if "--check" in sys.argv:
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "lib"))
    from groove import legacy_setup  # noqa: E402
    left = legacy_setup(os.path.realpath(repo))
    print("groove 0.x leftovers: " + ", ".join(left) if left else "✓ no groove 0.x leftovers")
    sys.exit(1 if left else 0)
changes = []
warnings = []


def p(*parts):
    return os.path.join(repo, *parts)


def remove(path, what):
    if os.path.islink(path) or os.path.isfile(path):
        os.remove(path)
    elif os.path.isdir(path):
        shutil.rmtree(path)
    else:
        return
    changes.append("removed " + what)


def load_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return None


def save_json(path, data):
    with open(path, "w") as f:
        json.dump(data, f, indent=2)
        f.write("\n")


# 1. Copied skills. 0.x installed every groove skill into .agents/skills/ and linked it into
#    .claude/skills/. An old /groove-admin-update run against 1.0 also pulls the new names in,
#    so anything the lock file attributes to groove goes too. Companions stay.
lock_path = p("skills-lock.json")
lock = load_json(lock_path)
from_groove = set()
if isinstance(lock, dict):
    entries = lock.get("skills", lock)
    if isinstance(entries, dict):
        from_groove = {n for n, e in entries.items() if isinstance(e, dict) and e.get("source") == GROOVE_SOURCE}
for base in (p(".agents", "skills"), p(".claude", "skills"), p(".cursor", "skills")):
    if not os.path.isdir(base):
        continue
    for name in sorted(os.listdir(base)):
        if name in COMPANIONS:
            continue
        if name.startswith("groove") or name in from_groove:
            remove(os.path.join(base, name), os.path.relpath(os.path.join(base, name), repo))
# links left pointing at removed skills
skills_dir = p(".claude", "skills")
if os.path.isdir(skills_dir):
    for name in sorted(os.listdir(skills_dir)):
        link = os.path.join(skills_dir, name)
        if os.path.islink(link) and not os.path.exists(link):
            remove(link, "dangling link .claude/skills/" + name)
if isinstance(lock, dict):
    entries = lock.get("skills", lock)
    gone = [n for n in list(entries) if (n.startswith("groove") or n in from_groove) and n not in COMPANIONS]
    if gone:
        for n in gone:
            del entries[n]
        save_json(lock_path, lock)
        changes.append("dropped {} groove entries from skills-lock.json".format(len(gone)))

# 2. Hook scripts and their settings entries. Read the worklog gate's mode first.
gate = None
gate_script = p(".groove", "hooks", "claude", "worklog-gate.sh")
settings_path = p(".claude", "settings.json")
settings = load_json(settings_path)
settings_unreadable = (os.path.exists(settings_path) and not isinstance(settings, dict)
                       and open(settings_path).read().strip() != "")
settings_as_read = json.dumps(settings, sort_keys=True) if isinstance(settings, dict) else None
if os.path.exists(gate_script):
    gate = "strict" if re.search(r"^STRICT=1", open(gate_script).read(), re.M) else "on"
elif settings and "worklog-gate" in json.dumps(settings):
    gate = "on"
if isinstance(settings, dict) and isinstance(settings.get("hooks"), dict):
    hooks, removed = settings["hooks"], 0
    for event in list(hooks):
        kept = []
        for entry in hooks[event]:
            inner = [h for h in entry.get("hooks", []) if not LEGACY_COMMAND.search(str(h.get("command", "")))]
            removed += len(entry.get("hooks", [])) - len(inner)
            if inner:
                entry["hooks"] = inner
                kept.append(entry)
        if kept:
            hooks[event] = kept
        else:
            del hooks[event]
    if removed and not hooks:
        del settings["hooks"]
    if removed:
        changes.append("removed {} groove 0.x hook entries from .claude/settings.json".format(removed))
for script in HOOK_SCRIPTS:
    remove(p(".groove", "hooks", "claude", script), ".groove/hooks/claude/" + script)
try:
    os.rmdir(p(".groove", "hooks", "claude"))
except OSError:
    pass

# 3. Cursor leftovers from before 0.23.0.
cursor_hooks = p(".cursor", "hooks.json")
data = load_json(cursor_hooks)
if isinstance(data, dict) and isinstance(data.get("hooks"), dict):
    n = 0
    for event in list(data["hooks"]):
        keep = [h for h in data["hooks"][event] if ".groove/hooks/cursor/" not in str(h.get("command", ""))]
        n += len(data["hooks"][event]) - len(keep)
        if keep:
            data["hooks"][event] = keep
        else:
            del data["hooks"][event]
    if n:
        if not data["hooks"] and set(data) <= {"version", "hooks"}:
            os.remove(cursor_hooks)
        else:
            save_json(cursor_hooks, data)
        changes.append("removed {} groove entries from .cursor/hooks.json".format(n))
if os.path.isdir(p(".groove", "hooks", "cursor")):
    if remove_cursor_hooks:
        remove(p(".groove", "hooks", "cursor"), ".groove/hooks/cursor/")
    else:
        changes.append("kept .groove/hooks/cursor/ (re-run with --remove-cursor-hooks to delete it)")
for d in (p(".cursor", "skills"), p(".cursor")):
    try:
        os.rmdir(d)
        changes.append("removed empty " + os.path.relpath(d, repo))
    except OSError:
        pass

# 4. Config and folders.
index_path = p(".groove", "index.md")
if os.path.exists(index_path):
    cfg = open(index_path).read()
    new = cfg
    if not re.search(r"^[ \t]+storage:", new, re.M) and re.search(r"^[ \t]+backend:", new, re.M):
        new = re.sub(r"^([ \t]+)backend:", r"\1storage:", new, count=1, flags=re.M)
        changes.append("renamed tasks.backend to tasks.storage")
    if gate and not re.search(r"^worklog:", new, re.M):
        end = new.index("\n---", 3)
        new = new[:end] + "\nworklog:\n  gate: " + gate + new[end:]
        changes.append("worklog gate kept as worklog.gate: " + gate)
    if new != cfg:
        with open(index_path, "w") as f:
            f.write(new)
for d in MEMORY_DIRS:
    path = p(".groove", "memory", d)
    if not os.path.isdir(path):
        os.makedirs(path)
        changes.append("created .groove/memory/" + d + "/")

# 5. Project settings: turn the plugin on for this repo, keeping everything else. Save when anything
#    differs from the file as read, so hook entries removed in step 2 are written even when the plugin
#    was already on. A file that isn't a JSON object is left alone rather than replaced.
if settings_unreadable:
    warnings.append("left .claude/settings.json alone: it isn't valid JSON. Fix it and run this again "
                    "to remove groove's 0.x hook entries and turn the plugin on")
else:
    settings = settings if isinstance(settings, dict) else {}
    before = json.dumps(settings, sort_keys=True)
    settings.setdefault("extraKnownMarketplaces", {}).setdefault(
        "groove", {"source": {"source": "github", "repo": GROOVE_SOURCE}, "autoUpdate": True})
    settings.setdefault("enabledPlugins", {}).setdefault("groove@groove", True)
    if json.dumps(settings, sort_keys=True) != before:
        changes.append("project settings: groove plugin on (.claude/settings.json)")
    if json.dumps(settings, sort_keys=True) != settings_as_read:
        os.makedirs(p(".claude"), exist_ok=True)
        save_json(settings_path, settings)

lines = ["✓ " + c for c in changes] + ["⚠ " + w for w in warnings]
print("\n".join(lines) if lines else "✓ nothing to migrate")
