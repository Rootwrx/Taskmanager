"""systemd services and XDG autostart entries. No Qt here."""
import json
import os
import subprocess
from pathlib import Path


def scope(user):
    return ["--user"] if user else []


def merge_services(units, files):
    """Combine the JSON of `list-units` and `list-unit-files` into one list."""
    found = {}
    for f in files:
        name = os.path.basename(f["unit_file"])
        if not name.endswith("@.service"):      # templates cannot be started
            found[name] = {"name": name, "active": "inactive", "sub": "dead",
                           "startup": f["state"], "description": ""}
    for u in units:
        if u["load"] == "not-found":
            continue
        entry = found.setdefault(u["unit"], {"name": u["unit"], "startup": "-"})
        entry.update(active=u["active"], sub=u["sub"], description=u["description"])
    return sorted(found.values(), key=lambda s: s["name"].lower())


def list_services(user=False):
    def query(command):
        out = subprocess.run(
            ["systemctl", *scope(user), command, "--type=service", "--output=json",
             "--no-pager", *(["--all"] if command == "list-units" else [])],
            capture_output=True, text=True, timeout=10, check=True).stdout
        return json.loads(out)

    return merge_services(query("list-units"), query("list-unit-files"))


def autostart_dirs():
    """User directory first: its files override system files of the same name."""
    home = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    system = os.environ.get("XDG_CONFIG_DIRS") or "/etc/xdg"
    return [Path(d) / "autostart" for d in [home, *system.split(":")] if d]


def read_entry(path):
    values, inside = {}, False
    for line in Path(path).read_text(errors="replace").splitlines():
        line = line.strip()
        if line.startswith("["):
            inside = line == "[Desktop Entry]"
        elif inside and "=" in line and not line.startswith("#"):
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
    return values


def list_autostart():
    seen = {}
    for folder in autostart_dirs():
        for path in sorted(folder.glob("*.desktop")):
            if path.name in seen:
                continue
            try:
                e = read_entry(path)
            except OSError:
                continue
            seen[path.name] = {
                "file": path.name, "path": path, "name": e.get("Name", path.stem),
                "command": e.get("Exec", ""), "icon": e.get("Icon", ""),
                "enabled": e.get("Hidden", "false").lower() != "true"}
    return sorted(seen.values(), key=lambda a: a["name"].lower())


def set_autostart(entry, enabled):
    """Write Hidden= into the user's copy. System files are never changed."""
    target = autostart_dirs()[0] / entry["file"]
    lines = Path(entry["path"]).read_text(errors="replace").splitlines()
    out, inside = [], False
    for line in lines:
        if line.strip().startswith("["):
            inside = line.strip() == "[Desktop Entry]"
            out.append(line)
            if inside:
                out.append("Hidden=" + ("false" if enabled else "true"))
        elif not (inside and line.split("=")[0].strip() == "Hidden"):
            out.append(line)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(out) + "\n")
