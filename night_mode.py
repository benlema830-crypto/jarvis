"""Night mode ("sleep mode"): the room goes dark, the PC goes to sleep, and while it sleeps the desk glows a dim red.

Asked for 2026-12-03: "create a night mode with my lights so all lights turn off and then when the PC goes asleep
it turns the lights to red, computer lights to red, and then the laptop does the display like the nighttime
display", and a few minutes later: "a mode on home assistant where its sleep mode and the computer goes to sleep
and the monitor lights turns red and the jarvis laptop dashboard turns on".

Home Assistant holds the switch (input_boolean.night_mode, also "Night Mode" in its scripts for the phone) and does
everything that has to happen while the PC is asleep (automation bedroom_night_mode):
  - night mode on: the ceiling lights and the lamp go off; presence won't switch them back on while it lasts.
  - input_boolean.pc_asleep on (set by Jarvis as the PC goes to sleep): the strips behind the monitors go dim red,
    and again 15 seconds later in case HyperHDR's own sleep handling switched them off in between. What they
    showed before is kept and put back when the PC wakes or night mode ends.
  - 9:30 AM: night mode ends if nothing ended it earlier.
  - since 2026-12-09 (asked for: "red, 5% brightness, WLED Candle effect" whenever night mode turns on): the strips
    go red at 5% on WLED's Candle effect as soon as night mode goes on, again as the PC sleeps, and stay so through
    a wake in the night; they are put back when night mode ends.

This side, in Jarvis:
  - night mode switched on (by voice, or in Home Assistant, which Jarvis looks at every few seconds): the PC goes
    to sleep a few seconds later. Home Assistant can't reach the PC itself, so this part needs Jarvis running.
  - sleep: Windows tells Jarvis the PC is about to sleep (any sleep: sleep_computer, the Start menu, the idle
    timer). If night mode is on, the keyboard, case and graphics card go red through OpenRGB and pc_asleep is set.
    Windows gives about two seconds for this; sleep_computer does it before asking for sleep, with time to spare.
  - screen sync is stopped as night mode goes on and kept stopped while it lasts (each look at the switch stops it
    again and relights the candle if HyperHDR came back, as it does after a wake); it comes back when night mode
    ends.
  - wake: pc_asleep is cleared, the colour flow comes back, and from 5 AM on night mode ends (the
    morning alarm wakes the PC five minutes early, so it ends before the alarm and the alarm runs as before).
  - the projector, when it is on: the night display goes up on it as the PC goes to sleep (_projector). It runs
    on the projector itself, so it lasts the night; the PC's picture comes back when night mode ends.
  - the laptop that showed the night display before (night_dash reads input_boolean.night_mode for it) left the
    shelf 2026-12-05; its page still works if it comes back.
"""
import ctypes
import datetime
import json
import threading
import time
from ctypes import wintypes
from pathlib import Path

NIGHT = "input_boolean.night_mode"
ASLEEP = "input_boolean.pc_asleep"
ROOM_LIGHTS = ("light.ceiling_light", "light.bedroom_lamp")
RED = (255, 0, 0)
MORNING = datetime.time(5, 0)       # a wake from here on is the morning: night mode ends
SUSPEND_BUDGET = 1.7                # seconds; Windows waits about two for a sleep notice to be handled
SLEEP_DELAY = 15                    # seconds from night mode on to the PC sleeping: time for a spoken reply to finish
WATCH_EVERY = 5                     # seconds between looks at the switch in Home Assistant
PATH = Path(__file__).resolve().parent / "data" / "night-mode.json"

_cached = {"on": None, "at": 0.0}
_lock = threading.Lock()


# ---------- Home Assistant ----------

def _api(method, path, body=None, timeout=None):
    import home_assistant
    if timeout is None:
        return home_assistant._api(method, path, body)
    import requests
    url, token = home_assistant._config()
    s = requests.Session()
    s.trust_env = False
    try:
        r = s.request(method, url + path, json=body, timeout=timeout,
                      headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    except requests.ConnectionError:
        if not home_assistant.unreachable():    # no second address to try, or it is the one that just failed
            raise
        return _api(method, path, body, timeout)
    r.raise_for_status()
    return r.json() if r.text else {}


def _state(entity, timeout=None):
    return str(_api("GET", f"/api/states/{entity}", timeout=timeout).get("state"))


def is_on(fresh=False):
    """Night mode's switch in Home Assistant. A cached answer (under a minute old) unless fresh; None if unknown."""
    if not fresh and time.time() - _cached["at"] < 60:
        return _cached["on"]
    try:
        on = {"on": True, "off": False}.get(_state(NIGHT, timeout=4))
    except Exception:
        return _cached["on"] if time.time() - _cached["at"] < 600 else None
    _cached.update(on=on, at=time.time())
    return on


def _switch(entity, on, timeout=None):
    _api("POST", f"/api/services/input_boolean/turn_{'on' if on else 'off'}", {"entity_id": entity}, timeout=timeout)


# ---------- remembered between sleep and wake ----------

def _read():
    try:
        return json.loads(PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write(**changes):
    data = {**_read(), **changes}
    PATH.parent.mkdir(parents=True, exist_ok=True)
    PATH.write_text(json.dumps(data), encoding="utf-8")


# ---------- the PC's own lights ----------

def _rgb_red(wait=1.4):
    """Keyboard, case and graphics card to red (the colour flow is stopped first, or it would paint over it).
    Each device on its own connection, all at once: OpenRGB has been seen to hang on one device (the board's
    headers, 2026-12-03) and that mustn't hold up the others. Returns (devices painted, devices that didn't answer)."""
    import socket
    import struct
    import pc_lights
    for process in pc_lights.flow_processes():
        try:
            process.kill()
        except Exception:
            pass
    flow = pc_lights._flow_module()
    first = flow.OpenRGB()
    try:
        first.sock.sendall(flow.packet(0, flow.REQUEST_CONTROLLER_COUNT))
        devices = struct.unpack("<I", first._reply(flow.REQUEST_CONTROLLER_COUNT))[0]
    finally:
        first.close()
    painted = []

    def one(index):
        rgb = flow.OpenRGB()
        rgb.sock.settimeout(wait)
        try:
            rgb.sock.sendall(flow.packet(index, flow.REQUEST_CONTROLLER_DATA))
            leds = flow.parse_led_count(rgb._reply(flow.REQUEST_CONTROLLER_DATA))
            for _ in range(2):      # the keyboard can drop the first frame after a mode change
                rgb.direct(index)
                if leds:
                    rgb.paint(index, leds, RED)
                time.sleep(.15)
            if leds:
                painted.append(index)
        except (OSError, ConnectionError, socket.timeout):
            pass
        finally:
            rgb.close()
    workers = [threading.Thread(target=one, args=(i,), daemon=True) for i in range(devices)]
    for w in workers:
        w.start()
    for w in workers:
        w.join(wait + .5)
    return len(painted), devices - len(painted)


def rgb_colours():
    """What each OpenRGB device reports it is showing: [(device index, set of colours)]. For checks."""
    import pc_lights
    flow = pc_lights._flow_module()
    rgb = flow.OpenRGB()
    try:
        out = []
        for index, leds in enumerate(rgb.led_counts()):
            if leds:
                rgb.sock.sendall(flow.packet(index, flow.REQUEST_CONTROLLER_DATA))
                out.append((index, set(pc_lights.parse_colours(rgb._reply(flow.REQUEST_CONTROLLER_DATA)))))
        return out
    finally:
        rgb.close()


# ---------- sleep and wake ----------

def before_sleep(budget=SUSPEND_BUDGET):
    """The PC is about to sleep. With night mode on: PC lights red, and Home Assistant told (it reddens the strips).
    Returns what was done, in words. Never raises; stops waiting after `budget` seconds."""
    with _lock:
        if _read().get("asleep_at") and time.time() - _read()["asleep_at"] < 120:
            return "already done for this sleep"
        if not is_on():
            return "night mode is off, nothing to do"
        done = {}

        def rgb():
            try:
                painted, silent = _rgb_red(wait=max(budget - .3, .5))
                done["rgb"] = f"PC lights red on {painted} devices" + (f", {silent} didn't answer" if silent else "")
            except Exception as error:
                done["rgb"] = f"PC lights NOT red ({error})"

        def home():
            try:
                _switch(ASLEEP, True, timeout=max(budget - .2, .5))
                done["home"] = "Home Assistant told (monitor strips go red)"
            except Exception as error:
                done["home"] = f"Home Assistant NOT told ({error})"
        workers = [threading.Thread(target=rgb, daemon=True), threading.Thread(target=home, daemon=True)]
        for w in workers:
            w.start()
        end = time.monotonic() + budget
        for w in workers:
            w.join(max(0, end - time.monotonic()))
        _write(asleep_at=time.time(), red=True)
        result = "; ".join(done.get(k, f"{k}: no answer in time") for k in ("rgb", "home"))
        print(f"(Night mode: the PC is going to sleep: {result})", flush=True)
        return result


def after_wake(now=None):
    """The PC is awake again (or Jarvis just started). Undo the red and, in the morning, end night mode."""
    now = now or datetime.datetime.now()
    saved = _read()
    lines = []
    try:
        if _state(ASLEEP, timeout=5) == "on":
            _switch(ASLEEP, False, timeout=5)
            lines.append("Home Assistant told the PC is awake")
    except Exception as error:
        lines.append(f"Home Assistant NOT told the PC is awake ({error})")
    if saved.get("red"):
        lines.append(_restore_pc())
    _write(asleep_at=None, red=False)
    if now.time() >= MORNING and now.hour < 12 and is_on(fresh=True):
        try:
            _switch(NIGHT, False, timeout=5)
            _cached.update(on=False, at=time.time())
            lines.append("night mode ended for the morning")
            _keep_dark(False)
            lines.append(_projector(False))
            lines.append(_sync_back())
        except Exception as error:
            lines.append(f"night mode NOT ended ({error})")
    lines = [line for line in lines if line]
    if lines:
        print(f"(Night mode: the PC is awake: {'; '.join(lines)})", flush=True)
    return "; ".join(lines)


def _restore_pc():
    import pc_lights
    import screen_sync
    parts = [pc_lights._rgb_on()]
    if is_on(fresh=True):           # a wake in the night: the strips keep the candle, screen sync stays stopped
        _write(sync_stopped=True)
        return " ".join(parts)
    _write(sync_stopped=False)
    try:
        parts.append(screen_sync.control("on"))
    except Exception as error:
        parts.append(f"screen sync NOT back on ({error})")
    return " ".join(parts)


def _sync_off():
    """Night mode going on: screen sync stopped so the strips show the candle Home Assistant gives them."""
    import screen_sync
    try:
        if not screen_sync.running():
            return ""
        _write(sync_stopped=True)
        return screen_sync.control("off")
    except Exception as error:
        return f"screen sync NOT stopped ({error})"


def _keep_candle():
    """While night mode is on and the PC awake: screen sync that came back is stopped and the candle relit."""
    import pc_lights
    try:
        said = pc_lights.keep_candle()
    except Exception as error:
        return f"the candle NOT kept ({error})"
    if said:
        _write(sync_stopped=True)
    return said


def _sync_back():
    """Night mode is over: screen sync back if night mode stopped it. "" when there was nothing to do."""
    if not _read().get("sync_stopped"):
        return ""
    import screen_sync
    _write(sync_stopped=False)
    try:
        return screen_sync.control("on")
    except Exception as error:
        return f"screen sync NOT back on ({error})"


def _projector(night):
    """The projector for the night, and back again when night mode ends. For the night it shows the night display,
    which runs on the projector itself (projector.night) and so carries on while the PC sleeps: the owner asked
    for that 2026-12-05 ("i removed the laptop dashboard ... i want that to be on the projector now"). If the
    display can't be put up, its picture goes off instead: with the PC asleep it would otherwise show a lit "no
    signal" screen until morning (its picture, not its power: standby can't be undone from here). A projector the
    owner already switched dark is left dark. When night mode ends the PC's picture comes back, only if this is
    what took it away. Who has the projector is room.py's to say (an empty room outranks night mode): this asks
    for it and lets go of it. Words for the log; "" when there was nothing to do."""
    try:
        import room
        if not night:
            if not room.holds("projector", "night"):
                return ""
            back = room.release("projector", "night")
            if back.got == "pc":
                return "the projector is back on the PC's picture"
            if back:
                return f"the projector stays on \"{back.got}\" because {back.why}"
            return "the projector NOT confirmed back on the PC's picture" if back.tried else ""
        got = room.claim("projector", "night", "night display")
        if got.got == "night display":
            return "the night display is on the projector"
        if got:
            return got.why + "; its picture is off instead"
        return got.why + "; its picture NOT confirmed off either" if got.tried else ""
    except Exception as error:
        return f"the projector could not be reached ({error})"


def _holds_projector():
    import room
    return room.holds("projector", "night")


# ---------- night mode on: the PC goes to sleep ----------

_sleep_asked = [0.0]


def sleep_pc(delay=SLEEP_DELAY):
    """Put the PC to sleep in `delay` seconds (the desk lights go red on the way, see tools._suspend). Asked twice
    within a minute, it sleeps once. Returns the work that sleep will pause, as short phrases."""
    import tools
    if time.time() - _sleep_asked[0] < 60:
        return []
    _sleep_asked[0] = time.time()
    _keep_dark(True)      # anything that wakes the PC in the night finds its screens going dark again
    timer = threading.Timer(delay, tools._suspend)
    timer.daemon = True
    timer.start()
    working = tools.running_work()
    print(f"(Night mode: on, the PC sleeps in {delay} seconds"
          + (f"; this pauses {'; '.join(working)}" if working else "") + ")", flush=True)
    threading.Thread(target=lambda: (lambda said: said and print(f"(Night mode: {said})", flush=True))(_projector(True)),
                     daemon=True, name="night-projector").start()
    threading.Thread(target=lambda: (lambda said: said and print(f"(Night mode: {said})", flush=True))(_sync_off()),
                     daemon=True, name="night-sync").start()
    return working


def _watch(last):
    """One look at the switch. last: what the look before saw. Switched on in Home Assistant (the phone, a
    dashboard) since then: the PC goes to sleep. Off, with the projector still as night mode left it (switched
    off on the phone, or by Home Assistant at 9:30 while the PC slept): the projector goes back to the PC's
    picture. Returns what to remember for the next look."""
    on = is_on(fresh=True)
    if on is None:
        return last
    if on and last is False:
        sleep_pc()
    if not on and last:
        _keep_dark(False)
    elif on and last:
        said = _keep_candle()
        if said:
            print(f"(Night mode: screen sync had come back: {said})", flush=True)
    if not on and _holds_projector():
        said = _projector(False)
        if said:
            print(f"(Night mode: off: {said})", flush=True)
    if not on:
        said = _sync_back()
        if said:
            print(f"(Night mode: off: {said})", flush=True)
    return on


# ---------- the Jarvis tool ----------

def control(action):
    action = action.strip().lower().replace("turn_", "").replace("turn ", "")
    if action == "status":
        on = is_on(fresh=True)
        return ("Night mode is " + {True: "on.", False: "off.", None: "unknown: Home Assistant didn't answer."}[on]
                + " " + RULE)
    if action not in ("on", "off"):
        raise ValueError("Use on, off or status.")
    on = action == "on"
    _switch(NIGHT, on)
    _cached.update(on=on, at=time.time())
    if not on:
        lines = ["Confirmed: night mode is off. The room lights stay as they are."]
        _keep_dark(False)
        if _read().get("red"):
            lines.append(_restore_pc())
            _write(red=False)
        synced = _sync_back()
        if synced:
            lines.append(synced)
        lit = _projector(False)
        if lit:
            lines.append(lit[0].upper() + lit[1:] + ".")
        return " ".join(lines)
    lights = {}
    deadline = time.monotonic() + 6
    while time.monotonic() < deadline:
        lights = {light: _state(light) for light in ROOM_LIGHTS}
        if all(s == "off" for s in lights.values()):
            break
        time.sleep(.5)
    still = [light for light, s in lights.items() if s != "off"]
    room = ("Confirmed: the ceiling lights and the lamp are off." if not still else
            f"NOT CONFIRMED: {', '.join(still)} still read {', '.join(lights[l] for l in still)}.")
    working = sleep_pc()
    paused = (f" This PAUSES work that is running now: {'; '.join(working)}. It picks up again when the PC wakes. "
              "Tell the user that in a few words." if working else "")
    return (f"Night mode is on. {room} The computer goes to sleep in {SLEEP_DELAY} seconds, and as it does the "
            "monitor strips glow red on a dim candle flicker (screen sync stays stopped) and the PC's own lights turn red; they go back to normal when it wakes. The projector, "
            f"if it is on, is being switched to the night display for the night.{paused}")


def _keep_dark(on):
    """The screens kept dark for the night (pc_lights, asked for 2026-12-10), or no longer."""
    try:
        import pc_lights
        if on:
            pc_lights.keep_dark()
        else:
            pc_lights.end_keep_dark("night mode ended")
    except Exception as error:
        print(f"(Night mode: the screens' keep-dark hold could not be {'started' if on else 'ended'}: {error})",
              flush=True)


RULE = ("Night mode turns the room lights off, keeps presence from switching them back on, puts the PC to sleep, "
        "puts the monitor strips on a dim red candle flicker while it lasts, turns the PC's lights red while it sleeps and puts the night display on the projector if it is on (a "
        "projector already switched dark stays dark). It ends when the "
        "PC wakes in the morning (5 AM on), at 9:30 AM at the latest, or when asked.")


# ---------- Windows' sleep notices ----------

PBT_APMSUSPEND, PBT_APMRESUMESUSPEND, PBT_APMRESUMEAUTOMATIC = 0x4, 0x7, 0x12
DEVICE_NOTIFY_CALLBACK = 2
_CALLBACK = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p, wintypes.ULONG, ctypes.c_void_p)


class _Subscribe(ctypes.Structure):
    _fields_ = [("Callback", _CALLBACK), ("Context", ctypes.c_void_p)]


_keep = []


def _notice(_context, kind, _setting):
    try:
        if kind == PBT_APMSUSPEND:
            before_sleep()
        elif kind in (PBT_APMRESUMEAUTOMATIC, PBT_APMRESUMESUSPEND):
            threading.Thread(target=_woke, daemon=True, name="night-mode-wake").start()
    except Exception:
        pass
    return 0


_last_wake = [0.0]


def _woke():
    if time.time() - _last_wake[0] < 30:   # Windows sends both resume notices for one wake
        return
    _last_wake[0] = time.time()
    time.sleep(8)                            # the network comes back a few seconds after the wake
    for _ in range(6):
        try:
            _state(NIGHT, timeout=5)
            break
        except Exception:
            time.sleep(5)
    after_wake()


def start():
    """Listen for the PC going to sleep and waking. Also undoes a red left over from before Jarvis started."""
    callback = _CALLBACK(_notice)
    params = _Subscribe(callback, None)
    handle = ctypes.c_void_p()
    status = ctypes.windll.powrprof.PowerRegisterSuspendResumeNotification(
        DEVICE_NOTIFY_CALLBACK, ctypes.byref(params), ctypes.byref(handle))
    _keep.extend([callback, params, handle])
    threading.Thread(target=lambda: (is_on(fresh=True), after_wake()), daemon=True, name="night-mode-start").start()

    def watch():
        last = None                 # unknown at the start: night mode already on must not sleep a PC just started
        while True:
            last = _watch(last)
            time.sleep(WATCH_EVERY)
    threading.Thread(target=watch, daemon=True, name="night-mode-watch").start()
    return status == 0
