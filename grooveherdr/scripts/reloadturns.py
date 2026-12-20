"""A `/reload-plugins` that grooveherdr types into a session isn't news (#189).

herdr may count the reload as a turn: the session works for a moment and finishes. A session you'd read then comes
back `done`, which the board and the sidebar show as unread, though nothing new was said in it. Whether herdr counts
it depends on catching that moment, so a reload may make a turn or not.

So the sender waits for each reload it sent to a read session to finish, and notes the turn it made: herdr's
`completion_seq` for the pane then. groovespaces shows `done` at exactly that turn as read. A later turn moves
`completion_seq` on, and a new session in the pane doesn't match the note, so real news is unread as before. A reload
herdr didn't count as a turn leaves nothing to note, and nothing is guessed: a later turn is never taken for the
reload's.

The notes: reload-turns.json in grooveherdr's state folder, {pane_id: {"seq": n, "session": id, "at": unix time}}.
herdr numbers turns afresh when its server restarts, so a note is kept for half a day only.
"""

from __future__ import annotations

import json
import os
import sys
import time
from typing import Any, Callable, Dict, List, Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dirs  # noqa: E402
from common import herdr_call, load_dict  # noqa: E402

KEEP = 12 * 3600
WAIT = 10.0  # a reload takes a second or two; past this, herdr didn't count it as a turn


Note = Dict[str, Any]
Agent = Dict[str, Any]


def path() -> str:
    return os.path.join(dirs.state_dir(), "reload-turns.json")


def load(now: Optional[float] = None) -> Dict[str, Note]:
    """The notes still kept: {pane_id: {"seq", "session", "at"}}."""
    when = time.time() if now is None else now
    kept: Dict[str, Note] = {}
    for pane, note in load_dict(path()).items():
        try:
            if isinstance(note, dict) and when - float(note.get("at") or 0) < KEEP:
                kept[pane] = note
        except (TypeError, ValueError):
            pass
    return kept


def seq_of(agent: Agent) -> int:
    try:
        return int(agent.get("completion_seq") or 0)
    except (TypeError, ValueError):
        return 0


def session_of(agent: Agent) -> Optional[str]:
    value = (agent.get("agent_session") or {}).get("value")
    return value if isinstance(value, str) else None


def made(note: Optional[Note], agent: Agent) -> bool:
    """Whether the agent's last finished turn is the reload's that the note is about."""
    return note is not None and note.get("seq") == seq_of(agent) and note.get("session") in (None, session_of(agent))


def listed() -> List[Agent]:
    """herdr's agent list now, or nothing when herdr can't be read."""
    ok, result = herdr_call("agent", "list")
    agents = result.get("agents") if ok else None
    return [a for a in agents if isinstance(a, dict)] if isinstance(agents, list) else []


def settle(before: Dict[str, int], agents: Optional[Callable[[], List[Agent]]] = None, wait: float = WAIT,
           step: float = 0.5, clock: Callable[[], float] = time.time,
           sleep: Callable[[float], None] = time.sleep) -> Dict[str, Note]:
    """Wait for the reloads just sent to finish, and note the turns they made. `before`: {pane_id: completion_seq}
    for each session that was read (idle) when its reload went in. `agents()`: herdr's agent list now. A pane the list
    doesn't show isn't waited for. Returns the notes made, {pane_id: note}."""
    fetch = agents or listed
    found: Dict[str, Note] = {}
    waiting = dict(before)
    end = clock() + wait
    while waiting:
        by_pane = {a.get("pane_id"): a for a in fetch() or []}
        for pane in list(waiting):
            a = by_pane.get(pane)
            if a is None:
                del waiting[pane]
            elif seq_of(a) > waiting[pane] and a.get("agent_status") in ("idle", "done"):
                found[pane] = {"seq": seq_of(a), "session": session_of(a), "at": clock()}
                del waiting[pane]
        if not waiting or clock() >= end:
            break
        sleep(step)
    if found:
        save(found, now=clock())
    return found


def save(notes: Dict[str, Note], now: Optional[float] = None) -> None:
    kept = load(now)
    kept.update(notes)
    try:
        os.makedirs(os.path.dirname(path()), exist_ok=True)
        tmp = path() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(kept, f, indent=2)
        os.replace(tmp, path())
    except OSError:
        pass
