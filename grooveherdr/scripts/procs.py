"""Processes and command lines, per platform (#66): what differs between Linux and macOS and Windows.

  NO_WINDOW                 creationflags for a console program run in the background: no console window of its own
                            on Windows (CREATE_NO_WINDOW), 0 elsewhere. Every subprocess call passes it (#91).
  resolve(argv)             argv with a Windows .cmd or .bat shim (npm's claude.cmd, backlog.cmd) as a full path, or,
                            for text cmd.exe would read, what the shim runs (shim_target).
  pid_alive(pid)            whether a process runs. Not os.kill(pid, 0): on Windows that terminates the process.
  detached()                Popen keyword arguments for a process that outlives its caller's session or console.
  start_detached(argv, ...) Popen with detached(), out of the caller's Windows job when it may leave one.
  kill_tree(pid)            kill a process started with detached() and everything it started.
  split_line(text)          a line of arguments as a list: shell quoting, but backslashes stay on Windows.
  command_line(argv, shell) argv as one line for a shell to run: "sh" (POSIX quoting), "powershell" or "cmd".
  pane_shell(names)         which of those a herdr pane runs, from its foreground process names.

Python 3.9, standard library only.
"""
from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys
from typing import Any, Iterable, List, Sequence

# Callers decide on WINDOWS (tests switch it); pid_alive() and detached() call the OS, so they ask sys.platform.
WINDOWS = os.name == "nt"

# A console program started from a process with no visible console opens a window of its own on Windows: herdr, git
# and gh flashed on screen every tick (#91). With CREATE_NO_WINDOW it gets a hidden console, which its own children
# share. A no-op when the caller already has a console; 0 (no flags) on Linux and macOS.
NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


# What cmd.exe, which runs a .cmd or .bat file, reads in its arguments however they're quoted
CMD_SPECIAL = re.compile(r'["&|<>^%!()\r\n]')
# The program an npm or pnpm .cmd shim runs: the quoted path before its %*, "%dp0%\\node_modules\\pkg\\cli.js" %* (npm),
# "%~dp0\\..\\pkg\\cli.js" %* (pnpm, older npm)
SHIM_TARGET = re.compile(r'"%(?:dp0%|~dp0)\\([^"\r\n]+)"[ \t]+%\*')


def resolve(argv: Sequence[str]) -> List[str]:
    """argv, runnable on Windows when its program is a .cmd or .bat file: subprocess finds only .exe files on PATH, so
    ["backlog", ...] raised FileNotFoundError for npm's backlog.cmd (#91). Its program becomes the file's full path;
    when an argument has a character cmd.exe would read, which it does however it's quoted, what the shim runs takes
    its place, so no cmd.exe reads the text (#244). FileNotFoundError, saying why, when that can't be done."""
    cmd = list(argv)
    if sys.platform != "win32" or not cmd:
        return cmd
    found = shutil.which(cmd[0])
    if not found or not found.lower().endswith((".cmd", ".bat")):
        return cmd
    if not any(CMD_SPECIAL.search(a) for a in cmd[1:]):
        return [found] + cmd[1:]
    target = shim_target(found)
    if not target:
        raise FileNotFoundError("{} can't be given this text: cmd.exe, which runs it, would read its ( ) % & \" ! "
                                "characters, and it isn't an npm shim that runs without cmd.exe".format(found))
    return target + cmd[1:]


def shim_target(shim: str) -> List[str]:
    """What an npm or pnpm .cmd shim runs, as argv with no cmd.exe in between: [node, script] for a JavaScript file
    (the node.exe next to the shim, else node on PATH), [program] for an .exe; [] for anything else, or when it isn't
    there."""
    try:
        with open(shim, encoding="utf-8", errors="replace") as f:
            m = SHIM_TARGET.search(f.read())
    except OSError:
        return []
    if not m:
        return []
    folder = os.path.dirname(shim)
    target = os.path.normpath(os.path.join(folder, m.group(1).replace("\\", os.sep)))
    if not os.path.isfile(target):
        return []
    if target.lower().endswith(".exe"):
        return [target]
    if not target.lower().endswith((".js", ".cjs", ".mjs")):
        return []
    node = os.path.join(folder, "node.exe")
    prog = node if os.path.isfile(node) else shutil.which("node")
    return [prog, target] if prog else []


def pid_alive(pid: int | str) -> bool:
    try:
        n = int(pid)
    except (TypeError, ValueError):
        return False
    if n <= 0:
        return False
    if sys.platform == "win32":
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, n)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return bool(ctypes.GetLastError() == 5)  # ERROR_ACCESS_DENIED: it runs, as someone else
        try:
            code = ctypes.c_ulong()
            return bool(kernel32.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(n, 0)
        return True
    except PermissionError:
        return True
    except OSError:
        return False


def detached() -> dict[str, Any]:
    """Its own session on Linux and macOS; on Windows its own process group, so closing the pane or stopping herdr
    doesn't take it down, with a hidden console. Not DETACHED_PROCESS: a process with no console at all opens a
    visible console window for every console program it runs (#91)."""
    if sys.platform == "win32":
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | NO_WINDOW}
    return {"start_new_session": True}


def start_detached(argv: Sequence[str], **kwargs: Any) -> "subprocess.Popen[bytes]":
    """subprocess.Popen(argv, **detached(), **kwargs). On Windows it asks to leave the caller's job object too
    (CREATE_BREAKAWAY_FROM_JOB), so a job that kills its processes when herdr's server stops can't take this one
    with it; where the job doesn't allow that, Windows refuses, and it starts without (#91). herdr 0.9.5 runs its
    panes in no job: this is for one that does."""
    flags = detached()
    if sys.platform == "win32":
        try:
            return subprocess.Popen(list(argv), creationflags=flags["creationflags"] | 0x01000000, **kwargs)
        except OSError:
            pass
    return subprocess.Popen(list(argv), **flags, **kwargs)


def kill_tree(pid: int) -> bool:
    """Kill a process started with detached() and everything it started: its process group on Linux and macOS,
    `taskkill /T` on Windows, which has no process groups to signal (#91: a timed-out claude or gh left its git
    behind). False when that failed; the caller can still kill the process itself."""
    try:
        if sys.platform == "win32":
            return subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], stdin=subprocess.DEVNULL,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW,
                                  timeout=15).returncode == 0
        import signal
        os.killpg(pid, getattr(signal, "SIGKILL", 9))
        return True
    except Exception:
        return False


def split_line(text: str) -> List[str]:
    """A line of arguments (the chat's claude_args) as a list. Quotes group as in sh; on Windows a backslash is a
    path's, not an escape: shlex.split read C:\\Users\\me as C:Usersme (#91)."""
    lex = shlex.shlex(text or "", posix=True)
    lex.whitespace_split = True
    lex.commenters = ""
    if WINDOWS:
        lex.escape = ""
    return list(lex)


def command_line(argv: Sequence[str], shell: str = "sh") -> str:
    if shell == "cmd":
        return subprocess.list2cmdline(argv)
    if shell == "powershell":
        # `&` runs a quoted path as a command; single quotes take everything literally ('' is a quote)
        return "& " + " ".join("'{}'".format(a.replace("'", "''")) for a in argv)
    return " ".join(shlex.quote(a) for a in argv)


def pane_shell(names: Iterable[str]) -> str:
    """"powershell", "cmd" or "sh" for a pane whose foreground processes have these names (basenames, no .exe). With
    no shell among them: PowerShell on Windows, herdr's default shell there (sh quoting does nothing in it, #91), else
    sh."""
    names = {n.lower() for n in names}
    if names & {"powershell", "pwsh"}:
        return "powershell"
    if "cmd" in names:
        return "cmd"
    if names & {"sh", "bash", "zsh", "fish", "dash", "ksh", "tcsh", "-zsh", "-bash", "login"}:
        return "sh"
    return "powershell" if WINDOWS else "sh"
