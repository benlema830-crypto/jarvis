"""The lights around the desk, and the screens themselves: off for sleeping, back on afterwards.

Three things glow in the bedroom at night while the PC works: the keyboard, case and graphics card (OpenRGB, kept
moving by scripts/rgb_flow.py), the LED strips behind the monitors (WLED through Home Assistant, "monitor
lights"), and the two screens. On 2026-11-12 "turn my computer lights off and my monitors off, an agent is running
but I'm trying to sleep" got the ceiling lights dimmed instead, and then the PC put to sleep, which stopped the
agent. This switches each of the three, and nothing else on the PC stops.

Each part reports what was observed: the backlights are read back through Home Assistant, the PC lights from
OpenRGB's own record of what each device shows. Windows gives no reading for screens that are powered down, so
that part says "sent". Since 2026-12-10 "off" also keeps them dark for the night (see "keeping them dark").
"""
import ctypes
import importlib.util
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil

HERE = Path(__file__).resolve().parent
FLOW = HERE / "scripts" / "rgb_flow.py"
BACKLIGHTS = "monitor lights"     # the Home Assistant group of both monitor strips (data/home-device-defaults.json)
PARTS = ("backlights", "rgb", "screens")
WORDS = {"all": PARTS, "everything": PARTS, "": PARTS,
         "rgb": ("rgb",), "pc": ("rgb",), "pc lights": ("rgb",), "computer lights": ("rgb",), "keyboard": ("rgb",),
         "case": ("rgb",), "lights": ("backlights", "rgb"), "backlights": ("backlights",),
         "monitor lights": ("backlights",), "backlight": ("backlights",), "led strips": ("backlights",),
         "screens": ("screens",), "monitors": ("screens",), "displays": ("screens",), "screen": ("screens",)}
HWND_BROADCAST, WM_SYSCOMMAND, SC_MONITORPOWER, MOUSEEVENTF_MOVE = 0xFFFF, 0x0112, 0xF170, 0x0001
SCREENS_OFF_AFTER = 4   # seconds, so the reply is on screen (or said) before they go dark


def _flow_module():
    spec = importlib.util.spec_from_file_location("rgb_flow", FLOW)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def flow_processes():
    """The running scripts/rgb_flow.py processes (it is started at login from the Startup folder)."""
    found = []
    for process in psutil.process_iter(["cmdline"]):
        try:
            if any("rgb_flow.py" in part for part in process.info["cmdline"] or []):
                found.append(process)
        except (psutil.Error, TypeError):
            pass
    return found


def parse_colours(d):
    """[(r, g, b), ...] the controller reports for its LEDs (OpenRGB protocol 0 controller description)."""
    o = 4 + 4  # data size, device type

    def u16():
        nonlocal o
        v = struct.unpack_from("<H", d, o)[0]
        o += 2
        return v

    def skip(n):
        nonlocal o
        o += n

    # Read each length first: "o += u16()" would add to the offset from before u16() moved it.
    for _ in range(5):                 # name, description, version, serial, location
        skip(u16())
    modes = u16()
    skip(4)                            # active mode
    for _ in range(modes):
        skip(u16())                    # name
        skip(4 * 9)
        skip(4 * u16())                # mode colours
    for _ in range(u16()):             # zones
        skip(u16())
        skip(4 * 4)
        skip(u16())                    # matrix
    for _ in range(u16()):             # LEDs: name, value
        skip(u16())
        skip(4)
    count = u16()
    return [tuple(d[o + 4 * i: o + 4 * i + 3]) for i in range(count)]


def _rgb_off():
    """Each device on a connection of its own (rgb_flow.each_device): until 2026-12-07 one connection asked them
    in turn, the board's headers never answered, and so nothing was switched off while the answer said "off was
    sent". What it says now is what each device reported after being painted black."""
    stopped = flow_processes()
    for process in stopped:
        try:
            process.terminate()
        except psutil.Error:
            pass
    psutil.wait_procs(stopped, timeout=3)
    flow = _flow_module()

    def off(rgb, index, leds):
        """True when the device still reports a colour afterwards; None when it has no lights."""
        if not leds:
            return None
        for _ in range(2):                       # twice: the keyboard can drop the first frame after a mode change
            rgb.direct(index)
            rgb.paint(index, leds, (0, 0, 0))
            time.sleep(.3)
        rgb.sock.sendall(flow.packet(index, flow.REQUEST_CONTROLLER_DATA))
        return any(any(colour) for colour in parse_colours(rgb._reply(flow.REQUEST_CONTROLLER_DATA)))
    try:
        seen, devices = flow.each_device(off)
    except (OSError, ConnectionError, struct.error):
        return "Keyboard and PC lights: NOT DONE, the OpenRGB service isn't answering."
    silent = devices - len(seen)
    dark = sum(1 for lit in seen.values() if lit is False)
    lit = sum(1 for lit in seen.values() if lit)
    if not silent and not lit:
        return f"Keyboard and PC lights: Confirmed off on all {dark} devices (the keyboard, the case and the graphics card)."
    parts = [f"Confirmed off on {dark} of {devices} devices"] if dark else []
    if lit:
        parts.append(f"NOT CONFIRMED on {lit}, which still report{'s' if lit == 1 else ''} a colour after being switched off")
    if silent:
        parts.append(f"NOT DONE on {silent}, which do{'es' if silent == 1 else ''}n't answer OpenRGB (the board's headers "
                     "have done this before; restarting the OpenRGB service is what brings them back), so those "
                     "lights are as they were")
    return "Keyboard and PC lights: " + "; ".join(parts) + "."


def _rgb_on():
    if flow_processes():
        return "Keyboard and PC lights were already on (the colour flow is running), so nothing changed."
    python = Path(sys.executable).with_name("pythonw.exe")
    subprocess.Popen([str(python if python.exists() else sys.executable), str(FLOW)], cwd=str(HERE),
                     creationflags=subprocess.CREATE_NO_WINDOW)
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline:
        if flow_processes():
            return "Keyboard and PC lights: Confirmed on, the colour flow is running again."
        time.sleep(.2)
    return "Keyboard and PC lights: NOT CONFIRMED, the colour flow didn't start."


def _backlights(on):
    import home_assistant
    try:
        return "Monitor backlights: " + home_assistant.control(BACKLIGHTS, "turn_on" if on else "turn_off")
    except Exception as error:
        return f"Monitor backlights: NOT DONE ({error})."


# Both bedtime modes (night mode, night work mode) give the strips behind the monitors a dim red candle flicker,
# asked for 2026-12-09: "red, 5% brightness, WLED Candle effect" instead of off or plain dim red, with screen sync
# kept stopped so it can't paint over it, and WLED's live override released so the effect shows.
STRIPS = ("light.monitor_1_oled", "light.monitor_2")
CANDLE = {"rgb_color": [255, 0, 0], "brightness_pct": 5, "effect": "Candle"}
CANDLE_BRIGHTNESS = range(11, 16)   # 5% of 255 is 12.75; Home Assistant and WLED round it to 13


def _candle_reads(entity):
    import home_assistant
    found = home_assistant._api("GET", f"/api/states/{entity}")
    a = found.get("attributes") or {}
    return (found.get("state") == "on" and a.get("effect") == "Candle"
            and list(a.get("rgb_color") or []) == CANDLE["rgb_color"] and a.get("brightness") in CANDLE_BRIGHTNESS)


def desk_candle(seconds=8):
    """Screen sync stopped, live override released, both strips red at 5% on the Candle effect, read back."""
    import home_assistant
    import screen_sync
    lines = []
    if screen_sync.running():
        try:
            lines.append(screen_sync.control("off"))
        except Exception as error:
            lines.append(f"Screen sync: NOT stopped ({error}).")
    for entity in STRIPS:
        select = "select." + entity.split(".", 1)[1] + "_live_override"
        try:
            home_assistant._api("POST", "/api/services/select/select_option", {"entity_id": select, "option": "0"})
        except Exception:
            pass        # read back below: a strip still on the screen's colours won't read Candle
    try:
        home_assistant._api("POST", "/api/services/light/turn_on", {"entity_id": list(STRIPS), **CANDLE})
    except Exception as error:
        return " ".join([*lines, f"Monitor backlights: NOT DONE, the red candle was refused ({error})."])
    deadline = time.monotonic() + seconds
    while True:
        wrong = [e for e in STRIPS if not _safe(_candle_reads, e)]
        if not wrong or time.monotonic() >= deadline:
            break
        time.sleep(.5)
    lines.append("Monitor backlights: Confirmed red at 5% on the Candle effect." if not wrong else
                 f"Monitor backlights: NOT CONFIRMED, {', '.join(wrong)} did not read red 5% Candle.")
    return " ".join(line for line in lines if line)


def keep_candle():
    """While a bedtime mode is on: if screen sync came back (a wake, a HyperHDR restart), stop it and light the
    candle again. "" when nothing needed doing."""
    import screen_sync
    return desk_candle() if screen_sync.running() else ""


def _safe(look, *args):
    try:
        return look(*args)
    except Exception:
        return False


def _screens_power(state):
    ctypes.windll.user32.PostMessageW(HWND_BROADCAST, WM_SYSCOMMAND, SC_MONITORPOWER, state)


def _screens(on):
    if on:
        end_keep_dark("the screens were asked back on")
        _screens_power(-1)
        ctypes.windll.user32.mouse_event(MOUSEEVENTF_MOVE, 0, 1, 0, 0)   # some monitors only wake on input
        ctypes.windll.user32.mouse_event(MOUSEEVENTF_MOVE, 0, -1, 0, 0)
        return "Screens: wake sent."
    until = keep_dark(first=SCREENS_OFF_AFTER)
    return (f"Screens: both go dark in {SCREENS_OFF_AFTER} seconds (sent; Windows can't confirm it), and stay dark "
            f"until {_clock_words(until)}: whenever nobody has touched the mouse or keyboard for "
            f"{KEEP_DARK_IDLE // 60} minutes they are switched off again. Touching the mouse or keyboard still wakes "
            "them; asking for the screens on ends the hold.")


# ---------- keeping them dark ----------
# Asked for 2026-12-10, 00:12: "keep my monitor screens off all night". One "off" message lasts only until anything
# wakes the screens, and that night they were back within minutes. So "off" starts a hold: every KEEP_DARK_EVERY
# seconds, if nobody has touched the mouse or keyboard for KEEP_DARK_IDLE seconds, "off" is sent again. Real use
# still wakes them; they only go dark again once it stops. The hold ends when the screens are asked back on, when
# night work mode or night mode ends, or at the morning alarm or 9:30 AM, whichever comes first. It is saved, so a
# restart of Jarvis keeps it.

KEEP_DARK_PATH = HERE / "data" / "keep-dark.json"
KEEP_DARK_EVERY = 45        # seconds between looks
KEEP_DARK_IDLE = 120        # seconds without a key or the mouse before the screens are switched off again
MORNING_END = (9, 30)

_hold_lock = threading.Lock()
_hold = {"until": None, "stop": None}


def _clock_words(at):
    return time.strftime("%I:%M %p", time.localtime(at)).lstrip("0")


def keep_dark_until(now=None, alarm=None):
    """When a hold started at `now` ends: the next 9:30 AM, or that morning's alarm if it comes first."""
    import datetime
    now = time.time() if now is None else now
    at = datetime.datetime.fromtimestamp(now)
    morning = datetime.time(*MORNING_END)
    day = at.date() if at.time() < morning else at.date() + datetime.timedelta(days=1)
    end = datetime.datetime.combine(day, morning)
    try:
        if alarm is None:
            import morning_wakeup
            alarm = morning_wakeup.wake_time(day)
        if alarm:
            ring = datetime.datetime.combine(day, alarm)
            if at < ring < end:
                end = ring
    except Exception:
        pass
    return end.timestamp()


def _idle_seconds():
    """Seconds since a key or the mouse was touched (any input, Jarvis's own nudges included)."""
    import win32api
    return (win32api.GetTickCount() - win32api.GetLastInputInfo()) / 1000.0


def _save_hold(until):
    import json
    import os
    KEEP_DARK_PATH.parent.mkdir(parents=True, exist_ok=True)
    temp = KEEP_DARK_PATH.with_suffix(".tmp")
    temp.write_text(json.dumps({"until": until}), encoding="utf-8")
    os.replace(temp, KEEP_DARK_PATH)


def keeping_dark(now=None):
    """The hold is on: other features leave the screens alone (no wake, no nudge) while it is."""
    until = _hold["until"]
    return bool(until and (time.time() if now is None else now) < until)


def keep_look(now, idle, until):
    """One look of the hold: "end" when its time is up, "off" when the screens should be switched off again,
    None when someone is using the PC."""
    if now >= until:
        return "end"
    if idle is None or idle >= KEEP_DARK_IDLE:
        return "off"
    return None


def keep_dark(until=None, first=None, save=True, log=print):
    """Start (or extend) the hold; returns when it ends. `first`: seconds before the first "off" (None: the first
    look decides, by idle time)."""
    until = until or keep_dark_until()
    with _hold_lock:
        if _hold["stop"]:
            _hold["stop"].set()
        stop = threading.Event()
        _hold.update(until=until, stop=stop)
        if save:
            _save_hold(until)

    def loop():
        if first is not None:
            if stop.wait(first):
                return
            _screens_power(2)
        while not stop.wait(KEEP_DARK_EVERY):
            try:
                idle = _idle_seconds()
            except Exception:
                idle = None
            what = keep_look(time.time(), idle, until)
            if what == "end":
                end_keep_dark("its time is up")
                return
            if what == "off":
                _screens_power(2)
    threading.Thread(target=loop, daemon=True, name="keep-dark").start()
    log(f"(Screens: kept dark until {_clock_words(until)})")
    return until


def end_keep_dark(why="", log=print):
    """End the hold. True when one was on."""
    with _hold_lock:
        stop, was = _hold["stop"], _hold["until"]
        _hold.update(until=None, stop=None)
        if stop:
            stop.set()
        try:
            KEEP_DARK_PATH.unlink(missing_ok=True)
        except OSError:
            pass
    if was:
        log(f"(Screens: no longer kept dark{': ' + why if why else ''})")
    return bool(was)


def resume_keep_dark():
    """At Jarvis's start: a hold saved before a restart carries on until its time. Its end time, or None."""
    import json
    try:
        until = json.loads(KEEP_DARK_PATH.read_text(encoding="utf-8")).get("until")
    except (OSError, ValueError):
        return None
    if not until or until <= time.time():
        end_keep_dark()
        return None
    return keep_dark(until=until, save=False)


def _status():
    import home_assistant
    lines = ["Status:", "Keyboard and PC lights: " + ("on, the colour flow is running" if flow_processes()
                                           else "the colour flow is not running, so they are off or frozen")]
    try:
        lines.append("Monitor backlights: " + home_assistant.status(BACKLIGHTS))
    except Exception as error:
        lines.append(f"Monitor backlights: unknown ({error})")
    lines.append("Screens: Windows doesn't report whether they are powered down." +
                 (f" They are being kept dark until {_clock_words(_hold['until'])}." if keeping_dark() else ""))
    return "\n".join(lines)


def control(action, what="all", running=()):
    """Switch the chosen lights. `running` is the background work going on, named in the result so the owner
    hears that it carries on."""
    action = action.strip().lower().replace("turn_", "").replace("turn ", "")
    if action == "status":
        return _status()
    if action not in ("on", "off"):
        raise ValueError("Use on, off or status.")
    key = what.strip().lower().replace("_", " ")
    if key not in WORDS:
        raise ValueError("Choose what to switch: all, rgb (keyboard and PC lights), backlights (the strips behind "
                         "the monitors) or screens.")
    on = action == "on"
    work = {"backlights": _backlights, "rgb": lambda lit: _rgb_on() if lit else _rgb_off(), "screens": _screens}
    lines = [work[part](on) for part in WORDS[key]]
    if not on:
        lines.append("Nothing else was touched: the PC stays awake" +
                     (f", and {', '.join(running)} keep{'s' if len(running) == 1 else ''} running." if running
                      else " and anything running carries on."))
    return "\n".join(lines)
