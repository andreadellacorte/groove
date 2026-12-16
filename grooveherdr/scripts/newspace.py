#!/usr/bin/env python3
"""Set up a new groovespace in one go: the folder, git, groove, the registry, and a herdr space with a Claude session.

  newspace.py FOLDER [--identity-from REPO | --no-identity] [--label NAME] [--no-space] [--bare] [--include-temp]

Each step checks before it acts, so a re-run finishes what an earlier one couldn't:
  1. refuse, before making anything: the home folder, the grooveherdr's home, a folder inside another groovespace,
     the system temp dirs and the cache folder (--include-temp allows those, for tests), and a space label another
     folder's space has
  2. mkdir and `git init`
  3. a git identity (git's environment variables or the folder's git config, includeIf rules too). Without one it
     stops with exit 3 and lists the identities the registry's groovespaces and the folder's neighbours commit as:
     the user picks, since work and personal repos sit side by side. --identity-from REPO copies that repo's
     user.name and user.email into the folder's own git config; --no-identity goes on without one (groove's files
     stay staged, uncommitted)
  4. `claude plugin install groove@groove --scope project` in the folder
  5. that plugin's admin-install script (install.py --no-doctor): groove's setup, committed
  6. the registry: the folder is listed as a groovespace (groovespaces.py --add)
  7. a herdr space labelled after the folder, with a Claude session started in it. Claude asks whether to trust a
     folder it hasn't seen. That question is the user's: this never answers it, and says where to answer it.
  8. the default shape (#120), unless --bare: that first session is the groovespace's coordinator. Its tab is
     named after the groovespace (not "coordinator", which every groovespace would share), its first turn
     introduces it (what it's for, what to ask it), .groove/IDENTITY.md gets a Coordinator section (committed), and
     `roles: coordinator` records it (roles.py, #119). Loops and desks come later, by request.

Exit 0 done (or done up to Claude's trust question); 1 a step failed; 2 refused, or bad arguments; 3 a git identity
is needed: ask the user, then run again with --identity-from REPO or --no-identity.
Python 3.9, standard library only.
"""
import argparse
import json
import os
import re
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import groovespaces  # noqa: E402
import space  # noqa: E402
from common import run_all as run  # noqa: E402

TRUST = re.compile(r"trust this folder|one you trust|Do you trust", re.I)


def last(out):
    return (out.splitlines() or ["?"])[-1]


def existing_ancestor(path):
    while path and not os.path.exists(path) and path != os.path.dirname(path):
        path = os.path.dirname(path)
    return path


def refusal(folder, include_temp):
    """Why this folder can't become a new groovespace, or ""."""
    home = os.path.realpath(os.path.expanduser("~"))
    if folder in (home, os.path.realpath("/")):
        return "{} is the home folder: pick a folder for this groovespace, such as {}".format(
            folder, os.path.join(home, "<name>"))
    coordinator = groovespaces.coordinator_home()
    if coordinator and folder == coordinator:
        return "{} is the grooveherdr's own home".format(folder)
    if groovespaces.is_temp(folder) and not include_temp:
        return "{} is under a temp or cache folder, where groovespaces aren't kept".format(folder)
    # the nearest folder that exists: groovespace_of() can't look at one that doesn't yet
    inside = groovespaces.groovespace_of(existing_ancestor(folder))
    if inside and inside != folder:
        return "{} is inside the groovespace {}: a new one needs its own folder".format(folder, inside)
    return ""


def identity(repo):
    """(name, email) a repo commits as: git's environment variables, else its git config. email "" when none."""
    env = os.environ.get
    code, out = run(["git", "-C", repo, "config", "--get-regexp", r"^user\.(name|email)$"], timeout=10)
    found = dict(l.split(" ", 1) for l in out.splitlines() if " " in l) if code == 0 else {}
    email = env("GIT_COMMITTER_EMAIL") or env("GIT_AUTHOR_EMAIL") or found.get("user.email") or env("EMAIL") or ""
    name = env("GIT_COMMITTER_NAME") or env("GIT_AUTHOR_NAME") or found.get("user.name") or ""
    return name.strip(), email.strip()


def configured(repo):
    """(name, email) from a repo's git config alone."""
    code, out = run(["git", "-C", repo, "config", "--get-regexp", r"^user\.(name|email)$"], timeout=10)
    found = dict(l.split(" ", 1) for l in out.splitlines() if " " in l) if code == 0 else {}
    return found.get("user.name", "").strip(), found.get("user.email", "").strip()


def suggestions(folder, registry=None, limit=5):
    """[(name, email, repo)]: the identities the registry's groovespaces and the folder's neighbours commit as."""
    known, _ = groovespaces.load_registry(registry or groovespaces.default_registry())
    parent = os.path.dirname(folder)
    try:
        near = [os.path.join(parent, n) for n in sorted(os.listdir(parent))[:200]]
    except OSError:
        near = []
    found, seen = [], set()
    for repo in list(known) + near:
        if os.path.realpath(repo) == folder or not os.path.exists(os.path.join(repo, ".git")):
            continue
        name, email = configured(repo)
        if email and (name, email) not in seen:
            seen.add((name, email))
            found.append((name, email, repo))
            if len(found) >= limit:
                break
    return found


def groove_install_script(folder):
    """The admin-install script of the groove plugin Claude Code installed for this folder, or ""."""
    config = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    try:
        with open(os.path.join(config, "plugins", "installed_plugins.json"), encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return ""
    entries = (data.get("plugins", data) or {}).get("groove@groove", [])
    mine = [e for e in entries if os.path.realpath(e.get("projectPath") or "") == folder]
    for e in (mine or entries)[::-1]:
        script = os.path.join(e.get("installPath", ""), "skills", "admin-install", "scripts", "install.py")
        if os.path.isfile(script):
            return script
    return ""


def agent_name(label):
    """herdr's agent names are [a-z][a-z0-9_-]{0,31}; one not taken yet."""
    base = re.sub(r"[^a-z0-9_-]+", "-", label.lower()).strip("-_") or "space"
    base = (base if base[0].isalpha() else "g" + base)[:29]
    name, n = base, 2
    while space.herdr("agent", "get", name)[0] == 0:
        name, n = "{}-{}".format(base, n), n + 1
    return name


def space_of(folder):
    """The herdr space with a pane in this folder, or None."""
    code, data = space.herdr("pane", "list")
    for p in (data.get("result") or {}).get("panes", []):
        cwd = os.path.realpath(p.get("foreground_cwd") or p.get("cwd") or "")
        if cwd == folder or cwd.startswith(folder + os.sep):
            return p.get("workspace_id")
    return None


COORDINATOR = """
## Coordinator

This groovespace's coordinator is the session in the `{label}` tab (`roles: coordinator` in .groove/index.md). It:
- keeps track of the work here: the tasks, today's log, and what's waiting on whom;
- opens a worker for a task with `/groove:session-start <task ID>`, and parks it once it's done;
- answers the grooveherdr and other sessions by Claude Code's session messaging (a message to a session's name),
  never by typing into anyone's chat;
- asks the user when only the user can decide.
"""
HELLO = ("You're this groovespace's coordinator ({label}): you keep track of the work here, open a worker for a task "
         "with /groove:session-start, and answer the grooveherdr and other sessions by session messaging. Introduce "
         "yourself to the user in a few lines: what you're for here, and what they can ask you (opening a worker for a "
         "task, where things stand, recording a decision). Keep it short, and don't start any work yet.")


def coordinator_section(root, label):
    """The Coordinator section in .groove/IDENTITY.md, written once and committed alone. A line to print."""
    import common
    path = os.path.join(root, ".groove", "IDENTITY.md")
    text = common.read(path)
    if "## Coordinator" in text:
        return "✓ IDENTITY.md already has a Coordinator section"
    with open(path, "a", encoding="utf-8") as f:
        f.write(("\n" if text and not text.endswith("\n") else "") + COORDINATOR.format(label=label))
    if not common.has_identity(root):  # on macOS git would make an author up, for the repo's first commit (#127)
        return "ℹ IDENTITY.md: a Coordinator section, not committed (no git identity)"
    code, out = run(["git", "-C", root, "commit", "-q", "-m",
                     common.commit_message(root, "groove: the coordinator's role (grooveherdr new)"), "--",
                     ".groove/IDENTITY.md"], timeout=30)
    return ("✓ IDENTITY.md: a Coordinator section, committed" if code == 0 else
            "ℹ IDENTITY.md: a Coordinator section, not committed ({})".format(last(out)))


def record_role(root, label):
    """roles: coordinator: <label> in .groove/index.md (#119), through roles.py. A line to print."""
    script = os.path.join(HERE, "roles.py")
    if not os.path.isfile(script):
        return "ℹ roles: this grooveherdr has no roles.py yet, so the coordinator isn't recorded in index.md"
    code, out = run([sys.executable, script, "set", root, "coordinator", label], timeout=60)
    if code != 0:
        return "ℹ roles: not recorded ({})".format(last(out))
    held = re.search(r"not committed(?: \(([^)]*)\))?", out)  # roles.py's own words (#129)
    if held:
        return "ℹ roles: {} is the coordinator, not committed ({})".format(label, held.group(1) or "see roles.py")
    return "✓ roles: {} is the coordinator".format(label)


def open_space(folder, label, shape=True):
    """Create the space and start Claude in it: with `shape`, as the groovespace's coordinator, its tab named after
    the groovespace and its first turn an introduction. (lines to print, whether it failed, whether this run started
    a session: one waiting on Claude's trust question counts)."""
    if not shutil.which("herdr"):
        return ["ℹ herdr isn't on PATH: no space made (open one on {} yourself)".format(folder)], False, False
    existing = space_of(folder)
    if existing:
        return ["✓ herdr: a space already runs in this folder ({}), so no second one".format(existing)], False, False
    taken = space.find_space(label)
    if taken:
        return ["✗ herdr: a space labelled {} already exists for another folder: run again with --label <name>".format(
            label)], True, False
    code, data = space.herdr("workspace", "create", "--cwd", folder, "--label", label, "--no-focus")
    result = data.get("result") or {}
    pane = (result.get("root_pane") or {}).get("pane_id")
    if code != 0 or not pane:
        return ["✗ herdr: couldn't create the space: {}".format((data.get("error") or {}).get("message") or data)], \
            True, False
    time.sleep(1.0)  # let the new pane's shell reach its prompt
    name = agent_name(label)
    tab = (result.get("tab") or {}).get("tab_id")
    if shape and tab:
        # the tab named after the groovespace, not "coordinator": every groovespace would then share that name
        space.herdr("tab", "rename", tab, label)
    code, data = space.herdr("agent", "start", name, "--kind", "claude", "--pane", pane, "--timeout", "30000",
                             *(["--", HELLO.format(label=label)] if shape else []), timeout=60)
    err = data.get("error") or {}
    lines = ["✓ herdr: space {} created".format(label)]
    if code == 0:
        return lines + ["✓ herdr: Claude session {} started in it".format(name)], False, True
    if err.get("code") == "agent_not_ready":
        rc, screen = run(["herdr", "agent", "read", name, "--source", "visible"], timeout=15)
        if TRUST.search(screen or ""):
            return lines + ["ℹ trust: Claude, in the {} space, is asking whether to trust {}. That's the user's to "
                            "answer, in that space: grooveherdr never answers it. Then session {} is ready.".format(
                                label, folder, name)], False, True
        return lines + ["ℹ herdr: Claude session {} started, but it's waiting for input in the {} space: have a "
                        "look there".format(name, label)], False, True
    return lines + ["✗ herdr: couldn't start Claude in it: {}".format(err.get("message") or data)], True, False


def main():
    ap = argparse.ArgumentParser(description="Set up a new groovespace: folder, git, groove, registry, herdr space.")
    ap.add_argument("folder")
    who = ap.add_mutually_exclusive_group()
    who.add_argument("--identity-from", metavar="REPO", help="copy REPO's git user.name and user.email, once the user "
                                                             "picked it")
    who.add_argument("--no-identity", action="store_true", help="go on without a git identity (nothing is committed)")
    ap.add_argument("--label", help="the herdr space's label (default: the folder's name)")
    ap.add_argument("--no-space", action="store_true", help="don't create a herdr space")
    ap.add_argument("--bare", action="store_true",
                    help="no default shape: no coordinator role, IDENTITY section or introduction")
    ap.add_argument("--include-temp", action="store_true", help="allow temp and cache folders (for tests)")
    ap.add_argument("--registry", help=argparse.SUPPRESS)
    a = ap.parse_args()

    folder = os.path.join(os.path.realpath(os.path.dirname(os.path.abspath(os.path.expanduser(a.folder)))),
                          os.path.basename(os.path.abspath(os.path.expanduser(a.folder))))
    why = refusal(folder, a.include_temp)
    if why:
        print("✗ " + why)
        sys.exit(2)
    source = ("", "")
    if a.identity_from:
        repo = os.path.abspath(os.path.expanduser(a.identity_from))
        source = configured(repo) if os.path.isdir(repo) else ("", "")
        if not source[1]:
            print("✗ {} has no git identity to copy (user.email isn't set there)".format(a.identity_from))
            sys.exit(2)
    label = a.label or os.path.basename(folder)
    if not a.no_space and shutil.which("herdr"):
        taken = space.find_space(label)
        if taken and taken.get("workspace_id") != space_of(folder):
            print("✗ a herdr space labelled {} already exists for another folder: pick another label with "
                  "--label <name>".format(label))
            sys.exit(2)
    lines = []

    if not os.path.isdir(folder):
        os.makedirs(folder)
        lines.append("✓ folder {} made".format(folder))
    if run(["git", "-C", folder, "rev-parse", "--is-inside-work-tree"], timeout=10)[0] != 0:
        code, out = run(["git", "init", "-q", folder], timeout=30)
        if code != 0:
            print("\n".join(lines + ["✗ git init failed: " + last(out)]))
            sys.exit(1)
        lines.append("✓ git: initialised")

    if source[1]:
        for key, value in (("name", source[0]), ("email", source[1])):
            if value:
                run(["git", "-C", folder, "config", "--local", "user." + key, value], timeout=10)
        lines.append("✓ git: commits as {} <{}> (copied from {}, this repo's config only)".format(
            source[0], source[1], a.identity_from))
    elif not identity(folder)[1] and not a.no_identity:
        found = suggestions(folder, a.registry)
        print("\n".join(lines + ["? identity: {} has no git identity. Ask the user which to commit as, then run again "
                                 "with --identity-from <repo>, or --no-identity to go on without one (nothing gets "
                                 "committed). Identities other repos here use:".format(folder)] +
                         ["  {}: {} <{}>".format(repo, name or "(no name)", email) for name, email, repo in found] +
                         ([] if found else ["  (none found: the user can set one with git config user.name / "
                                            "user.email in {})".format(folder)])))
        sys.exit(3)

    if not shutil.which("claude"):
        print("\n".join(lines + ["✗ claude isn't on PATH: can't install groove here"]))
        sys.exit(1)
    code, out = run(["claude", "plugin", "install", "groove@groove", "--scope", "project"], cwd=folder, timeout=300)
    if code != 0 and "already" not in out.lower():
        print("\n".join(lines + ["✗ claude plugin install groove@groove failed: " + last(out)]))
        sys.exit(1)
    lines.append("✓ groove plugin installed for this folder")
    script = groove_install_script(folder)
    if not script:
        print("\n".join(lines + ["✗ can't find the groove plugin's install script in Claude Code's plugins"]))
        sys.exit(1)
    plugin_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(script))))
    env = dict(os.environ, CLAUDE_PROJECT_DIR=folder, CLAUDE_PLUGIN_ROOT=plugin_root)
    code, out = run([sys.executable, script, "--no-doctor"], cwd=folder, env=env, timeout=600)
    lines += ["  " + l for l in out.splitlines() if l.strip()]
    if code != 0 or not os.path.isfile(os.path.join(folder, ".groove", "index.md")):
        print("\n".join(lines + ["✗ groove's install didn't finish (exit {})".format(code)]))
        sys.exit(1)
    lines.append("✓ groove set up")

    root = groovespaces.register(folder, a.registry)
    lines.append("✓ listed as a groovespace" if root else "✗ couldn't list it as a groovespace")

    failed, started = False, False
    if not a.no_space:
        more, failed, started = open_space(folder, label, shape=not a.bare)
        lines += more
    # the shape describes a session, so it's written only once this run has started one: IDENTITY's Coordinator
    # section and roles: coordinator are both there, or both missing (#128)
    if not a.bare and started:
        lines.append(coordinator_section(folder, label))
        lines.append(record_role(folder, label))
    elif not a.bare:
        lines.append("ℹ shape: no Claude session was started here, so no coordinator is recorded. Once one runs in a "
                     "tab named {} (herdr's tab label), ask the grooveherdr to \"make the {} tab the coordinator of "
                     "{}\", or run newspace.py again with herdr".format(label, label, os.path.basename(folder)))
    print("\n".join(lines))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
