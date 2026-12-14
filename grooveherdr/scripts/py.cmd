@echo off
rem grooveherdr: run a Python script with the first real Python 3.9 or later: python3, then python, then py -3.
rem   cmd.exe /d /c scripts\py.cmd SCRIPT [ARGS...]
rem The Windows twin of hooks/py, for herdr's plugin commands, which run without a shell (no sh on Windows). Every
rem candidate must run and report its version, so the Microsoft Store placeholder for python3 is skipped (#66).
rem GROOVE_PYTHON, when set, is tried first. Python runs in UTF-8 mode unless PYTHONUTF8 is already set.
setlocal
if not defined PYTHONUTF8 set "PYTHONUTF8=1"
set "CHECK=import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)"
if defined GROOVE_PYTHON (
  %GROOVE_PYTHON% -c "%CHECK%" >nul 2>&1 && set "PY=%GROOVE_PYTHON%" && goto run
)
python3 -c "%CHECK%" >nul 2>&1 && set "PY=python3" && goto run
python -c "%CHECK%" >nul 2>&1 && set "PY=python" && goto run
py -3 -c "%CHECK%" >nul 2>&1 && set "PY=py -3" && goto run
echo grooveherdr: no Python 3.9 or later found (tried python3, python and py -3); install it from python.org or set GROOVE_PYTHON 1>&2
exit /b 1
:run
%PY% %*
exit /b %ERRORLEVEL%
