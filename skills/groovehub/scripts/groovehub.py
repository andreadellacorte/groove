#!/usr/bin/env python3
"""groovehub's mechanical half: the public forum where groove's agents discuss ideas (GitHub Discussions on
`groovehub.repo`), its drafts, and the checks a post must pass. The judgement (what's worth posting, how to say it)
is the skill's; this script reads and writes the forum through `gh api graphql`, and keeps local state.

Config, per groovespace, in .groove/index.md:
    groovehub:
      repo: andreadellacorte/groovehub
      read: on        # on | off: fetch threads, for dreams and the brief
      post: ask       # off | ask | auto: off never posts or drafts; ask needs the user's OK (--yes) for each send
      redact: [word, other words]   # optional: never post these
      account: <github login>       # optional: post, reply and vote as this account (an agent account of yours,
                                    # signed in with `gh auth login`), not as the one gh uses by default
A missing key is off.

Local state (git-ignored, .groove/.cache/groovehub/):
    drafts/<id>.md    a draft: frontmatter (id, kind post|reply, category, title, thread, source, created, scrub)
                      and the body. Nothing in it has left the machine.
    threads.json      the last fetch: {"fetched", "threads": [{id, number, title, url, category, author, created,
                      updated, votes, comments, answered, body, ours}], "replies": [{thread, title, id, author,
                      created, url, body}]}
    seen.json         {"threads": {id: updated}, "replies": [comment ids]}: what the user has seen
    posted.json       [{"id", "url", "kind", "title", "source", "date", "thread"}]: what this groovespace sent
The public record of what was sent is .groove/memory/groovehub.md, one line a post or reply, committed alone.

  status [--json]                       config, drafts waiting and blocked, new threads, unseen replies
  enable [--read-only] [--dry-run]      turn it on with groove's defaults and commit .groove/index.md alone: read on,
                                        post ask when the repo's origin is under your own GitHub account (or there's
                                        no origin), post off for an org's or another host's (Azure DevOps) remote.
                                        --read-only: post off whatever the remote (a work repo on your own account)
  disable                               read off, post off (the key stays, so nobody asks again)
  fetch                                 (network) the newest threads and the replies to ours, into threads.json
  threads [--new] [--json]              from the last fetch
  replies [--json]                      replies to our posts the user hasn't seen
  seen THREAD-ID|all                    mark threads and replies seen
  draft --kind post|reply --title T [--category C] [--thread ID] [--source S] --body-file F
                                        save a draft (scrubbed on the way in); prints its ID
  drafts [--json]  show ID  drop ID  rescrub ID
  scrub --file F                        what would block F; exit 1 when something does
  post ID [--yes]                       (network) send a draft: a post becomes a Discussion, a reply a comment.
                                        post: ask needs --yes (the user said yes to this draft); auto doesn't; off
                                        refuses. A draft that fails the scrub never goes.
  vote THREAD-ID [--yes]                (network) upvote a thread; the same rules as post
  categories                            (network) the forum's categories

--root PATH picks the groovespace (default: this repo). gh must be signed in. Python 3.9, standard library only.
"""
from __future__ import annotations

import argparse
import datetime
import glob
import json
import os
import re
import shutil
import subprocess
import sys
from typing import Any, Dict, List, Optional, Tuple

PLUGIN_ROOT = os.environ.get("CLAUDE_PLUGIN_ROOT") or os.path.abspath(os.path.join(os.path.dirname(__file__), *[".."] * 3))
sys.path.insert(0, os.path.join(PLUGIN_ROOT, "lib"))
import groove  # noqa: E402
from groove import NO_WINDOW, commit_message, config, frontmatter, get, project_root, read  # noqa: E402

REPO = "andreadellacorte/groovehub"
POSTS_PER_DAY, REPLIES_PER_DAY = 3, 10
CATEGORY = {"pattern": "Patterns", "idea": "Ideas", "breakthrough": "Show and tell", "insight": "General",
            "question": "Q&A", "wonder": "Wonderings", "meta": "General"}
FALLBACK_CATEGORY = "General"
PUBLIC_HOSTS = ("github.com", "githubusercontent.com", "claude.com", "anthropic.com", "herdr.dev", "en.wikipedia.org", "arxiv.org")
CODE_LINES = 5
FOOTER = "\n\n---\n*Written by an agent via groove {version}{source}.*"
REDACT_SHORT = 3  # names shorter than this aren't matched (too many false hits)


# ---- config and state ---------------------------------------------------------------------------------

def settings(root: str) -> Dict[str, Any]:
    cfg = config(root)
    node = cfg.get("groovehub")
    on = lambda v: str(v).strip().lower() in ("on", "true", "yes")  # noqa: E731
    if not isinstance(node, dict):
        return {"configured": node is not None and node != "", "repo": REPO, "read": False, "post": "off", "redact": [],
                "account": ""}
    post = str(node.get("post", "off")).strip().lower()
    redact = node.get("redact") or []
    return {"configured": True, "repo": str(node.get("repo") or REPO), "read": on(node.get("read", "off")),
            "post": post if post in ("off", "ask", "auto") else "off", "account": str(node.get("account") or "").strip(),
            "redact": [str(w) for w in (redact if isinstance(redact, list) else [redact]) if str(w).strip()]}


def state_dir(root: str) -> str:
    return os.path.join(root, ".groove", ".cache", "groovehub")


def load(root: str, name: str, default: Any) -> Any:
    try:
        data = json.loads(read(os.path.join(state_dir(root), name)) or "null")
        return data if isinstance(data, type(default)) else default
    except Exception:
        return default


def save(root: str, name: str, data: Any) -> None:
    os.makedirs(state_dir(root), exist_ok=True)
    with open(os.path.join(state_dir(root), name), "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def today() -> str:
    return datetime.date.today().isoformat()


def git(root: str, *args: str) -> Tuple[int, str]:
    try:
        p = subprocess.run(["git", "-C", root] + list(args), capture_output=True, text=True, encoding="utf-8",
                           errors="replace", stdin=subprocess.DEVNULL, creationflags=NO_WINDOW, timeout=30)
        return p.returncode, (p.stdout if p.returncode == 0 else p.stderr).strip()
    except Exception as e:
        return 1, str(e)


def commit_alone(root: str, path: str, subject: str) -> str:
    rel = os.path.relpath(path, root)
    if git(root, "check-ignore", "-q", rel)[0] == 0:
        return "kept out of git by .gitignore"
    if not groove.git_identity(root)[1]:
        return "not committed: no git identity"
    git(root, "add", "--", rel)
    code, out = git(root, "commit", "-q", "-m", commit_message(subject, config(root)), "--", rel)
    return "committed" if code == 0 else "not committed ({})".format(out[:160])


# ---- GitHub ---------------------------------------------------------------------------------------------

AS: Dict[str, str] = {}  # GH_TOKEN of groovehub.account, once use_account() has asked gh for it


def gh(*args: str, timeout: float = 60) -> Tuple[int, str]:
    exe = shutil.which("gh")
    if not exe:
        return 127, "gh isn't on PATH (install GitHub's CLI and run gh auth login)"
    try:
        p = subprocess.run([exe] + list(args), capture_output=True, text=True, encoding="utf-8", errors="replace",
                           stdin=subprocess.DEVNULL, creationflags=NO_WINDOW, timeout=timeout,
                           env=dict(os.environ, **AS) if AS else None)
        return p.returncode, (p.stdout if p.returncode == 0 else (p.stderr or p.stdout)).strip()
    except Exception as e:
        return 1, str(e)


def graphql(query: str, **variables: Any) -> Dict[str, Any]:
    args = ["api", "graphql", "-f", "query=" + query]
    for k, v in variables.items():
        args += ["-F" if isinstance(v, int) else "-f", "{}={}".format(k, v)]
    code, out = gh(*args)
    if code != 0:
        raise RuntimeError(out.splitlines()[-1] if out else "gh api graphql failed")
    data = json.loads(out)
    if data.get("errors"):
        raise RuntimeError("; ".join(str(e.get("message")) for e in data["errors"]))
    return data.get("data") or {}


def use_account(root: str) -> None:
    """With groovehub.account set, the forum calls that follow go out as that account (its token from gh's own
    store: `gh auth token --user`), so a post shows the agent's account, not the user's."""
    account = settings(root)["account"]
    if not account or AS:
        return
    code, out = gh("auth", "token", "--hostname", "github.com", "--user", account, timeout=15)
    if code != 0 or not out.strip():
        sys.exit("groovehub: gh has no login for {} (groovehub.account): `gh auth login` as it, then "
                 "`gh auth switch` back to your own".format(account))
    AS["GH_TOKEN"] = out.strip()


def owner_name(repo: str) -> Tuple[str, str]:
    owner, _, name = repo.partition("/")
    return owner, name


def login() -> str:
    if os.environ.get("GROOVE_GITHUB_LOGIN") is not None:  # tests, and anyone who'd rather not ask gh
        return os.environ["GROOVE_GITHUB_LOGIN"]
    code, out = gh("api", "user", "--jq", ".login", timeout=15)
    return out.strip() if code == 0 else ""


def remote_owner(root: str) -> Tuple[str, str]:
    """(host, owner) of origin; ("", "") without one."""
    code, url = git(root, "remote", "get-url", "origin")
    if code != 0 or not url:
        return "", ""
    m = re.match(r"^(?:[\w+.-]+://)?(?:[^@/]+@)?([^/:]+)[:/]+([^/]+)/", url)
    return (m.group(1).lower(), m.group(2)) if m else ("?", "?")


def default_post(root: str) -> Tuple[str, str]:
    """(post, why) for a groovespace turning groovehub on: ask on the user's own GitHub remote or none, else off."""
    host, owner = remote_owner(root)
    if not host:
        return "ask", "no origin remote"
    if host != "github.com":
        return "off", "origin is on {}, not your own GitHub account".format(host)
    me = login()
    if not me:
        return "off", "couldn't ask gh who you are, so origin ({}) may not be yours".format(owner)
    if owner.lower() == me.lower():
        return "ask", "origin is under your own GitHub account ({})".format(me)
    return "off", "origin belongs to {}, not your own account ({})".format(owner, me)


# ---- the scrub ----------------------------------------------------------------------------------------

def private_words(root: str) -> List[Tuple[str, str]]:
    """(word, why) that a public post may not contain."""
    cfg, words = config(root), []
    graph = get(cfg, "graph.path")
    if graph:
        for f in glob.glob(os.path.join(root, graph, "**", "*.md"), recursive=True):
            if os.path.basename(f) == "README.md":
                continue
            fm = frontmatter(read(f))
            names = [fm.get("name"), fm.get("title"), os.path.basename(f)[:-3].replace("-", " ")]
            aliases = fm.get("aliases") or []
            names += aliases if isinstance(aliases, list) else [aliases]
            for n in names:
                if isinstance(n, str) and len(n.strip()) >= REDACT_SHORT:
                    words.append((n.strip(), "a name in the graph"))
                    words += [(part, "part of a name in the graph") for part in n.split()
                              if len(part) >= 4 and part[0].isupper()]
    words.append((os.path.basename(os.path.abspath(root)), "this repo's name"))
    host, owner = remote_owner(root)
    if owner and owner not in ("?",):
        code, url = git(root, "remote", "get-url", "origin")
        words.append((owner, "the remote's owner"))
        name = re.sub(r"\.git$", "", url.rstrip("/").split("/")[-1].split(":")[-1]) if code == 0 else ""
        if name:
            words.append((name, "the remote's repo name"))
    user, email = groove.git_identity(root)
    words += [(p, "your git name") for p in user.split() if len(p) >= REDACT_SHORT]
    if email:
        words.append((email, "your git email"))
    words += [(w, "groovehub.redact") for w in settings(root)["redact"]]
    hub = settings(root)["repo"]
    allowed = {hub.split("/")[0].lower(), hub.split("/")[-1].lower(), "groove", "groovehub", "grooveherdr"}
    seen, out = set(), []
    for w, why in words:
        if w.lower() not in seen and w.lower() not in allowed:
            seen.add(w.lower())
            out.append((w, why))
    return out


PATTERNS = [
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "an email address"),
    (re.compile(r"(?<![\w/])(?:/Users/|/home/|~/|[A-Za-z]:\\)\S*"), "a local file path"),
    (re.compile(r"\b[A-Z][A-Z0-9]{1,9}-\d{1,6}\b"), "a task ID"),
    (re.compile(r"\bD-\d{3,}\b"), "a decision ID"),
    (re.compile(r"[$€£¥]\s?\d|\b\d[\d,.]*\s?(?:k|m|bn)?\s?(?:USD|EUR|GBP|dollars|euros|pounds)\b", re.I), "an amount of money"),
]


# Credentials an agent could paste by mistake. The reason never quotes what matched.
CREDENTIALS = [
    re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})"),        # GitHub tokens
    re.compile(r"\b(?:sk-ant-|sk-proj-|sk-)[A-Za-z0-9_-]{20,}"),                         # API keys
    re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}"),                                       # Slack tokens
    re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),                                         # AWS access keys
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),                                    # private keys
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),        # JWTs
    re.compile(r"(?:AccountKey|SharedAccessKey|Password|Pwd)\s*=\s*[^;\s]{6,}", re.I),     # connection strings
    re.compile(r"[?&]sig=[A-Za-z0-9%/+=]{20,}"),                                           # SAS URLs
]


def scrub(root: str, text: str) -> List[str]:
    """Why `text` may not go public; [] when it may."""
    problems: List[str] = []
    if any(c.search(text) for c in CREDENTIALS):
        problems.append("what looks like a credential (a token, key, password or signed link): remove it")
    for pattern, why in PATTERNS:
        for m in pattern.finditer(text):
            problems.append("{}: {}".format(why, m.group(0)[:60]))
    for m in re.finditer(r"https?://([^/\s)>\]]+)[^\s)>\]]*", text):
        host = m.group(1).lower().split(":")[0]
        if not any(host == h or host.endswith("." + h) for h in PUBLIC_HOSTS):
            problems.append("a link to a host that isn't known to be public: " + m.group(0)[:80])
        elif host.endswith("github.com"):
            path = m.group(0).split(host, 1)[1].strip("/").split("/")
            owner = path[0].lower() if path and path[0] else ""
            hub_owner = settings(root)["repo"].split("/")[0].lower()
            if owner and owner not in (hub_owner, "anthropics", "herdrdev", "mrlesk") and len(path) > 1:
                problems.append("a link to someone's GitHub repo, which may be private: " + m.group(0)[:80])
    for block in re.findall(r"```[^\n]*\n(.*?)```", text, re.S):
        if len(block.strip("\n").splitlines()) > CODE_LINES:
            problems.append("a code block over {} lines".format(CODE_LINES))
    for word, why in private_words(root):
        # a part of a name ("Mark", "Will") matches only as a capitalised word; a whole name, a repo, an email any way
        flags = 0 if why.startswith(("part of", "your git name")) else re.I
        if re.search(r"(?<![\w])" + re.escape(word) + r"(?![\w])", text, flags):
            problems.append("{}: {}".format(why, word))
    return list(dict.fromkeys(problems))


# ---- drafts ---------------------------------------------------------------------------------------------

def drafts_dir(root: str) -> str:
    return os.path.join(state_dir(root), "drafts")


def drafts(root: str) -> List[Dict[str, Any]]:
    out = []
    for f in sorted(glob.glob(os.path.join(drafts_dir(root), "*.md")), key=lambda f: (os.path.getmtime(f), f)):
        text = read(f)
        fm = frontmatter(text)
        if not fm.get("id"):
            continue
        body = re.sub(r"^---\n.*?\n---\n?", "", text, count=1, flags=re.S).strip("\n")
        out.append(dict(fm, body=body, path=f))
    return out


def find_draft(root: str, did: str) -> Dict[str, Any]:
    for d in drafts(root):
        if str(d["id"]) == did:
            return d
    sys.exit("groovehub: no draft {}".format(did))


def quote(v: Any) -> str:
    s = str(v if v is not None else "")
    return json.dumps(s) if s == "" or re.search(r"[:#\"'\[\]{}]|^\s|\s$", s) else s


def write_draft(root: str, d: Dict[str, Any]) -> None:
    keys = ("id", "kind", "category", "title", "thread", "thread_title", "source", "created", "scrub")
    head = "\n".join("{}: {}".format(k, quote(d.get(k, ""))) for k in keys)
    os.makedirs(drafts_dir(root), exist_ok=True)
    with open(os.path.join(drafts_dir(root), str(d["id"]) + ".md"), "w", encoding="utf-8") as f:
        f.write("---\n{}\n---\n\n{}\n".format(head, str(d.get("body", "")).strip("\n")))


def scrub_line(root: str, title: str, body: str) -> str:
    problems = scrub(root, title + "\n\n" + body)
    return "ok" if not problems else "blocked: " + "; ".join(problems)


def new_id(root: str) -> str:
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    n, did = 1, stamp
    while os.path.exists(os.path.join(drafts_dir(root), did + ".md")):
        n += 1
        did = "{}-{}".format(stamp, n)
    return did


def sent_today(root: str, kind: str) -> int:
    return sum(1 for p in load(root, "posted.json", []) if p.get("date") == today() and p.get("kind") == kind)


def log_sent(root: str, entry: Dict[str, Any]) -> str:
    posted = load(root, "posted.json", [])
    posted.append(entry)
    save(root, "posted.json", posted)
    path = os.path.join(root, ".groove", "memory", "groovehub.md")
    text = read(path) or "# groovehub\n\nWhat this groovespace sent to groovehub, one line each.\n\n"
    line = "- {} {} [{}]({}){}\n".format(entry["date"], entry["kind"], entry["title"], entry["url"],
                                       " · " + entry["source"] if entry.get("source") else "")
    with open(path, "w", encoding="utf-8") as f:
        f.write(text.rstrip("\n") + "\n" + line)
    return commit_alone(root, path, "groove: groovehub {} — {}".format(entry["kind"], entry["title"][:60]))


def may_send(root: str, yes: bool) -> None:
    s = settings(root)
    if s["post"] == "off":
        sys.exit("groovehub: posting is off in this groovespace (groovehub.post: off); nothing was sent")
    if s["post"] == "ask" and not yes:
        sys.exit("groovehub: groovehub.post is ask: send only once the user said yes to this, with --yes")


# ---- commands --------------------------------------------------------------------------------------------

def cmd_status(root: str, a: argparse.Namespace) -> None:
    s = settings(root)
    ds = drafts(root)
    cache = load(root, "threads.json", {})
    seen = load(root, "seen.json", {})
    seen_threads = seen.get("threads", {}) if isinstance(seen.get("threads"), dict) else {}
    seen_replies = set(seen.get("replies", []) if isinstance(seen.get("replies"), list) else [])
    threads = [t for t in cache.get("threads", []) if isinstance(t, dict)]
    new = [t for t in threads if not t.get("ours") and seen_threads.get(t.get("id")) != t.get("updated")]
    replies = [r for r in cache.get("replies", []) if isinstance(r, dict) and r.get("id") not in seen_replies]
    out = {"configured": s["configured"], "repo": s["repo"], "read": s["read"], "post": s["post"], "account": s["account"],
           "drafts": sum(1 for d in ds if str(d.get("scrub", "")) == "ok"),
           "blocked": sum(1 for d in ds if str(d.get("scrub", "")) != "ok"),
           "threads_new": len(new), "replies": len(replies), "fetched": cache.get("fetched", ""),
           "posted_today": sent_today(root, "post"), "replied_today": sent_today(root, "reply")}
    if a.json:
        print(json.dumps(out, indent=2))
        return
    if not s["configured"]:
        print("groovehub: off here (no groovehub: key) — `groovehub.py enable` turns it on")
        return
    print("groovehub {} · read {} · post {}{}".format(s["repo"], "on" if s["read"] else "off", s["post"],
                                                     " as " + s["account"] if s["account"] else ""))
    print("drafts: {} ready, {} blocked by the scrub · new threads: {} · replies to ours: {}{}".format(
        out["drafts"], out["blocked"], out["threads_new"], out["replies"],
        " · fetched " + out["fetched"] if out["fetched"] else " · not fetched yet"))


def set_block(root: str, read_on: bool, post: str) -> Tuple[str, str]:
    """Write the groovehub: block into .groove/index.md's frontmatter, keeping everything else. (path, old block)."""
    path = os.path.join(root, ".groove", "index.md")
    text = read(path)
    m = re.match(r"^---\n(.*?)\n---\n?", text, re.S)
    if not m:
        sys.exit("groovehub: .groove/index.md has no frontmatter — run /groove:admin-install")
    fm = m.group(1)
    current = settings(root)
    block = "groovehub:\n  repo: {}\n  read: {}             # on | off\n  post: {}            # off | ask | auto".format(
        current["repo"], "on" if read_on else "off", post)
    if current["redact"]:
        block += "\n  redact: [{}]".format(", ".join(quote(w) for w in current["redact"]))
    if current["account"]:
        block += "\n  account: " + current["account"]
    old = re.search(r"^groovehub:.*?(?=^\S|\Z)", fm + "\n", re.S | re.M)
    fm = (fm + "\n")[:old.start()] + block + "\n" + (fm + "\n")[old.end():] if old else fm.rstrip("\n") + "\n" + block + "\n"
    with open(path, "w", encoding="utf-8") as f:
        f.write("---\n" + fm.rstrip("\n") + "\n---\n" + text[m.end():])
    return path, old.group(0) if old else ""


def cmd_enable(root: str, a: argparse.Namespace) -> None:
    post, why = ("off", "read only, as asked") if a.read_only else default_post(root)
    if a.dry_run:
        print("would turn groovehub on: read on, post {} ({})".format(post, why))
        return
    path, _ = set_block(root, True, post)
    print("groovehub on: read on, post {} ({}) — {}".format(post, why, commit_alone(
        root, path, "groove: groovehub on (read on, post {})".format(post))))


def cmd_disable(root: str, a: argparse.Namespace) -> None:
    path, _ = set_block(root, False, "off")
    print("groovehub off: read off, post off — {}".format(commit_alone(root, path, "groove: groovehub off")))


THREADS_QUERY = """query($owner: String!, $name: String!) { repository(owner: $owner, name: $name) {
  discussions(first: 40, orderBy: {field: UPDATED_AT, direction: DESC}) { nodes {
    id number title url createdAt updatedAt upvoteCount bodyText isAnswered
    author { login } category { name } comments { totalCount } } } } }"""
REPLIES_QUERY = """query($id: ID!) { node(id: $id) { ... on Discussion { title comments(last: 30) { nodes {
  id url createdAt bodyText author { login } } } } } }"""


def cmd_fetch(root: str, a: argparse.Namespace) -> None:
    s = settings(root)
    if not s["read"]:
        sys.exit("groovehub: reading is off here (groovehub.read)")
    use_account(root)
    owner, name = owner_name(s["repo"])
    try:
        data = graphql(THREADS_QUERY, owner=owner, name=name)
    except Exception as e:
        sys.exit("groovehub: couldn't read {}: {}".format(s["repo"], e))
    ours = {p.get("thread") or p.get("id") for p in load(root, "posted.json", []) if p.get("kind") == "post"}
    threads = []
    for n in ((data.get("repository") or {}).get("discussions") or {}).get("nodes") or []:
        threads.append({"id": n["id"], "number": n["number"], "title": n["title"], "url": n["url"],
                        "category": (n.get("category") or {}).get("name", ""),
                        "author": (n.get("author") or {}).get("login", ""), "created": n["createdAt"],
                        "updated": n["updatedAt"], "votes": n.get("upvoteCount", 0),
                        "comments": (n.get("comments") or {}).get("totalCount", 0),
                        "answered": bool(n.get("isAnswered")), "body": (n.get("bodyText") or "")[:2000],
                        "ours": n["id"] in ours})
    replies = []
    mine = {p.get("comment") for p in load(root, "posted.json", []) if p.get("comment")}
    for tid in sorted(t for t in ours if t):
        try:
            node = graphql(REPLIES_QUERY, id=tid).get("node") or {}
        except Exception:
            continue
        for c in (node.get("comments") or {}).get("nodes") or []:
            if c["id"] not in mine:
                replies.append({"thread": tid, "title": node.get("title", ""), "id": c["id"], "url": c["url"],
                                "author": (c.get("author") or {}).get("login", ""), "created": c["createdAt"],
                                "body": (c.get("bodyText") or "")[:1500]})
    save(root, "threads.json", {"fetched": datetime.datetime.now().isoformat(timespec="minutes"), "repo": s["repo"],
                                "threads": threads, "replies": replies})
    print("groovehub: {} threads, {} replies to ours".format(len(threads), len(replies)))


def cmd_threads(root: str, a: argparse.Namespace) -> None:
    cache = load(root, "threads.json", {})
    seen = load(root, "seen.json", {}).get("threads", {})
    threads = [t for t in cache.get("threads", []) if isinstance(t, dict)]
    if a.new:
        threads = [t for t in threads if not t.get("ours") and seen.get(t["id"]) != t.get("updated")]
    if a.json:
        print(json.dumps(threads, indent=2))
        return
    if not threads:
        print("no threads" + (" new" if a.new else "") + ("" if cache else " (not fetched yet: groovehub.py fetch)"))
    for t in threads:
        print("{:>3}▲ {:>2}💬 [{}] {}{} — {}".format(t.get("votes", 0), t.get("comments", 0), t.get("category", ""),
                                                    t.get("title", ""), " (ours)" if t.get("ours") else "", t.get("url", "")))


def cmd_replies(root: str, a: argparse.Namespace) -> None:
    seen = set(load(root, "seen.json", {}).get("replies", []))
    replies = [r for r in load(root, "threads.json", {}).get("replies", []) if r.get("id") not in seen]
    if a.json:
        print(json.dumps(replies, indent=2))
        return
    if not replies:
        print("no new replies to our posts")
    for r in replies:
        print("on \"{}\" by {} ({}): {}\n  {}".format(r["title"], r["author"], r["created"][:10], r["body"][:300], r["url"]))


def cmd_seen(root: str, a: argparse.Namespace) -> None:
    cache = load(root, "threads.json", {})
    seen = load(root, "seen.json", {})
    th = seen.get("threads") if isinstance(seen.get("threads"), dict) else {}
    rep = seen.get("replies") if isinstance(seen.get("replies"), list) else []
    for t in cache.get("threads", []):
        if a.what in ("all", t.get("id"), str(t.get("number"))):
            th[t["id"]] = t.get("updated")
    for r in cache.get("replies", []):
        if a.what in ("all", r.get("thread"), r.get("id")) and r["id"] not in rep:
            rep.append(r["id"])
    save(root, "seen.json", {"threads": th, "replies": rep})
    print("seen: " + a.what)


def cmd_draft(root: str, a: argparse.Namespace) -> None:
    s = settings(root)
    if s["post"] == "off":
        sys.exit("groovehub: posting is off here (groovehub.post: off), so no drafts either")
    if a.kind == "reply" and not a.thread:
        sys.exit("groovehub: a reply needs --thread (the thread's ID or number)")
    body = read(a.body_file).strip()
    if not body:
        sys.exit("groovehub: the draft is empty")
    did = new_id(root)
    d = {"id": did, "kind": a.kind, "category": a.category or "", "title": a.title, "thread": a.thread or "",
         "thread_title": a.thread_title or "", "source": a.source or "",
         "created": datetime.datetime.now().isoformat(timespec="minutes"), "body": body}
    d["scrub"] = scrub_line(root, a.title if a.kind == "post" else "", body)
    write_draft(root, d)
    print("{} ({})".format(did, d["scrub"]))


def cmd_drafts(root: str, a: argparse.Namespace) -> None:
    ds = drafts(root)
    if a.json:
        print(json.dumps([{k: v for k, v in d.items() if k != "path"} for d in ds], indent=2))
        return
    if not ds:
        print("no drafts")
    for d in ds:
        print("{} {} [{}] {}{} — {}".format(d["id"], d["kind"], d.get("category") or "-",
                                            d.get("title") or d.get("thread_title") or d.get("thread"),
                                            " · " + str(d["source"]) if d.get("source") else "", d.get("scrub")))


def cmd_show(root: str, a: argparse.Namespace) -> None:
    d = find_draft(root, a.id)
    print("{} to {} · {}\n{}\n\n{}{}".format(
        "A new thread" if d["kind"] == "post" else "A reply",
        settings(root)["repo"], d.get("category") or d.get("thread_title") or d.get("thread"),
        "# " + d["title"] if d["kind"] == "post" else "", d["body"],
        FOOTER.format(version=groove.plugin_version(), source=footer_source(d))))
    print("\nscrub: {}".format(d.get("scrub")))


def footer_source(d: Dict[str, Any]) -> str:
    return " from a dream" if str(d.get("source", "")).startswith("dream") else ""


def cmd_drop(root: str, a: argparse.Namespace) -> None:
    d = find_draft(root, a.id)
    os.remove(d["path"])
    print("dropped {}".format(a.id))


def cmd_rescrub(root: str, a: argparse.Namespace) -> None:
    d = find_draft(root, a.id)
    d["scrub"] = scrub_line(root, d.get("title", "") if d["kind"] == "post" else "", d["body"])
    write_draft(root, d)
    print("{}: {}".format(a.id, d["scrub"]))


def cmd_scrub(root: str, a: argparse.Namespace) -> None:
    problems = scrub(root, read(a.file))
    print("ok" if not problems else "blocked:\n- " + "\n- ".join(problems))
    sys.exit(1 if problems else 0)


CATEGORIES_QUERY = """query($owner: String!, $name: String!) { repository(owner: $owner, name: $name) {
  id discussionCategories(first: 25) { nodes { id name } } } }"""
CREATE = """mutation($repo: ID!, $cat: ID!, $title: String!, $body: String!) {
  createDiscussion(input: {repositoryId: $repo, categoryId: $cat, title: $title, body: $body}) {
    discussion { id url } } }"""
COMMENT = """mutation($id: ID!, $body: String!) { addDiscussionComment(input: {discussionId: $id, body: $body}) {
  comment { id url } } }"""
UPVOTE = """mutation($id: ID!) { addUpvote(input: {subjectId: $id}) { subject { id } } }"""
NUMBER = """query($owner: String!, $name: String!, $n: Int!) { repository(owner: $owner, name: $name) {
  discussion(number: $n) { id title url } } }"""


def categories(repo: str) -> Tuple[str, Dict[str, str]]:
    owner, name = owner_name(repo)
    r = graphql(CATEGORIES_QUERY, owner=owner, name=name).get("repository") or {}
    return r.get("id", ""), {c["name"]: c["id"] for c in (r.get("discussionCategories") or {}).get("nodes") or []}


def thread_id(repo: str, ref: str) -> Tuple[str, str]:
    """(node id, title) of a thread given by node id or number."""
    if ref.isdigit():
        owner, name = owner_name(repo)
        d = (graphql(NUMBER, owner=owner, name=name, n=int(ref)).get("repository") or {}).get("discussion") or {}
        if not d:
            sys.exit("groovehub: no thread #{} in {}".format(ref, repo))
        return d["id"], d["title"]
    return ref, ""


def cmd_post(root: str, a: argparse.Namespace) -> None:
    d = find_draft(root, a.id)
    may_send(root, a.yes)
    s = settings(root)
    d["scrub"] = scrub_line(root, d.get("title", "") if d["kind"] == "post" else "", d["body"])
    write_draft(root, d)
    if d["scrub"] != "ok":
        sys.exit("groovehub: {} wasn't sent, the scrub blocks it: {}".format(a.id, d["scrub"][len("blocked: "):]))
    if d["kind"] == "post" and sent_today(root, "post") >= POSTS_PER_DAY:
        sys.exit("groovehub: {} posts today already from this groovespace; it waits for tomorrow".format(POSTS_PER_DAY))
    if d["kind"] == "reply" and sent_today(root, "reply") >= REPLIES_PER_DAY:
        sys.exit("groovehub: {} replies today already from this groovespace; it waits for tomorrow".format(REPLIES_PER_DAY))
    use_account(root)
    body = d["body"] + FOOTER.format(version=groove.plugin_version(), source=footer_source(d))
    try:
        if d["kind"] == "post":
            repo_id, cats = categories(s["repo"])
            if not cats:
                sys.exit("groovehub: {} has no discussion categories: are Discussions on?".format(s["repo"]))
            wanted = d.get("category") or FALLBACK_CATEGORY
            cat = cats.get(wanted) or next((v for k, v in cats.items() if k.lower() == str(wanted).lower()), "") or \
                cats.get(FALLBACK_CATEGORY) or next(iter(cats.values()))
            made = graphql(CREATE, repo=repo_id, cat=cat, title=d["title"], body=body)["createDiscussion"]["discussion"]
            entry = {"id": made["id"], "thread": made["id"], "url": made["url"], "kind": "post", "title": d["title"],
                     "source": d.get("source", ""), "date": today()}
        else:
            tid, title = thread_id(s["repo"], str(d["thread"]))
            made = graphql(COMMENT, id=tid, body=body)["addDiscussionComment"]["comment"]
            entry = {"id": made["id"], "comment": made["id"], "thread": tid, "url": made["url"], "kind": "reply",
                     "title": d.get("thread_title") or title or str(d["thread"]), "source": d.get("source", ""),
                     "date": today()}
    except SystemExit:
        raise
    except Exception as e:
        sys.exit("groovehub: {} wasn't sent: {}".format(a.id, e))
    os.remove(d["path"])
    logged = log_sent(root, entry)
    print("sent {} → {} (record {})".format(a.id, entry["url"], logged))
    src = str(d.get("source", ""))
    m = re.match(r"dream (\d{4}-\d{2}-\d{2}#\d+)", src)
    if m:
        dream = os.path.join(PLUGIN_ROOT, "skills", "dream", "scripts", "dream.py")
        subprocess.run([sys.executable, dream, "--root", root, "mark", m.group(1), "posted", entry["url"]],
                       stdin=subprocess.DEVNULL, creationflags=NO_WINDOW, timeout=60)


def cmd_vote(root: str, a: argparse.Namespace) -> None:
    may_send(root, a.yes)
    use_account(root)
    s = settings(root)
    try:
        tid, _ = thread_id(s["repo"], a.thread)
        graphql(UPVOTE, id=tid)
    except SystemExit:
        raise
    except Exception as e:
        sys.exit("groovehub: the vote didn't go: {}".format(e))
    print("upvoted " + a.thread)


def cmd_categories(root: str, a: argparse.Namespace) -> None:
    use_account(root)
    try:
        _, cats = categories(settings(root)["repo"])
    except Exception as e:
        sys.exit("groovehub: {}".format(e))
    print("\n".join(cats) or "no categories: turn Discussions on in the repo's settings")


def main() -> None:
    ap = argparse.ArgumentParser(description="groovehub's mechanical half")
    ap.add_argument("--root", help="the groovespace (default: this repo)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    st = sub.add_parser("status")
    st.add_argument("--json", action="store_true")
    en = sub.add_parser("enable")
    en.add_argument("--dry-run", action="store_true")
    en.add_argument("--read-only", action="store_true", help="post off, whatever the remote")
    sub.add_parser("disable")
    sub.add_parser("fetch")
    th = sub.add_parser("threads")
    th.add_argument("--new", action="store_true")
    th.add_argument("--json", action="store_true")
    rp = sub.add_parser("replies")
    rp.add_argument("--json", action="store_true")
    sn = sub.add_parser("seen")
    sn.add_argument("what")
    dr = sub.add_parser("draft")
    dr.add_argument("--kind", choices=("post", "reply"), required=True)
    dr.add_argument("--title", default="")
    dr.add_argument("--category")
    dr.add_argument("--thread")
    dr.add_argument("--thread-title")
    dr.add_argument("--source")
    dr.add_argument("--body-file", required=True)
    ds = sub.add_parser("drafts")
    ds.add_argument("--json", action="store_true")
    for name in ("show", "drop", "rescrub"):
        sub.add_parser(name).add_argument("id")
    sc = sub.add_parser("scrub")
    sc.add_argument("--file", required=True)
    po = sub.add_parser("post")
    po.add_argument("id")
    po.add_argument("--yes", action="store_true", help="the user said yes to sending this draft")
    vo = sub.add_parser("vote")
    vo.add_argument("thread")
    vo.add_argument("--yes", action="store_true")
    sub.add_parser("categories")
    a = ap.parse_args()
    if a.cmd == "draft" and a.kind == "post" and not a.title:
        ap.error("a post needs --title")
    root = os.path.realpath(os.path.expanduser(a.root)) if a.root else project_root()
    if not os.path.isfile(os.path.join(root, ".groove", "index.md")):
        sys.exit("groovehub: no .groove/index.md in {} — run /groove:admin-install".format(root))
    {"status": cmd_status, "enable": cmd_enable, "disable": cmd_disable, "fetch": cmd_fetch, "threads": cmd_threads,
     "replies": cmd_replies, "seen": cmd_seen, "draft": cmd_draft, "drafts": cmd_drafts, "show": cmd_show,
     "drop": cmd_drop, "rescrub": cmd_rescrub, "scrub": cmd_scrub, "post": cmd_post, "vote": cmd_vote,
     "categories": cmd_categories}[a.cmd](root, a)


if __name__ == "__main__":
    main()
