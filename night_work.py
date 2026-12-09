"""Night work mode: the room goes dark for the night and the PC stays awake, so the agents can finish.

Asked for 2026-12-07: "i want to add a mode for my room called night work mode where it turns off everything
projector, lights, monitor lights but DONT sleep the computer to allow the agents to finish running".

Night mode (night_mode.py) is the other bedtime switch, and it puts the PC to sleep, which pauses every agent.
This one switches off what glows and leaves the PC working:
  - the ceiling lights and the lamp go off, and presence does not switch them back on. Home Assistant does that
    part (input_boolean.night_work_mode and automation bedroom_night_work_mode, built by
    scripts/bedroom_night_work_mode.py), so the switch also works from the phone;
  - the projector's picture and laser go off (room.py, holder "work"; not standby, which can't be undone from here);
  - the strips behind the monitors glow red at 5% on WLED's Candle effect (asked for 2026-12-09, in place of
    off), with screen sync stopped first and kept stopped while the mode is on (each look restarts the candle if
    it came back), and WLED's live override released so the effect shows (pc_lights.desk_candle);
  - the keyboard, case and graphics card lights go off and both monitors are powered down (pc_lights);
  - Windows is told the system is needed, and the empty-room rule is told the PC is held awake (room.py, "pc"),
    so nothing puts it to sleep by itself.

What the desk was like before is kept and put back when the mode ends; the projector goes back to the PC's
picture. The room lights stay as they are, as with night mode. It ends:
  - when asked, here or on the phone (Jarvis looks at the switch every few seconds);
  - five minutes before the morning alarm, the moment night mode ends on a morning the PC was asleep, so the
    alarm finds the room as it always does;
  - at 9:30 AM at the latest (Home Assistant);
  - when the PC has been asleep after all (sleep_computer, night mode asked for later): its point is gone, and
    whatever woke the PC finds the desk as it was.

When the work is done, night mode takes over (asked for the same night, after "it does not put the PC to sleep
once the agents finish ... if you'd like it to hand over to night mode when the work is done, say so": "do that").
Work is what Jarvis runs himself (tools.running_work) and any agent session elsewhere on the PC: Claude Code and
the Codex CLI append to one log file per session as they work, so a log written lately is a session at work.
Measured 2026-12-07: processor time can't tell them apart (five Claude Code processes each used 0.1 to 0.8
CPU-seconds in 40 seconds, working or idle), and that night four sessions were at work that Jarvis had not
started. Once work has been seen while the mode is on and then QUIET seconds pass with none, and nobody is at the
keyboard, Home Assistant's night mode switch is turned on: night mode sleeps the PC as it always does, and this
mode ends when the PC wakes. If no work is ever seen, the PC is left awake until morning: something may be
running that can't be seen from here (the Codex app keeps no such log), and sleep would stop it.
"""
import datetime
import json
import os
import threading
import time
from pathlib import Path

SWITCH = "input_boolean.night_work_mode"
ROOM_LIGHTS = ("light.ceiling_light", "light.bedroom_lamp")
DESK = "light.desk_lights"          # both strips behind the monitors, one group in Home Assistant
WATCH_EVERY = 5                     # seconds between looks at the switch
SLEPT_GAP = 30                      # the clock moved this far between two looks: the PC was asleep
BEFORE_ALARM = 5 * 60               # it ends this long before the alarm (morning_wakeup wakes a sleeping PC then too)
RELIGHT_FOR = 10 * 60               # a projector that didn't answer when the mode ended is asked again this long
NIGHT = "input_boolean.night_mode"  # switched on when the work is done: night_mode.py takes it from there
QUIET = 30 * 60                     # no work for this long is "done". An agent's command can run ten minutes
                                    # without a line written and a background run longer; awake too long costs
                                    # little, asleep too early stops the work
CHECK_WORK_EVERY = 60               # seconds between looks at what is running
OWN_REPLY = 2 * 60                  # a log written this soon after the mode went on is Jarvis answering the request
AGENT_LOGS = (Path.home() / ".claude" / "projects", Path.home() / ".codex" / "sessions")
PATH = Path(__file__).resolve().parent / "data" / "night-work.json"

RULE = ("Night work mode turns off the room lights (presence won't switch them back on), the projector, the keyboard "
        "and PC lights and both monitors, puts the strips behind the monitors on a dim red candle flicker (screen sync "
        "stays stopped), and keeps the PC awake so running work carries on. Half an hour after the last work is done, night mode takes over and the PC goes to sleep; "
        "if no work is ever seen, the PC stays awake. It ends when asked, five minutes before the morning alarm, "
        "at 9:30 AM at the latest, or when the PC has slept; the desk and the projector then go back to how they were.")

_lock = threading.RLock()
_kept = [None]                      # what the watcher last told Windows: True while the system is needed
_watching = [False]


# ---------- Home Assistant ----------

def _home(method, path, body=None):
    import home_assistant
    return home_assistant._api(method, path, body)


def _look():
    """The switch in Home Assistant: (on, when it last changed). (None, None) when Home Assistant didn't answer
    or doesn't have the switch."""
    try:
        found = _home("GET", f"/api/states/{SWITCH}")
        on = {"on": True, "off": False}.get(found.get("state"))
    except Exception:
        return None, None
    try:
        since = datetime.datetime.fromisoformat(found["last_changed"]).timestamp()
    except (KeyError, TypeError, ValueError):
        since = None
    return on, since


def _switch(on):
    _home("POST", f"/api/services/input_boolean/turn_{'on' if on else 'off'}", {"entity_id": SWITCH})


def _light(entity):
    """{"on", "brightness", "rgb"} for a light, or None when Home Assistant doesn't answer."""
    try:
        found = _home("GET", f"/api/states/{entity}")
    except Exception:
        return None
    attributes = found.get("attributes") or {}
    return {"on": found.get("state") == "on", "brightness": attributes.get("brightness"),
            "rgb": attributes.get("rgb_color"), "effect": attributes.get("effect")}


def _read_back(entities, on, seconds=6):
    """Wait for the lights to read on (or off). The ones that don't."""
    deadline = time.monotonic() + seconds
    while True:
        wrong = [entity for entity in entities if (_light(entity) or {}).get("on") is not on]
        if not wrong or time.monotonic() >= deadline:
            return wrong
        time.sleep(.5)


# ---------- remembered while the mode is on ----------

def _read():
    try:
        saved = json.loads(PATH.read_text(encoding="utf-8"))
        return saved if isinstance(saved, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(data):
    PATH.parent.mkdir(parents=True, exist_ok=True)
    temp = PATH.with_suffix(".tmp")
    temp.write_text(json.dumps(data), encoding="utf-8")
    os.replace(temp, PATH)


# ---------- the pieces, each answering in words ----------

def _part(name, do):
    """One step, in words. A step that fails says so, and the steps after it still run."""
    try:
        return str(do() or "")
    except Exception as error:
        return f"{name}: NOT DONE ({error})."


def _room_dark():
    """The room lights are Home Assistant's to switch off (its automation does it as the switch goes on)."""
    still = _read_back(ROOM_LIGHTS, False)
    return ("Confirmed: the ceiling lights and the lamp are off." if not still else
            f"NOT CONFIRMED: {', '.join(still)} did not read off.")


def _projector(dark):
    """The projector dark for the night, and back on the PC's picture after. room.py says who has it: one that
    was already switched off or is in standby is left alone, and so is not lit later. "" when nothing was to do."""
    try:
        import room
        if dark:
            got = room.claim("projector", "work", "dark")
            if got:
                return "Confirmed: the projector is dark (its picture and laser are off; it is not in standby)."
            if got.tried:
                return f"NOT CONFIRMED: the projector was asked to go dark and {got.why}."
            return f"The projector was left as it is: {got.why}."
        if not room.holds("projector", "work"):
            return ""
        back = room.release("projector", "work")
        if back.got == "pc":
            return "Confirmed: the projector is back on the PC's picture."
        if back:
            return f"The projector stays on \"{back.got}\" because {back.why}."
        return f"NOT CONFIRMED: the projector is not back on the PC's picture ({back.why or 'it did not confirm'})."
    except Exception as error:
        return f"NOT CONFIRMED: the projector could not be reached ({error})."


def _hold(on):
    """The promise that no rule puts the PC to sleep (room.py). "" when it stands."""
    try:
        import room
        if not on:
            room.release("pc", "work")
            return ""
        return "" if room.claim("pc", "work", "awake") else "NOT CONFIRMED: the empty-room rule was not told to leave the PC awake."
    except Exception as error:
        return f"NOT CONFIRMED: the empty-room rule was not told to leave the PC awake ({error})." if on else ""


def _found():
    """What the desk is like now, to be put back when the mode ends."""
    import pc_lights
    import screen_sync
    found = {"flow": False, "sync": False, "strips": None}
    for key, look in (("flow", lambda: bool(pc_lights.flow_processes())), ("sync", screen_sync.running),
                      ("strips", lambda: _light(DESK))):
        try:
            found[key] = look()
        except Exception:
            pass
    return found


def _desk_off():
    import pc_lights
    import screen_sync
    return [_part("Screen sync", lambda: screen_sync.control("off") if screen_sync.running() else ""),
            _part("Monitor backlights", pc_lights.desk_candle),
            _part("Keyboard and PC lights", pc_lights._rgb_off),
            _part("Screens", lambda: pc_lights._screens(False))]


def _strips_on(strips):
    body = {"entity_id": DESK}
    if strips.get("brightness"):
        body["brightness"] = strips["brightness"]
    if strips.get("rgb"):
        body["rgb_color"] = strips["rgb"]
    body["effect"] = strips.get("effect") or "Solid"     # off the candle
    _home("POST", "/api/services/light/turn_on", body)
    return ("Monitor backlights: NOT CONFIRMED, they were asked to come back on and don't read on."
            if _read_back((DESK,), True) else "Monitor backlights: Confirmed on, as they were.")


def _strips_off():
    _home("POST", "/api/services/light/turn_off", {"entity_id": DESK})
    return ("Monitor backlights: NOT CONFIRMED, they were off before and don't read off again."
            if _read_back((DESK,), False) else "Monitor backlights: Confirmed off again, as they were before.")


def _keep_candle():
    import pc_lights
    return _part("Monitor backlights", pc_lights.keep_candle)


def _desk_back(found):
    import pc_lights
    import screen_sync
    strips = found.get("strips") or {}
    lines = []
    if found.get("flow"):
        lines.append(_part("Keyboard and PC lights", pc_lights._rgb_on))
    else:
        lines.append("The keyboard and PC lights were off before, so they stay off.")
    if found.get("sync"):
        lines.append(_part("Screen sync", lambda: screen_sync.control("on")))
    elif strips.get("on"):
        lines.append(_part("Monitor backlights", lambda: _strips_on(strips)))
    else:
        lines.append(_part("Monitor backlights", _strips_off))
    lines.append(_part("Screens", lambda: pc_lights._screens(True)))
    return lines


# ---------- on and off ----------

def _clock():
    return time.time()


def _apply():
    """Jarvis's part of the mode going on: the projector, the desk, the hold on the PC. What happened, in lines."""
    if not _read().get("on"):       # on twice: what was found before the first time is what gets put back
        _write({"on": True, "at": _clock(), "found": _found()})
    return [line for line in (_projector(True), *_desk_off(), _hold(True)) if line]


def _restore(now=None):
    """Jarvis's part of the mode ending: everything back as it was found. What happened, in lines."""
    saved = _read()
    lit = _projector(False)
    after = {"on": False}
    if lit.startswith("NOT CONFIRMED"):     # off the Wi-Fi for a moment: asked again by the watcher
        after["relight"] = (_clock() if now is None else now) + RELIGHT_FOR
    lines = [lit, *_desk_back(saved.get("found") or {}), _hold(False)]
    _write(after)
    return [line for line in lines if line]


def _relight(now):
    """A projector that didn't answer when the mode ended is asked again until it shows a picture or time is up."""
    saved = _read()
    until = saved.get("relight")
    if not until or saved.get("on"):
        return ""
    back = None
    if now < until:
        try:
            import room
            back = room.release("projector", "work")
        except Exception:
            pass
    if back or now >= until:
        saved.pop("relight", None)
        _write(saved)
    return f"the projector answered and shows \"{back.got}\"" if back else ""


def _alarm(now):
    """Today's alarm as a timestamp, or None on a day without one."""
    import morning_wakeup
    day = datetime.datetime.fromtimestamp(now).date()
    at = morning_wakeup.wake_time(day)
    return datetime.datetime.combine(day, at).timestamp() if at else None


def _newest_log():
    """(when, where) the agent session log written last was written: (0, "") when there is none."""
    newest, where = 0.0, ""
    for root in AGENT_LOGS:
        for folder, _folders, files in os.walk(root):
            for name in files:
                if name.endswith(".jsonl"):
                    try:
                        at = os.stat(os.path.join(folder, name)).st_mtime
                    except OSError:
                        continue
                    if at > newest:
                        kind = "Claude Code" if ".claude" in root.parts else "Codex"
                        newest, where = at, f"a {kind} session ({Path(folder).relative_to(root).parts[0] if Path(folder) != root else name})"
    return newest, where


def _idle():
    """Seconds since a key or the mouse was touched, or None when Windows can't say."""
    import activity
    return activity._idle_seconds()


def _work(now, saved):
    """(the latest moment work was seen while the mode was on or None, what it was). Jarvis's own running work
    counts as now; an agent session elsewhere counts from when its log was last written."""
    at, what = saved.get("work_at"), saved.get("work") or ""
    working = _working()
    if working:
        at, what = now, "; ".join(working)
    newest, where = _newest_log()
    if newest > (saved.get("at") or 0) + OWN_REPLY and newest > (at or 0):
        at, what = min(newest, now), where
    return at, what


def _kept_awake(wait=8):
    """Windows was told the system is needed. The watcher's thread tells it (it only counts for the thread that
    asks), within one look of the mode going on."""
    deadline = time.monotonic() + wait
    while _watching[0] and _kept[0] is not True and time.monotonic() < deadline:
        time.sleep(.2)
    return _kept[0] is True


def _working():
    import tools
    return tools.running_work()


def status():
    on, since = _look()
    if on is None:
        return ("Night work mode is unknown: Home Assistant didn't answer, or doesn't have its switch "
                f"({SWITCH}). " + RULE)
    when = work = ""
    if on and since:
        when = " since " + time.strftime("%I:%M %p", time.localtime(since)).lstrip("0")
    saved = _read()
    if on and saved.get("on"):
        at, what = _work(_clock(), saved)
        if saved.get("handed"):
            work = " The work was done, so night mode was switched on and the PC is going to sleep."
        elif at is None:
            work = " No work has been seen since it went on, so the PC stays awake until the mode ends."
        else:
            work = (f" Work was last seen {max(0, round((_clock() - at) / 60))} minutes ago ({what}); after "
                    f"{QUIET // 60} minutes without any, night mode takes over and the PC sleeps.")
    return f"Night work mode is {'on' + when if on else 'off'}.{work} {RULE}"


def control(action):
    action = str(action or "").strip().lower().replace("turn_", "").replace("turn ", "")
    if action in ("status", ""):
        return status()
    if action not in ("on", "off"):
        raise ValueError("Use on, off or status.")
    want = action == "on"
    with _lock:
        _switch(want)
        if _look()[0] is not want:
            return (f"NOT DONE: Home Assistant did not switch night work mode {action} (its switch is {SWITCH}). "
                    "Nothing else was changed.")
        if not want:
            lines = ["Confirmed: night work mode is off."]
            lines += _restore() if _read().get("on") else ["It was not on here, so nothing else changed."]
            lines.append("The room lights stay as they are.")
            return " ".join(lines)
        lines = ["Night work mode is on.", _room_dark(), *_apply()]
    working = _working()      # outside the lock: the watcher needs it to tell Windows
    newest, where = _newest_log()
    carries = (f"{'; '.join(working)} keep{'s' if len(working) == 1 else ''} running" if working else
               f"{where} was at work {max(0, round((_clock() - newest) / 60))} minutes ago" if _clock() - newest < QUIET
               else "no work is running on it that can be seen from here")
    lines.append(f"Confirmed: the PC stays awake, and {carries}." if _kept_awake() else
                 f"NOT CONFIRMED: Windows was not told to keep the PC awake (the watcher isn't running); {carries}.")
    lines.append(f"Once work has been seen and then {QUIET // 60} minutes pass without any, night mode takes over "
                 "and the PC goes to sleep; if none is ever seen, the PC stays awake. Otherwise it ends when asked, "
                 "five minutes before the morning alarm, or at 9:30 AM at the latest.")
    return " ".join(lines)


# ---------- the watcher ----------

def _awake(on):
    """Tell Windows the system is needed (or no longer). Counts for the calling thread, so the watcher calls it.
    "Needed" is said again on every look: Windows drops a request made before a sleep (see morning_wakeup._stay_awake)."""
    if _kept[0] == on and not on:
        return
    import ctypes
    told = ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | (0x00000001 if on else 0))
    _kept[0] = on if told else None


class Watch:
    """The looks at the switch, one every few seconds: switched on or off on the phone, the alarm coming up,
    the PC having slept. It acts through this module's own pieces, so tests replace those."""

    def __init__(self, clock=time.time, say=None, awake=_awake):
        self.clock, self.awake = clock, awake
        self.say = say or (lambda line: print(line, flush=True))
        self.last = None            # when the look before ended
        self.slept = False
        self.next_work = 0.0        # when to look at what is running again

    def look(self):
        """One look. What was decided ("on", "off", "ended"), or None when nothing was to decide."""
        now = self.clock()
        if self.last is not None and now - self.last >= SLEPT_GAP:
            self.slept = True
        try:
            return self._decide(now)
        finally:
            self.awake(bool(_read().get("on")))
            self.last = self.clock()        # a slow look is not a sleep

    def _decide(self, now):
        with _lock:
            applied = bool(_read().get("on"))
            if not applied:
                self.slept = False
            on, since = _look()
            if on is None:
                return None
            if not on:
                if applied:
                    self.say(f"(Night work mode: off: {' '.join(_restore(now))})")
                    return "off"
                said = _relight(now)
                if said:
                    self.say(f"(Night work mode: {said})")
                return None
            alarm = _alarm(now)
            why = ("the PC has been asleep" if self.slept else
                   "the alarm is five minutes away" if alarm and since is not None and since < alarm - BEFORE_ALARM <= now
                   else "")
            if why:
                _switch(False)
                if _look()[0] is not False:     # not taken: tried again at the next look, nothing undone twice
                    return None
                self.slept = False
                self.say(f"(Night work mode: over, {why}: {' '.join(_restore(now)) if applied else 'nothing was changed here'})")
                return "ended"
            if not applied:
                self.say(f"(Night work mode: on: {' '.join(_apply())})")
                return "on"
            relit = _keep_candle()
            if relit:
                self.say(f"(Night work mode: screen sync had come back: {relit})")
            return self._hand_over(now)

    def _hand_over(self, now):
        """The work is done: night mode takes over. Its switch in Home Assistant is all that is touched; night
        mode sleeps the PC, and that sleep is what ends this mode."""
        if now < self.next_work:
            return None
        self.next_work = now + CHECK_WORK_EVERY
        saved = _read()
        if saved.get("handed"):
            return None
        at, what = _work(now, saved)
        if (at, what) != (saved.get("work_at"), saved.get("work") or ""):
            saved.update(work_at=at, work=what)
            _write(saved)
        if at is None or now - at < QUIET:
            return None
        idle = _idle()
        if idle is not None and idle < QUIET:       # someone is at the keyboard: not yet
            return None
        _home("POST", "/api/services/input_boolean/turn_on", {"entity_id": NIGHT})
        saved["handed"] = now
        _write(saved)
        self.say(f"(Night work mode: no work for {round((now - at) / 60)} minutes (the last was {what}): night mode "
                 "is switched on, so the PC goes to sleep)")
        return "handed over"


def start():
    """Watch the switch, and keep Windows awake while the mode is on. False when Home Assistant isn't configured."""
    import home_assistant
    try:
        home_assistant._config()
    except home_assistant.HomeError:
        return False
    watch, failed = Watch(), [""]

    def loop():
        while True:
            try:
                watch.look()
                failed[0] = ""
            except Exception as error:
                said = f"{type(error).__name__}: {error}"
                if said != failed[0]:       # said once, not every five seconds
                    failed[0] = said
                    print(f"(Night work mode: a look at its switch failed: {said})", flush=True)
            time.sleep(WATCH_EVERY)
    threading.Thread(target=loop, daemon=True, name="night-work").start()
    _watching[0] = True
    return True
