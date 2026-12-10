"""The PC and the projector follow the room: asleep after an hour and a half with nobody in it, awake again when
the owner walks back in.

Asked for 2026-12-05: "when i walk in the room the computer wakes up and the projector turns on. also when i leave
the room i want it to go to sleep after an hour and a half".

Leaving. Every few seconds Jarvis notes the latest sign of someone: the door-side presence sensor, the camera's own
person detection, a key or the mouse, and the bed-side sensor while it still changes (it sat on "occupied" from
2026-12-02 to at least 12-05 without a break, so a long unbroken "occupied" from it is not believed). After
EMPTY_SECONDS without a sign, with night mode off (night mode is its own way to sleep), he takes one look with the
camera, because every sensor can miss a person lying still:
  - a person: nothing happens, and he looks again twenty minutes later;
  - nobody (or, three looks running, the camera can't say): the projector's picture and light go off (not standby:
    standby can't be undone from here), Home Assistant is told that a walk-in should wake the PC
    (input_boolean.pc_wake_on_entry) and the PC goes to sleep.
Work that sleep would pause (an agent, an away job, a build, research, a film on the wall) holds it off until done.

Remote use holds it off too. Asked for 2026-12-09, after it slept the PC at 12:28 and 2:37 while the owner was at
work using it through Claude remote control: "I work on my computer at work using Remote Desktop and using Claude
remote control". So the PC stays awake while the owner's phone is away from home, within EMPTY_SECONDS of the
owner's last turn in a Claude Code session (any transcript under ~/.claude/projects except Jarvis's own brain,
which writes entrypoint "sdk-py"), and while Chrome Remote Desktop has a connection (remoting_desktop.exe runs only
then).

The owner switches the rule on and off with switch() (the empty_room_rule tool; preferences: room_power). It takes
effect on the next look, and switching it back on starts a fresh hour and a half.

Coming back. The PC is asleep, so Home Assistant does that part (automation bedroom_pc_wake_on_entry, built by
scripts/bedroom_room_power.py): the door-side sensor or the camera sees someone, that switch is on, night mode is
off and the owner's phone is home: wake packets to the PC. When Jarvis finds the PC awake again and sees a sign
of someone, he switches the screens on and lights the projector he darkened, on the PC's picture. A wake with
nobody there (a text from outside wakes it too: automation jarvis_text_wakes_pc) leaves the projector dark until
someone is seen.

Windows puts a PC woken over the network back to sleep after about two minutes if nobody touches it. So while night
mode is off this thread tells Windows the system is needed, and the rule above is what sends it to sleep.

To try it without leaving for an hour and a half: create the empty file data/room-power-try. Within a few seconds
the projector goes dark, the walk-in switch goes on and the PC sleeps, exactly as for an empty room. Have a way
back first (a walk-in, a text, a key, or Home Assistant's script.wake_pc_test).
"""
import datetime
import json
import re
import threading
import time
from pathlib import Path

from room_sense import CAMERA, FIRST, SECOND, STUCK_SECONDS

EMPTY_SECONDS = 90 * 60
LOOK_AGAIN = 20 * 60        # after the camera showed a person
LOOK_RETRY = 5 * 60         # after the camera couldn't say
BLIND_LOOKS = 3             # this many looks in a row without an answer count as nobody
LIGHT_RETRY = 20            # between tries to light a projector that didn't take it (it can be off the Wi-Fi for
                            # a minute or two after the PC wakes: seen in the 2026-12-05 try-out)
BACK_SECONDS = 60           # a sign this fresh means someone is here now
LIGHT_FOR = 10 * 60         # how long after that sign a projector that won't light is tried again
POLL_SECONDS = 5
WAKE_GAP = 30               # the clock moved this far between two polls: the PC was asleep
ASKED_WAIT = 45             # this long after this rule asked for sleep, the PC counts as having slept and woken
                            # (a sleep shorter than WAKE_GAP, or one that never happened, is not left hanging)
ARMED = 'input_boolean.pc_wake_on_entry'
PATH = Path(__file__).resolve().parent / 'data' / 'room-power.json'
TRY = PATH.with_name('room-power-try')
CLAUDE_PROJECTS = Path.home() / '.claude' / 'projects'
OWN_BRAIN = 'sdk-py'                        # the entrypoint Jarvis's own Claude brain writes in its transcripts
REMOTE_DESKTOP = 'remoting_desktop.exe'     # Chrome Remote Desktop's process for a connected client


def _since(state):
    try:
        return datetime.datetime.fromisoformat(state['last_changed']).timestamp()
    except (KeyError, TypeError, ValueError):
        return None


class Follower:
    """The rule itself. Everything it touches is handed in, so tests run it against a pretend room."""

    def __init__(self, read_state, idle, anyone, working, night, sleep, dark, light, arm, screens, awake, kick,
                 clock=time.time, say=print, load=dict, save=lambda **changes: None, enabled=lambda: True):
        self.read_state, self.idle, self.anyone, self.working, self.night = read_state, idle, anyone, working, night
        self.enabled, self.off = enabled, False
        self.sleep, self.dark, self.light, self.arm, self.screens = sleep, dark, light, arm, screens
        self.awake, self.kick, self.clock, self.say, self.save = awake, kick, clock, say, save
        saved = load()
        self.is_dark = bool(saved.get('dark'))      # the projector is dark because this rule darkened it
        self.armed = bool(saved.get('armed'))
        self.seen = self.last = clock()             # a start counts as a sign: a restart never sleeps the PC early
        self.next_look = self.next_light = self.back_until = 0.0
        self.blind = 0
        self.held = None
        self.asked = None           # when this rule last asked for sleep, until the wake is noticed

    def _signs(self, now):
        """(the latest moment someone was certainly here or None, whether the room could be read at all)."""
        latest, readable = None, False
        idle = self.idle()
        if idle is not None and idle < EMPTY_SECONDS:
            latest = now - idle
        for entity in (FIRST, CAMERA, SECOND):
            try:
                state = self.read_state(entity)
            except Exception:
                continue
            value, since = state.get('state'), _since(state)
            if value not in ('on', 'off'):
                continue
            if entity != SECOND:
                readable = True
            if value == 'on':
                if entity == SECOND and (since is None or now - since > STUCK_SECONDS):
                    continue
                when = now
            else:
                when = since        # it stopped seeing someone then; a sighting shorter than a poll still counts
            if when is not None and when <= now and (latest is None or when > latest):
                latest = when
        return latest, readable

    def poll(self):
        """One look at the room. What was decided, or None when there was nothing to decide."""
        now = self.clock()
        if not self.enabled():
            self.off, self.last = True, now
            self.awake(not self.night())    # still no sleep timer behind a PC woken over the network
            return 'off'
        if self.off:                        # switched back on: a fresh hour and a half
            self.off = False
            self.seen = self.last = now
            self.next_look, self.blind, self.held = 0.0, 0, None
        woke = now - self.last >= WAKE_GAP or (self.asked is not None and now - self.asked >= ASKED_WAIT)
        try:
            return self._decide(now, woke)
        finally:
            self.last = self.clock()    # a slow look with the camera is not a sleep

    def _decide(self, now, woke):
        night = bool(self.night())
        self.awake(not night)
        if woke:
            self._woke(now)
        latest, readable = self._signs(now)
        if latest is not None and latest > self.seen:
            self.seen = latest
            self.next_look, self.blind, self.held = 0.0, 0, None
        if latest is not None and now - latest < BACK_SECONDS:
            self.back_until = now + LIGHT_FOR
        if now < self.back_until and not night:     # in night mode nothing lights up; the morning does it
            self._back(now)
        if night or now - self.seen < EMPTY_SECONDS or not readable:
            return None
        working = self.working()
        if working:
            if self.held != tuple(working):
                self.held = tuple(working)
                self.say(f"(Room power: nobody for {round((now - self.seen) / 60)} minutes, but the PC stays awake "
                         f"for {'; '.join(working)})")
            return 'working'
        if now < self.next_look:
            return None
        seen = self.anyone()
        if seen:
            self.next_look, self.blind = now + LOOK_AGAIN, 0
            self.say("(Room power: no sensor has seen anyone for "
                     f"{round((now - self.seen) / 60)} minutes, but the camera shows a person: the PC stays awake)")
            return 'person'
        if seen is None:
            self.blind += 1
            if self.blind < BLIND_LOOKS:
                self.next_look = now + LOOK_RETRY
                return 'could not say'
        return self._sleep(now, "the camera shows nobody" if seen is False else "the camera couldn't say three times")

    def _sleep(self, now, why):
        try:
            self.is_dark = bool(self.dark()) or self.is_dark
        except Exception as error:
            self.say(f"(Room power: the projector could not be darkened: {error})")
        try:
            self.arm(True)
            self.armed = True
        except Exception as error:
            self.say(f"(Room power: Home Assistant NOT told to wake the PC on a walk-in: {error})")
        self.save(dark=self.is_dark, armed=self.armed, slept_at=now, why=why)
        self.say(f"(Room power: nobody for {round((now - self.seen) / 60)} minutes and {why}: the PC goes to sleep"
                 + ("; the projector is dark" if self.is_dark else "")
                 + ("; a walk-in wakes it" if self.armed else "") + ")")
        self.blind, self.next_look, self.back_until = 0, 0.0, 0.0
        self.seen = now + ASKED_WAIT    # nothing more is decided until the wake is noticed
        self.asked = now
        self.sleep()
        return 'sleep'

    def try_out(self):
        """Do now what an empty room does after an hour and a half, whoever is in it."""
        return self._sleep(self.clock(), "a try-out was asked for")

    def _woke(self, now):
        self.seen = now                 # a fresh hour and a half, whoever or whatever woke it
        self.asked = None
        self.next_look, self.blind, self.held = 0.0, 0, None
        try:
            self.kick()
        except Exception:
            pass
        if self.armed:
            try:
                self.arm(False)
                self.armed = False
                self.save(armed=False)
            except Exception as error:
                self.say(f"(Room power: Home Assistant NOT told the PC is awake: {error})")
        self.say("(Room power: the PC is awake again)")

    def _back(self, now):
        """Someone is here now. Undo what the empty room did."""
        if self.armed:
            try:
                self.arm(False)
                self.armed = False
                self.save(armed=False)
            except Exception:
                pass
        if not self.is_dark or now < self.next_light:
            return
        self.next_light = now + LIGHT_RETRY
        try:
            self.screens()
        except Exception:
            pass
        try:
            lit = self.light()
        except Exception as error:
            self.say(f"(Room power: someone is back, but the projector could not be lit: {error})")
            return
        if lit:
            self.is_dark = False
            self.save(dark=False)
            self.say("(Room power: someone is back: screens on, the projector is lit on the PC's picture)")

    def describe(self):
        now = self.clock()
        left = EMPTY_SECONDS - (now - self.seen)
        if not self.enabled():
            return "The empty-room rule is switched off: the PC never sleeps because the room is empty."
        if self.night():
            return "Night mode is on, so the empty-room rule is resting: night mode decides when the PC sleeps."
        dark = " The projector is dark because the room was empty; it lights when someone is seen." if self.is_dark else ""
        if left > 0:
            return (f"Someone was last seen {max(0, round((now - self.seen) / 60))} minutes ago. With nobody for "
                    f"{round(left / 60)} minutes more, and the camera agreeing, the PC goes to sleep and the projector "
                    f"goes dark; walking back in wakes both.{dark}")
        return ("Nobody has been seen for an hour and a half; the PC is being kept awake by running work or by a "
                f"person the camera shows.{dark}")


# ---------- the real room ----------

def _read():
    try:
        return json.loads(PATH.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def _write(**changes):
    data = {**_read(), **changes}
    PATH.parent.mkdir(parents=True, exist_ok=True)
    PATH.write_text(json.dumps(data), encoding='utf-8')


def _busy():
    """What sleep would interrupt, as short phrases: Jarvis's own running work, a film on the wall, or a feature
    that holds the PC awake (room.py: night work mode does, so the work it is on for can finish)."""
    import tools
    found = list(tools.running_work())
    try:
        import room
        held = room.holders("pc")
        if held:
            found.append(f"a hold on the PC ({'; '.join(held)})")
    except Exception:
        pass
    try:
        import cinema
        if cinema.is_on():
            found.append("movie night")
    except Exception:
        pass
    try:
        import home_assistant
        import psutil
        running = {(p.info['name'] or '').lower() for p in psutil.process_iter(['name'])}
        found += _remote(lambda entity: home_assistant._api('GET', f'/api/states/{entity}'), CLAUDE_PROJECTS, running)
    except Exception as error:
        print(f"(Room power: could not check for remote use: {type(error).__name__}: {error})", flush=True)
    return found


def _remote(read_state, projects, running, now=None):
    """Signs the owner is using the PC from somewhere else, as short phrases (see the module's docstring)."""
    from presence_greeting import PERSON
    now = time.time() if now is None else now
    found = []
    try:
        if read_state(PERSON).get('state') not in (None, 'home', 'unknown', 'unavailable'):
            found.append("your phone is away from home")
    except Exception:
        pass        # Home Assistant can't say: the rule works as it did before
    if _claude_used(projects, now):
        found.append("a Claude session used in the last hour and a half")
    if REMOTE_DESKTOP in running:
        found.append("a Chrome Remote Desktop connection")
    return found


def _claude_used(projects, now):
    """True when one of the owner's own Claude Code transcripts changed within EMPTY_SECONDS."""
    try:
        files = list(projects.glob('*/*.jsonl'))
    except OSError:
        return False
    for path in files:
        try:
            if now - path.stat().st_mtime >= EMPTY_SECONDS:
                continue
            with open(path, 'rb') as handle:
                handle.seek(max(0, handle.seek(0, 2) - 65536))
                tail = handle.read().decode('utf-8', 'replace')
        except OSError:
            continue
        entrypoints = re.findall(r'"entrypoint"\s*:\s*"([^"]*)"', tail)
        if not entrypoints or entrypoints[-1] != OWN_BRAIN:
            return True
    return False


def switch(value=''):
    """The owner's switch for this rule: "on", "off", or "" to report. Saved, then read back."""
    import preferences
    value = (value or '').strip().lower()
    if value not in ('', 'on', 'off'):
        return f'NOT DONE: the empty-room rule takes "on" or "off", not "{value}".'
    if value:
        preferences.update(room_power=value == 'on')
    on = preferences.read().get('room_power') is not False
    if value and on != (value == 'on'):
        return f"NOT CONFIRMED: asked for {value}, but the saved setting reads {'on' if on else 'off'}."
    head = "Confirmed: " if value else ""
    if not on:
        return head + "the empty-room rule is off. The PC no longer sleeps because the room is empty."
    running = "" if _follower[0] else (" It is not running yet: Home Assistant isn't set up, or Jarvis needs a "
                                       "restart to start it.")
    return (head + "the empty-room rule is on. The PC sleeps and the projector goes dark after 90 minutes with "
            "nobody in the bedroom; walking in wakes both. It stays awake while your phone is away from home, "
            "within 90 minutes of you using a Claude session, during a Chrome Remote Desktop connection, and "
            "while Jarvis's work runs." + running)


def _dark():
    """The projector's picture and light off, if it is on and lit. True when this darkened it: one in standby, or
    already dark by someone's choice, is not taken and so is not lit again later (room.py has the rules)."""
    import room
    return bool(room.claim('projector', 'empty', 'dark'))


def _light():
    """The projector given back: lit on the PC's picture, or on whatever the next holder wants. True once it is;
    False in standby (only its remote helps) or while the network isn't back yet, to be tried again."""
    import room
    return bool(room.release('projector', 'empty'))


def _arm(on):
    import night_mode
    night_mode._switch(ARMED, on, timeout=5)


def _screens():
    import pc_lights
    if pc_lights.keeping_dark():    # asked to stay dark for the night (2026-12-10): a walk-in doesn't wake them
        return
    pc_lights._screens(True)


_kept = [None]


def _keep_awake(on):
    """Tell Windows the system is needed (or no longer). Counts for the calling thread, so the watcher calls it.
    "Needed" is said again on every look: Windows drops a request made before a sleep (see morning_wakeup._stay_awake)."""
    if _kept[0] == on and not on:
        return
    _kept[0] = on
    import ctypes
    ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | (0x00000001 if on else 0))


def _kick():
    import telegram_bridge
    telegram_bridge.BRIDGE.kick()


_follower = [None]


def describe():
    return _follower[0].describe() if _follower[0] else "The empty-room rule isn't running."


def start():
    """Follow the room. False when Home Assistant isn't configured. Runs while the rule is switched off too
    (preferences: room_power false), resting, so switching it on needs no restart."""
    import activity
    import home_assistant
    import night_mode
    import preferences
    import room_camera
    try:
        home_assistant._config()
    except home_assistant.HomeError:
        return False
    follower = Follower(
        read_state=lambda entity: home_assistant._api('GET', f'/api/states/{entity}'), idle=activity._idle_seconds,
        anyone=room_camera.anyone, working=_busy, night=night_mode.is_on, sleep=lambda: __import__('tools')._suspend(),
        dark=_dark, light=_light, arm=_arm, screens=_screens, awake=_keep_awake, kick=_kick,
        say=lambda line: print(line, flush=True), load=_read, save=_write,
        enabled=lambda: preferences.read().get('room_power') is not False)
    _follower[0] = follower

    def loop():
        while True:
            try:
                if TRY.exists():
                    TRY.unlink()
                    follower.try_out()
                follower.poll()
            except Exception as error:
                print(f"(Room power: a look at the room failed: {type(error).__name__}: {error})", flush=True)
            time.sleep(POLL_SECONDS)
    threading.Thread(target=loop, daemon=True, name='room-power').start()
    return True
