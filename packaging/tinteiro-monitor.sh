#!/bin/sh
# Launcher for Debian/Ubuntu. Uses the distribution's PySide6 when present
# (Debian 13, Ubuntu 26.04 and later). Where it is not packaged (Ubuntu 24.04),
# installs PySide6-Essentials from PyPI once, into the user's own environment.
set -e
if python3 -c 'import PySide6.QtWidgets' 2>/dev/null; then
    exec python3 -m tinteiro_monitor "$@"
fi
VENV="${XDG_DATA_HOME:-$HOME/.local/share}/tinteiro-monitor/qt"
if ! "$VENV/bin/python" -c 'import PySide6.QtWidgets' 2>/dev/null; then
    msg="First start: installing PySide6 into $VENV (about 100 MB)..."
    echo "$msg" >&2
    command -v notify-send >/dev/null && notify-send "Tinteiro Monitor" "$msg" || true
    python3 -m venv --system-site-packages "$VENV"
    "$VENV/bin/python" -m pip install --quiet --upgrade pip
    "$VENV/bin/python" -m pip install --quiet "PySide6-Essentials>=6.4"
fi
exec "$VENV/bin/python" -m tinteiro_monitor "$@"
