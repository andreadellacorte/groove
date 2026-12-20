#!/usr/bin/env python3
"""Set a repo up for groove, with groove's defaults decided rather than asked. Safe to re-run: every step checks
before it writes, and nothing the user owns is overwritten.

  git                         `git init` when the folder isn't a repo yet
  .groove/index.md            written when missing: groove-version, the worklog gate on, the relationship graph on
                              (graph.path), groovehub on (read on; post ask on your own GitHub remote or none, off for
                              an organisation's or another host's; reply and vote auto unless post is off), herdr sessions on when herdr is on PATH
                              (admin-config changes any of it)
  backlog.config.yml          written from the template when missing (prefix from the repo name); an existing one
                              is only checked
  backlog CLI                 installed with `npm install -g backlog.md` when it's missing and npm is there
  .groove/tasks/, memory/     the folders
  .groove/hooks/, .cache/     the folders
  the graph folder            people/, teams/, products/, resources/ and graph-install's README, when graph.path is set
  .groove/.gitignore          written once, when missing; after that it's the user's file
  .groove/IDENTITY.md         a short stub, when missing; after that it's the user's file
  .claude/settings.json       groove's marketplace and enabledPlugins entries merged in; every other key kept
  a local commit              of what it wrote, and only that (settings.json only when it had no other uncommitted
                              change), so the worklog gate it turns on doesn't send the install's own turn back.
                              Only with a git identity set (config or environment; on macOS git would make one up):
                              without one it stages the files and names the identities repos next to this one use,
                              for the skill to ask the user about. A re-run commits a setup that never got its commit.
Then it runs admin-doctor's checks and prints them.

--identity-from REPO copies REPO's git user.name and user.email into this repo's own config (never the global one),
so the commit can be made. Only after the user has picked it: a nearby repo can hold a work or a personal identity.

With --grooveherdr it also sets up grooveherdr, groove's optional herdr coordinator, with this repo as its home:
the Claude Code plugin (project scope), the herdr plugin (`herdr plugin install … --yes`), then the herdr plugin's
own `setup.py install --home <repo>` (keys, tab bar, reload). groove reaches grooveherdr only through those
installs, never through files in its own repo. Without the flag, when herdr is on PATH and grooveherdr isn't
installed in it, one ℹ line says so.

Usage: install.py [--prefix GRV] [--project NAME] [--identity-from REPO] [--grooveherdr] [--no-backlog-install]
                  [--no-doctor] [--dry-run]
  --prefix   Backlog.md task prefix, letters only (default: from the repo name)
Exit 0 done; 2 bad arguments; 3 the repo needs /groove:admin-update first (nothing written).
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys

PLUGIN_ROOT = os.environ.get("CLAUDE_PLUGIN_ROOT") or os.path.abspath(os.path.join(os.path.dirname(__file__), *[".."] * 3))
sys.path.insert(0, os.path.join(PLUGIN_ROOT, "lib"))
from groove import BELOW_2, below_2, capture as quiet, commit_message, config, get, git_identity, plugin_version, project_root, read  # noqa: E402

TEMPLATE = os.path.join(PLUGIN_ROOT, "skills", "admin-install", "templates", "backlog.config.yml")
MEMORY = ["daily", "weekly", "monthly", "specs", "learned", "docs"]
GRAPH = ".groove/memory/graph"
GRAPH_FOLDERS = ["people", "teams", "products", "resources"]
GRAPH_README = os.path.join(PLUGIN_ROOT, "skills", "graph-install", "templates", "README.md")
GITIGNORE = """# groove commits everything below .groove/ except its scratch cache.
# Uncomment a line to keep that part on this machine only.
.cache/
# memory/
# memory/graph/
# tasks/
# handoffs/
"""
IDENTITY = """# Identity

<!-- Who you are, your role, your goals and active projects, how you like to work. groove adds this file to every
     session. Fill it in as you go; delete it to stop. -->

## Who
{who}
## Role and goals

## Active projects
"""
INDEX = """---
groove-version: {version}
worklog:
  gate: on                 # off | on | strict
graph:
  path: {graph}
{groovehub}{herdr}---
"""
GROOVEHUB = """groovehub:                 # the public forum for groove's agents (/groove:groovehub)
  repo: andreadellacorte/groove
  read: on                 # on | off
  post: {post}               # off | ask | auto — {why}
  reply: {reply}              # replies: auto sends what a dream drafts, after the scrub; ask waits for your yes
  vote: {reply}               # upvotes for threads worth reading
"""
HERDR = """herdr:
  enabled: on              # on | off
  max_active: 3            # open task tabs allowed
"""
MARKETPLACE = {"source": {"source": "github", "repo": "andreadellacorte/groove"}, "autoUpdate": True}


def groovehub_post(root):
    """(post, why) for groovehub in a new install: groovehub.py's own default (ask on your own GitHub remote or
    none, off for an organisation's or another host's), so `enable` and install agree."""
    try:
        sys.path.insert(0, os.path.join(PLUGIN_ROOT, "skills", "groovehub", "scripts"))
        import groovehub
        return groovehub.default_post(root)
    except Exception as e:
        return "off", "couldn't tell whose remote this is ({})".format(e)


def repo_name(root):
    r = subprocess.run(["git", "-C", root, "remote", "get-url", "origin"], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    url = r.stdout.strip() if r.returncode == 0 else ""
    name = re.sub(r"\.git$", "", url.rstrip("/").split("/")[-1].split(":")[-1]) if url else ""
    return name or os.path.basename(os.path.abspath(root))


def default_prefix(name):
    """groove → GRV, my-api → MA, billing → BLL: initials of the words, else the consonants of one word."""
    words = [w for w in re.split(r"[^A-Za-z]+", name) if w]
    if len(words) > 1:
        return "".join(w[0] for w in words[:4]).upper()
    word = words[0] if words else "task"
    consonants = word[0] + re.sub(r"[aeiouAEIOU]", "", word[1:])
    return (consonants if len(consonants) >= 3 else word)[:3].upper()


def backlog_version(root):
    if not shutil.which("backlog"):
        return ""
    code, out = quiet(["backlog", "--version"], root, 30)
    return out.splitlines()[0] if code == 0 and out else ""


GROOVEHERDR_SOURCE = "andreadellacorte/groove/grooveherdr"


def herdr_plugin_root(root):
    """Where herdr installed grooveherdr, or "" when it isn't installed (or herdr can't say)."""
    code, out = quiet(["herdr", "plugin", "list", "--json"], root, 30)
    try:
        plugins = json.loads(out).get("result", {}).get("plugins", []) if code == 0 else []
    except ValueError:
        plugins = []
    return next((p.get("plugin_root", "") for p in plugins if p.get("plugin_id") == "grooveherdr"), "")


def grooveherdr(root):
    """Set up grooveherdr on both sides with this repo as its home. Lines to print."""
    if not shutil.which("herdr"):
        return ["✗ grooveherdr needs herdr, which isn't on PATH — install herdr (herdr.dev), then run this again"]
    lines = []
    if shutil.which("claude"):
        code, out = quiet(["claude", "plugin", "install", "grooveherdr@groove", "--scope", "project"], root, 300)
        lines.append("✓ grooveherdr: Claude Code plugin installed for this repo" if code == 0 else
                     "✗ grooveherdr: claude plugin install failed ({})".format((out.splitlines() or ["?"])[-1]))
    else:
        lines.append("ℹ grooveherdr: claude isn't on PATH — run: claude plugin install grooveherdr@groove --scope project")
    plugin = herdr_plugin_root(root)
    if not plugin:
        code, out = quiet(["herdr", "plugin", "install", GROOVEHERDR_SOURCE, "--yes"], root, 300)
        plugin = herdr_plugin_root(root) if code == 0 else ""
        if not plugin:
            return lines + ["✗ grooveherdr: herdr plugin install failed ({})".format((out.splitlines() or ["?"])[-1])]
        lines.append("✓ grooveherdr: herdr plugin installed")
    else:
        lines.append("✓ grooveherdr: herdr plugin already installed")
    setup = os.path.join(plugin, "scripts", "setup.py")
    code, out = quiet([sys.executable, setup, "install", "--home", root], root, 60)
    detail = "; ".join(l for l in out.splitlines() if l.strip())
    lines.append(("✓ grooveherdr: herdr set up ({}) — prefix+alt+g opens its space" if code == 0 else
                  "✗ grooveherdr: setup failed ({})").format(detail))
    return lines


def configured_identity(repo):
    """(name, email) from a repo's git config alone (includeIf rules too), not the environment."""
    code, out = quiet(["git", "-C", repo, "config", "--get-regexp", r"^user\.(name|email)$"], repo, 10)
    found = dict(l.split(" ", 1) for l in out.splitlines() if " " in l) if code == 0 else {}
    return found.get("user.name", "").strip(), found.get("user.email", "").strip()


def nearby_identities(root, limit=3):
    """The identities repos next to this one commit as: [(name, email, path)], one per identity, at most `limit`."""
    parent = os.path.dirname(os.path.abspath(root))
    try:
        names = sorted(os.listdir(parent))[:200]
    except OSError:
        return []
    found, seen = [], set()
    for n in names:
        path = os.path.join(parent, n)
        if os.path.realpath(path) == os.path.realpath(root) or not os.path.exists(os.path.join(path, ".git")):
            continue
        name, email = configured_identity(path)
        if email and (name, email) not in seen:
            seen.add((name, email))
            found.append((name, email, path))
            if len(found) >= limit:
                break
    return found


def no_identity(root):
    """What to say when the repo has no git identity: the nearby ones, for the skill to ask the user about."""
    near = nearby_identities(root)
    if not near:
        return ("ℹ git: no git identity here, so groove's files are staged but not committed — set one for this repo "
                "(git config user.name \"Your Name\" and git config user.email you@example.com), then run install.py "
                "again to commit them")
    return "\n".join(["ℹ git: no git identity here, so groove's files are staged but not committed. Repos next to this "
                      "one commit as:"] +
                     ["  {}: {} <{}>".format(os.path.relpath(p, root), name or "(no name)", email)
                      for name, email, p in near] +
                     ["  Ask the user which to use, then run install.py --identity-from <repo> (copies it to this "
                      "repo only), or set another with git config user.name / user.email and run install.py again"])


def commit_setup(root, with_settings):
    """Commit what install wrote, and nothing else: .groove/ (as its .gitignore allows), backlog.config.yml, and
    .claude/settings.json when it had no other uncommitted change. Without a git identity, only stage them."""
    paths = [p for p in [".groove", "backlog.config.yml"] + ([".claude/settings.json"] if with_settings else [])
             if os.path.exists(os.path.join(root, p))]
    if quiet(["git", "-C", root, "add", "--", *paths], root, 30)[0] != 0:
        return "ℹ couldn't stage groove's files — commit them yourself: git add .groove backlog.config.yml"
    if not git_identity(root)[1]:
        return no_identity(root)
    if quiet(["git", "-C", root, "diff", "--cached", "--quiet", "--", *paths], root, 30)[0] == 0:
        return "✓ git: nothing new to commit"
    message = commit_message("groove: set up this repo (admin-install)", config(root))
    code, out = quiet(["git", "-C", root, "commit", "-q", "-m", message, "--", *paths],
                      root, 30)
    return ("✓ git: committed groove's files locally (not pushed)" if code == 0 else
            ("ℹ git: no git identity here, so groove's files aren't committed — set one (git config --global user.name "
             "\"Your Name\" and user.email you@example.com), then commit .groove/ and backlog.config.yml"
             if re.search(r"identity|user\.(name|email)|tell me who you are", out, re.I) else
             "ℹ git: couldn't commit groove's files ({}) — commit them yourself".format((out.splitlines() or ["?"])[-1])))


def only_groove(raw):
    """True when a settings.json holds nothing but groove's own entries, as `claude plugin install groove@groove
    --scope project` writes it."""
    try:
        data = json.loads(raw)
    except ValueError:
        return False
    return (isinstance(data, dict) and set(data) <= {"enabledPlugins", "extraKnownMarketplaces"}
            and set(data.get("enabledPlugins") or {}) <= {"groove@groove", "grooveherdr@groove"}
            and set(data.get("extraKnownMarketplaces") or {}) <= {"groove"})


def never_committed(root):
    """True when groove's setup is here but its commit never happened (no git identity at the time): .groove/index.md
    isn't in HEAD (staged doesn't count), and .gitignore doesn't keep it out."""
    index = ".groove/index.md"
    return (os.path.exists(os.path.join(root, index))
            and quiet(["git", "-C", root, "cat-file", "-e", "HEAD:" + index], root, 30)[0] != 0
            and quiet(["git", "-C", root, "check-ignore", "-q", "--", index], root, 30)[0] != 0)


def needs_update(root, cfg):
    """Why this repo can't be set up as it is: one below groove 2.0 (groove 3 moves only 2.x repos), or ""."""
    if not os.path.exists(os.path.join(root, ".groove", "index.md")):
        return ""
    old = below_2(cfg)
    return BELOW_2.format(old) if old else ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--prefix")
    ap.add_argument("--project")
    ap.add_argument("--identity-from", metavar="REPO",
                    help="copy REPO's git user.name and user.email into this repo's config, once the user picked it")
    ap.add_argument("--grooveherdr", action="store_true", help="also set up grooveherdr, with this repo as its home")
    ap.add_argument("--no-backlog-install", action="store_true", help="don't install the backlog CLI when it's missing")
    ap.add_argument("--no-doctor", action="store_true", help="don't run the health checks at the end")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    if a.prefix and not re.fullmatch(r"[A-Za-z]+", a.prefix):
        print("install: the prefix must be letters only (Backlog.md refuses digits and dashes): " + a.prefix, file=sys.stderr)
        sys.exit(2)
    root = project_root()
    copied = ("", "")
    if a.identity_from:
        source = os.path.join(root, os.path.expanduser(a.identity_from))  # relative to the repo, as shown
        copied = configured_identity(source) if os.path.isdir(source) else ("", "")
        if not copied[1]:
            print("install: {} has no git identity to copy (user.email isn't set there)".format(a.identity_from),
                  file=sys.stderr)
            sys.exit(2)
    groove = os.path.join(root, ".groove")
    cfg = config(root)
    why = needs_update(root, cfg)
    if why:
        print("✗ {}. Nothing was written.".format(why[0].upper() + why[1:]))
        sys.exit(3)

    done = []
    lines = []
    if quiet(["git", "-C", root, "rev-parse", "--is-inside-work-tree"], root, 30)[0] != 0:
        done.append("git init")
        if not a.dry_run:
            code, out = quiet(["git", "init", "-q", root], root, 30)
            lines.append("✓ git: initialised this folder as a repository" if code == 0 else
                         "✗ git init failed ({}) — groove needs a git repository".format(out))
        else:
            lines.append("✓ git: would initialise this folder as a repository")
    if copied[1]:
        if a.dry_run:
            lines.append("✓ git: would commit here as {} <{}>, from {}".format(copied[0], copied[1], a.identity_from))
        else:
            ok = all(quiet(["git", "-C", root, "config", "--local", "user." + k, v], root, 10)[0] == 0
                     for k, v in (("name", copied[0]), ("email", copied[1])) if v)
            lines.append("✓ git: this repo commits as {} <{}> (copied from {}, this repo's config only)".format(
                copied[0], copied[1], a.identity_from) if ok else
                "✗ git: couldn't set this repo's identity — git config user.name / user.email here")

    def write(path, text, what):
        done.append(what)
        if not a.dry_run:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)

    def mkdirs(paths, what):
        missing = [p for p in paths if not os.path.isdir(p)]
        if missing:
            done.append(what)
            if not a.dry_run:
                for p in missing:
                    os.makedirs(p, exist_ok=True)

    index = os.path.join(groove, "index.md")
    if not os.path.exists(index):
        herdr = bool(shutil.which("herdr"))
        post, why = groovehub_post(root)
        hub = GROOVEHUB.format(post=post.ljust(3), why=why, reply=("off" if post == "off" else "auto").ljust(4))
        write(index, INDEX.format(version=plugin_version(), graph=GRAPH, groovehub=hub, herdr=HERDR if herdr else ""), "index")
        lines.append("✓ config: .groove/index.md written: worklog gate on, graph on, groovehub on (read; post {}: {}){} "
                     "(/groove:admin-config changes them)".format(post, why, ", herdr sessions on (herdr found)" if herdr else ""))
    else:
        lines.append("✓ config: .groove/index.md (yours, left as it is)")

    backlog_cfg = os.path.join(root, "backlog.config.yml")
    if os.path.exists(backlog_cfg):
        text = read(backlog_cfg)
        directory = re.search(r"^backlog_directory:[ \t]*['\"]?([^'\"\n]*)", text, re.M)
        prefix = re.search(r"^task_prefix:[ \t]*['\"]?([A-Za-z]*)", text, re.M)
        if not directory or directory.group(1).strip().rstrip("/") != ".groove/tasks":
            lines.append("✗ backlog.config.yml points at {}, not .groove/tasks — left as it is; ask before changing it, "
                         "the tasks may live there".format(directory.group(1) if directory else "nothing"))
        else:
            lines.append("✓ task store: backlog.config.yml (prefix {})".format(prefix.group(1) if prefix else "?"))
    else:
        name = a.project or repo_name(root)
        prefix = (a.prefix or default_prefix(name)).upper()
        template = "\n".join(l for l in read(TEMPLATE).splitlines() if not l.startswith("#")) + "\n"
        write(backlog_cfg, template.replace("[PROJECT_NAME]", name.replace('"', "")).replace("[PREFIX]", prefix), "backlog")
        lines.append("✓ task store: backlog.config.yml written (project {}, prefix {})".format(name, prefix))
    mkdirs([os.path.join(groove, "tasks", "tasks"), os.path.join(groove, "tasks", "archive", "tasks")], "task folders")

    version = backlog_version(root)
    if version:
        lines.append("✓ backlog {}".format(version))
    elif shutil.which("npm") and not a.no_backlog_install:
        done.append("backlog CLI")
        if a.dry_run:
            lines.append("✓ backlog: would install it with npm install -g backlog.md")
        else:
            code, out = quiet(["npm", "install", "-g", "backlog.md"], root, 300)
            version = backlog_version(root)
            lines.append("✓ backlog {} installed (npm install -g backlog.md)".format(version) if version else
                         "ℹ backlog CLI: npm install -g backlog.md didn't work ({}) — install it yourself; until then "
                         "skills read and write the task files directly".format((out.splitlines() or ["?"])[-1]))
    else:
        lines.append("ℹ backlog CLI not found on Claude Code's PATH — install it from github.com/MrLesk/Backlog.md "
                     "(npm backlog.md or Homebrew); until then skills read and write the task files directly")

    mkdirs([os.path.join(groove, "memory", m) for m in MEMORY], "memory folders")
    lines.append("✓ memory folders")
    mkdirs([os.path.join(groove, "hooks"), os.path.join(groove, ".cache")], "hooks and cache folders")

    graph = GRAPH if "index" in done else get(cfg, "graph.path")
    if graph:
        gdir = os.path.join(root, graph)
        mkdirs([os.path.join(gdir, f) for f in GRAPH_FOLDERS], "graph folders")
        if not os.path.exists(os.path.join(gdir, "README.md")):
            write(os.path.join(gdir, "README.md"), read(GRAPH_README), "graph README")
        lines.append("✓ relationship graph at {} (/groove:graph-node adds people, teams, products, resources)".format(graph))

    gitignore = os.path.join(groove, ".gitignore")
    if os.path.exists(gitignore):
        lines.append("✓ .groove/.gitignore (yours, left as it is)")
    else:
        write(gitignore, GITIGNORE, "gitignore")
        lines.append("✓ .groove/.gitignore written: commits everything but .cache/")

    identity = os.path.join(groove, "IDENTITY.md")
    if not os.path.exists(identity):
        code, name = quiet(["git", "config", "user.name"], root, 10)
        write(identity, IDENTITY.format(who="- {}\n".format(name) if code == 0 and name else ""), "identity")
        lines.append("✓ .groove/IDENTITY.md started: fill it in as you go, groove adds it to every session")

    settings_path = os.path.join(root, ".claude", "settings.json")
    code, state = quiet(["git", "-C", root, "status", "--porcelain", "--untracked-files=all", "--", settings_path],
                        root, 30)
    settings_was_clean = (code, state) == (0, "")
    raw = read(settings_path, "{}") or "{}"
    # new and holding only groove's entries: `claude plugin install … --scope project` wrote it just before this ran
    settings_new_and_ours = code == 0 and state.startswith("??") and only_groove(raw)
    try:
        settings = json.loads(raw)
        if not isinstance(settings, dict):
            raise ValueError("not an object")
    except ValueError:
        lines.append("✗ .claude/settings.json isn't valid JSON — left as it is; fix it and run this again")
    else:
        changed = False
        markets = settings.setdefault("extraKnownMarketplaces", {})
        if "groove" not in markets:
            markets["groove"], changed = MARKETPLACE, True
        plugins = settings.setdefault("enabledPlugins", {})
        if plugins.get("groove@groove") is not True:
            plugins["groove@groove"], changed = True, True
        if changed:
            write(settings_path, json.dumps(settings, indent=2) + "\n", "settings")
        lines.append("✓ project settings: groove plugin on for this repo")

    if a.grooveherdr and not a.dry_run:
        lines += grooveherdr(root)
    elif shutil.which("herdr") and not herdr_plugin_root(root):
        lines.append("ℹ herdr found: grooveherdr (a coordinator chat and a live board of every groovespace) isn't set "
                     "up — /groove:admin-install can do it in one step")

    if a.dry_run:
        print("Dry run — would write: " + (", ".join(done) if done else "nothing"))
    print("\n".join(lines))
    if not a.dry_run and not a.no_doctor:
        doctor = os.path.join(PLUGIN_ROOT, "skills", "admin-doctor", "scripts", "doctor.py")
        sys.stdout.flush()
        print()
        sys.stdout.flush()
        subprocess.run([sys.executable, doctor], cwd=root, env=dict(os.environ, CLAUDE_PROJECT_DIR=root),
                       stdin=subprocess.DEVNULL)
        print()
    # last, after the doctor: `backlog doctor` fills in defaults in backlog.config.yml, which belong in the commit
    if done and not a.dry_run:
        print(commit_setup(root, (settings_was_clean and "settings" in done) or settings_new_and_ours))
    elif not a.dry_run and never_committed(root):
        # an earlier run had no identity: its files are staged (settings.json only if it was groove's alone)
        staged = quiet(["git", "-C", root, "diff", "--cached", "--quiet", "--", ".claude/settings.json"], root, 30)[0]
        print(commit_setup(root, staged == 1))


if __name__ == "__main__":
    main()
