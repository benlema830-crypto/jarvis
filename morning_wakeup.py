"""Weekday wake-up at 6:40: an alarm tone on the bedroom speaker, then Jarvis's morning briefing.

The routine, in order (ROUTINE below is the summary Jarvis gives when asked):
  1. 6:35 Home Assistant wakes the PC over Wi-Fi (automation "Jarvis: wake the PC for the morning
     alarm", weekdays, only when the owner's phone is home).
  2. 6:40 the box fan goes off and the bedroom lights (ceiling group + lamp) come on. Until 7:10 the
     presence automations leave them that way (scripts/bedroom_morning_window.py).
  3. Jarvis reconnects the Bose (sleep drops Bluetooth) and makes it the Windows default output. The alarm
     tone and the briefing play on it. If the Bose can't be reached they play on the PC's default output
     and the owner's iPhone gets an alert, so the alarm can't go unheard.
  4. When the briefing ends, Spotify plays preferences "morning_music" (the "Jarvis Morning" playlist)
     on the default output, so on the Bose when it connected.
  5. Every 3 minutes (up to 5 times) a nudge, until they talk to Jarvis, touch the PC or leave the room. Before
     each nudge the room camera looks at the bed (room_camera.bed_state): an empty bed, seen twice, ends the
     nudges, and a body still in it is told to Jarvis so he can say he sees it. No camera, no change.
Each run's results are saved in data/morning-wakeup.json ("last_run") and shown by self_check.
"""
import datetime
import json
import os
import threading
import time
from pathlib import Path

import presence_greeting

WAKE_AT = datetime.time.fromisoformat(os.getenv('JARVIS_WAKE_AT', '06:40'))  # override only for a rehearsal
DAYS = range(0, 5)               # Monday-Friday
LATE_LIMIT_MINUTES = 30          # PC woke later than this: skip rather than alarm at a random time
FOLLOWUP_MINUTES = 3
MAX_FOLLOWUPS = 5
LEFT_ROOM_SECONDS = 120          # the room empty this long counts as up
FAN = 'fan.bedroom_fan'
LIGHTS = ['light.ceiling_light', 'light.bedroom_lamp']
PHONE = 'mobile_app_jarvis'      # Home Assistant notify service for the owner's iPhone
ROUTINE = ("Weekdays (Mon-Fri) at 6:40: Home Assistant wakes the PC at 6:35 if the phone is home; then the fan "
           "turns off and stays off until 7:10 unless asked for, the bedroom lights turn on, Jarvis reconnects the "
           "Bose speaker, an alarm tone and the morning briefing play on it (iPhone alert if the Bose can't be "
           "reached), then Spotify plays the Jarvis Morning playlist, with up to five nudges three minutes apart "
           "until the owner is up. Before each nudge the room camera looks at the bed, and an empty bed ends them.")
# After the briefing: preferences "morning_music" is a Spotify link or a music command ("play my Morning
# playlist"); unset means resume whatever Spotify last played.
DEFAULT_MUSIC = 'resume'

PATH = Path(__file__).resolve().parent / 'data' / 'morning-wakeup.json'


def keep_awake_window(now):
    """From 6:30 until the late limit on alarm days: Windows woken over the network sleeps again in ~2 min."""
    start = datetime.datetime.combine(now.date(), WAKE_AT)
    return (now.weekday() in DAYS and
            start - datetime.timedelta(minutes=10) <= now < start + datetime.timedelta(minutes=LATE_LIMIT_MINUTES))


def _stay_awake(on):
    import ctypes
    ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
    ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if on else 0))


def due(now, last_day):
    """True when today's wake-up should fire now. `last_day` is the ISO date it last fired."""
    if now.weekday() not in DAYS or last_day == now.date().isoformat():
        return False
    start = datetime.datetime.combine(now.date(), WAKE_AT)
    return start <= now < start + datetime.timedelta(minutes=LATE_LIMIT_MINUTES)


def wake_prompt(now, briefing):
    return f"""[MORNING WAKE-UP] It's {now.strftime('%A %I:%M %p').replace(' 0', ' ')}. An alarm tone just played on the bedroom speaker to wake the owner; you're the voice that follows it. They're most likely still in bed.

Wake them properly, then give the morning briefing. Open with a short, crisp wake-up line in your own words (vary it day to day: composed, dryly witty, never chirpy). Then, in three or four sentences: the weather and what to wear if it matters, today's calendar and reminders, and anything that finished or is waiting on them. You've switched the fan off and the lights on for them; mention it only in passing if at all. Their morning playlist starts as soon as you finish, so keep it brief.

Briefing data:
{briefing}

Speak as JARVIS, calling them "sir". No tools, no closing question, nothing invented."""


def nudge_prompt(n, now, bed=None):
    tone = ("gentle", "a touch drier", "pointed but polite", "openly amused", "the final, firm word")[min(n, 4)]
    seen = {"asleep": " The room camera shows them still lying in bed; you may let on that you can see it.",
            "awake": " The room camera shows them awake but still in bed; you may let on that you can see it."
            }.get(bed, "")
    return (f"[MORNING WAKE-UP, CHECK {n + 1}] It's {now.strftime('%I:%M %p').lstrip('0')} and the owner still "
            f"hasn't got up since your wake-up call.{seen} Give them one short sentence to get moving. Tone: {tone}. "
            "Don't repeat the briefing or your earlier wording. Speak as JARVIS, calling them \"sir\". No tools.")


class Alarm:
    def __init__(self, put, read_state, call_service, briefing, idle_seconds=None, last_user_turn=None,
                 clock=time.time, speaker_ready=None, bed_state=None):
        self.put, self.read_state, self.call_service = put, read_state, call_service
        self.speaker_ready, self.bed_state = speaker_ready, bed_state
        self.briefing, self.idle_seconds = briefing, idle_seconds
        self.last_user_turn = last_user_turn or (lambda: 0.0)
        self.clock = clock
        self.woke_at = None
        self.followups = 0
        self.empty_since = None
        self.saved = _load()

    def poll(self):
        now_ts = self.clock()
        now = datetime.datetime.fromtimestamp(now_ts)
        if self.woke_at is None:
            if due(now, self.saved.get('last_day')):
                return self._wake(now_ts, now)
            return None
        return self._follow_up(now_ts, now)

    def _wake(self, now_ts, now):
        run = self.saved['last_run'] = {'at': now.isoformat(timespec='seconds')}
        self.saved['last_day'] = now.date().isoformat()
        _save(self.saved)
        try:
            if self.read_state(presence_greeting.PERSON)['state'] != 'home':
                run['result'] = 'skipped: phone not home'
                _save(self.saved)
                return 'not home'
        except Exception:
            pass  # can't tell: better to ring than to let them oversleep
        run['fan'] = self._step('fan', 'turn_off', {'entity_id': FAN})
        run['lights'] = self._step('light', 'turn_on', {'entity_id': LIGHTS, 'brightness_pct': 100})
        ready = True
        if self.speaker_ready:
            try:
                ready = bool(self.speaker_ready())
            except Exception:
                ready = False
        run['speaker'] = 'Bose' if ready else 'Bose NOT connected - played on the PC default output'
        if not ready:
            run['phone_alert'] = self._step('notify', PHONE, {
                'title': 'Good morning - time to get up',
                'message': "Jarvis's alarm is playing, but the Bose speaker isn't connected, so this is the backup.",
                'data': {'push': {'sound': {'name': 'default', 'critical': 1, 'volume': 1.0},
                                  'interruption-level': 'critical'}}})
        try:
            briefing = self.briefing()
        except Exception:
            briefing = 'Unavailable.'
        self.woke_at, self.followups, self.empty_since = now_ts, 0, None
        run['result'] = 'alarm and briefing queued'
        _save(self.saved)
        self.put({'label': 'Morning wake-up', 'alarm': 4, 'output': presence_greeting.SPEAKER,
                  'prompt': wake_prompt(now, briefing), 'after': lambda _: self.play_music()})
        return 'woke'

    def _step(self, domain, service, data):
        try:
            self.call_service(domain, service, data)
            return 'done'
        except Exception as e:
            print(f"(Morning wake-up: {domain}.{service} failed: {e})", flush=True)
            return f'failed: {e}'

    def play_music(self):
        """Start Spotify in the background so the next turn isn't held up while it opens."""
        def run():
            try:
                result = start_music()
            except Exception as e:
                result = f'failed: {e}'
            self.saved.setdefault('last_run', {})['music'] = result
            _save(self.saved)
        threading.Thread(target=run, daemon=True, name='morning-music').start()

    def _up(self, now_ts):
        if self.last_user_turn() > self.woke_at:
            return True
        if self.idle_seconds and self.idle_seconds() < min(60, now_ts - self.woke_at):
            return True  # touched the PC since the wake-up
        try:
            occupied = self._room_occupied()
        except Exception:
            return False
        if occupied:
            self.empty_since = None
            return False
        self.empty_since = self.empty_since or now_ts
        return now_ts - self.empty_since >= LEFT_ROOM_SECONDS

    def _room_occupied(self):
        """Every sensor's answer together when Home Assistant has it; the one presence sensor otherwise. That
        sensor alone loses a sleeper, which used to count as "left the room" and end the nudges."""
        try:
            room = self.read_state(presence_greeting.ROOM)['state']
            if room in ('on', 'off'):
                return room == 'on'
        except Exception:
            pass
        return self.read_state(presence_greeting.SENSOR)['state'] == 'on'

    def _follow_up(self, now_ts, now):
        if self._up(now_ts) or self.followups >= MAX_FOLLOWUPS:
            self.woke_at = None
            return 'up' if self.followups < MAX_FOLLOWUPS else 'gave up'
        if now_ts - self.woke_at < (self.followups + 1) * FOLLOWUP_MINUTES * 60:
            return None
        bed = self._bed(now)
        if bed == 'empty':  # out of bed, though still in the room and not at the PC: getting dressed
            self.woke_at = None
            return 'up'
        self.put({'label': 'Wake-up check', 'alarm': 1, 'output': presence_greeting.SPEAKER,
                  'prompt': nudge_prompt(self.followups, now, bed)})
        self.followups += 1
        return 'nudged'

    def _bed(self, now):
        """What the room camera makes of the bed, kept with the run's results. None without a camera."""
        if not self.bed_state:
            return None
        try:
            bed = self.bed_state()
        except Exception:
            bed = None
        run = self.saved.setdefault('last_run', {})
        seen = f"{now.strftime('%H:%M')} {bed or 'the camera could not say'}"
        run['bed'] = f"{run['bed']}, {seen}" if run.get('bed') else seen
        _save(self.saved)
        return bed


def start_music():
    import music
    import preferences
    command = str(preferences.read().get('morning_music') or DEFAULT_MUSIC)
    if command == 'resume':
        problem = music.perform('resume')
    elif command.startswith('spotify:'):  # a playlist/album link, e.g. the "Jarvis Morning" playlist
        problem = music.perform('play', command)
        if not problem:  # it's ordered easy-to-energetic; shuffle would scramble that
            try:
                import spotify_mcp
                spotify_mcp.api('PUT', '/me/player/shuffle', params={'state': 'false'})
            except Exception:
                pass
    else:
        problem = music.run(command)
    if problem:
        print(f"(Morning music didn't start: {problem})", flush=True)
        return f'failed: {problem}'
    print(f"(Morning music started: {command})", flush=True)
    return f'started {command}'


def describe(state=None):
    """The routine and what happened on its last run, for self_check."""
    state = _load() if state is None else state
    lines = [f"Morning alarm: {ROUTINE}"]
    run = state.get('last_run')
    if run:
        parts = [f"{k} {v}" for k, v in run.items() if k != 'at']
        lines.append(f"Last alarm run {run.get('at', '?')}: " + '; '.join(parts))
    elif state.get('last_day'):
        lines.append(f"Last alarm ran {state['last_day']} (step-by-step results weren't recorded yet).")
    return lines


def _load():
    try:
        saved = json.loads(PATH.read_text(encoding='utf-8'))
        return saved if isinstance(saved, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(state):
    PATH.parent.mkdir(parents=True, exist_ok=True)
    temp = PATH.with_suffix('.tmp')
    temp.write_text(json.dumps(state), encoding='utf-8')
    temp.replace(PATH)


def start(put, briefing, last_user_turn, speaker_ready=None, bed_state=None):
    """Run the weekday alarm in the background. False when Home Assistant isn't configured.
    speaker_ready() says whether the Bose is connected (re-checking Bluetooth devices). bed_state() is the
    room camera's look at the bed before each nudge."""
    import home_assistant
    try:
        home_assistant._config()
    except home_assistant.HomeError:
        return False
    try:
        import activity
        idle = activity._idle_seconds
    except Exception:
        idle = None
    alarm = Alarm(put, lambda entity: home_assistant._api('GET', f'/api/states/{entity}'),
                  lambda domain, service, data: home_assistant._api('POST', f'/api/services/{domain}/{service}', data),
                  briefing, idle, last_user_turn, speaker_ready=speaker_ready, bed_state=bed_state)

    def loop():
        awake = False
        while True:
            try:
                alarm.poll()
                wanted = alarm.woke_at is not None or keep_awake_window(datetime.datetime.now())
                if wanted != awake:  # the execution state belongs to this thread, so set it here
                    _stay_awake(wanted)
                    awake = wanted
            except Exception:
                pass
            time.sleep(10)
    threading.Thread(target=loop, daemon=True, name='morning-wakeup').start()
    return True
