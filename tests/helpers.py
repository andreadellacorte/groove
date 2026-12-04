"""Shared helpers for groove's tests. Standard library only."""
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILLS = ROOT / "skills"
HOOKS_SKILL = SKILLS / "groove-admin-claude-hooks" / "SKILL.md"
PRIME = SKILLS / "groove-utilities-prime" / "scripts" / "groove-utilities-prime.sh"

GIT_ENV = {
    "GIT_AUTHOR_NAME": "groove-tests", "GIT_AUTHOR_EMAIL": "tests@example.com",
    "GIT_COMMITTER_NAME": "groove-tests", "GIT_COMMITTER_EMAIL": "tests@example.com",
}


def frontmatter(path):
    """Top-level `key: value` pairs from a SKILL.md frontmatter block."""
    text = Path(path).read_text()
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    if not m:
        return None
    return dict(re.findall(r"^([\w-]+):[ \t]*(.*)$", m.group(1), re.M))


def hook_template(name):
    """The shell script template for one hook, exactly as the installer writes it."""
    text = HOOKS_SKILL.read_text()
    m = re.search(r"### `" + re.escape(name) + r"\.sh`[^\n]*\n\n```bash\n(.*?)```", text, re.S)
    if not m:
        raise AssertionError(f"no template for {name}.sh in {HOOKS_SKILL}")
    return m.group(1)


def settings_template():
    text = HOOKS_SKILL.read_text()
    m = re.search(r"## `\.claude/settings\.json` entries.*?```json\n(.*?)```", text, re.S)
    return json.loads(m.group(1))


def git(repo, *args):
    env = dict(os.environ, **GIT_ENV)
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True, env=env).stdout


def make_repo(index_md):
    """A temp git repo with .groove/index.md and one commit."""
    d = Path(tempfile.mkdtemp(prefix="groove-test-"))
    git(d, "init", "-q")
    (d / ".groove").mkdir()
    (d / ".groove" / "index.md").write_text(index_md)
    (d / "README.md").write_text("fixture\n")
    git(d, "add", "-A")
    git(d, "commit", "-qm", "init")
    return d


def run_hook(script_text, stdin_obj, project_dir, extra_env=None):
    path = Path(tempfile.mkdtemp(prefix="groove-hook-")) / "hook.sh"
    path.write_text(script_text)
    env = dict(os.environ)
    env["CLAUDE_PROJECT_DIR"] = str(project_dir)
    env.update(extra_env or {})
    return subprocess.run(["bash", str(path)], input=json.dumps(stdin_obj), capture_output=True, text=True, env=env, cwd=str(project_dir))


INDEX_COMMIT_ALL = """---
groove-version: 0.23.0
tasks:
  storage: none
memory:
  review_days: 5
git:
  memory: commit-all
  tasks: commit-all
  hooks: commit-all
---
"""
