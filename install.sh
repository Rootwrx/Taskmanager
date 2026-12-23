#!/bin/sh
# Adds Taskmanager to the app launcher for the current user.
set -eu
dir=$(cd "$(dirname "$0")" && pwd)
data=${XDG_DATA_HOME:-$HOME/.local/share}

install -Dm644 "$dir/taskman.svg" "$data/icons/hicolor/scalable/apps/taskman.svg"
mkdir -p "$data/applications"
cat > "$data/applications/taskman.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Task Manager
Comment=View and manage processes, services and startup apps
Exec=python "$dir/taskman.py"
Icon=$dir/taskman.svg
Terminal=false
Categories=System;Monitor;
Keywords=htop;process;kill;cpu;memory;
StartupWMClass=taskman
EOF

# refresh the KDE menu cache right away
if command -v kbuildsycoca6 >/dev/null 2>&1; then
    kbuildsycoca6 >/dev/null 2>&1 || true
fi
echo "Installed. Search for 'Task Manager' in your app launcher."
