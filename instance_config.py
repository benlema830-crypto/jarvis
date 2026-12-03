"""Stable identity and HUD defaults for each installed Jarvis copy."""
import hashlib
import json
import os
import re
from pathlib import Path
from dotenv import dotenv_values

HERE = Path(__file__).resolve().parent
_profile_path = HERE / "voice-profile.json"
PROFILE = json.loads(_profile_path.read_text(encoding="utf-8")) if _profile_path.exists() else {}


def mutex_name(folder):
    canonical = os.path.normcase(os.path.realpath(folder))
    suffix = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]
    return "JarvisAssistant_" + suffix


MUTEX_NAME = mutex_name(HERE)
# Launchers also read the install's ports, without exporting credentials to their children.
_ports = {name: value for name, value in dotenv_values(HERE / ".env", encoding="utf-8-sig").items()
          if name in ("JARVIS_HUD_PORT", "JARVIS_BRAIN_PORT", "JARVIS_PHONE_PORT")}
HUD_PORT = int(os.getenv("JARVIS_HUD_PORT") or _ports.get("JARVIS_HUD_PORT") or PROFILE.get("hud_port", 7777))
BRAIN_PORT = int(os.getenv("JARVIS_BRAIN_PORT") or _ports.get("JARVIS_BRAIN_PORT") or 7781)
PHONE_PORT = int(os.getenv("JARVIS_PHONE_PORT") or _ports.get("JARVIS_PHONE_PORT") or 7782)

SCRIPTS = ("jarvis.py", "brain.py", "spotify_mcp.py")


def set_env(key, value):
    """Save one setting in this install's .env, replacing its line (commented out or not) or adding one."""
    path, lines = HERE / ".env", []
    if path.exists():
        lines = path.read_text(encoding="utf-8").splitlines()
    for number, line in enumerate(lines):
        if re.match(rf"\s*#?\s*{re.escape(key)}\s*=", line):
            lines[number] = f"{key}={value}"
            break
    else:
        lines.append(f"{key}={value}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def process_script(cmdline, cwd=None, root=HERE):
    """Identify the script Python is executing, resolving relative paths in that process."""
    if not cmdline or Path(cmdline[0]).name.casefold() not in {"python.exe", "pythonw.exe", "python", "python3"}:
        return None
    args = iter(cmdline[1:])
    for arg in args:
        if arg in {"-W", "-X", "--check-hash-based-pycs"}:
            next(args, None)
            continue
        if arg == "--":
            arg = next(args, "")
        elif arg.startswith(("-c", "-m")) or arg == "-":
            return None
        elif arg.startswith("-"):
            continue
        path = Path(arg)
        if path.name.casefold() not in SCRIPTS or (not path.is_absolute() and not cwd):
            return None
        try:
            resolved = path if path.is_absolute() else Path(cwd) / path
            return path.name.casefold() if resolved.resolve().parent == root.resolve() else None
        except (OSError, ValueError):
            return None
    return None
