"""The PC follows the room (room_power.py): asleep after ninety empty minutes, never under someone, lit again when
they are back."""
import datetime
import unittest

import room_power as rp

T0 = 1_800_000_000.0


def stamp(when):
    return datetime.datetime.fromtimestamp(when, datetime.timezone.utc).isoformat()


class Room:
    """A room, a PC and a projector, as the follower sees them."""

    def __init__(self):
        self.now = T0
        self.states = {rp.FIRST: ("off", T0 - 10), rp.CAMERA: ("off", T0 - 10), rp.SECOND: ("off", T0 - 10)}
        self.idle = 10.0
        self.camera = False         # what a look with the camera says: True, False or None
        self.looks = 0
        self.work = []
        self.night = False
        self.did = []
        self.said = []
        self.saved = {}
        self.follower = rp.Follower(
            read_state=self.read, idle=lambda: self.idle, anyone=self.look, working=lambda: list(self.work),
            night=lambda: self.night, sleep=lambda: self.did.append("sleep"),
            dark=lambda: self.did.append("dark") or True, light=lambda: self.did.append("light") or True,
            arm=lambda on: self.did.append("arm" if on else "disarm"), screens=lambda: self.did.append("screens"),
            awake=lambda on: None, kick=lambda: self.did.append("kick"), clock=lambda: self.now,
            say=self.said.append, load=lambda: dict(self.saved), save=self.saved.update)

    def read(self, entity):
        state, since = self.states[entity]
        if state is None:
            raise OSError("no answer")
        return {"state": state, "last_changed": stamp(since)}

    def look(self):
        self.looks += 1
        return self.camera

    def set(self, entity, state):
        self.states[entity] = (state, self.now)

    def run(self, seconds, step=20):
        """Time passes with nobody touching anything."""
        out = []
        for _ in range(int(seconds // step)):
            self.now += step
            self.idle += step
            out.append(self.follower.poll())
        return out


class Leaving(unittest.TestCase):
    def test_ninety_empty_minutes_then_one_look_then_sleep(self):
        room = Room()
        room.run(89 * 60)
        self.assertEqual(room.did, [])
        self.assertEqual(room.looks, 0)
        room.run(60)
        self.assertEqual(room.did, ["dark", "arm", "sleep"])
        self.assertEqual(room.looks, 1)
        self.assertTrue(room.saved["dark"])

    def test_a_key_press_starts_the_ninety_minutes_again(self):
        room = Room()
        room.run(80 * 60)
        room.idle = 1
        room.run(80 * 60)
        self.assertEqual(room.did, [])
        room.run(11 * 60)
        self.assertIn("sleep", room.did)

    def test_the_door_sensor_seeing_someone_holds_it_off(self):
        room = Room()
        room.run(60 * 60)
        room.set(rp.FIRST, "on")
        room.run(120 * 60)
        self.assertEqual(room.did, [])

    def test_a_short_sighting_between_looks_still_counts(self):
        room = Room()
        room.run(80 * 60)
        room.states[rp.CAMERA] = ("off", room.now - 5)      # it saw someone and stopped, all within one poll
        room.run(60 * 60)
        self.assertEqual(room.did, [])

    def test_a_person_on_camera_is_not_slept_under(self):
        room = Room()
        room.camera = True
        room.run(200 * 60)
        self.assertEqual(room.did, [])
        self.assertGreaterEqual(room.looks, 2)
        self.assertLessEqual(room.looks, 7)                  # every twenty minutes, not every poll

    def test_a_camera_that_cannot_say_is_asked_three_times(self):
        room = Room()
        room.camera = None
        room.run(91 * 60)
        self.assertEqual(room.did, [])
        room.run(12 * 60)
        self.assertEqual(room.looks, 3)
        self.assertIn("sleep", room.did)

    def test_running_work_holds_it_off_and_is_said_once(self):
        room = Room()
        room.work = ["the Frontier agent"]
        room.run(150 * 60)
        self.assertEqual(room.did, [])
        self.assertEqual(room.looks, 0)
        self.assertEqual(sum("Frontier" in line for line in room.said), 1)
        room.work = []
        room.run(60)
        self.assertIn("sleep", room.did)

    def test_night_mode_is_left_alone(self):
        room = Room()
        room.night = True
        room.run(300 * 60)
        self.assertEqual(room.did, [])

    def test_a_stuck_bed_sensor_is_not_believed(self):
        room = Room()
        room.states[rp.SECOND] = ("on", T0 - 20 * 3600)
        room.run(91 * 60)
        self.assertIn("sleep", room.did)

    def test_a_bed_sensor_that_still_changes_is_believed(self):
        room = Room()
        room.states[rp.SECOND] = ("on", T0 - 3600)
        room.run(200 * 60)
        self.assertEqual(room.did, [])

    def test_home_assistant_silent_means_no_sleep(self):
        room = Room()
        room.run(60 * 60)
        room.states[rp.FIRST] = (None, 0)
        room.states[rp.CAMERA] = (None, 0)
        room.run(120 * 60)
        self.assertEqual(room.did, [])


class ComingBack(unittest.TestCase):
    def asleep(self):
        room = Room()
        room.run(90 * 60 + 30)
        self.assertEqual(room.did, ["dark", "arm", "sleep"])
        room.did.clear()
        return room

    def test_a_sleep_too_short_to_show_on_the_clock_is_still_a_wake(self):
        room = self.asleep()
        room.run(60)                                         # asleep for under a minute, or not at all
        self.assertEqual(sorted(room.did), ["disarm", "kick"])
        room.did.clear()
        room.run(60 * 60)
        self.assertEqual(room.did, [])                       # and one wake only

    def test_a_slow_look_with_the_camera_is_not_taken_for_a_sleep(self):
        room = Room()
        room.camera = True
        room.look = lambda: setattr(room, "now", room.now + 80) or True
        room.follower.anyone = room.look
        room.run(120 * 60)
        self.assertEqual(room.did, [])
        self.assertFalse(any("awake again" in line for line in room.said))

    def test_a_try_out_sleeps_at_once_and_comes_back_the_same_way(self):
        room = Room()
        room.set(rp.FIRST, "on")                             # someone is sitting right there
        room.follower.poll()
        self.assertEqual(room.follower.try_out(), "sleep")
        self.assertEqual(room.did, ["dark", "arm", "sleep"])
        room.did.clear()
        room.now += 600
        room.follower.poll()
        self.assertEqual(sorted(room.did), ["disarm", "kick", "light", "screens"])

    def test_a_walk_in_lights_everything(self):
        room = self.asleep()
        room.now += 5 * 3600                                 # asleep for five hours
        room.idle = 5 * 3600 + 91 * 60
        room.set(rp.FIRST, "on")                             # the sensor that had Home Assistant wake the PC
        room.follower.poll()
        self.assertEqual(sorted(room.did), ["disarm", "kick", "light", "screens"])
        self.assertFalse(room.saved["dark"])

    def test_a_wake_with_nobody_there_stays_dark_until_someone_is(self):
        room = self.asleep()
        room.now += 3600
        room.idle += 3600                                    # a text woke it: no key, no sensor
        room.follower.poll()
        self.assertEqual(sorted(room.did), ["disarm", "kick"])
        room.run(10 * 60)
        self.assertNotIn("light", room.did)
        room.set(rp.CAMERA, "on")
        room.run(30)
        self.assertIn("light", room.did)
        self.assertIn("screens", room.did)

    def test_a_wake_gives_a_fresh_ninety_minutes(self):
        room = self.asleep()
        room.now += 3600
        room.idle += 3600
        room.follower.poll()
        room.did.clear()
        room.run(89 * 60)
        self.assertNotIn("sleep", room.did)
        room.run(2 * 60)
        self.assertIn("sleep", room.did)

    def test_a_restart_still_knows_the_projector_is_dark(self):
        room = self.asleep()
        again = Room()
        again.saved = dict(room.saved)
        again.follower = rp.Follower(
            read_state=again.read, idle=lambda: 1.0, anyone=again.look, working=lambda: [], night=lambda: False,
            sleep=lambda: None, dark=lambda: True, light=lambda: again.did.append("light") or True,
            arm=lambda on: again.did.append("arm" if on else "disarm"), screens=lambda: again.did.append("screens"),
            awake=lambda on: None, kick=lambda: None, clock=lambda: again.now, say=again.said.append,
            load=lambda: dict(again.saved), save=again.saved.update)
        again.follower.poll()
        self.assertIn("light", again.did)

    def test_a_projector_that_will_not_light_is_tried_again(self):
        room = self.asleep()
        room.follower.light = lambda: room.did.append("light") and False
        room.now += 3600
        room.idle = 1
        room.follower.poll()
        room.run(5 * 60, step=5)
        self.assertGreaterEqual(room.did.count("light"), 5)
        self.assertLessEqual(room.did.count("light"), 17)    # every twenty seconds, not every poll


class Telling(unittest.TestCase):
    def test_describe_says_how_long_is_left(self):
        room = Room()
        room.run(30 * 60)
        self.assertIn("60 minutes", room.follower.describe())


class TextWake(unittest.TestCase):
    """After a wake the Telegram bridge asks again at once, and no message is answered twice."""

    def test_a_kick_takes_over_and_each_message_is_handled_once(self):
        import threading
        import telegram_bridge
        bridge = telegram_bridge.Bridge()
        handled, release, first_waiting = [], threading.Event(), threading.Event()
        message = [{"update_id": 7, "message": {"text": "wake up"}}]
        calls = []

        def updates(offset):
            calls.append(offset)
            if len(calls) == 1:                 # the request that was waiting when the PC went to sleep
                first_waiting.set()
                release.wait(5)
                return message
            if offset is None:
                return message                  # the new thread is given the same message
            bridge.running = False
            return []
        bridge._updates = updates
        bridge._handle = lambda body: handled.append(body["text"])
        bridge.running = True
        old = threading.Thread(target=bridge._loop, args=(bridge.turn,), daemon=True)
        old.start()
        self.assertTrue(first_waiting.wait(5))
        self.assertTrue(bridge.kick())
        deadline = __import__("time").time() + 5
        while bridge.running and __import__("time").time() < deadline:
            __import__("time").sleep(.01)
        release.set()
        old.join(5)
        self.assertEqual(handled, ["wake up"])
        self.assertEqual(bridge.offset, 8)

    def test_a_bridge_that_is_not_running_is_not_started_by_a_kick(self):
        import telegram_bridge
        self.assertFalse(telegram_bridge.Bridge().kick())


class RemoteUse(unittest.TestCase):
    """2026-12-09: the rule slept the PC twice while the owner was at work using it remotely."""

    def sessions(self, folder, *files):
        import os
        from pathlib import Path
        for name, entrypoint, minutes_ago in files:
            path = Path(folder) / "C--project" / f"{name}.jsonl"
            path.parent.mkdir(exist_ok=True)
            path.write_text('{"type":"user","entrypoint":"%s"}\n' % entrypoint, encoding="utf-8")
            os.utime(path, (T0 - minutes_ago * 60, T0 - minutes_ago * 60))
        return Path(folder)

    def test_a_claude_session_used_lately_holds_the_pc_awake(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            projects = self.sessions(folder, ("mine", "claude-desktop", 10), ("his", "sdk-py", 1))
            said = rp._remote(lambda entity: {"state": "home"}, projects, [], now=T0)
        self.assertEqual(said, ["a Claude session used in the last hour and a half"])

    def test_jarvis_own_brain_and_old_sessions_do_not(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            projects = self.sessions(folder, ("old", "cli", 95), ("his", "sdk-py", 1))
            self.assertEqual(rp._remote(lambda entity: {"state": "home"}, projects, [], now=T0), [])

    def test_the_phone_away_from_home_holds_it_awake(self):
        from pathlib import Path
        nowhere = Path("does-not-exist")
        self.assertEqual(rp._remote(lambda entity: {"state": "not_home"}, nowhere, [], now=T0),
                         ["your phone is away from home"])
        for state in ("home", "unknown", "unavailable"):
            self.assertEqual(rp._remote(lambda entity, s=state: {"state": s}, nowhere, [], now=T0), [])

        def down(entity):
            raise OSError("Home Assistant down")
        self.assertEqual(rp._remote(down, nowhere, [], now=T0), [])

    def test_a_remote_desktop_connection_holds_it_awake(self):
        from pathlib import Path
        said = rp._remote(lambda entity: {"state": "home"}, Path("does-not-exist"),
                          ["chrome.exe", "remoting_desktop.exe"], now=T0)
        self.assertEqual(said, ["a Chrome Remote Desktop connection"])


class Switch(unittest.TestCase):
    def test_off_rests_the_rule_and_on_starts_a_fresh_ninety_minutes(self):
        room = Room()
        on = [False]
        room.follower.enabled = lambda: on[0]
        room.run(200 * 60)
        self.assertEqual(room.did, [])
        self.assertIn("switched off", room.follower.describe())
        on[0] = True
        room.run(89 * 60)
        self.assertEqual(room.did, [])
        room.run(2 * 60)
        self.assertIn("sleep", room.did)

    def test_the_switch_saves_and_reads_back(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        import preferences
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(preferences, "PATH", Path(folder) / "preferences.json"):
                said = rp.switch("off")
                self.assertIs(preferences.read()["room_power"], False)
                self.assertTrue(said.startswith("Confirmed"), said)
                self.assertIn("off", said)
                said = rp.switch("on")
                self.assertIs(preferences.read()["room_power"], True)
                self.assertTrue(said.startswith("Confirmed"), said)
                self.assertIn("NOT DONE", rp.switch("maybe"))


if __name__ == "__main__":
    unittest.main()
