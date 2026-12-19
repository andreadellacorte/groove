#!/usr/bin/env python3
"""groove PreCompact hook: compaction keeps groove's records (#164).

Claude Code runs it before it summarises a conversation: on `/compact` (trigger `manual`), at the auto-compact window
and on idle compaction (`auto`). What lives only in the conversation would be paraphrased or lost, so in a groove repo
it:
  1. saves the prompts of this session, verbatim, to .groove/.cache/compacted/<session id>.md (git-ignored), so the
     user's exact words don't depend on the summary. The newest are kept when there are too many. Not for a session
     off the record (#166): $GROOVE_OFF_RECORD, or its marker from `groove.py off-record`, which this writes when the
     env says so. Saved prompts older than 7 days are removed;
  2. stages the day's git capture, as the Stop hook does (.groove/.cache/pending-capture.md);
  3. prints instructions for the summary, which is what Claude Code does with a PreCompact hook's output: keep the tasks
     in flight by ID and step, refer to recorded decisions by ID, quote the user's words for what isn't recorded, and
     end with what's not yet recorded in groove.
After the compaction, groove's SessionStart hook names the saved prompts and asks the session to record what isn't.
A task's worker outside its hub writes nothing (its record is in the hub): its summary keeps its task, brief and
coordinator. It never blocks compaction, never commits, and prints nothing outside groove repos. Python 3.9.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple

PLUGIN_ROOT = os.environ.get("CLAUDE_PLUGIN_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
sys.path.insert(0, os.path.join(PLUGIN_ROOT, "lib"))
from groove import NO_WINDOW, compacted_path, coordinator_line, decisions, env_off_record, mark_off_record, off_record, prune_compacted, read, stage_capture, tasks as task_files, worker  # noqa: E402

PROMPT_MAX = 8000  # characters of one prompt kept: its start and its end
SAVED_MAX = 200000  # characters of prompts kept in all, the newest first
REMINDER = re.compile(r"<system-reminder>.*?</system-reminder>", re.S)
FROM_SESSION = ("<cross-session-message", "<agent-message", "<task-notification")
COMPACTED = None  # where an earlier compaction was, in the list of prompts


def hook_input() -> Dict[str, Any]:
    try:
        if sys.stdin is None or sys.stdin.isatty():
            return {}
        data = json.loads(sys.stdin.read() or "{}")
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        items = [c for c in content if isinstance(c, dict)]
        if any(c.get("type") == "tool_result" for c in items):
            return ""
        return "\n".join(str(c.get("text") or "") for c in items if c.get("type") == "text")
    return ""


def prompt_text(entry: Dict[str, Any]) -> str:
    """A prompt's words as the session got them (typed, pasted, or sent by another session); "" for a tool's result,
    a compaction summary, a local command's output or a note Claude Code adds itself. A slash command reads as its
    name and arguments."""
    if entry.get("type") != "user" or entry.get("isMeta") or entry.get("isCompactSummary"):
        return ""
    text = REMINDER.sub("", text_of((entry.get("message") or {}).get("content"))).strip()
    if text.startswith(("<local-command-", "Caveat:")):
        return ""
    name = re.search(r"<command-name>(.*?)</command-name>", text, re.S)
    if name:
        args = re.search(r"<command-args>(.*?)</command-args>", text, re.S)
        text = (name.group(1).strip() + " " + (args.group(1).strip() if args else "")).strip()
    return text


def prompts(transcript: str) -> List[Optional[Tuple[str, str]]]:
    """[(time, words)] for each prompt in a transcript, in order, with COMPACTED where an earlier compaction was."""
    out: List[Optional[Tuple[str, str]]] = []
    try:
        with open(transcript, encoding="utf-8", errors="replace") as f:
            for line in f:
                if "compact_boundary" not in line and '"user"' not in line:
                    continue  # most lines: no JSON to read
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(entry, dict):
                    continue
                if entry.get("type") == "system" and entry.get("subtype") == "compact_boundary":
                    out.append(COMPACTED)
                    continue
                words = prompt_text(entry)
                if words:
                    out.append((str(entry.get("timestamp") or ""), words))
    except OSError:
        return []
    return out


def local_time(stamp: str) -> str:
    """An ISO time from the transcript (UTC, ending in Z) as local "YYYY-MM-DD HH:MM"; as it is when it won't parse."""
    try:
        return datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone().strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return stamp


def shorten(words: str) -> str:
    if len(words) <= PROMPT_MAX:
        return words
    head, tail = words[:PROMPT_MAX * 3 // 4], words[-PROMPT_MAX // 4:]
    return "{}\n\n[… {} characters left out here …]\n\n{}".format(head, len(words) - len(head) - len(tail), tail)


def saved_text(items: List[Optional[Tuple[str, str]]], session_id: str, transcript: str, trigger: str) -> str:
    blocks: List[str] = []
    total = left_out = 0
    for item in reversed(items):  # the newest first, so a long session keeps its latest words
        if item is COMPACTED:
            block = "---- compacted here ----"
        else:
            stamp, words = item
            words = shorten(words)
            label = " · from another session (not the user's words)" if words.startswith(FROM_SESSION) else ""
            block = "## {}{}\n\n{}".format(local_time(stamp) or "(no time)", label, words)
        if total + len(block) > SAVED_MAX and blocks:
            left_out = sum(1 for x in items[:len(items) - len(blocks)] if x is not COMPACTED)
            break
        blocks.append(block)
        total += len(block)
    head = ("# Prompts in session {}, verbatim\n\nSaved by groove's PreCompact hook before a compaction ({}, {}), from "
            "the session's transcript ({}). The words are as the session got them: quote them from here when you "
            "record a decision (`/groove:decision`), a task or a log entry. Messages from other sessions are marked: "
            "they aren't the user's words.").format(session_id or "?", trigger or "compaction",
                                                    datetime.now().strftime("%Y-%m-%d %H:%M"), transcript)
    if left_out:
        head += " {} earlier prompt{} left out here: the transcript has them.".format(left_out, "" if left_out == 1 else "s")
    return head + "\n\n" + "\n\n".join(reversed(blocks)) + "\n"


def save_prompts(data: Dict[str, Any]) -> str:
    """Write this session's prompts to .groove/.cache/compacted/; its path from the repo, "" when there's none."""
    transcript = str(data.get("transcript_path") or "")
    session_id = str(data.get("session_id") or "") or os.path.splitext(os.path.basename(transcript))[0]
    if off_record(ROOT, session_id):
        if session_id:
            mark_off_record(ROOT, session_id)  # the marker, for readers of compacted/, and nothing of its words kept
        return ""
    items = prompts(transcript) if transcript else []
    if not any(item is not COMPACTED for item in items):
        return ""
    path = compacted_path(ROOT, session_id)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(saved_text(items, session_id, transcript, str(data.get("trigger") or "")))
    return os.path.relpath(path, ROOT).replace(os.sep, "/")


def log_threads() -> Optional[List[str]]:
    """Today's `### <thread>` headings under `## Work log`; None when today's log isn't started."""
    path = os.path.join(ROOT, ".groove", "memory", "daily", date.today().isoformat() + ".md")
    if not os.path.isfile(path):
        return None
    text = read(path)
    work = text.split("## Work log", 1)[1] if "## Work log" in text else ""
    work = re.split(r"^## ", work, maxsplit=1, flags=re.M)[0]
    return [h.strip() for h in re.findall(r"^### (.*)$", work, re.M)]


def clip(text: str, n: int = 70) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[:n - 1] + "…"


def instructions(saved: str) -> str:
    """What the summary should keep, for a groove repo: about 1,500 characters, and never over 3,000 (a test checks)."""
    lines = ["This repo keeps its record with groove, in .groove/: decisions, tasks and today's log."
             + (" groove saved the prompts of this session, verbatim, in `{}`.".format(saved) if saved else ""),
             "", "In the summary:"]
    try:
        doing = [t for t in task_files(ROOT) if t.get("status") == "In Progress"]
    except Exception:
        doing = []
    task_line = ("- Keep every task in flight by its ID, with the step it's at (brainstorm, plan, exec, review, "
                 "compound), the files, branches and commands involved, and what comes next.")
    if doing:
        shown = ["{} \"{}\"".format(t.get("id"), clip(t.get("title") or "", 50)) for t in doing[:8]]
        task_line += " In progress now: {}{}.".format("; ".join(shown), "; …" if len(doing) > 8 else "")
    lines.append(task_line)
    try:
        ds = decisions(ROOT)
    except Exception:
        ds = []
    if ds:
        lines.append("- Refer to recorded decisions by their ID ({} to {} in .groove/memory/decisions.md) rather than "
                     "restating them.".format(ds[0]["id"], ds[-1]["id"]))
    lines.append("- Quote the user's own words, verbatim and in quotation marks, for each request, approval or decision "
                 "that isn't recorded yet. Don't paraphrase them.")
    lines.append("- Keep agreements with other sessions or people: who, what, and by when.")
    threads = log_threads()
    log = ("Today's log isn't started." if threads is None else
           "Today's Work log has: {}.".format("; ".join(clip(h, 50) for h in threads[:12]) + ("; …" if len(threads) > 12 else ""))
           if threads else "Today's Work log has no entries yet.")
    lines.append("- End with a section titled \"Not yet recorded in groove\": each decision, agreement, task change or "
                 "piece of work that isn't yet in .groove/memory/decisions.md, a task, or today's Work log, so it can "
                 "be recorded right after the compaction. " + log)
    return "\n".join(lines)


def worker_instructions(task_id: str, hub: str) -> str:
    where = hub or "the hub repo"
    return ("This session is the worker for task {} of the groovespace at {}. In the summary, keep the task's ID, its "
            "brief ({}/.groove/handoffs/{}.brief.md) and where its report goes, the step the work is at, the files, "
            "branches and commands involved, what comes next, and, verbatim, the words of the user or the coordinator "
            "for anything they decided or asked. {}").format(task_id, where, where, task_id, coordinator_line(hub))


def in_git() -> bool:
    if not shutil.which("git"):
        return False
    try:
        return subprocess.run(["git", "-C", ROOT, "rev-parse", "--git-dir"], capture_output=True,
                              stdin=subprocess.DEVNULL, creationflags=NO_WINDOW, timeout=10).returncode == 0
    except Exception:
        return False


def main() -> None:
    data = hook_input()
    w = worker(ROOT, str(data.get("session_id") or ""))
    if w:
        print(worker_instructions(*w))
        return
    if not os.path.isfile(os.path.join(ROOT, ".groove", "index.md")):
        return
    saved = ""
    try:
        prune_compacted(ROOT)
        saved = save_prompts(data)
    except Exception:
        pass
    try:
        if in_git():
            stage_capture(ROOT)
    except Exception:
        pass
    print(instructions(saved))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass  # never block or break a compaction
    sys.exit(0)
