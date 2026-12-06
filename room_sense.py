"""The room camera vouches for someone the presence sensors have lost.

Home Assistant decides "is someone in the bedroom" itself (binary_sensor.bedroom_occupied, made by
scripts/bedroom_room_sense.py): either presence sensor, or the camera's own person detection. All three can miss
a person lying still. So when all three say nobody, the owner's phone is home and a light or the fan is still on
(something Home Assistant is about to switch off), Jarvis takes one look with the camera (room_camera.anyone). If
a person is there he sets input_datetime.bedroom_vouched_until ten minutes ahead, which keeps the room "occupied",
and looks again when that is about to run out. If nobody is there he does nothing and the lights go off as usual.

The vouch runs out by itself, so a Jarvis that has stopped or a sleeping PC can't hold the lights on. Every look
is written to data/room-sense.jsonl (time, what the sensors said, what the camera said), for tuning.
"""
import datetime
import json
import threading
import time
from pathlib import Path

import presence_greeting

FIRST = 'binary_sensor.bedroom_presence_occupancy'
SECOND = 'binary_sensor.bedroom_presence_fp300_occupancy'
CAMERA = 'binary_sensor.e1_pro_person'
VOUCH = 'input_datetime.bedroom_vouched_until'
ROOM = 'binary_sensor.bedroom_occupied'
LIGHTS = ('light.ceiling_light', 'light.bedroom_lamp')
FAN = 'fan.bedroom_fan'
SETTLE_SECONDS = 30         # all clear this long before a look: a flicker isn't worth one
VOUCH_SECONDS = 10 * 60
NOBODY_SECONDS = 10 * 60    # after "nobody", no second look in the same quiet spell before this
RETRY_SECONDS = 3 * 60      # the camera couldn't say (privacy mode, no answer)
POLL_SECONDS = 5
STUCK_SECONDS = 14 * 3600   # the second sensor "occupied" this long without one break is not believed
LOG = Path(__file__).resolve().parent / 'data' / 'room-sense.jsonl'
KEEP_LINES = 2000


def stuck(entity, state, now=None):
    """The second sensor (the FP300, by the bed) sat on "occupied" from 2026-12-02 16:32 for more than three
    days, through whole days with the room empty, while its light and temperature readings kept arriving: its
    presence reports stop under ZHA (others report the same; the fix is awaited upstream). Everything that
    asked "is anyone there" answered yes for those days. So an unbroken "occupied" from it, longer than
    anyone lies in bed, is not believed. Home Assistant's combined sensor has the same rule
    (scripts/bedroom_room_sense.py)."""
    if entity != SECOND or (state or {}).get('state') != 'on':
        return False
    try:
        since = datetime.datetime.fromisoformat(state['last_changed']).timestamp()
    except (KeyError, TypeError, ValueError):
        return False
    return (now or time.time()) - since > STUCK_SECONDS


def _note(now, sensors, seen):
    """One line per look, the oldest dropped past KEEP_LINES."""
    line = json.dumps({'at': datetime.datetime.fromtimestamp(now).isoformat(timespec='seconds'),
                       'sensors': sensors, 'camera': {True: 'person', False: 'nobody'}.get(seen, 'could not say')})
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        lines = LOG.read_text(encoding='utf-8').splitlines()[-KEEP_LINES + 1:] if LOG.is_file() else []
        LOG.write_text('\n'.join(lines + [line]) + '\n', encoding='utf-8')
    except OSError:
        pass
    print(f"(room sense: the sensors saw nobody; the camera says {json.loads(line)['camera']})", flush=True)


class Watcher:
    def __init__(self, read_state, anyone, vouch, clock=time.time, note=_note):
        self.read_state, self.anyone, self.vouch, self.clock, self.note = read_state, anyone, vouch, clock, note
        self.clear_since = None
        self.next_look = 0.0

    def _value(self, entity):
        try:
            value = self.read_state(entity).get('state')
        except Exception:
            return None
        return value if value in ('on', 'off') else None

    def _worth_a_look(self, now):
        """Something Home Assistant would switch off for an empty room is on. At night the fan isn't one: the
        automation leaves it running from 23:00 to 06:40 whatever the sensors say."""
        if any(self._value(light) == 'on' for light in LIGHTS):
            return True
        return not presence_greeting.quiet(datetime.datetime.fromtimestamp(now)) and self._value(FAN) == 'on'

    def poll(self):
        """One check. None when there was no reason to look; otherwise what the camera said."""
        now = self.clock()
        sensors = {name: self._value(entity) for name, entity in (('first', FIRST), ('second', SECOND),
                                                                  ('camera', CAMERA))}
        if 'on' in sensors.values():
            self.clear_since, self.next_look = None, 0.0    # they have him; the next quiet spell starts afresh
            return None
        if sensors['first'] is None and sensors['second'] is None:
            return None                                     # no sensor to second-guess; Home Assistant holds still
        self.clear_since = self.clear_since or now
        if now - self.clear_since < SETTLE_SECONDS or now < self.next_look:
            return None
        try:
            if self.read_state(presence_greeting.PERSON).get('state') != 'home':
                return None
        except Exception:
            return None
        if not self._worth_a_look(now):
            return None
        seen = self.anyone()
        self.note(now, sensors, seen)
        if seen:
            self.vouch(now + VOUCH_SECONDS)
            self.next_look = now + VOUCH_SECONDS - 60       # look again just before the vouch runs out
            return 'person'
        self.next_look = now + (RETRY_SECONDS if seen is None else NOBODY_SECONDS)
        return 'nobody' if seen is False else 'could not say'


def _vouch(until):
    import home_assistant
    home_assistant._api('POST', '/api/services/input_datetime/set_datetime',
                        {'entity_id': VOUCH, 'timestamp': int(until)})


def describe():
    """What the room's sensors say right now, in one sentence, for the brain and self_check."""
    import home_assistant

    def value(entity):
        try:
            return home_assistant._api('GET', f'/api/states/{entity}').get('state')
        except Exception:
            return None
    room = value(ROOM)
    if room is None:
        return "The bedroom's combined sensor can't be read from Home Assistant."
    names = {FIRST: "the first presence sensor", SECOND: "the second presence sensor",
             CAMERA: "the camera's person detection"}
    seeing = [name for entity, name in names.items() if value(entity) == 'on']
    try:
        if stuck(SECOND, home_assistant._api('GET', f'/api/states/{SECOND}')):
            seeing.remove(names[SECOND])
            names[SECOND] += " (stuck on 'occupied' for over 14 hours, so not counted)"
    except Exception:
        pass
    try:
        until = datetime.datetime.fromisoformat(value(VOUCH)).timestamp()
    except (TypeError, ValueError):
        until = 0
    if until > time.time():
        seeing.append(f"my own look with the camera (good for {max(1, round((until - time.time()) / 60))} more minutes)")
    if room == 'on':
        sees = f"{' and '.join(seeing)} see{'s' if len(seeing) == 1 else ''} someone." if seeing else \
            "nothing sees anyone now, and it clears a minute after that."
        return "The bedroom counts as occupied: " + sees
    if room == 'off':
        return "The bedroom counts as empty: neither presence sensor nor the camera sees anyone."
    return "The bedroom's combined sensor is unavailable: neither presence sensor can be read."


def start():
    """Second-guess an empty room with the camera. False when Home Assistant isn't configured."""
    import home_assistant
    import room_camera
    try:
        home_assistant._config()
    except home_assistant.HomeError:
        return False
    def read(entity):
        state = home_assistant._api('GET', f'/api/states/{entity}')
        return {**state, 'state': 'off'} if stuck(entity, state) else state
    watcher = Watcher(read, room_camera.anyone, _vouch)

    def loop():
        while True:
            try:
                watcher.poll()
            except Exception:
                pass  # the Pi is away; try again next poll
            time.sleep(POLL_SECONDS)
    threading.Thread(target=loop, daemon=True, name='room-sense').start()
    return True
