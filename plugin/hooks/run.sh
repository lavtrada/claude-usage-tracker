#!/bin/sh
# Launcher for report.py on macOS, Linux and Windows (Git Bash).
# Tries python3, python, py -3. If no Python is found it exits 0 so Claude Code is never blocked.
DIR=${0%[/\\]*}
[ "$DIR" = "$0" ] && DIR=.
for PY in python3 python "py -3"; do
  if $PY -c "import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)" >/dev/null 2>&1; then
    exec $PY "$DIR/report.py" "$@"
  fi
done
case "$1" in --sync|--status) echo "usage-tracker: Python 3.8+ not found. Install it from https://www.python.org/downloads/" ;; esac
exit 0
