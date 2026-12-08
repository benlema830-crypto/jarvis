"""Screen sync: the LED strips behind both monitors follow the colours on the screens.

HyperHDR (installed on this PC) captures both screens and streams each half to its monitor's WLED controller.
Switching it is done through HyperHDR's local API; the result is read back from the WLED controllers themselves,
which report whether they are receiving the live stream. The controller addresses come from HyperHDR's own
settings, so they stay right if the strips are re-pointed there.
"""
import json
import os
import sqlite3
import subprocess
import time
from pathlib import Path

import requests

EXE = Path(r"C:\Program Files\HyperHDR\bin\hyperhdr.exe")
DB = Path(os.getenv("LOCALAPPDATA", "")) / "HyperHDR" / "db" / "hyperhdr.db"
API = "http://127.0.0.1:8090/json-rpc"
START_TIMEOUT = 20    # seconds for a freshly started HyperHDR to answer
CONFIRM_SECONDS = 8   # the controllers switch to or from the live stream within a few seconds
POLL = 0.5


class SyncError(RuntimeError):
    pass


def _session():
    s = requests.Session()
    s.trust_env = False  # both HyperHDR and the controllers are local; never through a proxy
    return s


def _rpc(body):
    with _session() as s:
        try:
            r = s.post(API, json=body, timeout=(2, 8))
        except requests.RequestException:
            return None
    try:
        return r.json()
    except ValueError:
        return None


def controllers():
    """{instance name: controller address} from HyperHDR's settings (read-only)."""
    import json
    if not DB.exists():
        raise SyncError("HyperHDR isn't set up on this PC, so there is no screen sync.")
    db = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    try:
        names = dict(db.execute("select instance, friendly_name from instances where enabled=1"))
        out = {}
        for inst, config in db.execute("select hyperhdr_instance, config from settings where type='device'"):
            device = json.loads(config)
            if inst in names and device.get("type") == "wled" and device.get("host"):
                out[names[inst]] = device["host"]
        return out
    finally:
        db.close()


def _controller(host):
    """(receiving the live stream, light switched on), or None when the controller doesn't answer."""
    with _session() as s:
        try:
            info = s.get(f"http://{host}/json/info", timeout=(2, 4)).json()
            state = s.get(f"http://{host}/json/state", timeout=(2, 4)).json()
        except (requests.RequestException, ValueError):
            return None
    return bool(info.get("live")), bool(state.get("on"))


def _start():
    if not EXE.exists():
        raise SyncError("HyperHDR isn't installed, so screen sync can't start.")
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
    subprocess.Popen([str(EXE)], cwd=str(EXE.parent), creationflags=flags, close_fds=True)
    deadline = time.monotonic() + START_TIMEOUT
    while time.monotonic() < deadline:
        if _rpc({"command": "serverinfo"}):
            return
        time.sleep(POLL)
    raise SyncError(f"HyperHDR was started but didn't answer within {START_TIMEOUT} seconds.")


def _wake_outputs():
    """After the PC has slept, HyperHDR can come back with each screen's capture and LED output switched off while
    still calling itself on, and switching it on again changes nothing (seen 2026-12-03). Switch both back on,
    screen by screen. One connection for all of it: 'switchTo' only holds for the connection it was sent on."""
    info = (_rpc({"command": "serverinfo"}) or {}).get("info") or {}
    with _session() as s:
        try:
            for instance in info.get("instance") or []:
                s.post(API, json={"command": "instance", "subcommand": "switchTo", "instance": instance["instance"]},
                       timeout=(2, 8))
                for component in ("LEDDEVICE", "SYSTEMGRABBER"):
                    s.post(API, json={"command": "componentstate",
                                      "componentstate": {"component": component, "state": True}}, timeout=(2, 8))
        except requests.RequestException:
            pass


def _confirm(hosts, on):
    """Wait for the controllers to say they are (or are no longer) on the live stream. Returns those that aren't."""
    deadline = time.monotonic() + CONFIRM_SECONDS
    while True:
        seen = {name: _controller(host) for name, host in hosts.items()}
        wrong = [name for name, s in seen.items() if s is None or s[0] != on]
        if not wrong or time.monotonic() >= deadline:
            return wrong
        time.sleep(POLL)


def running():
    """A strip is following the screen right now: HyperHDR answers and a controller says it is on the live stream."""
    try:
        return _rpc({"command": "serverinfo"}) is not None and any(
            (_controller(host) or (False,))[0] for host in controllers().values())
    except Exception:
        return False


def status():
    hosts = controllers()
    if _rpc({"command": "serverinfo"}) is None:
        return "Status: screen sync is off (HyperHDR isn't running)."
    parts = []
    for name, host in hosts.items():
        seen = _controller(host)
        if seen is None:
            parts.append(f"{name} isn't answering")
        else:
            parts.append(f"{name} {'is following the screen' if seen[0] else 'is not following the screen'}"
                         + ("" if seen[1] else " (its lights are switched off)"))
    return "Status: " + "; ".join(parts) + "."


def control(action):
    action = action.strip().lower()
    if action == "status":
        return status()
    if action not in ("on", "off"):
        raise SyncError("Screen sync takes on, off or status.")
    on = action == "on"
    hosts = controllers()
    running = _rpc({"command": "serverinfo"}) is not None
    if not on and not running:
        return "Screen sync was already off (HyperHDR isn't running), so nothing changed."
    if on and not running:
        _start()
    reply = _rpc({"command": "componentstate", "componentstate": {"component": "ALL", "state": on}})
    if not reply or not reply.get("success"):
        raise SyncError(f"HyperHDR refused to switch screen sync {action}.")
    switched_on = []
    if on:  # following the screen means nothing if the strip itself is off
        for name, host in hosts.items():
            seen = _controller(host)
            if seen and not seen[1]:
                with _session() as s:
                    try:
                        s.post(f"http://{host}/json/state", json={"on": True}, timeout=(2, 4))
                        switched_on.append(name)
                    except requests.RequestException:
                        pass
    wrong = _confirm(hosts, on)
    if on and wrong:
        _wake_outputs()
        wrong = _confirm(hosts, on)
    right = [name for name in hosts if name not in wrong]
    parts = []
    if right:
        parts.append(f"Confirmed: {', '.join(right)} {'now follow' if on else 'stopped following'} the screen.")
    if switched_on:
        parts.append(f"I also switched on {', '.join(switched_on)}, which {'were' if len(switched_on) > 1 else 'was'} off.")
    if wrong:
        parts.append(f"NOT CONFIRMED after {CONFIRM_SECONDS} seconds: {', '.join(wrong)} "
                     f"{'did not start' if on else 'did not stop'} following the screen. Do not say it worked.")
    return " ".join(parts)


# ---------- where the strips look ----------
#
# HyperHDR captures every screen into one picture, side by side from the left, each shrunk by its own whole number
# and top-aligned (measured 2026-11-12 and again 2026-12-04 by flooding each screen with a colour and reading the
# strips back). With the two monitors that picture is the OLED (320 x 180) then the ASUS (512 x 288). With the
# projector on, it joins at the right (480 x 270), so every strip's patch of the picture moves: left as it was, the
# OLED's strip followed part of the ASUS and the ASUS's strip followed the projector. fit() rewrites the patches
# to suit whichever screens are there, and for a film ("picture") points both strips at the projector instead.

PARTS = {"oled": (320, 180), "asus": (512, 288), "projector": (480, 270)}     # each screen's size in that picture
STRIPS = {0: "asus", 1: "oled"}      # HyperHDR instance -> the monitor its strip is behind
SIDE = {"asus": 0, "oled": 1}        # the ASUS is the left monitor on the desk, the OLED the right one
BASE = Path(__file__).resolve().parent / "data" / "screen-sync-leds.json"   # the patches over the two monitors alone
BAND = (0.7, 1.0)                    # a film lights the strips from this much of the picture: its bottom edge
REACH = 0.07                         # how far to each side of its own spot a light looks, as a share of the picture


def _rects(projector):
    """{screen: (left, top, right, bottom)} as shares of the captured picture."""
    order = ["oled", "asus"] + (["projector"] if projector else [])
    wide, tall, out, x = sum(PARTS[n][0] for n in order), max(PARTS[n][1] for n in order), {}, 0
    for name in order:
        w, h = PARTS[name]
        out[name] = (x / wide, 0.0, (x + w) / wide, h / tall)
        x += w
    return out


def layouts(base, projector, aim="monitors"):
    """Each strip's patches, {instance: [led, ...]}, from the two-monitor ones in `base`. aim "monitors": every
    light follows its own monitor's edge. aim "picture": the two monitors sit under the projector's picture, so
    together they carry on its bottom edge, the left monitor the left half and the right monitor the right."""
    if aim == "picture" and not projector:
        raise SyncError("The strips can only follow the projector's picture while the projector is on.")
    was, now, out = _rects(False), _rects(projector), {}
    for instance, leds in base.items():
        name = STRIPS[int(instance)]
        a, b = was[name], now[name]
        made = []
        for led in leds:
            u0, u1 = ((led[k] - a[0]) / (a[2] - a[0]) for k in ("hmin", "hmax"))     # within its own monitor, 0 to 1
            v0, v1 = ((led[k] - a[1]) / (a[3] - a[1]) for k in ("vmin", "vmax"))
            if aim == "picture":
                p, mid = now["projector"], (SIDE[name] + (u0 + u1) / 2) / 2
                u0, u1, v0, v1, b = max(0.0, mid - REACH), min(1.0, mid + REACH), BAND[0], BAND[1], p
            made.append({**led, "hmin": round(b[0] + u0 * (b[2] - b[0]), 4), "hmax": round(b[0] + u1 * (b[2] - b[0]), 4),
                         "vmin": round(b[1] + v0 * (b[3] - b[1]), 4), "vmax": round(b[1] + v1 * (b[3] - b[1]), 4)})
        out[int(instance)] = made
    return out


def _saved():
    import json
    db = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    try:
        return {inst: json.loads(config) for inst, config in
                db.execute("select hyperhdr_instance, config from settings where type='leds'") if inst in STRIPS}
    finally:
        db.close()


def _base():
    """The two-monitor patches. Kept the first time from HyperHDR's own settings, which held exactly that."""
    import json
    if BASE.is_file():
        return {int(k): v for k, v in json.loads(BASE.read_text(encoding="utf-8")).items()}
    base = _saved()
    if set(base) != set(STRIPS):
        raise SyncError("HyperHDR doesn't have both monitor strips set up, so their layout can't be changed.")
    BASE.parent.mkdir(parents=True, exist_ok=True)
    BASE.write_text(json.dumps(base), encoding="utf-8")
    return base


def _stop():
    import process_tree
    process_tree.kill_named(EXE.name)
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline and _rpc({"command": "serverinfo"}) is not None:
        time.sleep(POLL)
    time.sleep(1)      # its settings file is let go a moment after it stops answering


HELD = BASE.with_name("screen-sync-held.json")      # there while the capture is stopped for a protected film


def hold_capture():
    """Stop HyperHDR while a film from a service that protects its picture (Netflix and the like) plays. Its screen
    capture sees such a film as black anyway, and the two running together made every screen flicker black and red
    with the graphics driver logging an error each time (2026-12-04, the first film on the projector). True when it
    was running, which release_capture() then puts back."""
    running = _rpc({"command": "serverinfo"}) is not None
    if running:
        HELD.parent.mkdir(parents=True, exist_ok=True)
        HELD.write_text(json.dumps({"at": time.time()}), encoding="utf-8")
        _stop()
    return running or HELD.exists()


def release_capture():
    """Start HyperHDR again if hold_capture() stopped it. True when it did."""
    if not HELD.exists():
        return False
    HELD.unlink()
    if _rpc({"command": "serverinfo"}) is None:
        _start()
        _wake_outputs()
    return True


def fit(aim="monitors", projector=None):
    """Point the strips where they should look now. Changing it means HyperHDR is stopped, its settings rewritten
    and, if it was running, started again (about ten seconds, the strips pause). Words for what happened."""
    import json
    if projector is None:
        import wall
        projector = wall.projector_on()
    wanted = layouts(_base(), projector, aim)
    words = "the projector's picture" if aim == "picture" else "the monitors" + (" (projector on)" if projector else "")
    if _saved() == wanted:
        return f"The strips already follow {words}."
    running = _rpc({"command": "serverinfo"}) is not None
    if running:
        _stop()
    db = sqlite3.connect(str(DB), timeout=10)
    try:
        with db:
            for instance, leds in wanted.items():
                db.execute("update settings set config=? where type='leds' and hyperhdr_instance=?", (json.dumps(leds), instance))
    finally:
        db.close()
    if running:
        _start()
        _wake_outputs()
    return f"The strips now follow {words}."
