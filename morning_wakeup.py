"""Weekday wake-up, 6:00 unless the owner asked for another time: an alarm tone on the bedroom speaker, then
Jarvis's morning briefing.

The time lives in data/alarm.json: the weekday time, and changes for single days (another time, or no alarm).
set_alarm() changes it, and everything that needs the time asks wake_time() or around(): this routine, the
PC's wake-up in Home Assistant (sync_pc_wake) and the night display (night_dash.py).

The routine, in order (ROUTINE below is the summary Jarvis gives when asked):
  1. Five minutes before, Home Assistant wakes the PC over Wi-Fi (automation "Jarvis: wake the PC for the
     morning alarm", only when the owner's phone is home).
  2. At the alarm the box fan goes off and the bedroom lights (ceiling group + lamp) come on. On weekdays from
     6:00 to 7:10 the presence automations leave them that way (scripts/bedroom_morning_window.py; that window
     is fixed in Home Assistant and does not move with the alarm).
  3. Jarvis reconnects the Bose (sleep drops Bluetooth) and makes it the Windows default output, starting in
     the minutes before the alarm so the speaker is already up when it rings (prepare). The alarm tone and the
     briefing play on it, with the speaker turned up to at least WAKE_VOLUME. If the Bose can't be reached
     they play on the PC's default output and the owner's iPhone gets an alert, so the alarm can't go unheard.
     Since 2026-12-04, when the projector is on, the alarm tone, the briefing and the nudges play on the
     projector's own speakers instead (the Bose "has been having a lot of trouble"), and the wall shows the
     morning screen while Jarvis talks. The projector off or unplugged: the Bose, as before. The music after
     the briefing still plays on the PC's default output.
  4. When the briefing ends, Spotify plays preferences "morning_music" (the "Jarvis Morning" playlist)
     on the default output, so on the Bose when it connected.
  5. Every 3 minutes (up to 5 times) a nudge, until they talk to Jarvis, touch the PC or leave the room. Each
     nudge rings the tone longer and louder than the one before. Before each nudge the room camera looks at
     the bed (room_camera.bed_state): an empty bed, seen twice, ends the nudges, and a body still in it is
     told to Jarvis so he can say he sees it. While the camera still sees them in bed the nudges carry on
     past the fifth, up to MAX_IN_BED. Seen asleep, the lights are switched on again, the speaker is turned
     up a step each time, and from the third nudge the iPhone gets an alert. The speaker's volume is put
     back when the wake-up ends. No camera: five nudges, as before.
  6. The alarm checks that it is heard (asked for 2026-12-08). That morning every step above was recorded as
     done and the owner heard nothing at all, not the tone, the briefing or the music, until they unlocked the PC
     two hours later; music was playing from then on. Tried the same day with the owner in the room: Spotify,
     already open or freshly opened, is heard with the PC locked and with the screens off as well, so the lock
     alone is not the cause. What silenced a PC that Home Assistant had woken from sleep with nobody there was
     not found; the owner did not want the PC put to sleep for a test that day. So the alarm now listens for
     itself: the room camera's microphone reads the room just before the ring and for two minutes after it
     (listen), and a room that did not get louder sends the iPhone a critical alert and records what the PC's
     outputs were doing. After the play command, start_music reads back what Spotify says and where Windows is
     sending its sound. The record also keeps what the speaker's volume was before the wake-up, and when and why
     the wake-up ended, because the volume is put back then and the music carries on at it. HEARD_DB is a guess
     until a real alarm has been measured: the tone measured about 17 dB above music on 2026-12-03.
Each run's results are saved in data/morning-wakeup.json ("last_run") and shown by self_check.
"""
import datetime
import json
import os
import threading
import time
from pathlib import Path

import presence_greeting

STANDING = datetime.time(6, 0)   # the weekday alarm until the owner asks for another time (6:40 until 2026-12-03)
REHEARSAL = os.getenv('JARVIS_WAKE_AT')  # a rehearsal: ring at this time today, whatever is saved
DAYS = range(0, 5)               # Monday-Friday
PC_WAKE_MINUTES = 5              # Home Assistant wakes the PC this long before the alarm
PC_WAKE_AUTOMATION = 'jarvis_morning_wake_pc'
LATE_LIMIT_MINUTES = 30          # PC woke later than this: skip rather than alarm at a random time
FOLLOWUP_MINUTES = 3
MAX_FOLLOWUPS = 5
MAX_IN_BED = 10                  # nudges while the room camera still sees the owner in bed (30 minutes)
RING = (6, 0.7)                  # the alarm tone: how many rounds, and how loud the last one is (1.0 is full)
WAKE_VOLUME = 0.7                # the speaker's own volume is raised to at least this for the alarm
PHONE_AFTER = 2                  # still asleep at this nudge (counted from 0): the iPhone gets an alert too
PREPARE_SECONDS = (90, 300)      # the speaker is reconnected this long before the alarm
LEFT_ROOM_SECONDS = 120          # the room empty this long counts as up
HEARD_DB = 8                     # the room this much louder than just before the ring counts as heard (a guess, see 6.)
LISTEN = (12, 8)                 # after the ring: how many readings of the room, and the seconds between them
MUSIC_SETTLE = 6                 # seconds after the play command before Spotify is asked what it is doing
SPOTIFY = 'Spotify.exe'
FAN = 'fan.bedroom_fan'
LIGHTS = ['light.ceiling_light', 'light.bedroom_lamp']
PHONE = 'mobile_app_jarvis'      # Home Assistant notify service for the owner's iPhone
ROUTINE = ("Weekdays (Mon-Fri), at 6:00 unless the owner asked for another time (set_alarm changes the time, moves "
           "one day or skips one): Home Assistant wakes the PC five minutes before if the phone is home; then the fan "
           "turns off, the bedroom lights turn on, Jarvis reconnects the "
           "Bose speaker, an alarm tone and the morning briefing play on it (iPhone alert if the Bose can't be "
           "reached), then Spotify plays the Jarvis Morning playlist, with up to five nudges three minutes apart "
           "until the owner is up, each one louder. Before each nudge the room camera looks at the bed: an empty bed ends "
           "them, and while it still sees the owner in bed they carry on, up to ten, with the lights switched back "
           "on, the speaker turned up and an alert to the iPhone. The alarm also listens for itself through the room "
           "camera's microphone: if the room is no louder after the ring than before it, the iPhone gets an alert, "
           "and the run's record says what was heard and where the PC's sound was going.")
# After the briefing: preferences "morning_music" is a Spotify link or a music command ("play my Morning
# playlist"); unset means resume whatever Spotify last played.
DEFAULT_MUSIC = 'resume'

PATH = Path(__file__).resolve().parent / 'data' / 'morning-wakeup.json'


def _clock(text):
    """'06:00', '6:00', '6', '6am', '6:30 PM' as a time; None when it isn't one."""
    import re
    found = re.fullmatch(r'\s*(\d{1,2})(?::(\d{2}))?(?::\d{2})?\s*([ap])?\.?m?\.?\s*', str(text or '').lower())
    if not found:
        return None
    hour, minute, half = int(found[1]), int(found[2] or 0), found[3]
    if half:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if half == 'p' else 0)
    return datetime.time(hour, minute) if hour < 24 and minute < 60 else None


def settings():
    """What the owner has asked for: {'time': a time, or None for no weekday alarm; 'once': {date: time or None}}."""
    try:
        saved = json.loads(PATH.with_name('alarm.json').read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        saved = {}
    saved = saved if isinstance(saved, dict) else {}
    standing = None if saved.get('time') == 'off' else _clock(saved.get('time')) or STANDING
    once = {}
    for day, value in (saved.get('once') or {}).items() if isinstance(saved.get('once'), dict) else ():
        try:
            day = datetime.date.fromisoformat(day)
        except (TypeError, ValueError):
            continue
        if value == 'off' or _clock(value):
            once[day] = _clock(value)
    return {'time': standing, 'once': once}


def _keep(saved):
    path = PATH.with_name('alarm.json')
    path.parent.mkdir(parents=True, exist_ok=True)
    words = lambda at: at.strftime('%H:%M') if at else 'off'
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps({'time': words(saved['time']),
                                'once': {day.isoformat(): words(at) for day, at in sorted(saved['once'].items())}},
                               indent=1), encoding='utf-8')
    temp.replace(path)


def wake_time(day, saved=None):
    """When the alarm rings on `day` (a date): a time, or None on a day without one."""
    if REHEARSAL:
        return datetime.time.fromisoformat(REHEARSAL) if day.weekday() in DAYS else None
    saved = settings() if saved is None else saved
    if day in saved['once']:
        return saved['once'][day]
    return saved['time'] if day.weekday() in DAYS else None


def around(now):
    """The alarm either side of `now` (a local datetime): the last one, the next one, and today's if today has one."""
    saved, found = settings(), {'prev': None, 'next': None}
    for step, key in ((-1, 'prev'), (1, 'next')):
        for away in range(0, 9):
            day = now.date() + datetime.timedelta(days=away * step)
            at = wake_time(day, saved)
            alarm = at and datetime.datetime.combine(day, at)
            if alarm and (alarm > now if step > 0 else alarm <= now):
                found[key] = alarm
                break
    today = wake_time(now.date(), saved)
    found['today'] = datetime.datetime.combine(now.date(), today) if today else None
    return found


def _said(alarm):
    return alarm.strftime('%A %b %d, %I:%M %p').replace(' 0', ' ')


def plan(now=None):
    """The alarms as they stand, in a sentence or two: the next one, and the weekday time if that differs."""
    now = now or datetime.datetime.now()
    saved, coming = settings(), around(now)['next']
    usual = saved['time'].strftime('%I:%M %p').lstrip('0') if saved['time'] else None
    lines = [f"Next alarm: {_said(coming)}." if coming else "No alarm in the next week."]
    if coming and coming.date() in saved['once']:
        lines.append(f"That is a one-day change; weekdays are otherwise {usual}." if usual else
                     "That is a one-day alarm; there is no weekday alarm otherwise.")
    elif not usual:
        lines.append("The weekday alarm is switched off.")
    skipped = sorted(day for day, at in saved['once'].items() if at is None and day >= now.date())
    if skipped:
        lines.append("No alarm on " + ", ".join(day.strftime('%A %b %d').replace(' 0', ' ') for day in skipped) + ".")
    return ' '.join(lines)


def set_alarm(time_of_day='', day='', off=False, now=None, api=None):
    """Change the alarm and say what now stands. time_of_day: '06:00'. day: '' for every weekday from now on,
    'next' for only the next time that hour comes round (with off: only the next alarm), or one date
    'YYYY-MM-DD'. off: no alarm (for that day, or with day '' no weekday alarm at all). Raises ValueError on a
    time or date it can't read."""
    now = now or datetime.datetime.now()
    saved = settings()
    at = None if off else _clock(time_of_day)
    if not off and at is None:
        raise ValueError(f"I can't read {time_of_day!r} as a time. Give it as HH:MM, like 06:00.")
    if not day:
        saved['time'] = at
    else:
        if day == 'next':
            coming = around(now)['next']
            if off:
                if not coming:
                    raise ValueError('There is no alarm coming up to skip.')
                target = coming.date()
            else:
                target = now.date() if datetime.datetime.combine(now.date(), at) > now else now.date() + datetime.timedelta(days=1)
        else:
            try:
                target = datetime.date.fromisoformat(day)
            except ValueError:
                raise ValueError(f"I can't read {day!r} as a date. Give it as YYYY-MM-DD.") from None
            if target < now.date():
                raise ValueError(f'{target.isoformat()} has already passed.')
        saved['once'][target] = at
    saved['once'] = {d: t for d, t in saved['once'].items() if d >= now.date()   # past days, and changes that change nothing
                     and t != (saved['time'] if d.weekday() in DAYS else None)}
    _keep(saved)
    try:
        pc = sync_pc_wake(now, api)
    except Exception as e:
        pc = (f"But Home Assistant could not be told ({e}), so the PC may still be asleep at that time: it is "
              "woken at the old time. Leave the PC awake, or try again.")
    return f"Saved. {plan(now)} {pc}"


def sync_pc_wake(now=None, api=None):
    """Point Home Assistant's "wake the PC" automation at five minutes before each alarm of the coming week.
    Called when the alarm changes, when Jarvis starts and after each alarm rings, so a one-day change is in
    place for its day and gone again after it."""
    if api is None:
        import home_assistant
        api = home_assistant._api
    now = now or datetime.datetime.now()
    saved, names, by_time = settings(), ('mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'), {}
    for away in range(0, 8):
        day = now.date() + datetime.timedelta(days=away)
        at = wake_time(day, saved)
        alarm = at and datetime.datetime.combine(day, at)
        if alarm and alarm > now:
            wake = alarm - datetime.timedelta(minutes=PC_WAKE_MINUTES)
            days = by_time.setdefault(wake.strftime('%H:%M:00'), [])
            if names[wake.weekday()] not in days:
                days.append(names[wake.weekday()])
    if not by_time:
        return 'No alarm is coming up, so the PC wake-up in Home Assistant was left as it was.'
    endpoint = '/api/config/automation/config/' + PC_WAKE_AUTOMATION
    config = api('GET', endpoint)
    triggers = [{'trigger': 'time', 'at': at, 'weekday': sorted(days, key=names.index)} for at, days in sorted(by_time.items())]
    said = '; '.join(f"{t['at'][:5]} {', '.join(t['weekday'])}" for t in triggers)
    if config.get('triggers') == triggers:
        return f'Home Assistant already wakes the PC for it ({said}).'
    config = dict(config, triggers=triggers, description=(
        f'Five minutes before each Jarvis morning alarm of the coming week ({said}), so Jarvis (on the PC) is up '
        'for it. Jarvis rewrites the times whenever the alarm changes (morning_wakeup.sync_pc_wake). Harmless if '
        'the PC is already awake.'))
    api('POST', endpoint, config)
    if api('GET', endpoint).get('triggers') != triggers:
        raise RuntimeError('the automation read back differently after saving')
    return f'Home Assistant will wake the PC for it ({said}).'


def keep_awake_window(now):
    """From ten minutes before the alarm until the late limit: Windows woken over the network sleeps again in ~2 min."""
    at = wake_time(now.date())
    if not at:
        return False
    start = datetime.datetime.combine(now.date(), at)
    return start - datetime.timedelta(minutes=10) <= now < start + datetime.timedelta(minutes=LATE_LIMIT_MINUTES)


def _stay_awake(on):
    """Tell Windows the system is needed (or no longer), for the calling thread. Said again every loop while needed.
    On 2026-12-08 a try-out alarm (18:40) had the PC woken by Home Assistant at 18:35, and Windows put it back to
    sleep as idle at 18:40:12, four seconds into the ring; it rang in full only when the owner touched the PC at
    18:49. The request had been made at 18:30, before the PC slept, and only once. Measured the same evening: a
    request made before a sleep is gone after the wake (Windows' combined state read 0 just after a timer woke the
    PC, with this request and Jarvis's own made before it), and the same request made again read 1 at once."""
    import ctypes
    ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
    ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if on else 0))


def due(now, last_day, last_at=None):
    """True when today's wake-up should fire now. `last_day` is the ISO date it last fired and `last_at` the
    moment: an alarm set for later the same day (a try-out in the evening) still rings."""
    at = wake_time(now.date())
    if not at:
        return False
    start = datetime.datetime.combine(now.date(), at)
    if last_day == now.date().isoformat():
        try:
            if datetime.datetime.fromisoformat(last_at) >= start:
                return False
        except (TypeError, ValueError):
            return False
    return start <= now < start + datetime.timedelta(minutes=LATE_LIMIT_MINUTES)


def wake_prompt(now, briefing):
    return f"""[MORNING WAKE-UP] It's {now.strftime('%A %I:%M %p').replace(' 0', ' ')}. An alarm tone just played on the bedroom speaker to wake the owner; you're the voice that follows it. They're most likely still in bed.

Wake them properly, then give the morning briefing. Open with a short, crisp wake-up line in your own words (vary it day to day: composed, dryly witty, never chirpy). Then, in three or four sentences: the weather and what to wear if it matters, today's calendar and reminders, and anything that finished or is waiting on them. You've switched the fan off and the lights on for them; mention it only in passing if at all. Their morning playlist starts as soon as you finish, so keep it brief.

Briefing data:
{briefing}

Speak as JARVIS, calling them "sir". No tools, no closing question, nothing invented."""


def nudge_prompt(n, now, bed=None):
    tone = ("gentle", "a touch drier", "pointed but polite", "openly amused", "the final, firm word",
            "blunt and brief: they slept through your last call")[min(n, 5)]
    seen = {"asleep": " The room camera shows them still lying in bed; you may let on that you can see it.",
            "awake": " The room camera shows them awake but still in bed; you may let on that you can see it."
            }.get(bed, "")
    return (f"[MORNING WAKE-UP, CHECK {n + 1}] It's {now.strftime('%I:%M %p').lstrip('0')} and the owner still "
            f"hasn't got up since your wake-up call.{seen} Give them one short sentence to get moving. Tone: {tone}. "
            "Don't repeat the briefing or your earlier wording. Speak as JARVIS, calling them \"sir\". No tools.")


class Alarm:
    def __init__(self, put, read_state, call_service, briefing, idle_seconds=None, last_user_turn=None,
                 clock=time.time, speaker_ready=None, bed_state=None, after_ring=None, speaker_volume=None,
                 wake_output=None, on_wake=None, room_sound=None, pc_sound=None):
        self.put, self.read_state, self.call_service = put, read_state, call_service
        self.room_sound = room_sound     # () -> how loud the room is in dB through the camera's microphone, or None
        self.pc_sound = pc_sound         # () -> one line saying what each of the PC's outputs is set to
        self.quiet, self.listener, self.sleep = None, None, time.sleep
        self.wake_output = wake_output   # () -> another speaker to wake them on (the projector's, when it is on), or ""
        self.on_wake = on_wake           # called as the alarm rings: the wall shows the morning
        self.output = presence_greeting.SPEAKER
        self.speaker_ready, self.bed_state, self.after_ring = speaker_ready, bed_state, after_ring
        self.speaker_volume = speaker_volume   # (at_least=) turns the speaker up and returns where it was; (level=) sets it
        self.volume_before, self.in_bed, self.prepared = None, False, None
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
            if due(now, self.saved.get('last_day'), (self.saved.get('last_run') or {}).get('at')):
                return self._wake(now_ts, now)
            return None
        return self._follow_up(now_ts, now)

    def prepare(self):
        """In the minutes before the alarm, bring the speaker up, so it is already playing when the alarm rings.
        Reconnecting takes about 25 seconds from a sleeping PC; on 2026-12-03 that was one second longer than
        the alarm waited, and the tone went out on a link four seconds old. True when it tried."""
        now = datetime.datetime.fromtimestamp(self.clock())
        at = wake_time(now.date())
        alarm = at and datetime.datetime.combine(now.date(), at)
        if not at or not self.speaker_ready or self.woke_at is not None or self.prepared == alarm:
            return False
        ahead = (alarm - now).total_seconds()
        if not PREPARE_SECONDS[0] <= ahead <= PREPARE_SECONDS[1]:
            return False
        try:
            if self.speaker_ready():
                self.prepared = alarm   # the alarm, not the day: a second one the same day gets its own
            print(f"(Alarm: {ahead / 60:.0f} min to go, the speaker is "
                  f"{'up' if self.prepared == alarm else 'not answering yet'})", flush=True)
        except Exception as e:
            print(f"(Alarm: the speaker could not be brought up ahead of time: {e})", flush=True)
        return True

    def _louder(self, at_least):
        """Turn the speaker up to at least this, remembering where it was the first time."""
        if not self.speaker_volume:
            return
        try:
            before = self.speaker_volume(at_least=at_least)
            if self.volume_before is None and before is not None:
                self.volume_before = before
                self.saved.setdefault('last_run', {})['speaker_was'] = f"{before:.0%} before the wake-up"
        except Exception as e:
            print(f"(Morning wake-up: the speaker's volume could not be raised: {e})", flush=True)

    def _end(self, result):
        """The wake-up is over: the speaker goes back to the volume it had."""
        self.woke_at, self.in_bed = None, False
        ended = f"{datetime.datetime.fromtimestamp(self.clock()):%H:%M} {result}"
        if self.speaker_volume and self.volume_before is not None:
            try:
                self.speaker_volume(level=self.volume_before)
                ended += f", the speaker back at {self.volume_before:.0%} (the music carries on at that)"
            except Exception:
                pass
        self.volume_before = None
        self.saved.setdefault('last_run', {})['ended'] = ended
        _save(self.saved)
        print(f"(Morning wake-up over: {ended})", flush=True)
        return result

    def _room_level(self):
        try:
            return self.room_sound()
        except Exception:
            return None

    def listen(self, sleep=None):
        """Is the alarm heard in the room? Reads the room through the camera's microphone until it is HEARD_DB
        louder than it was just before the ring, for about two minutes. Never heard: the iPhone gets a critical
        alert, and what the PC's outputs were doing is kept with the run. The answer, also saved as "heard"."""
        run = self.saved.setdefault('last_run', {})
        sleep = sleep or self.sleep
        loudest = None
        if self.quiet is not None:
            for n in range(LISTEN[0]):
                sleep(LISTEN[1])
                level = self._room_level()
                if n == 0 or level is None:      # the first reading only starts the stream again
                    continue
                loudest = level if loudest is None else max(loudest, level)
                if loudest - self.quiet >= HEARD_DB:
                    break
        if self.quiet is None or loudest is None:
            run['heard'] = "not checked: the room camera's microphone gave no reading"
        elif loudest - self.quiet >= HEARD_DB:
            run['heard'] = (f"Confirmed: the room got {loudest - self.quiet:.0f} dB louder "
                            f"({self.quiet:.0f} dB before the ring, {loudest:.0f} dB after)")
        else:
            run['heard'] = (f"NOT CONFIRMED: the room stayed as quiet as before the ring "
                            f"({self.quiet:.0f} dB before, {loudest:.0f} dB at its loudest after)")
            if self.pc_sound:
                try:
                    run['pc_sound'] = str(self.pc_sound())
                except Exception as e:
                    run['pc_sound'] = f"could not be read: {e}"
            if 'phone_alert' not in run:     # not twice in a minute; a sleeper's own alert still comes later
                run['heard_alert'] = self._phone("Jarvis's alarm is playing on the PC, but the room camera can't "
                                                 "hear it, so this is the backup.")
        _save(self.saved)
        print(f"(Alarm heard in the room? {run['heard']})", flush=True)
        return run['heard']

    def _phone(self, message):
        return self._step('notify', PHONE, {
            'title': 'Good morning - time to get up', 'message': message,
            'data': {'push': {'sound': {'name': 'default', 'critical': 1, 'volume': 1.0},
                              'interruption-level': 'critical'}}})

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
        warm = None
        if self.room_sound:      # start the camera's stream now, so the quiet reading below is quick and fresh
            warm = threading.Thread(target=self._room_level, daemon=True, name='alarm-ear')
            warm.start()
        run['fan'] = self._step('fan', 'turn_off', {'entity_id': FAN})
        run['lights'] = self._step('light', 'turn_on', {'entity_id': LIGHTS, 'brightness_pct': 100})
        ready = True
        if self.speaker_ready:
            try:
                ready = bool(self.speaker_ready())
            except Exception:
                ready = False
        self.output = presence_greeting.SPEAKER
        if self.wake_output:
            try:
                self.output = self.wake_output() or self.output
            except Exception as e:
                print(f"(Morning wake-up: the projector's speakers could not be checked: {e})", flush=True)
        elsewhere = self.output != presence_greeting.SPEAKER
        run['speaker'] = 'Bose' if ready else 'Bose NOT connected' + ('' if elsewhere else ' - played on the PC default output')
        if elsewhere:
            run['voice'] = self.output
        if not ready and not elsewhere:
            run['phone_alert'] = self._phone(
                "Jarvis's alarm is playing, but the Bose speaker isn't connected, so this is the backup.")
        else:
            self._louder(WAKE_VOLUME)
        try:
            briefing = self.briefing()
        except Exception:
            briefing = 'Unavailable.'
        self.woke_at, self.followups, self.empty_since, self.in_bed = now_ts, 0, None, False
        run['result'] = 'alarm and briefing queued'
        _save(self.saved)
        if self.after_ring:   # a one-day change for today is done with: the PC's wake-up goes back to the usual
            threading.Thread(target=self.after_ring, daemon=True, name='alarm-pc-wake').start()
        if self.on_wake:
            try:
                self.on_wake()
                run['wall'] = 'morning screen'
            except Exception as e:
                run['wall'] = f'failed: {e}'
            _save(self.saved)
        self.quiet = None
        if warm:                 # the room as it is with the fan off and nothing playing yet
            warm.join(30)
            self.quiet = self._room_level()
        self.put({'label': 'Morning wake-up', 'alarm': RING[0], 'alarm_peak': RING[1],
                  'output': self.output, 'prompt': wake_prompt(now, briefing),
                  'after': lambda _: self.play_music()})
        if self.room_sound:
            self.listener = threading.Thread(target=self.listen, daemon=True, name='alarm-listen')
            self.listener.start()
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
        # Five nudges, then quiet, used to be the rule whatever the camera saw: on 2026-12-03 it saw the owner
        # asleep at all five and the alarm stopped at 6:15 with them still in bed.
        limit = MAX_IN_BED if self.in_bed else MAX_FOLLOWUPS
        if self._up(now_ts) or self.followups >= limit:
            return self._end('up' if self.followups < limit else 'gave up')
        if now_ts - self.woke_at < (self.followups + 1) * FOLLOWUP_MINUTES * 60:
            return None
        bed = self._bed(now)
        if bed == 'empty':  # out of bed, though still in the room and not at the PC: getting dressed
            return self._end('up')
        n = self.followups
        self.in_bed = bed in ('asleep', 'awake')
        if bed == 'asleep':
            self._asleep(n)
        self.put({'label': 'Wake-up check', 'alarm': min(n + 2, RING[0]), 'alarm_peak': min(0.5 + 0.1 * n, 0.8),
                  'output': self.output, 'prompt': nudge_prompt(n, now, bed)})
        self.followups += 1
        return 'nudged'

    def _asleep(self, n):
        """The camera still sees them asleep: lights on again (they may have been switched off half awake),
        the speaker up a step, and from the third nudge the iPhone too, once."""
        run = self.saved.setdefault('last_run', {})
        run['lights_again'] = self._step('light', 'turn_on', {'entity_id': LIGHTS, 'brightness_pct': 100})
        self._louder(min(WAKE_VOLUME + 0.1 * (n + 1), 1.0))
        if n >= PHONE_AFTER and 'phone_alert' not in run:
            run['phone_alert'] = self._phone("Jarvis's alarm has been going for a while and the room camera "
                                             "still sees you asleep.")
        _save(self.saved)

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
    said = spotify_says()
    if said.startswith('NOT'):   # the play command was taken and nothing plays: once more, as a person would
        retry = music.perform('play', command) if command.startswith('spotify:') else music.perform('resume')
        said = spotify_says() + (f' (after a second try; that one said: {retry})' if retry else ' (after a second try)')
    result = f'started {command}; {said}'
    print(f"(Morning music {result})", flush=True)
    return result


def spotify_says(settle=MUSIC_SETTLE, sleep=time.sleep):
    """A few seconds after the play command: what Spotify says it is doing, and where Windows is sending its
    sound. "Confirmed: ..." only when both agree that music is leaving the PC. Whether the room hears it is the
    alarm's own listening (Alarm.listen): Windows' meter still moves with the speaker at 3% or switched off."""
    import sound
    import spotify_mcp
    sleep(settle)
    try:
        now = spotify_mcp.dispatch('spotify_playback', {})
        if not now.get('is_playing'):
            sleep(settle)    # a Spotify that has just opened says "nothing" for a few seconds first
            now = spotify_mcp.dispatch('spotify_playback', {})
    except Exception as e:
        return f'NOT CONFIRMED: Spotify could not be asked ({e})'
    if not now.get('is_playing'):
        return 'NOT CONFIRMED: Spotify says nothing is playing'
    playing = f"Spotify says \"{(now.get('item') or {}).get('name', '?')}\" is playing on {(now.get('device') or {}).get('name', '?')}"
    try:
        outputs = [o for o in sound.from_program(SPOTIFY) if o['peak'] > 0]
    except Exception as e:
        return f'NOT CONFIRMED: {playing}, but Windows could not be asked where its sound goes ({e})'
    if not outputs:
        return f'NOT CONFIRMED: {playing}, but no sound from it is reaching any of the PC\'s outputs'
    where = ', '.join(f"{o['name']} at {o['volume']}%" + (' MUTED' if o['muted'] else '') for o in outputs)
    return f'Confirmed: {playing}, and its sound is going to {where}'


def describe(state=None):
    """The routine and what happened on its last run, for self_check."""
    state = _load() if state is None else state
    lines = [f"Morning alarm: {ROUTINE}", plan()]
    run = state.get('last_run')
    if run:
        parts = [f"{k} {v}" for k, v in run.items() if k != 'at']
        lines.append(f"Last alarm run {run.get('at', '?')}: " + '; '.join(parts))
    elif state.get('last_day'):
        lines.append(f"Last alarm ran {state['last_day']} (step-by-step results weren't recorded yet).")
    return lines


def _sync_quietly():
    try:
        print(f"(Alarm: {sync_pc_wake()})", flush=True)
    except Exception as e:
        print(f"(Alarm: the PC wake-up in Home Assistant could not be checked: {e})", flush=True)


def _load():
    try:
        saved = json.loads(PATH.read_text(encoding='utf-8-sig'))
        return saved if isinstance(saved, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(state):
    PATH.parent.mkdir(parents=True, exist_ok=True)
    temp = PATH.with_suffix('.tmp')
    temp.write_text(json.dumps(state), encoding='utf-8')
    temp.replace(PATH)


def start(put, briefing, last_user_turn, speaker_ready=None, bed_state=None, speaker_volume=None,
          wake_output=None, on_wake=None, room_sound=None, pc_sound=None):
    """Run the weekday alarm in the background. False when Home Assistant isn't configured.
    speaker_ready() says whether the Bose is connected (re-checking Bluetooth devices). bed_state() is the
    room camera's look at the bed before each nudge. speaker_volume(at_least=) turns the Bose up and returns
    where it was, and speaker_volume(level=) sets it."""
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
                  briefing, idle, last_user_turn, speaker_ready=speaker_ready, bed_state=bed_state,
                  after_ring=_sync_quietly, speaker_volume=speaker_volume, wake_output=wake_output, on_wake=on_wake,
                  room_sound=room_sound, pc_sound=pc_sound)

    def loop():
        awake = False
        while True:
            try:
                alarm.prepare()
                alarm.poll()
                wanted = alarm.woke_at is not None or keep_awake_window(datetime.datetime.now())
                if wanted or wanted != awake:  # this thread's own; again each loop, a sleep drops it
                    _stay_awake(wanted)
                    awake = wanted
            except Exception:
                pass
            time.sleep(10)
    threading.Thread(target=loop, daemon=True, name='morning-wakeup').start()
    threading.Thread(target=_sync_quietly, daemon=True, name='alarm-pc-wake').start()
    return True
