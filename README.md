# Taskmanager

A Qt task manager for Linux that combines htop's process data with the feel of the Windows Task Manager. It follows your KDE Plasma theme.

## Features

- Process list with search, sorting, tree view and heat-map highlighting
- Right-click menu: end task or tree, suspend, resume, signals, priority, CPU affinity
- Live CPU, memory, disk and network graphs, per-core meters and temperatures
- systemd services: start, stop, restart, enable, disable and view logs
- Startup apps (XDG autostart)
- Run new task, CSV export and remembered window layout

## Install on Arch Linux

```bash
sudo pacman -S --needed pyside6 python-psutil polkit
python taskman.py
```

On other distributions, install PySide6 and psutil.

To add it to your app launcher:

```bash
sh install.sh
```

Run it again if you move the folder.

## Shortcuts

| Key | Action |
| --- | --- |
| Del | End task |
| Shift+Del | Force kill |
| Enter | Properties |
| Ctrl+F | Search |
| Ctrl+N | Run new task |
| Ctrl+E | Export to CSV |

## Files

| File | Contents |
| --- | --- |
| `taskman.py` | Main window, Processes and Performance tabs |
| `pages.py` | Services and Startup apps tabs |
| `sysmon.py` | Process data and actions |
| `services.py` | systemd and autostart logic |
| `taskman.svg` | App icon |
| `install.sh` | Adds the app to the launcher |
