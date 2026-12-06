"""The bedroom projector itself: its input, its standby, its volume and its remote, from this PC.

The wall (wall.py) is only the PC's picture; this is the Dangbei Mars Pro that shows it. Asked for 2026-12-05 ("how
can we get you into the projector so you can change it to what we need"), after a paused film ended in the
projector's own photo montage and nothing on the PC could bring the PC's picture back.

It is reached over Wi-Fi through Android's debugging door (ADB, port 5555). The owner opened it that night: developer
mode on the projector, then "allow" for this PC's key (data/projector-adb.key). Measured the same night:
  - switching it to the PC's input works;
  - standby works, but in standby it leaves the Wi-Fi, so nothing sent from here wakes it: only its remote does
    (wake-over-network was switched on and tried with it in standby: 90 seconds of wake packets, no answer);
  - in standby Windows still lists it as a screen, so whether it answers here is the only way to know it is on;
  - its "picture off" setting is the off that can be undone from here: the screen goes dark, it stays awake and on
    the network, sound keeps playing (a tone through its speakers measured the same by microphone), and the
    setting brings the picture back. A button press sent from here did not bring it back; the setting does.
  - "picture off" alone is a black picture with the laser still lit (the owner: "picture was just showing black").
    Its light source has a switch of its own, /sys/class/projector/led_onoff, which its own software
    (DangsService, read out of the projector) writes for its Bluetooth-speaker mode and which the debugging door
    may write too. Off there, the screen measured darker through the camera. picture() uses both.

It also runs an app of Jarvis's own (projector_app/, built by scripts/build_projector_app.py), asked for the same
day: "i removed the laptop dashboard that had the nightime red and black background, i want that to be on the
projector now. also can we make apps on the projector". The app is one full-screen page; the pages are Jarvis's
own web pages, left in the app's folder on the projector, so they run there with the PC asleep. night() puts the
night display up that way. Its web view is Chrome 66: a page for it can't use ?? or ?. (tests/test_projector.py).

Asked for 2026-12-05, later the same night ("I want to further customize the projector now that we are in
developer mode"; the owner picked all four offered):
  - its home screen is Jarvis's (home_screen(); the screen is Home.java and projector_app/assets/home.html);
  - its laser's power follows what it shows (Dimmer): lowest under the night display, lower late at night, full by
    day and for a film. brightness() is the node its own menu writes (read out of its ProjectorFunction app):
    /sys/class/projector/brightness, 100 to 200 for its "custom" 0 to 10. The room camera's picture measured
    darker at 100 than at 200, three times out of three;
  - Dangbei's extras are switched off, not removed (extras());
  - switched on with its remote it goes to the PC's picture (jarvis.py, projector_switched_on).
It has no root: its start-up logo and what its remote's power button does can't be changed.
"""
import json
import re
import socket
import threading
import time
from pathlib import Path
from urllib.parse import quote

ADDRESS, PORT = "192.168.0.201", 5555       # on Wi-Fi; the router hands the address out and may change it
KEY = Path(__file__).resolve().parent / "data" / "projector-adb.key"      # the key it was told to always allow
SEEN = KEY.with_name("projector-seen.json")
TRUST = 14 * 86400                          # how long after its last answer no answer is taken to mean "off"
PC_INPUT = "com.mediatek.tvinput/.hdmi.HDMIInputService/HW5"      # HDMI 1, where the PC's cable goes
INPUT_APP = "com.mediatek.wwtv.tvcenter"    # what is in front while it shows an input
STREAM = 3                                  # Android's media volume
PICTURE = "power_picture_off"               # its "picture off" setting, named backwards: 1 shows the picture, 0 is black
LIGHT = "/sys/class/projector/led_onoff"    # its light source (the laser): 1 lit, 0 off
BRIGHT = "/sys/class/projector/brightness"  # its laser's power: 100 (lowest) to 200 (full); 0 to 3 are its own presets
LEVELS = {"night display": 0, "late": 60, "film": 100, "day": 100}      # what the Dimmer sets, in percent
LATE = (22, 7)                              # from this hour to this hour the room is dark and full power glares
OWN_HOME = "com.oversea.aslauncher/.ui.main.MainActivity"      # Dangbei's home screen
# Dangbei's extras, switched off by extras(False): its photo-montage screensaver, its poster wall, its browser,
# its community and "contact us" apps and a music tab that was never opened. Left alone: settings, the file
# manager, screen casting, the keyboard and everything the projector itself runs on.
EXTRAS = ("net.emotn.screensaver", "com.dangbei.lerad.videoposter", "com.emotn.browser", "com.emton.community",
          "com.emotn.feedback", "com.dangbei.dbmusic.dbos.tab")
APP, APP_VERSION = "jarvis.projector", 2    # Jarvis's own app on it; the version is the one in projector_app's manifest
APK = KEY.with_name("projector-app.apk")    # built by scripts/build_projector_app.py
PAGES = f"/sdcard/Android/data/{APP}/files"   # where the app looks for the pages it shows
HOME = f"{APP}/.Home"                        # Jarvis's home screen in that app
HUD = KEY.parent.parent / "hud"
NIGHT = ("night.html", "night.css", "night.js", "night-kit.js", "night-land.js", "night-clocks.js", "night-own.js")
KEYS = {"up": "DPAD_UP", "down": "DPAD_DOWN", "left": "DPAD_LEFT", "right": "DPAD_RIGHT", "ok": "DPAD_CENTER",
        "select": "DPAD_CENTER", "enter": "DPAD_CENTER", "back": "BACK", "home": "HOME", "menu": "MENU",
        "settings": "SETTINGS", "play": "MEDIA_PLAY_PAUSE", "pause": "MEDIA_PLAY_PAUSE", "mute": "VOLUME_MUTE",
        "louder": "VOLUME_UP", "quieter": "VOLUME_DOWN"}
_lock = threading.Lock()
_seen = [0.0]                               # when it last answered, as far as this process knows


class Unreachable(RuntimeError):
    """It did not take the command: in standby, off the network, or no longer allowing this PC."""


def answers(tries=2, timeout=1.0):
    """Its debugging door takes a connection, so it is switched on (in standby it is off the network)."""
    for _ in range(tries):
        try:
            socket.create_connection((ADDRESS, PORT), timeout).close()
        except OSError:
            continue
        _answered()
        return True
    return False


def _answered():
    now = time.time()
    if now - _seen[0] > 3600:               # kept on disk so a restarted Jarvis still knows the door works
        try:
            SEEN.write_text(json.dumps({"at": now}), encoding="utf-8")
        except OSError:
            pass
    _seen[0] = now


def known(now=None):
    """It has answered here in the last two weeks, so silence means it is off, not that the door never worked."""
    try:
        return (now or time.time()) - json.loads(SEEN.read_text(encoding="utf-8"))["at"] < TRUST
    except (OSError, ValueError, KeyError, TypeError):
        return False


def off(grace=0.0):
    """True only when it is known to be switched off: it answered before and doesn't now. `grace` forgives that
    many seconds of silence since its last answer, so a moment of bad Wi-Fi is not taken for the power button."""
    if answers() or not known():
        return False
    return time.time() - _seen[0] > grace


def _door(work, timeout=8):
    """Open its debugging door, hand the connection to work(device), close it again. What work returned."""
    from adb_shell.adb_device import AdbDeviceTcp
    from adb_shell.auth.sign_pythonrsa import PythonRSASigner
    with _lock:
        device = AdbDeviceTcp(ADDRESS, PORT, default_transport_timeout_s=timeout)
        try:
            key = PythonRSASigner(Path(str(KEY) + ".pub").read_text(), KEY.read_text())
            device.connect(rsa_keys=[key], auth_timeout_s=4)
            done = work(device)
        except Exception as error:
            if not answers(tries=1):
                raise Unreachable(f"The projector doesn't answer at {ADDRESS}: it is in standby or switched off "
                                  "(or the router gave it a new address).") from error
            raise Unreachable("The projector answers but didn't take the command: its 'Allow USB debugging' box "
                              f"may be waiting on its screen for 'Always allow' ({type(error).__name__}).") from error
        finally:
            try:
                device.close()
            except Exception:
                pass
    _answered()
    return done


def _shell(*commands, timeout=8):
    """Run commands on the projector in one go; what each printed, in order."""
    printed = _door(lambda device: device.shell("; echo @@@; ".join(commands), read_timeout_s=timeout), timeout)
    return [part.strip() for part in str(printed or "").split("@@@")]


def _push(files, timeout=30):
    """Copy files onto the projector: {where on the projector: a Path here, or the bytes themselves}."""
    import io

    def copy(device):
        for where, what in files.items():
            device.push(io.BytesIO(what) if isinstance(what, bytes) else str(what), where, read_timeout_s=timeout)
    _door(copy, timeout)


def _percent(node):
    """The brightness node's number as a percentage; its own presets (0 to 3) count as full. None: unreadable."""
    node = str(node).strip()
    if not node.isdigit():
        return None
    return int(node) - 100 if 100 <= int(node) <= 200 else 100


def _read(power, focus, volume, picture="1", light="1", bright=""):
    level = re.search(r"volume is (\d+) in range \[(\d+)\.\.(\d+)\]", volume)
    app = re.search(r" u0 ([\w.]+)(/[\w.]+)?", focus)
    state = re.search(r"mWakefulness=(\w+)", power)
    return {"on": True, "state": state[1].lower() if state else "",
            "app": app[1] if app else "", "pc": bool(app) and app[1] == INPUT_APP, "picture": picture.strip() != "0" and light.strip() != "0",
            "home": bool(app) and ((app[1] == APP and (app[2] or "").endswith(".Home")) or app[1] == OWN_HOME.split("/")[0]),
            "brightness": _percent(bright),
            "volume": round(100 * int(level[1]) / int(level[3])) if level and int(level[3]) else None}


def status():
    """What it is doing: {"on": False} in standby; otherwise awake, dreaming (its screensaver) or asleep, the app in
    front, whether that is the PC's picture or a home screen, whether its picture is lit, its laser's power and its
    volume, both as percentages."""
    if not answers():
        return {"on": False}
    return _read(*_shell("dumpsys power | grep mWakefulness=", "dumpsys window | grep mCurrentFocus",
                         f"media volume --stream {STREAM} --get", f"settings get global {PICTURE}", f"cat {LIGHT}",
                         f"cat {BRIGHT}")[:6])


def picture(on):
    """Its picture and its light on or off while the projector itself stays awake and reachable: dark, and able to
    be lit again from here, which standby is not. True when both read back as asked."""
    want = "1" if on else "0"
    steps = ((f"echo 1 > {LIGHT}", f"settings put global {PICTURE} 1") if on
             else (f"settings put global {PICTURE} 0", "sleep 1", f"echo 0 > {LIGHT}"))
    printed = _shell(*steps, "sleep 1", f"settings get global {PICTURE}", f"cat {LIGHT}")
    return [part.strip() for part in printed[-2:]] == [want, want]


def show_pc(wait=8.0, sleep=time.sleep):
    """Bring the PC's picture up, out of its home screen, an app, its screensaver or the dark. True once it is in
    front."""
    now = status()
    if not now["on"]:
        raise Unreachable(f"The projector doesn't answer at {ADDRESS}: it is in standby or switched off.")
    if not now["picture"]:
        picture(True)
    if now["pc"] and now["state"] == "awake":
        return True
    _shell("input keyevent KEYCODE_WAKEUP",
           f"am start -a android.intent.action.VIEW -d content://android.media.tv/passthrough/{quote(PC_INPUT, safe='')}")
    until = time.time() + wait
    while time.time() < until:
        sleep(1)
        if status().get("pc"):
            _nudge()
            return True
    return False


def standby(wait=20.0, sleep=time.sleep):
    """Put it in standby. True once it has left the network. Nothing sent from here wakes it again."""
    try:
        _shell("input keyevent KEYCODE_SLEEP", timeout=4)
    except Unreachable:
        pass                                # going down mid-answer is what this command looks like
    until = time.time() + wait
    while time.time() < until:
        sleep(2)
        if not answers(tries=1):
            _seen[0] = 0.0                  # known off from now, not after the grace
            return True
    return False


def volume(percent=None, at_least=None):
    """Its own volume, 0 to 100: read it, set it, or raise it to a floor. What it is afterwards."""
    span = re.search(r"volume is (\d+) in range \[(\d+)\.\.(\d+)\]", _shell(f"media volume --stream {STREAM} --get")[0])
    if not span:
        raise RuntimeError("The projector didn't say what its volume is.")
    now, top = int(span[1]), int(span[3])
    want = now
    if percent is not None:
        want = round(top * max(0, min(100, int(percent))) / 100)
    if at_least is not None:
        want = max(want, -(-top * int(at_least) // 100))
    if want != now:
        _shell(f"media volume --stream {STREAM} --set {want}")
        span = re.search(r"volume is (\d+)", _shell(f"media volume --stream {STREAM} --get")[0])
        now = int(span[1]) if span else want
    return round(100 * now / top)


def press(names):
    """Presses of its remote, in order: "home", "back", "down down ok". ValueError names a key it doesn't have."""
    wanted = re.findall(r"[a-z_]+", str(names).lower())
    unknown = [name for name in wanted if name not in KEYS]
    if unknown or not wanted:
        raise ValueError(f"No such remote key: {', '.join(unknown) or names!r}. There are: {', '.join(sorted(KEYS))}.")
    _shell("input keyevent " + " ".join("KEYCODE_" + KEYS[name] for name in wanted), timeout=4 + 2 * len(wanted))
    return wanted


def stay_awake(on=True):
    """Its own idle timer off (or back on): left alone for ten minutes without a picture it starts a photo montage
    that only its remote ends. True when the projector reports the setting took."""
    printed = _shell(f"settings put global stay_on_while_plugged_in {3 if on else 0}", "sleep 1",
                     "dumpsys power | grep mStayOn=")[-1]
    return ("mStayOn=true" in printed) == bool(on)


def brightness(percent=None):
    """Its laser's power, 0 (its lowest: dim, not off) to 100: read it, or set it. What it is afterwards, None when
    it doesn't say. Set the way its own menu sets its "custom" brightness, and its menu is told the new value."""
    steps = []
    if percent is not None:
        want = max(0, min(100, int(percent)))
        steps = [f"echo {100 + want} > {BRIGHT}", f"settings put global projector_brightness_value {round(want / 10)}"]
    return _percent(_shell(*steps, f"cat {BRIGHT}")[-1])


def extras(show=False):
    """Dangbei's extras (EXTRAS) switched off, or back on with show. Nothing is removed from the projector. The
    names of the ones that did not take it; one that is no longer on the projector is not counted."""
    verb = "enable" if show else "disable-user --user 0"
    printed = _shell(*(f"pm {verb} {name}" for name in EXTRAS), "pm list packages -d", "pm list packages", timeout=30)
    off, there = (set(re.findall(r"package:([\w.]+)", text)) for text in printed[-2:])
    return [name for name in EXTRAS if name in there and (name in off) == bool(show)]


def home_screen(jarvis=True):
    """Whose home screen its Home button and its start-up land on: Jarvis's (Home in its app) or Dangbei's own
    again. True when the projector names that one as its home screen afterwards."""
    if jarvis and not install():
        raise RuntimeError("The projector didn't take Jarvis's app.")
    want = HOME if jarvis else OWN_HOME
    printed = _shell(f"cmd package set-home-activity {want}", "sleep 1",
                     "cmd package resolve-activity --brief -a android.intent.action.MAIN -c android.intent.category.HOME")
    return want in printed[-1]


class Dimmer:
    """Keeps the laser's power at what suits what the projector shows (LEVELS). A power asked for by voice holds
    until what it shows changes: the night display going up or coming down, a film starting or ending, the hour
    turning late or day. A dark projector is left alone."""

    def __init__(self, status, film, hour, set_level):
        self.status, self.film, self.hour, self.set_level = status, film, hour, set_level
        self.context = None         # what it last showed: a key of LEVELS
        self.level = None           # what its power should be: that context's own, or what was asked for since

    def _context(self, now):
        if now.get("app") == APP and not now.get("home"):
            return "night display"
        if self.film():
            return "film"
        late, day = LATE
        return "late" if self.hour() >= late or self.hour() < day else "day"

    def poll(self):
        """Look, and set its power when it is not what it should be. The power set, or None when nothing was."""
        now = self.status()
        if not now.get("on"):
            return None
        context = self._context(now)
        if context != self.context:
            self.context, self.level = context, LEVELS[context]
        if not now.get("picture", True) or now.get("brightness") == self.level:
            return None
        self.set_level(self.level)
        return self.level

    def ask(self, percent=None):
        """A power asked for (or, with None, back to its usual one). What the projector reports afterwards."""
        now = self.status()
        if not now.get("on"):
            raise Unreachable(f"The projector doesn't answer at {ADDRESS}: it is in standby or switched off.")
        self.context = self._context(now)
        self.level = LEVELS[self.context] if percent is None else max(0, min(100, int(percent)))
        return self.set_level(self.level)


_dimmer = [None]


def _nudge():
    """What it shows just changed: its power follows now, not at the Dimmer's next look."""
    try:
        if _dimmer[0]:
            _dimmer[0].poll()
    except Exception:
        pass


def start_dimmer(every=60, log=print):
    """The Dimmer, running for good. False when it is switched off (preferences: "projector_auto_brightness": false)."""
    import preferences
    if preferences.read().get("projector_auto_brightness") is False:
        return False

    def film():
        import cinema
        return cinema.is_on()
    dimmer = Dimmer(status, film, lambda: time.localtime().tm_hour, brightness)
    _dimmer[0] = dimmer

    def loop():
        while True:
            try:
                level = dimmer.poll()
                if level is not None:
                    log(f"(Projector brightness: {level}% for {dimmer.context})")
            except Unreachable:
                pass                # it went to standby between two commands
            except Exception as error:
                log(f"(The projector's brightness could not be followed: {error})")
            time.sleep(every)
    threading.Thread(target=loop, daemon=True, name="projector-dimmer").start()
    return True


# ---------- Jarvis's own app on it ----------

def install():
    """Jarvis's app on the projector, in the version this code expects. False when the projector refused it."""
    found = re.search(r"versionCode=(\d+)", _shell(f"dumpsys package {APP} | grep versionCode")[0])
    if found and int(found[1]) == APP_VERSION:
        return True
    if not APK.exists():
        raise RuntimeError("Jarvis's projector app hasn't been built on this PC: run scripts/build_projector_app.py.")
    _push({"/data/local/tmp/jarvis-projector.apk": APK})
    return "Success" in _shell("pm install -r /data/local/tmp/jarvis-projector.apk", timeout=60)[0]


def show(page, files, wait=8.0, sleep=time.sleep):
    """Put one of Jarvis's own pages up on the projector, in its app. files: {name: a Path or bytes}, everything
    the page is made of; it is copied over first, so the page then runs there without the PC. True once the app
    is in front."""
    now = status()
    if not now["on"]:
        raise Unreachable(f"The projector doesn't answer at {ADDRESS}: it is in standby or switched off.")
    if not install():
        raise RuntimeError("The projector didn't take Jarvis's app.")
    _shell(f"mkdir -p {PAGES}")
    _push({f"{PAGES}/{name}": what for name, what in files.items()})
    if not now["picture"]:
        picture(True)
    _shell("input keyevent KEYCODE_WAKEUP", f"am start -n {APP}/.Show --es page {page}")
    until = time.time() + wait
    while time.time() < until:
        sleep(1)
        if status().get("app") == APP:
            _nudge()
            return True
    return False


def night(sleep=time.sleep):
    """The night display (hud/night.html: the red and black clock, the horizon, the weather, the next launch, the
    space station) on the projector. It carries on by itself when the PC sleeps: the PC leaves it a note with the
    place and the alarm, and the page fetches the rest from there (hud/night-own.js)."""
    import night_dash
    files = {name: HUD / name for name in NIGHT}
    files["night-data.json"] = json.dumps(night_dash.note()).encode()
    return show("night", files, sleep=sleep)


# ---------- what Jarvis says ----------

def describe(now=None):
    now = status() if now is None else now
    if not now["on"]:
        return ("The projector doesn't answer: it is in standby or switched off. Only its remote can switch it on."
                if known() else f"The projector has never answered at {ADDRESS}, so nothing is known about it.")
    showing = ("the PC's picture" if now["pc"] else "its home screen" if now.get("home")
               else "the night display, in Jarvis's own app" if now["app"] == APP
               else f"its own screens ({now['app'] or 'unknown app'}), not the PC's picture")
    state = {"awake": "on", "dreaming": "on, with its screensaver up", "asleep": "asleep"}.get(now["state"], now["state"])
    loud = "" if now["volume"] is None else f" Its volume is {now['volume']}%."
    if now.get("brightness") is not None and now["brightness"] < 100:
        loud = f" Its laser is at {now['brightness']}% power.{loud}"
    if not now.get("picture", True):
        return f"The projector is on with its picture and light off: dark, and it can be lit again from here.{loud}"
    return f"The projector is {state}, showing {showing}.{loud}"


def control(action, value=""):
    """One request from Jarvis, answered in words that say what was confirmed."""
    action, value = str(action or "").strip().lower(), str(value or "").strip().lower()
    try:
        if action in ("status", "state", ""):
            return describe()
        if action in ("pc", "hdmi", "computer", "wall", "input"):
            return ("Confirmed: the projector is showing the PC's picture." if show_pc()
                    else "NOT CONFIRMED: the projector was told to switch to the PC's picture but doesn't report it yet.")
        if action in ("night", "night display", "night clock", "clock", "night dashboard"):
            return ("Confirmed: the projector is showing the night display. It runs on the projector itself, so it "
                    "carries on when the PC sleeps." if night()
                    else "NOT CONFIRMED: the night display was sent to the projector but it doesn't report it in front.")
        if action in ("off", "dark", "picture off", "screen off"):
            return ("Confirmed: the projector's picture and light are off. It is still on underneath, so it can be lit again from here."
                    if picture(False) else "NOT CONFIRMED: the projector was told to switch its picture off but doesn't report it.")
        if action in ("on", "light", "picture on", "screen on", "wake"):
            if not answers():
                return "NOT DONE: the projector is in standby or switched off, and only its remote can switch it on."
            return ("Confirmed: the projector's picture is on." if picture(True)
                    else "NOT CONFIRMED: the projector was told to switch its picture on but doesn't report it.")
        if action in ("standby", "sleep", "power off"):
            return ("Confirmed: the projector is in standby. Only its remote can switch it back on."
                    if standby() else "NOT CONFIRMED: the projector was told to go to standby but still answers.")
        if action == "volume":
            if value in ("", "status"):
                return f"The projector's volume is {volume()}%."
            if value in ("mute", "unmute"):
                press("mute")
                return "Mute was pressed on the projector."
            number = re.search(r"\d+", value)
            if value in ("up", "louder", "down", "quieter"):
                target = volume() + (10 if value in ("up", "louder") else -10)
            elif number:
                target = int(number[0])
            else:
                return "NOT DONE: say a volume from 0 to 100, up, down or mute."
            return f"Confirmed: the projector's volume is {volume(target)}%."
        if action in ("key", "keys", "press", "remote"):
            return f"Pressed on the projector: {', '.join(press(value))}. {describe()}"
        if action == "home":
            press("home")
            return "Home was pressed. " + describe()
        if action in ("brightness", "bright", "dim", "power", "laser"):
            number = re.search(r"\d+", value)
            if value in ("", "status"):
                level = brightness()
                return ("The projector doesn't say what its laser's power is." if level is None
                        else f"The projector's laser is at {level}% power.")
            if value in ("auto", "automatic", "usual", "normal", "reset"):
                if not _dimmer[0]:
                    return "NOT DONE: the projector's automatic brightness is switched off."
                level = _dimmer[0].ask(None)
                return f"Confirmed: the projector's laser is back at its usual {level}% for {_dimmer[0].context}."
            if value in ("up", "brighter", "down", "dimmer", "lower", "higher"):
                target = (brightness() or 0) + (20 if value in ("up", "brighter", "higher") else -20)
            elif value in ("full", "max", "high"):
                target = 100
            elif value in ("low", "min", "lowest"):
                target = 0
            elif number:
                target = int(number[0])
            else:
                return "NOT DONE: say a brightness from 0 to 100, up, down, full, low or auto."
            level = _dimmer[0].ask(target) if _dimmer[0] else brightness(target)
            held = " It stays there until what the projector shows changes." if _dimmer[0] else ""
            return f"Confirmed: the projector's laser is at {level}% power.{held}"
        if action in ("extras", "bloat", "tidy", "dangbei"):
            show = value in ("on", "back", "show", "restore", "enable")
            left = extras(show)
            said = "back on" if show else "switched off (nothing was removed; 'extras on' brings them back)"
            return (f"Confirmed: Dangbei's extras are {said}." if not left
                    else f"NOT CONFIRMED: these did not take it: {', '.join(left)}.")
        if action in ("home screen", "homescreen", "launcher"):
            own = value in ("dangbei", "own", "its own", "stock", "original", "off")
            whose = "Dangbei's own" if own else "Jarvis's"
            return (f"Confirmed: the projector's home screen is {whose}." if home_screen(not own)
                    else f"NOT CONFIRMED: the projector doesn't name {whose} as its home screen.")
        if action in ("screensaver", "stay awake", "stay_awake"):
            awake = value not in ("on", "allow", "back")
            done = stay_awake(awake)
            said = ("stays on with no screensaver until it is switched off" if awake
                    else "starts its screensaver after ten idle minutes again")
            return f"Confirmed: the projector {said}." if done else f"NOT CONFIRMED: the projector didn't report that it {said}."
        return ("NOT DONE: the projector takes status, on, off, pc, night, standby, volume, brightness, key, home, "
                "screensaver, extras and home screen.")
    except (Unreachable, ValueError, RuntimeError) as error:
        return f"NOT DONE: {error}"
