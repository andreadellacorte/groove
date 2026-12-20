#!/usr/bin/env python3
"""Keep the grooveherdr space: one herdr space with the grooveherdr chat (a Claude Code session named
`grooveherdr`) on the left and the board on the right. Safe to run any number of times.

  open    focus the space if it exists (restarting the chat's Claude session if it exited, the board, which
          herdr's restore doesn't re-run, and its pane beside the chat if it was closed; the board runs the
          watch), or create it:
          `herdr workspace create`, then herdr's `layout.apply` replaces its first tab with chat + board,
          then `herdr agent start grooveherdr` in the chat pane. Never creates a second space and never
          touches any other space. Where Python has no AF_UNIX (Windows, whose herdr API is a named pipe), it builds
          the same space with herdr's CLI instead: `pane split`, `pane rename`, `tab rename`, then `pane run` starts
          the board in the pane's shell (#66).
  board   start the board in the space's board pane if it isn't running, and nothing else: no space or pane is created
          and the chat is left alone, so it's safe while herdr is still restoring after a restart (restart_herdr.py
          runs it). With no board pane it says `no board pane`: `open` makes one. --wait SECONDS retries until the
          board runs, for panes that aren't back yet. --restart makes a running board reload itself (its `R` key: it
          starts again in the same pane, from the plugin's current folder): after a `herdr plugin update`, the new
          board without a herdr restart. Not while the board has a prompt or a confirmation open (its
          <state dir>/board-modal holds a running pid): the key would land in what the user is typing, so it waits up
          to --wait SECONDS for it to close, then says so. Boards before 0.5.1 don't know `R`; they need one herdr
          restart.
  feed    the groovehub tab (feed.py, groovehub across groovespaces): make it, a second tab labelled `groovehub` in
          the grooveherdr space, if it's missing, and start the feed in it if it isn't running. --restart makes a
          running feed reload its code (`R`), unless it has a prompt open (<state dir>/feed-modal). `open` makes the
          tab too, and `board` starts the feed again in a tab that's there, so a herdr restart or an update brings
          it back with the board. `board` makes the tab only when it was never made (<state dir>/feed-made): a
          grooveherdr space from before the tab existed gets it, and a tab the user closed stays closed.
  config  save settings: --home (the folder the chat runs in, ideally a groovespace so it has memory),
          --claude-args (passed to claude, e.g. "--model sonnet"), --label (default "grooveherdr")
  layout  print the layout.apply tree it would use (for checking)

Usage: space.py open [--no-focus] [--home DIR] [--claude-args "..."] | board [--wait SECONDS] [--restart]
       | feed [--wait SECONDS] [--restart]
       | config [--home DIR] [--claude-args "..."] [--label NAME] | layout
Settings live in <herdr plugin config dir>/space.json. Python 3.9, standard library only.
"""
import argparse
import json
import os
import socket
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import procs  # noqa: E402
import runner  # noqa: E402
from common import herdr, herdr_text  # noqa: E402

AGENT = "grooveherdr"


def config_path():
    return os.path.join(runner.config_dir(), "space.json")


def load_config():
    try:
        with open(config_path(), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_config(cfg):
    p = config_path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)
        f.write("\n")
    return p


def socket_path():
    if os.environ.get("HERDR_SOCKET_PATH"):
        return os.environ["HERDR_SOCKET_PATH"]
    code, data = herdr("session", "list", "--json")
    for s in data.get("sessions", []):
        if s.get("default"):
            return s.get("socket_path")
    return None


def rpc(method, params):
    """One request over herdr's socket API (newline-delimited JSON), for methods the CLI doesn't have."""
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(15)
    s.connect(socket_path())
    s.sendall((json.dumps({"id": "grooveherdr:" + method, "method": method, "params": params}) + "\n").encode())
    buf = b""
    while not buf.endswith(b"\n"):
        chunk = s.recv(65536)
        if not chunk:
            break
        buf += chunk
    s.close()
    return json.loads(buf.decode() or "{}")


def layout(home, run=None):
    """chat (a shell the Claude session starts in) | board, started through the runner (see runner.py), so the
    pane's command outlives `herdr plugin update`."""
    return {"type": "split", "direction": "right", "ratio": 0.5,
            "first": {"type": "pane", "cwd": home, "label": "chat"},
            "second": {"type": "pane", "cwd": home, "label": "board",
                       "command": runner.runner_argv(run) + ["board.py"]}}


def find_space(label):
    code, data = herdr("workspace", "list")
    for w in (data.get("result") or {}).get("workspaces", []):
        if (w.get("label") or "").lower() == label.lower():
            return w
    return None


def panes_of(workspace_id):
    code, data = herdr("pane", "list", "--workspace", workspace_id)
    return (data.get("result") or {}).get("panes", [])


SHELLS = {"zsh", "bash", "sh", "fish", "dash", "ksh", "tcsh", "nu", "-zsh", "-bash", "login", "powershell", "pwsh",
          "cmd"}


def shell_name(path):
    """A process's name as SHELLS spells it: the basename, without Windows' `.exe` (#66)."""
    name = os.path.basename((path or "").replace("\\", "/"))
    return name[:-4] if name.lower().endswith(".exe") else name


def foreground_names(pane_id):
    code, data = herdr("pane", "process-info", "--pane", pane_id)
    found = ((data.get("result") or {}).get("process_info") or {}).get("foreground_processes", [])
    return {shell_name((p.get("argv") or [p.get("name", "")])[0] or p.get("name", "")) for p in found}


def pane_busy(pane_id):
    """True when something other than a shell runs in the pane's foreground (a resume in progress, an editor)."""
    return bool(foreground_names(pane_id) - SHELLS)


def run_board(pane_id):
    """Type the command that starts the board, through the runner, into the pane's shell, quoted for that shell
    (PowerShell by default on Windows)."""
    argv = runner.runner_argv(runner.ensure_runner()) + ["board.py"]
    return herdr("pane", "run", pane_id, procs.command_line(argv, procs.pane_shell(foreground_names(pane_id))))


BOARD_HEADER = "grooveherdr board ·"  # the first line the board draws, curses or plain text


def board_running(pane_id):
    """Whether the board runs in the pane: board.py in its foreground processes, or else, unless only a shell runs
    there, the board's record of its pid (board.pid), or the board's header on its screen. On Windows process-info can come back without argv, and the launch
    command typed into a live board went to a session as a message (#91). On Windows it also lists only the pane's
    shell while the board runs under it (no process groups there), so "only a shell" says nothing there: the record
    and the screen decide (#96)."""
    code, data = herdr("pane", "process-info", "--pane", pane_id)
    found = ((data.get("result") or {}).get("process_info") or {}).get("foreground_processes", [])
    if any("board.py" in " ".join(p.get("argv") or [p.get("name", "")]) for p in found):
        return True
    names = {shell_name((p.get("argv") or [p.get("name", "")])[0] or p.get("name", "")) for p in found}
    if names and names <= SHELLS and not procs.WINDOWS:
        return False
    if recorded_board(pane_id):  # the board's own record (#95), for when the screen read fails or is empty
        return True
    code, screen = herdr_text("pane", "read", pane_id, "--source", "visible")
    return code == 0 and BOARD_HEADER in screen


def ensure_board(workspace_id, home=None, make=False):
    """herdr's restore brings panes back but re-runs only agents, so after a restart the board pane is a bare
    shell: start the board in it again. With `make` (only `open`), a board pane that was closed is made again."""
    pane = next((p for p in panes_of(workspace_id) if (p.get("label") or "") == "board"), None)
    if not pane:
        return make_board(workspace_id, home) if make else "no board pane"
    if board_running(pane["pane_id"]):
        return "running"
    if pane_busy(pane["pane_id"]):
        return "the board pane is busy; left alone"
    if not claim_start():
        return "starting"
    run_board(pane["pane_id"])
    return "restarted"


def make_board(workspace_id, home=None):
    """A board pane beside the chat, labelled `board`, and the board started in it, for a space whose board pane was
    closed (#96). Only `open` makes one: it runs when someone asks for the space. `board` doesn't, since right after
    a restart the pane may only be missing until herdr has restored it, and making one then could leave two boards."""
    chat = next((p for p in panes_of(workspace_id) if (p.get("label") or "") == "chat"), None)
    if not chat:
        return "no board pane, and no chat pane to put one beside"
    home = home or load_config().get("home") or os.path.expanduser("~")
    code, data = herdr("pane", "split", chat["pane_id"], "--direction", "right", "--ratio", "0.5", "--cwd", home,
                       "--no-focus")
    board = ((data.get("result") or {}).get("pane") or {}).get("pane_id")
    if code != 0 or not board:
        return "no board pane, and couldn't make one: {}".format(data.get("error") or data)
    herdr("pane", "rename", board, "board")
    if not claim_start():
        return "starting"
    time.sleep(1.0)  # let the new pane's shell reach its prompt
    run_board(board)
    return "made"


STARTING_FOR = 20  # seconds a board just typed into its pane is given to come up before it may be typed again


def claim_start(now=None):
    """Whether this caller may type the board's command into its pane: not when another did in the last STARTING_FOR
    seconds. After a restart both restart_herdr.py and herdr's startup command start the board (#162), and a second
    command typed into a board already starting would land in it as keys."""
    import dirs
    path = os.path.join(dirs.state_dir(create=True), "board-starting")
    now = time.time() if now is None else now
    try:
        if now - os.path.getmtime(path) < STARTING_FOR:
            return False
        os.remove(path)
    except OSError:
        pass
    try:
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
        return True
    except OSError:
        return False  # the other caller made it between the two steps


def recorded_board(pane_id):
    """Whether <state dir>/board.pid says a board runs in this pane, with a pid that's still running."""
    import groovespaces
    try:
        with open(os.path.join(groovespaces.state_dir(), "board.pid"), encoding="utf-8") as f:
            pid = (json.load(f) or {}).get(pane_id)
        return bool(pid) and procs.pid_alive(pid)
    except Exception:
        return False


def board_modal():
    """The pid of a board with a prompt or a confirmation open, or None. A pid that's no longer running (a board that
    crashed with one open) doesn't count, so it can't hold reloads off for good."""
    import groovespaces
    try:
        with open(os.path.join(groovespaces.state_dir(), "board-modal"), encoding="utf-8") as f:
            pid = int(f.read().strip())
        return pid if procs.pid_alive(pid) else None
    except Exception:
        return None


FEED_TAB, FEED_PANE = "groovehub", "feed"
FEED_HEADER = "grooveherdr groovehub ·"  # the first line feed.py draws


def feed_pane(workspace_id):
    return next((p for p in panes_of(workspace_id) if (p.get("label") or "") == FEED_PANE), None)


def run_feed(pane_id):
    argv = runner.runner_argv(runner.ensure_runner()) + ["feed.py"]
    return herdr("pane", "run", pane_id, procs.command_line(argv, procs.pane_shell(foreground_names(pane_id))))


def recorded(name, pane_id):
    import groovespaces
    try:
        with open(os.path.join(groovespaces.state_dir(), name), encoding="utf-8") as f:
            pid = (json.load(f) or {}).get(pane_id)
        return bool(pid) and procs.pid_alive(pid)
    except Exception:
        return False


def feed_running(pane_id):
    """Whether feed.py runs in the pane: by its foreground process, its pid record (feed.pid), or its header."""
    code, data = herdr("pane", "process-info", "--pane", pane_id)
    found = ((data.get("result") or {}).get("process_info") or {}).get("foreground_processes", [])
    if any("feed.py" in " ".join(p.get("argv") or [p.get("name", "")]) for p in found):
        return True
    names = {shell_name((p.get("argv") or [p.get("name", "")])[0] or p.get("name", "")) for p in found}
    if names and names <= SHELLS:
        return False
    if recorded("feed.pid", pane_id):
        return True
    code, screen = herdr_text("pane", "read", pane_id, "--source", "visible")
    return code == 0 and FEED_HEADER in screen


def feed_modal():
    import groovespaces
    try:
        with open(os.path.join(groovespaces.state_dir(), "feed-modal"), encoding="utf-8") as f:
            pid = int(f.read().strip())
        return pid if procs.pid_alive(pid) else None
    except Exception:
        return None


def start_feed(pane):
    if feed_running(pane["pane_id"]):
        return "running"
    if pane_busy(pane["pane_id"]):
        return "the groovehub tab is busy; left alone"
    run_feed(pane["pane_id"])
    return "restarted"


FEED_MADE = "feed-made"  # in the state folder: the groovehub tab was made once, so `board` doesn't make it again


def feed_made():
    import groovespaces
    return os.path.exists(os.path.join(groovespaces.state_dir(), FEED_MADE))


def make_feed(workspace_id, home):
    """The groovehub tab, beside chat and board: a new tab labelled groovehub, its pane labelled feed, the feed
    started in it through the runner. The tab is never focused."""
    code, data = herdr("tab", "create", "--workspace", workspace_id, "--cwd", home, "--label", FEED_TAB, "--no-focus")
    res = data.get("result") or {}
    if code != 0 or not res:
        return "couldn't make the groovehub tab: {}".format(json.dumps(data)[:160])
    pane = (res.get("root_pane") or res.get("pane") or {}).get("pane_id")
    tab = (res.get("tab") or {}).get("tab_id")
    if not pane and tab:
        pane = next((p.get("pane_id") for p in panes_of(workspace_id) if p.get("tab_id") == tab), None)
    if not pane:
        return "made the groovehub tab, but couldn't find its pane"
    herdr("pane", "rename", pane, FEED_PANE)
    import groovespaces
    try:
        os.makedirs(groovespaces.state_dir(), exist_ok=True)
        with open(os.path.join(groovespaces.state_dir(), FEED_MADE), "w", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%dT%H:%M:%S") + "\n")
    except OSError:
        pass
    time.sleep(1.0)  # let the pane's shell reach its prompt
    run_feed(pane)
    return "started"


def ensure_feed(workspace_id, home=None, make=True):
    """Make the groovehub tab when it's missing (only with `make`), and start the feed when it isn't running."""
    pane = feed_pane(workspace_id)
    if pane:
        return start_feed(pane)
    if not make:
        return ""
    return make_feed(workspace_id, home or load_config().get("home") or os.path.expanduser("~"))


def reload_feed(workspace_id, deadline):
    pane = feed_pane(workspace_id)
    if not pane or not feed_running(pane["pane_id"]):
        return ""
    while feed_modal() and time.time() < deadline:
        time.sleep(1.0)
    if feed_modal():
        return "not reloaded: the groovehub tab has a prompt open"
    herdr("pane", "send-keys", pane["pane_id"], "R")
    return "reloaded"


def cmd_feed(a):
    label = load_config().get("label", "grooveherdr")
    deadline = time.time() + max(0.0, a.wait)
    ws = find_space(label)
    if not ws:
        print(json.dumps({"space": None, "feed": "no {} space".format(label)}))
        return
    if a.restart and feed_pane(ws["workspace_id"]):
        print(json.dumps({"space": ws["workspace_id"], "feed": reload_feed(ws["workspace_id"], deadline) or
                          ensure_feed(ws["workspace_id"])}))
        return
    print(json.dumps({"space": ws["workspace_id"], "feed": ensure_feed(ws["workspace_id"])}))


def cmd_board(a):
    """Only the board: never creates the space or starts the chat's Claude session. Right after a restart,
    herdr may still be restoring: the space or its board pane may not be back yet, and the chat pane may sit
    at a shell prompt before its session resumes. `open` would start a second Claude there; this doesn't."""
    label = load_config().get("label", "grooveherdr")
    deadline = time.time() + max(0.0, a.wait)
    if getattr(a, "restart", False):
        ws = find_space(label)
        pane = next((p for p in panes_of(ws["workspace_id"]) if (p.get("label") or "") == "board"), None) if ws else None
        if pane and board_running(pane["pane_id"]):
            while board_modal() and time.time() < deadline:
                time.sleep(1.0)
            if board_modal():
                print(json.dumps({"space": ws["workspace_id"], "board": "not reloaded: the board has a prompt open, "
                                  "and the reload key would land in it; run this again once it's closed"}))
                return
            herdr("pane", "send-keys", pane["pane_id"], "R")  # not `q`: herdr closes a pane when its command ends
            time.sleep(2)
            ok = board_running(pane["pane_id"])
            result = {"space": ws["workspace_id"], "board": "reloaded" if ok else "not running after the reload"}
            feed = reload_feed(ws["workspace_id"], deadline) or ensure_feed(ws["workspace_id"], make=not feed_made())
            if feed:
                result["feed"] = feed
            print(json.dumps(result))
            return
    while True:
        ws = find_space(label)
        result = {"space": ws["workspace_id"] if ws else None,
                  "board": ensure_board(ws["workspace_id"]) if ws else "no {} space".format(label)}
        if result["board"] in ("running", "restarted", "starting") or time.time() >= deadline:
            break
        time.sleep(1.0)
    if ws:  # the groovehub tab comes back with the board; `board` makes it only if it was never made (a space from
        # before the tab existed), so a tab the user closed stays closed
        feed = ensure_feed(ws["workspace_id"], make=not feed_made())
        if feed:
            result["feed"] = feed
    print(json.dumps(result))


def seed(no_seed):
    """Give a new grooveherdr session its first turn: a status, which also gives it a transcript, so herdr's
    restore can resume it later (Claude Code writes a session's transcript with its first message)."""
    if not no_seed:
        herdr("agent", "prompt", AGENT, "/grooveherdr:status")


# The grooveherdr coordinates and reads; it doesn't do the work groove's worklog gate tracks. Its chat runs
# with the gate off (groove reads $GROOVE_WORKLOG_GATE), so a status check isn't sent back to log itself.
COORDINATOR_SETTINGS = '{"env": {"GROOVE_WORKLOG_GATE": "off", "GROOVEHERDR_COORDINATOR": "1"}}'


HOME_ENV = {"GROOVE_WORKLOG_GATE": "off"}


def ensure_home_settings(home):
    """The gate off for sessions in the home, in its .claude/settings.local.json (never committed). `--settings` sets it
    only for a chat this script starts: herdr's restore resumes the chat without it, and the gate came back. Only
    the grooveherdr works in its home (any other session there is told so), so the home needs no gate. Other keys in
    the file are kept; a file that isn't valid JSON is left alone. Returns a line to report, or ""."""
    path = os.path.join(home, ".claude", "settings.local.json")
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        data = {}
    except Exception:
        return "{} isn't valid JSON: the worklog gate stays on there".format(path)
    if not isinstance(data, dict):
        return ""
    env = data.setdefault("env", {})
    if all(env.get(k) == v for k, v in HOME_ENV.items()):
        return ""
    env.update(HOME_ENV)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    return "worklog gate off for the home's sessions ({})".format(path)


def build_space_cli(created, home, label):
    """The space `layout.apply` would make, through herdr's CLI: split the new space's pane into chat | board, label
    them, then start the board. The chat pane's id."""
    chat, tab = created["root_pane"]["pane_id"], created["tab"]["tab_id"]
    code, data = herdr("pane", "split", chat, "--direction", "right", "--ratio", "0.5", "--cwd", home, "--no-focus")
    board = ((data.get("result") or {}).get("pane") or {}).get("pane_id")
    if code != 0 or not board:
        sys.exit("couldn't split the space into chat and board: {}".format(data))
    herdr("pane", "rename", chat, "chat")
    herdr("pane", "rename", board, "board")
    herdr("tab", "rename", tab, label)
    time.sleep(1.0)  # let the board pane's shell reach its prompt
    run_board(board)
    return chat


def coordinator_args(claude_args):
    """claude's arguments for the grooveherdr chat: the user's, plus the gate-off settings unless they pass their
    own --settings (claude reads one)."""
    if any(a == "--settings" or a.startswith("--settings=") for a in claude_args):
        return list(claude_args)
    return ["--settings", COORDINATOR_SETTINGS] + list(claude_args)


def start_agent(pane_id, claude_args):
    code, data = herdr("agent", "start", AGENT, "--kind", "claude", "--pane", pane_id, "--timeout", "60000",
                       "--", *coordinator_args(claude_args), timeout=90)
    err = data.get("error") or {}
    if err.get("code") == "agent_not_ready":
        return ("started, but Claude is waiting for input in the chat pane: most likely asking whether to trust the "
                "folder. That's yours to answer there; grooveherdr never answers it for you")
    if code != 0:
        return "couldn't start the grooveherdr session: {}".format(err.get("message") or data)
    return "started"


def cmd_open(a):
    cfg = load_config()
    label = cfg.get("label", "grooveherdr")
    if not (a.home or cfg.get("home")):
        # herdr runs plugin actions from the plugin's folder, so there's no sensible default to fall back to
        msg = ("grooveherdr doesn't know which folder its chat runs in yet: run "
               "`{} config --home <folder>` once (ideally a groovespace)".format(
                   procs.command_line([sys.executable, os.path.abspath(__file__)])))
        herdr("notification", "show", "grooveherdr", "--body", msg)
        sys.exit(msg)
    home = os.path.realpath(os.path.expanduser(a.home or cfg.get("home")))
    claude_args = procs.split_line(a.claude_args if a.claude_args is not None else cfg.get("claude_args", ""))
    result = {"space": None, "created": False, "agent": None}
    note = ensure_home_settings(home)
    if note:
        result["home_settings"] = note
    ws = find_space(label)
    if ws:
        result["space"] = ws["workspace_id"]
        code, data = herdr("agent", "get", AGENT)
        if code != 0:
            chat = next((p for p in panes_of(ws["workspace_id"]) if (p.get("label") or "") == "chat"), None)
            if chat and not chat.get("agent") and not pane_busy(chat["pane_id"]):
                result["agent"] = start_agent(chat["pane_id"], claude_args)
                if result["agent"] == "started":
                    seed(a.no_seed)
            elif chat and pane_busy(chat["pane_id"]):
                result["agent"] = "the chat pane is busy (herdr may still be resuming it); try again in a moment"
            else:
                result["agent"] = "no idle chat pane to start the grooveherdr session in"
        else:
            result["agent"] = "running"
        result["board"] = ensure_board(ws["workspace_id"], home, make=True)
        result["feed"] = ensure_feed(ws["workspace_id"], home)
        # the board runs the watch (`watch.py tick` every two minutes), so a running board is a running watch
    else:
        code, data = herdr("workspace", "create", "--cwd", home, "--label", label, "--no-focus")
        if code != 0:
            sys.exit("couldn't create the space: {}".format(data))
        res = data["result"]
        result.update(space=res["workspace"]["workspace_id"], created=True)
        if hasattr(socket, "AF_UNIX"):
            applied = rpc("layout.apply", {"tab_id": res["tab"]["tab_id"], "tab_label": label, "focus": False,
                                           "root": layout(home, runner.ensure_runner())})
            if "error" in applied:
                sys.exit("layout.apply failed: {}".format(applied["error"]))
            chat = applied["result"]["layout"]["root"]["first"]["pane_id"]
        else:
            chat = build_space_cli(res, home, label)
        time.sleep(1.0)  # let the chat pane's shell reach its prompt
        result["agent"] = start_agent(chat, claude_args)
        if result["agent"] == "started":
            seed(a.no_seed)
        result["feed"] = ensure_feed(result["space"], home)
    if not a.no_focus:
        herdr("workspace", "focus", result["space"])
    print(json.dumps(result))


def main():
    ap = argparse.ArgumentParser(description="Keep the grooveherdr space.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    o = sub.add_parser("open")
    o.add_argument("--no-focus", action="store_true")
    o.add_argument("--no-seed", action="store_true", help="don't send /grooveherdr:status to a newly started session")
    o.add_argument("--home")
    o.add_argument("--claude-args", help="for this run only; `config --claude-args` saves them")
    b = sub.add_parser("board")
    b.add_argument("--wait", type=float, default=0.0, help="retry for up to this many seconds until the board runs")
    b.add_argument("--restart", action="store_true",
                   help="make a running board reload its code (its R key), unless it has a prompt open")
    fd = sub.add_parser("feed")
    fd.add_argument("--wait", type=float, default=0.0, help="with --restart: how long to wait for a prompt to close")
    fd.add_argument("--restart", action="store_true", help="make a running feed reload its code (its R key)")
    c = sub.add_parser("config")
    c.add_argument("--home")
    c.add_argument("--claude-args")
    c.add_argument("--label")
    lay = sub.add_parser("layout")
    lay.add_argument("--home", default=os.getcwd())
    a = ap.parse_args()
    if a.cmd == "open":
        cmd_open(a)
    elif a.cmd == "board":
        cmd_board(a)
    elif a.cmd == "feed":
        cmd_feed(a)
    elif a.cmd == "config":
        cfg = load_config()
        for k in ("home", "claude_args", "label"):
            v = getattr(a, k)
            if v is not None:
                cfg[k] = os.path.realpath(os.path.expanduser(v)) if k == "home" else v
        print("saved {}: {}".format(save_config(cfg), json.dumps(cfg)))
    else:
        print(json.dumps(layout(os.path.realpath(a.home)), indent=2))


if __name__ == "__main__":
    main()
