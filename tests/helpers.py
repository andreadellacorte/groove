"""Shared helpers for groove's tests. Standard library only; Python 3.9 compatible."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# groove's state folder (lib/groove.py state_dir(): the hubs session start has seen) and grooveherdr's registry beside
# it, both in a temporary folder: a test never reads or writes the real ones.
os.environ["GROOVE_STATE_DIR"] = os.path.join(tempfile.mkdtemp(prefix="groove-tests-state-"), "groove")
SKILLS = ROOT / "skills"
HOOKS = ROOT / "hooks"
MIGRATIONS = ROOT / "migrations"
SESSION_START = HOOKS / "session-start.py"

# A PATH with the system's tools and none of the user's CLIs (backlog, herdr, npm): on Windows, the folders git, sh and
# this Python live in.
USER_CLIS = ("herdr", "backlog", "npm", "claude", "gh")


def system_path():
    """/usr/bin:/bin, unless one of the user's CLIs is installed there (herdr is, from some packages): then a folder of
    links to everything in them but those, so no test reaches the machine's own herdr or claude."""
    if os.name == "nt":
        return os.pathsep.join(
            dict.fromkeys(os.path.dirname(p) for p in (shutil.which("git"), shutil.which("sh"), sys.executable) if p))
    dirs = ["/usr/bin", "/bin"]
    if not any(os.path.exists(os.path.join(d, c)) for d in dirs for c in USER_CLIS):
        return ":".join(dirs)
    folder = tempfile.mkdtemp(prefix="groove-system-path-")
    for d in dirs:
        try:
            names = os.listdir(d)
        except OSError:
            continue
        for name in names:
            link = os.path.join(folder, name)
            if name not in USER_CLIS and not os.path.lexists(link):
                os.symlink(os.path.join(d, name), link)
    return folder


SYSTEM_PATH = system_path()

def locale_encoded(text):
    """The subprocess calls with text=True and the open() calls of text files in Python source that leave the encoding
    to the locale: cp1252 on Windows without PYTHONUTF8 (#91)."""
    def spans(pattern):  # each match through its closing parenthesis, however deep the nesting
        for m in re.finditer(pattern, text):
            depth, i = 1, m.end()
            while depth and i < len(text):
                depth += {"(": 1, ")": -1}.get(text[i], 0)
                i += 1
            yield text[m.start():i]
    calls = [s for s in spans(r"subprocess\.\w+\(") if "text=True" in s and "encoding=" not in s]
    opens = [s for s in spans(r"(?<![\w.])open\(")
             if "encoding=" not in s and not re.search(r",\s*['\"][rwa]?b['\"]", s)]
    return calls + opens


GIT_ENV = {
    "GIT_AUTHOR_NAME": "groove-tests", "GIT_AUTHOR_EMAIL": "tests@example.com",
    "GIT_COMMITTER_NAME": "groove-tests", "GIT_COMMITTER_EMAIL": "tests@example.com",
}

# No git identity anywhere: no global or system config, nothing in the environment, and useConfigOnly, so git on
# macOS doesn't make one up from the host name.
NO_IDENTITY = {
    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "EMAIL": "", "GIT_CONFIG_COUNT": "1",
    "GIT_CONFIG_KEY_0": "user.useConfigOnly", "GIT_CONFIG_VALUE_0": "true",
}

INDEX = """---
groove-version: 2.0.0
---
"""


def plugin_version():
    return json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())["version"]


def frontmatter(path):
    """Top-level `key: value` pairs from a SKILL.md frontmatter block."""
    text = Path(path).read_text()
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    if not m:
        return None
    return dict(re.findall(r"^([\w-]+):[ \t]*(.*)$", m.group(1), re.M))


def skill_dirs():
    return sorted(p for p in SKILLS.iterdir() if (p / "SKILL.md").exists())


def with_section(index, section):
    """Add a top-level section (e.g. 'worklog:\\n  gate: on') to an index.md frontmatter."""
    return index.replace("---\n", "---\n" + section.rstrip("\n") + "\n", 1)


def git(repo, *args):
    env = dict(os.environ, **GIT_ENV)
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True, env=env).stdout


def make_repo(index_md=INDEX, commit=True):
    """A temp git repo with .groove/index.md and one commit."""
    d = Path(tempfile.mkdtemp(prefix="groove-test-"))
    git(d, "init", "-q")
    if index_md is not None:
        (d / ".groove").mkdir()
        (d / ".groove" / "index.md").write_text(index_md)
    (d / "README.md").write_text("fixture\n")
    if commit:
        git(d, "add", "-A")
        git(d, "commit", "-qm", "init")
    return d


def run_hook(script, stdin_obj, project_dir, extra_env=None, args=()):
    """Run a hook file the way Claude Code does: JSON on stdin, project dir in the environment."""
    env = dict(os.environ)
    env["CLAUDE_PROJECT_DIR"] = str(project_dir)
    env["CLAUDE_PLUGIN_ROOT"] = str(ROOT)
    env.update(extra_env or {})
    cmd = [sys.executable, str(script), *args] if str(script).endswith(".py") else ["bash", str(script), *args]
    return subprocess.run(cmd, input=json.dumps(stdin_obj), capture_output=True, text=True, env=env, cwd=str(project_dir))
