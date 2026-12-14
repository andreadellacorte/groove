"""Processes and command lines, per platform (#66): what differs between Linux and macOS and Windows.

  pid_alive(pid)            whether a process runs. Not os.kill(pid, 0): on Windows that terminates the process.
  detached()                Popen keyword arguments for a process that outlives its caller's session or console.
  command_line(argv, shell) argv as one line for a shell to run: "sh" (POSIX quoting), "powershell" or "cmd".
  pane_shell(names)         which of those a herdr pane runs, from its foreground process names.

Python 3.9, standard library only.
"""
from __future__ import annotations

import os
import shlex
import subprocess
import sys
from typing import Any, Iterable, Sequence

# Callers decide on WINDOWS (tests switch it); pid_alive() and detached() call the OS, so they ask sys.platform.
WINDOWS = os.name == "nt"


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
    """Its own session on Linux and macOS; on Windows its own process group with no console, so closing the pane or
    stopping herdr doesn't take it down."""
    if sys.platform == "win32":
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | 0x00000008}  # DETACHED_PROCESS
    return {"start_new_session": True}


def command_line(argv: Sequence[str], shell: str = "sh") -> str:
    if shell == "cmd":
        return subprocess.list2cmdline(argv)
    if shell == "powershell":
        # `&` runs a quoted path as a command; single quotes take everything literally ('' is a quote)
        return "& " + " ".join("'{}'".format(a.replace("'", "''")) for a in argv)
    return " ".join(shlex.quote(a) for a in argv)


def pane_shell(names: Iterable[str]) -> str:
    """"powershell", "cmd" or "sh" for a pane whose foreground processes have these names (basenames, no .exe). With
    nothing to go on: PowerShell on Windows, herdr's default shell there, else sh."""
    names = {n.lower() for n in names}
    if names & {"powershell", "pwsh"}:
        return "powershell"
    if "cmd" in names:
        return "cmd"
    if names:
        return "sh"
    return "powershell" if WINDOWS else "sh"
