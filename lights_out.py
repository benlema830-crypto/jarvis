"""Lights out when the owner has fallen asleep with them on.

Late at night, when a light in the bedroom is still on, the PC hasn't been touched and Jarvis hasn't been spoken
to for twenty minutes, the room camera looks at the bed (room_camera.bed_state). If it shows the owner lying
still, asleep, on two looks five minutes apart, the room lights go off and so do the desk's (pc_lights: the
backlights, the RGB and the two screens, while any work on the PC carries on). The fan is left alone.

Someone reading in bed or on their phone is "awake" to the camera, and nothing happens. A wrong "asleep" costs one
"lights on"; it does it at most twice a night. "sleep lights off" (room_camera_control) turns the whole thing off.
"""
import datetime
import json
import threading
import time
from pathlib import Path

import presence_greeting

NIGHT_START = datetime.time(22, 0)
NIGHT_END = datetime.time(5, 0)
QUIET_SECONDS = 20 * 60     # no keyboard, mouse or talk with Jarvis for this long
RECHECK_SECONDS = 5 * 60    # the second look that confirms "asleep"
BACKOFF_SECONDS = 15 * 60   # after "awake", "empty" or no answer
MAX_A_NIGHT = 2
POLL_SECONDS = 60
ROOM_LIGHTS = ['light.ceiling_light', 'light.bedroom_lamp']
GLOW = ROOM_LIGHTS + ['light.desk_lights', 'light.monitor_1_oled', 'light.monitor_2']
PATH = Path(__file__).resolve().parent / 'data' / 'lights-out.json'


def enabled():
    import preferences
    return preferences.read().get('sleep_lights', True) is not False


def switch(on):
    import preferences
    preferences.update(sleep_lights=bool(on))
    return ("Confirmed: sleep lights are on. " + RULE) if on else \
        "Confirmed: sleep lights are off. The lights stay as they are when you fall asleep."


RULE = ("Between 10 PM and 5 AM, if the room camera shows the owner asleep in bed with a light still on and the "
        "PC untouched for twenty minutes, the room lights, the desk lights and the screens are switched off.")


def _last():
    try:
        return json.loads(PATH.read_text(encoding='utf-8')).get('last')
    except (OSError, ValueError, AttributeError):
        return None


def status():
    if not enabled():
        return "Sleep lights are off."
    last = _last()
    return "Sleep lights are on. " + RULE + (f" Last done {last['at']}: {last['result']}" if last else "")


def night(now):
    t = now.time()
    return t >= NIGHT_START or t < NIGHT_END


def lights_off():
    """The room lights through Home Assistant, then everything that glows at the desk. What happened, in words."""
    import home_assistant
    import pc_lights
    try:
        home_assistant._api('POST', '/api/services/light/turn_off', {'entity_id': ROOM_LIGHTS})
        room = "room lights off"
    except Exception as e:
        room = f"room lights NOT switched off ({e})"
    try:
        desk = ' '.join(str(pc_lights.control('off', 'all')).split())
    except Exception as e:
        desk = f"desk lights NOT switched off ({e})"
    return f"{room}; {desk}"


def _note(result, now):
    PATH.parent.mkdir(parents=True, exist_ok=True)
    PATH.write_text(json.dumps({'last': {'at': now.strftime('%Y-%m-%d %I:%M %p'), 'result': result[:600]}}),
                    encoding='utf-8')
    print(f"(lights out: the owner was asleep with the lights on; {result[:300]})", flush=True)
    try:
        import hud
        hud.emit('event', text="Lights out: you were asleep with the lights on")
    except Exception:
        pass


class Watch:
    def __init__(self, read_state, bed_state, lights_off, idle_seconds, last_user_turn, enabled=enabled,
                 clock=time.time, note=_note):
        self.read_state, self.bed_state, self.lights_off = read_state, bed_state, lights_off
        self.idle_seconds, self.last_user_turn = idle_seconds, last_user_turn
        self.enabled, self.clock, self.note = enabled, clock, note
        self.night_of, self.done, self.asleep, self.next_look = None, 0, 0, 0.0

    def poll(self):
        """One check. Returns what it found when it looked, 'lights out' when it acted, None when there was no
        reason to look."""
        now_ts = self.clock()
        now = datetime.datetime.fromtimestamp(now_ts)
        night_of = (now - datetime.timedelta(hours=12)).date()   # 10 PM and 2 AM belong to the same night
        if night_of != self.night_of:
            self.night_of, self.done, self.asleep, self.next_look = night_of, 0, 0, 0.0
        if not night(now) or self.done >= MAX_A_NIGHT or not self.enabled():
            self.asleep = 0
            return None
        if now_ts < self.next_look:
            return None
        idle = self.idle_seconds()
        if idle is None or idle < QUIET_SECONDS or now_ts - (self.last_user_turn() or 0) < QUIET_SECONDS:
            self.asleep = 0
            return None         # up and about
        if self.read_state(presence_greeting.PERSON).get('state') != 'home':
            return None
        if not any(self._on(light) for light in GLOW):
            self.asleep = 0
            return None         # already dark
        state = self.bed_state()
        if state != 'asleep':
            self.asleep, self.next_look = 0, now_ts + BACKOFF_SECONDS
            return state or 'the camera could not say'
        self.asleep += 1
        if self.asleep < 2:
            self.next_look = now_ts + RECHECK_SECONDS
            return 'asleep, to be confirmed'
        self.done, self.asleep, self.next_look = self.done + 1, 0, now_ts + BACKOFF_SECONDS
        self.note(self.lights_off(), now)
        return 'lights out'

    def _on(self, light):
        try:
            return self.read_state(light).get('state') == 'on'
        except Exception:
            return False


def start(last_user_turn):
    """Watch for the owner asleep with the lights on. False when Home Assistant isn't configured."""
    import home_assistant
    import room_camera
    try:
        home_assistant._config()
    except home_assistant.HomeError:
        return False
    try:
        import activity
        idle = activity._idle_seconds
    except Exception:
        return False   # without the PC's idle time it can't tell asleep from working
    watch = Watch(lambda entity: home_assistant._api('GET', f'/api/states/{entity}'), room_camera.bed_state,
                  lights_off, idle, last_user_turn)

    def loop():
        while True:
            try:
                watch.poll()
            except Exception:
                pass
            time.sleep(POLL_SECONDS)
    threading.Thread(target=loop, daemon=True, name='lights-out').start()
    return True
