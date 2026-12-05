#!/bin/sh
# groove-herdr popup: list the groovespaces, then wait for a key so the popup stays open.
here=$(cd "$(dirname "$0")" && pwd)
python3 "$here/groovespaces.py"
printf '\n(press enter to close) '
read -r _
