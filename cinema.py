"""Movie night: one phrase sets the bedroom up for a film on the projector, and one puts it back.

Asked for 2026-12-04, the day the projector went up: "build movie night, we can try syncing to picture for now but
it might look weird cause the 2 monitors are right below it".

On:
  - the ceiling lights and the lamp go off. Home Assistant's own "switched off by hand" hold then keeps presence
    from switching them back on until the room has been empty three minutes.
  - the strips behind the monitors follow the bottom edge of the projector's picture (screen_sync.fit "picture"),
    or sit at a dim amber ("dim"), or go off ("off"). A film whose service protects its picture (Netflix and the
    like) reaches screen capture as black, and with the capture running every screen flickered black and red
    (2026-12-04), so for those the capture is stopped while it plays (wall._capture) and the strips sit at amber.
  - both monitors go black, so nothing glows under the picture (scripts/blackout.py: a click or Esc on one brings
    them back; the PC is untouched and whatever is running carries on).
  - the film starts on the wall, if one was named (wall.play: a file, a link, or a service by name).
  - sound stays where the PC's sound already goes, unless the projector's own speakers are asked for.
Off puts back what it changed: the film stops, the monitors return, the strips follow the monitors again (and
screen sync is on or off as it was), the room lights come back on if they were on, the sound goes back.

What it was like before is kept in data/movie-night.json, so "off" works after a restart of Jarvis too.
"""
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PATH = ROOT / "data" / "movie-night.json"
BLACKOUT = ROOT / "scripts" / "blackout.py"
ROOM_LIGHTS = ("light.ceiling_light", "light.bedroom_lamp")
DESK = "light.desk_lights"
AMBER = {"rgb_color": [255, 110, 30], "brightness_pct": 6}
PROJECTOR_SOUND = "Dangbei"
LIGHTS = {"sync": "sync", "follow": "sync", "picture": "sync", "": "sync", "dim": "dim", "low": "dim", "off": "off", "dark": "off",
          "leave": "leave", "same": "leave"}


def _read():
    try:
        saved = json.loads(PATH.read_text(encoding="utf-8"))
        return saved if isinstance(saved, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(data):
    PATH.parent.mkdir(parents=True, exist_ok=True)
    PATH.write_text(json.dumps(data), encoding="utf-8")


def is_on():
    return bool(_read().get("on"))


# ---------- the pieces, each answering in words ----------

def _home(method, path, body=None):
    import home_assistant
    return home_assistant._api(method, path, body)


def _light(entity):
    """{"on", "brightness", "rgb"} for a light, or None when Home Assistant doesn't answer."""
    try:
        found = _home("GET", f"/api/states/{entity}")
    except Exception:
        return None
    attributes = found.get("attributes") or {}
    return {"on": found.get("state") == "on", "brightness": attributes.get("brightness"), "rgb": attributes.get("rgb_color")}


def _night():
    """Night mode is on: the room is meant to stay dark, whatever it was like before the film."""
    try:
        import night_mode
        return bool(night_mode.is_on())
    except Exception:
        return False


def _room_lights(on, only=ROOM_LIGHTS):
    if not only:
        return ""
    try:
        _home("POST", f"/api/services/light/turn_{'on' if on else 'off'}", {"entity_id": list(only)})
    except Exception as error:
        return f"NOT CONFIRMED: the room lights did not answer ({error})."
    deadline = time.time() + 6
    while time.time() < deadline:
        seen = [_light(entity) for entity in only]
        if all(s and s["on"] == on for s in seen):
            return f"Confirmed: the room lights are {'on' if on else 'off'}."
        time.sleep(.5)
    return f"NOT CONFIRMED: the room lights were asked to go {'on' if on else 'off'} and haven't."


def _sync_running():
    import screen_sync
    try:
        return screen_sync._rpc({"command": "serverinfo"}) is not None and any(
            (screen_sync._controller(host) or (False,))[0] for host in screen_sync.controllers().values())
    except Exception:
        return False


def _strips(mode):
    """sync: follow the projector's picture. dim: a low amber. off. leave: as they are."""
    import screen_sync
    if mode == "leave":
        return ""
    try:
        if mode == "sync":
            fitted = screen_sync.fit("picture")
            return f"{fitted} {screen_sync.control('on')}"
        if _sync_running():
            screen_sync.control("off")
        if mode == "dim":
            _home("POST", "/api/services/light/turn_on", {"entity_id": DESK, **AMBER})
            return "The strips behind the monitors are a dim amber."
        _home("POST", "/api/services/light/turn_off", {"entity_id": DESK})
        return "The strips behind the monitors are off."
    except Exception as error:
        return f"NOT CONFIRMED: the strips behind the monitors could not be set ({error})."


def _blackout_processes():
    import psutil
    found = []
    for process in psutil.process_iter(["cmdline"]):
        try:
            if BLACKOUT.name in " ".join(process.info["cmdline"] or []):
                found.append(process)
        except (psutil.Error, OSError):
            continue
    return found


def _monitors(dark):
    for process in _blackout_processes():
        try:
            process.kill()
        except Exception:
            pass
    if not dark:
        return "The monitors are back."
    python = Path(sys.executable).with_name("pythonw.exe")
    subprocess.Popen([str(python if python.exists() else sys.executable), str(BLACKOUT)], cwd=str(ROOT),
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return "Both monitors are black (a click or Esc on one brings them back)."


def _default_sound():
    import bluetooth_audio
    from pycaw.pycaw import AudioUtilities
    bluetooth_audio._com()
    return AudioUtilities.GetSpeakers().FriendlyName or ""


def _sound(name):
    import bluetooth_audio
    try:
        return bluetooth_audio.set_default(name)
    except Exception:
        return False


# ---------- on and off ----------

def start(play="", lights="sync", sound=""):
    import wall
    mode = LIGHTS.get(str(lights or "").strip().lower())
    if mode is None:
        raise ValueError("lights takes sync (follow the picture), dim, off or leave.")
    if not wall.projector_lit():
        raise ValueError("The projector is off or in standby, so there is nothing to watch a film on. "
                         "Switch it on with its remote, then ask again.")
    saved = _read()
    if not saved.get("on"):      # asked for twice: what it was like before the first time is what gets put back
        saved = {"on": True, "at": time.time(), "room": {e: (_light(e) or {}).get("on") for e in ROOM_LIGHTS},
                 "desk": _light(DESK), "sync": _sync_running(), "sound": ""}
        try:
            saved["sound"] = _default_sound()
        except Exception:
            pass
    protected = False
    if mode == "sync" and str(play or "").strip():
        try:      # a service's own page: its picture can't be followed (it reaches screen capture as black, and the
            protected = wall.film_for(play)["kind"] == "web"      # capture makes the screens flicker), so a dim glow
        except ValueError:
            pass
        mode = "dim" if protected else mode
    saved["strips"] = mode
    _write(saved)
    said = [_room_lights(False), _strips(mode), _monitors(True)]
    if protected:
        said.insert(2, "(They can't follow this one: the service protects its picture.)")
    if str(sound or "").strip().lower() in ("projector", "dangbei", "projector speakers"):
        said.append("Sound is on the projector's speakers." if _sound(PROJECTOR_SOUND)
                    else "NOT CONFIRMED: the projector's speakers could not be made the PC's sound output.")
    if str(play or "").strip():
        try:
            said.append(wall.control("play", play))
        except Exception as error:
            said.append(f"NOT DONE: the film was not started ({error})")
    else:
        said.append("Nothing was named to play: say what to put on, or start it yourself on the projector.")
    return "Movie night is on. " + " ".join(part for part in said if part)


def stop():
    import screen_sync
    import wall
    saved = _read()
    if not saved.get("on"):
        return "Movie night wasn't on, so nothing changed."
    said = []
    try:
        if wall.state()["film"]:
            wall.control("stop")
            said.append("The film is stopped.")
    except Exception as error:
        said.append(f"NOT CONFIRMED: the film could not be stopped ({error}).")
    said.append(_monitors(False))
    try:
        fitted = screen_sync.fit("monitors")
        if saved.get("sync") and not _sync_running():
            screen_sync.control("on")
        elif not saved.get("sync") and _sync_running():
            screen_sync.control("off")
        desk = saved.get("desk") or {}
        if saved.get("strips") in ("dim", "off") and not saved.get("sync"):
            if desk.get("on"):
                body = {"entity_id": DESK}
                if desk.get("brightness"):
                    body["brightness"] = desk["brightness"]
                if desk.get("rgb"):
                    body["rgb_color"] = desk["rgb"]
                _home("POST", "/api/services/light/turn_on", body)
            else:
                _home("POST", "/api/services/light/turn_off", {"entity_id": DESK})
        said.append(fitted + (" Screen sync is on, as before." if saved.get("sync") else ""))
    except Exception as error:
        said.append(f"NOT CONFIRMED: the strips behind the monitors could not be put back ({error}).")
    were_on = [entity for entity, on in (saved.get("room") or {}).items() if on]
    if were_on and _night():      # a film that ends at bedtime (the projector switched off from bed) must not light the room
        said.append("The room lights stay off: night mode is on.")
    else:
        said.append(_room_lights(True, were_on) if were_on else "The room lights were off before, so they stay off.")
    try:
        if saved.get("sound") and PROJECTOR_SOUND.lower() in _default_sound().lower() and PROJECTOR_SOUND.lower() not in saved["sound"].lower():
            _sound(saved["sound"])
            said.append("Sound is back where it was.")
    except Exception:
        pass
    _write({"on": False, "ended": time.time()})
    return "Movie night is over. " + " ".join(part for part in said if part)


def status():
    import wall
    saved = _read()
    if not saved.get("on"):
        return "Movie night is off."
    return f"Movie night is on, since {time.strftime('%I:%M %p', time.localtime(saved['at'])).lstrip('0')}. " + wall.describe()


def control(action, play="", lights="sync", sound=""):
    action = str(action or "").strip().lower()
    if action in ("on", "start"):
        return start(play, lights, sound)
    if action in ("off", "stop", "end"):
        return stop()
    if action == "status":
        return status()
    raise ValueError("Movie night takes on, off or status.")
