"""Night work mode (night_work.py): the room dark for the night, the PC awake, everything put back after.

Nothing real is touched: Home Assistant, the projector, the desk's lights and the screens are stand-ins."""
import datetime
import importlib.util
import unittest
from pathlib import Path
from unittest import mock

import night_work
import pc_lights
import room
import room_power
import screen_sync

T0 = datetime.datetime(2026, 12, 7, 23, 30).timestamp()      # a Monday night


def stamp(when):
    return datetime.datetime.fromtimestamp(when, datetime.timezone.utc).isoformat()


class Projector:
    """A projector that remembers what it was told to show."""
    name = "The projector"
    usual = "pc"

    def __init__(self):
        self.on, self.shows = True, "pc"

    def look(self):
        if not self.on:
            return None
        return "dark" if self.shows == "dark" else "lit"

    def put(self, want):
        self.shows = want
        return want, ""


class Bedroom(unittest.TestCase):
    """The room as night work mode sees it."""

    def setUp(self):
        self.now = T0
        self.states = {night_work.SWITCH: ["off", T0 - 3600], night_work.NIGHT: ["off", T0 - 3600], "light.ceiling_light": ["on", T0], "light.bedroom_lamp": ["on", T0],
                       night_work.DESK: ["on", T0]}
        self.answers = True         # Home Assistant answers
        self.takes = True           # and its switch takes what it is told
        self.flow, self.sync = True, True
        self.did, self.said, self.kept = [], [], []
        self.saved, self.held = {}, {}
        self.projector = Projector()
        self.work = []
        self.alarm = None
        self.log = (0.0, "")        # (when, where) the newest agent session log was written
        self.idle = 8 * 3600.0      # nobody has touched the keyboard for hours
        for owner, name, value in (
                (night_work, "_home", self.home), (night_work, "_read", lambda: dict(self.saved)),
                (night_work, "_write", lambda data: (self.saved.clear(), self.saved.update(data))),
                (night_work, "_working", lambda: list(self.work)), (night_work, "_kept_awake", lambda wait=8: True),
                (night_work, "_alarm", lambda now: self.alarm),
                (night_work, "_clock", lambda: self.now),
                (night_work, "_newest_log", lambda: self.log), (night_work, "_idle", lambda: self.idle),
                (room, "_read", lambda: {k: dict(v) for k, v in self.held.items()}),
                (room, "_write", lambda data: (self.held.clear(), self.held.update(data))),
                (room, "DEVICES", {"projector": self.projector, "pc": room.PC()}),
                (pc_lights, "flow_processes", lambda: [object()] if self.flow else []),
                (pc_lights, "_backlights", self.backlights), (pc_lights, "_rgb_off", self.rgb_off),
                (pc_lights, "desk_candle", self.candle),
                (pc_lights, "_rgb_on", self.rgb_on), (pc_lights, "_screens", self.screens),
                (screen_sync, "running", lambda: self.sync), (screen_sync, "control", self.sync_control)):
            patch = mock.patch.object(owner, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.watch = night_work.Watch(clock=lambda: self.now, say=self.said.append, awake=self.kept.append)

    # ----- the stand-ins -----

    def home(self, method, path, body=None):
        if not self.answers:
            raise OSError("no answer")
        if method == "GET":
            state, since = self.states[path.rsplit("/", 1)[1]]
            return {"state": state, "last_changed": stamp(since), "attributes": {"brightness": 128, "rgb_color": [255, 180, 90]}}
        service, entities = path.rsplit("/", 1)[1], body["entity_id"]
        for entity in [entities] if isinstance(entities, str) else entities:
            if entity == night_work.SWITCH and not self.takes:
                continue
            self.set(entity, "on" if service == "turn_on" else "off")
        return {}

    def set(self, entity, state):
        if self.states[entity][0] == state:
            return
        self.states[entity] = [state, self.now]
        if entity == night_work.SWITCH and state == "on":       # Home Assistant's own automation
            for light in night_work.ROOM_LIGHTS:
                self.states[light] = ["off", self.now]

    def backlights(self, on):
        self.did.append("strips on" if on else "strips off")
        self.states[night_work.DESK] = ["on" if on else "off", self.now]
        return "Monitor backlights: Confirmed off."

    def candle(self):
        self.did.append("candle")
        self.sync = False
        self.states[night_work.DESK] = ["on", self.now]
        return "Monitor backlights: Confirmed red at 5% on the Candle effect."

    def rgb_off(self):
        self.did.append("rgb off")
        self.flow = False
        return "Keyboard and PC lights: Confirmed off on all 3 devices."

    def rgb_on(self):
        self.did.append("rgb on")
        self.flow = True
        return "Keyboard and PC lights: Confirmed on, the colour flow is running again."

    def screens(self, on):
        self.did.append("screens on" if on else "screens off")
        return "Screens: wake sent." if on else "Screens: both go dark in 4 seconds."

    def sync_control(self, action):
        self.did.append(f"sync {action}")
        self.sync = action == "on"
        if self.sync:
            self.states[night_work.DESK] = ["on", self.now]
        return f"Confirmed: the strips {'now follow' if self.sync else 'stopped following'} the screen."

    def look(self, seconds=5):
        """Time passes, and the watcher looks at the switch."""
        self.now += seconds
        return self.watch.look()

    def lights(self):
        return [self.states[light][0] for light in night_work.ROOM_LIGHTS]


class TheCandleStaysAllNight(Bedroom):
    def test_screen_sync_that_comes_back_is_stopped_and_the_candle_relit(self):
        night_work.control("on")
        self.did.clear()
        self.look()
        self.assertEqual(self.did, [])                  # nothing came back: nothing done
        self.sync = True                                # HyperHDR restarted in the night
        self.look()
        self.assertEqual(self.did, ["candle"])
        self.assertTrue(any("screen sync had come back" in line for line in self.said))


class AskedByVoice(Bedroom):
    def test_everything_goes_dark_and_the_pc_is_held_awake(self):
        self.work = ["the Builder agent"]
        said = night_work.control("on")
        self.assertEqual(self.states[night_work.SWITCH][0], "on")
        self.assertEqual(self.lights(), ["off", "off"])
        self.assertEqual(self.projector.shows, "dark")
        self.assertEqual(self.did, ["sync off", "candle", "rgb off", "screens off"])      # sync stopped before the candle
        self.assertEqual(room.holders("pc"), ["night work mode is on"])
        self.assertIn("Confirmed: the ceiling lights and the lamp are off.", said)
        self.assertIn("Confirmed: the projector is dark", said)
        self.assertIn("Confirmed: the PC stays awake, and the Builder agent keeps running.", said)
        self.assertNotIn("NOT", said)

    def test_off_puts_back_what_was_found(self):
        night_work.control("on")
        self.did.clear()
        said = night_work.control("off")
        self.assertEqual(self.states[night_work.SWITCH][0], "off")
        self.assertEqual(self.projector.shows, "pc")
        self.assertEqual(self.did, ["rgb on", "sync on", "screens on"])
        self.assertEqual(room.holders("pc"), [])
        self.assertEqual(self.held, {})
        self.assertFalse(self.saved["on"])
        self.assertIn("Confirmed: the projector is back on the PC's picture.", said)
        self.assertIn("The room lights stay as they are.", said)
        self.assertEqual(self.lights(), ["off", "off"])

    def test_what_was_off_before_stays_off_after(self):
        self.flow, self.sync = False, False
        self.states[night_work.DESK] = ["off", T0]
        self.projector.shows = "dark"                           # switched off by its remote earlier
        said = night_work.control("on")
        self.assertIn("The projector was left as it is: it was already switched off.", said)
        self.assertNotIn("sync off", self.did)
        self.did.clear()
        said = night_work.control("off")
        self.assertEqual(self.did, ["screens on"])
        self.assertEqual(self.projector.shows, "dark")
        self.assertIn("Monitor backlights: Confirmed off again, as they were before.", said)
        self.assertEqual(self.states[night_work.DESK][0], "off")

    def test_strips_on_a_colour_of_their_own_come_back_on_it(self):
        self.sync = False
        night_work.control("on")
        self.assertIn("candle", self.did)
        said = night_work.control("off")
        self.assertEqual(self.states[night_work.DESK][0], "on")
        self.assertIn("Monitor backlights: Confirmed on, as they were.", said)

    def test_asked_twice_what_was_there_before_the_first_time_is_kept(self):
        night_work.control("on")
        night_work.control("on")                                # the desk is dark by now
        self.assertEqual(self.saved["found"]["flow"], True)
        self.assertEqual(self.saved["found"]["sync"], True)

    def test_a_switch_that_does_not_take_changes_nothing(self):
        self.takes = False
        said = night_work.control("on")
        self.assertIn("NOT DONE", said)
        self.assertEqual((self.did, self.saved, self.projector.shows), ([], {}, "pc"))

    def test_lights_that_stay_on_are_said(self):
        with mock.patch.object(night_work, "_read_back", lambda entities, on, seconds=6: ["light.bedroom_lamp"]):
            self.assertIn("NOT CONFIRMED: light.bedroom_lamp did not read off.", night_work.control("on"))

    def test_one_part_failing_does_not_stop_the_rest(self):
        with mock.patch.object(pc_lights, "_rgb_off", side_effect=OSError("OpenRGB is gone")):
            said = night_work.control("on")
        self.assertIn("Keyboard and PC lights: NOT DONE (OpenRGB is gone).", said)
        self.assertEqual(self.did, ["sync off", "candle", "screens off"])
        self.assertEqual(self.projector.shows, "dark")

    def test_without_the_watcher_the_pc_staying_awake_is_not_claimed(self):
        with mock.patch.object(night_work, "_kept_awake", lambda wait=8: False):
            self.assertIn("NOT CONFIRMED: Windows was not told to keep the PC awake", night_work.control("on"))

    def test_status_says_which(self):
        self.assertIn("Night work mode is off.", night_work.control("status"))
        night_work.control("on")
        self.assertIn("Night work mode is on since 11:30 PM.", night_work.control("status"))
        self.answers = False
        self.assertIn("unknown", night_work.control("status"))


class SwitchedOnThePhone(Bedroom):
    def test_on_and_off_on_the_phone_are_followed(self):
        self.assertIsNone(self.look())
        self.set(night_work.SWITCH, "on")
        self.assertEqual(self.look(), "on")
        self.assertEqual(self.projector.shows, "dark")
        self.assertEqual(self.did, ["sync off", "candle", "rgb off", "screens off"])
        self.assertIsNone(self.look())                          # done once, not at every look
        self.set(night_work.SWITCH, "off")                      # or Home Assistant at 9:30
        self.assertEqual(self.look(), "off")
        self.assertEqual(self.projector.shows, "pc")
        self.assertIsNone(self.look())
        self.assertEqual(self.did.count("rgb on"), 1)

    def test_windows_is_told_for_as_long_as_it_is_on(self):
        self.look()
        self.set(night_work.SWITCH, "on")
        self.look()
        self.look()
        self.set(night_work.SWITCH, "off")
        self.look()
        self.assertEqual(self.kept, [False, True, True, False])

    def test_home_assistant_not_answering_is_not_a_switch(self):
        night_work.control("on")
        self.did.clear()
        self.answers = False
        self.assertIsNone(self.look())
        self.assertEqual(self.did, [])
        self.assertTrue(self.saved["on"])

    def test_already_on_after_a_restart_nothing_is_done_twice(self):
        night_work.control("on")
        self.did.clear()
        self.watch = night_work.Watch(clock=lambda: self.now, say=self.said.append, awake=self.kept.append)
        self.assertIsNone(self.look())
        self.assertEqual(self.did, [])
        self.assertEqual(self.kept, [True])                     # the new watcher tells Windows again


class HowItEnds(Bedroom):
    def test_five_minutes_before_the_alarm(self):
        night_work.control("on")
        self.alarm = datetime.datetime(2026, 12, 8, 6, 0).timestamp()
        self.now = self.alarm - 6 * 60
        self.assertIsNone(self.look(0))
        self.now = self.alarm - 5 * 60
        self.watch.last = self.now                              # the PC was awake all night: no gap between looks
        self.assertEqual(self.look(0), "ended")
        self.assertEqual(self.states[night_work.SWITCH][0], "off")
        self.assertEqual(self.projector.shows, "pc")
        self.assertIn("the alarm is five minutes away", self.said[-1])

    def test_switched_on_after_that_moment_it_stays(self):
        self.alarm = datetime.datetime(2026, 12, 8, 6, 0).timestamp()
        self.now = self.alarm - 60                              # 5:59, on purpose
        night_work.control("on")
        self.watch.last = self.now
        self.assertIsNone(self.look())
        self.assertEqual(self.projector.shows, "dark")

    def test_the_pc_having_slept_ends_it(self):
        night_work.control("on")
        self.look()
        self.did.clear()
        self.assertEqual(self.look(3 * 3600), "ended")          # sleep_computer, or night mode asked for later
        self.assertEqual(self.states[night_work.SWITCH][0], "off")
        self.assertEqual(self.did, ["rgb on", "sync on", "screens on"])
        self.assertIn("the PC has been asleep", self.said[-1])
        self.assertIsNone(self.look())

    def test_asleep_and_home_assistant_slow_to_come_back_it_still_ends(self):
        night_work.control("on")
        self.look()
        self.answers = False
        self.assertIsNone(self.look(3 * 3600))
        self.answers = True
        self.assertEqual(self.look(), "ended")

    def test_a_switch_that_will_not_go_off_undoes_nothing(self):
        night_work.control("on")
        self.look()
        self.did.clear()
        self.takes = False
        self.assertIsNone(self.look(3 * 3600))
        self.assertEqual(self.did, [])
        self.assertTrue(self.saved["on"])
        self.takes = True
        self.assertEqual(self.look(), "ended")

    def test_a_projector_that_did_not_answer_is_asked_again(self):
        night_work.control("on")
        self.projector.on = False                               # off the Wi-Fi for a moment
        self.assertIn("NOT CONFIRMED: the projector is not back", night_work.control("off"))
        self.assertIsNone(self.look())
        self.projector.on = True
        self.look()
        self.assertEqual(self.projector.shows, "pc")
        self.assertNotIn("relight", self.saved)
        self.assertIn("the projector answered", self.said[-1])

    def test_it_is_not_asked_for_ever(self):
        night_work.control("on")
        self.projector.on = False
        night_work.control("off")
        self.look(night_work.RELIGHT_FOR + 60)
        self.assertNotIn("relight", self.saved)


class TheWorkIsDone(Bedroom):
    """Night mode takes over once the work has ended, and never before."""

    def night(self):
        return self.states[night_work.NIGHT][0]

    def wait(self, minutes):
        """That long passes, a look every minute. What the looks decided, without the Nones."""
        decided = []
        for _ in range(minutes):
            self.now += 60
            self.watch.last = self.now          # awake the whole time: no gap between looks
            decided.append(self.watch.look())
        return [d for d in decided if d]

    def test_an_agent_of_jarvis_finishing_hands_over_after_the_quiet_time(self):
        self.work = ["the Builder agent"]
        night_work.control("on")
        self.assertEqual(self.wait(90), [])                    # at work for an hour and a half: nothing
        self.work = []
        self.assertEqual(self.wait(29), [])
        self.assertEqual(self.night(), "off")
        self.assertEqual(self.wait(2), ["handed over"])
        self.assertEqual(self.night(), "on")
        self.assertEqual(self.states[night_work.SWITCH][0], "on")       # this mode ends when the PC has slept
        self.assertEqual(self.projector.shows, "dark")                  # nothing is lit up on the way
        self.assertIn("the last was the Builder agent", self.said[-1])
        self.assertEqual(self.wait(5), [])                              # asked once

    def test_an_agent_session_jarvis_did_not_start_counts_as_work(self):
        night_work.control("on")
        for _ in range(60):                                    # Claude Code in a terminal, writing its log as it goes
            self.log = (self.now, "a Claude Code session (C--Users-Lemab-Jarvis)")
            self.assertEqual(self.wait(1), [])
        self.assertEqual(self.wait(28), [])                    # its last line was written a minute before the loop ended
        self.assertEqual(self.wait(2), ["handed over"])
        self.assertIn("a Claude Code session", self.said[-1])

    def test_no_work_ever_seen_the_pc_stays_awake_all_night(self):
        self.log = (T0 - 60, "a Claude Code session (old)")    # written before the mode went on
        night_work.control("on")
        self.assertEqual(self.wait(6 * 60), [])
        self.assertEqual(self.night(), "off")

    def test_jarvis_answering_the_request_is_not_work(self):
        night_work.control("on")
        self.log = (T0 + 30, "a Claude Code session (C--Users-Lemab-Jarvis)")
        self.assertEqual(self.wait(3 * 60), [])
        self.assertEqual(self.night(), "off")

    def test_work_that_starts_again_starts_the_quiet_time_again(self):
        self.work = ["the Builder agent"]
        night_work.control("on")
        self.wait(5)
        self.work = []
        self.wait(20)
        self.work = ["an away job"]
        self.wait(5)
        self.work = []
        self.assertEqual(self.wait(29), [])
        self.assertEqual(self.wait(2), ["handed over"])

    def test_someone_at_the_keyboard_holds_it_off(self):
        self.work = ["the Builder agent"]
        night_work.control("on")
        self.wait(2)
        self.work = []
        self.idle = 30.0
        self.assertEqual(self.wait(60), [])
        self.idle = 3600.0
        self.assertEqual(self.wait(2), ["handed over"])

    def test_night_mode_not_taking_is_tried_again(self):
        self.work = ["the Builder agent"]
        night_work.control("on")
        self.wait(2)
        self.work = []
        self.wait(29)
        self.answers = False
        self.wait(5)
        self.assertNotIn("handed", self.saved)
        self.answers = True
        self.assertEqual(self.wait(2), ["handed over"])

    def test_the_answer_and_the_status_say_what_will_happen(self):
        self.work = ["the Builder agent"]
        said = night_work.control("on")
        self.assertIn("the Builder agent keeps running", said)
        self.assertIn("30 minutes pass without any, night mode takes over", said)
        self.wait(3)
        self.assertIn("Work was last seen 0 minutes ago (the Builder agent)", night_work.control("status"))
        self.work = []
        self.wait(31)
        self.assertIn("night mode was switched on", night_work.control("status"))

    def test_with_nothing_seen_the_answer_says_it_stays_awake(self):
        said = night_work.control("on")
        self.assertIn("no work is running on it that can be seen from here", said)
        self.assertIn("if none is ever seen, the PC stays awake", said)
        self.wait(3)
        self.assertIn("No work has been seen since it went on", night_work.control("status"))


class TheSessionLogs(unittest.TestCase):
    def test_the_newest_log_is_found_in_any_folder(self):
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            claude, codex = Path(folder) / ".claude" / "projects", Path(folder) / ".codex" / "sessions"
            for path, at in ((claude / "C--Jarvis" / "a.jsonl", 1000), (claude / "C--Hobbes" / "sub" / "b.jsonl", 3000),
                             (codex / "2026" / "12" / "07" / "rollout.jsonl", 2000), (claude / "C--Jarvis" / "notes.md", 9000)):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("{}", encoding="utf-8")
                os.utime(path, (at, at))
            with mock.patch.object(night_work, "AGENT_LOGS", (claude, codex)):
                self.assertEqual(night_work._newest_log(), (3000.0, "a Claude Code session (C--Hobbes)"))
            with mock.patch.object(night_work, "AGENT_LOGS", (codex, Path(folder) / "missing")):
                self.assertEqual(night_work._newest_log(), (2000.0, "a Codex session (2026)"))


class TheOtherFeatures(Bedroom):
    def test_night_mode_asked_for_later_gets_the_projector(self):
        night_work.control("on")
        got = room.claim("projector", "night", "night display")
        self.assertEqual((got.got, self.projector.shows), ("night display", "night display"))
        night_work.control("off")
        self.assertEqual(self.projector.shows, "night display")     # night mode still has it

    def test_the_empty_room_rule_does_not_sleep_a_held_pc(self):
        import tools
        with mock.patch.object(tools, "running_work", return_value=[]), \
                mock.patch.object(room_power, "_remote", return_value=[]), \
                mock.patch.dict("sys.modules", {"cinema": mock.Mock(is_on=lambda: False)}):
            self.assertEqual(room_power._busy(), [])
            night_work.control("on")
            self.assertEqual(room_power._busy(), ["a hold on the PC (night work mode is on)"])
            night_work.control("off")
            self.assertEqual(room_power._busy(), [])

    def test_jarvis_has_the_tool_and_must_pass_on_its_failures(self):
        import tools
        import truth_guard
        self.assertIn(tools.night_work_mode, tools.TOOLS)
        self.assertIn("night_work_mode", truth_guard.MUST_REPORT_FAILURE)


class HomeAssistantPlan(unittest.TestCase):
    def setUp(self):
        scripts = Path(__file__).resolve().parents[1] / "scripts"

        def load(name):
            spec = importlib.util.spec_from_file_location(name, scripts / f"{name}.py")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module
        self.night, self.work = load("bedroom_night_mode"), load("bedroom_night_work_mode")

    def test_presence_is_guarded_once_and_night_modes_guard_stays(self):
        config = {"description": "x", "actions": [{"choose": [
            {"conditions": [{"condition": "trigger", "id": "arrive"}], "sequence": []},
            {"conditions": [{"condition": "trigger", "id": "empty"}], "sequence": []}]}]}
        both = self.night.guard_presence(self.night.guard_presence(config), self.work.GUARD, "Night work mode")
        again = self.night.guard_presence(both, self.work.GUARD, "Night work mode")
        arrive = again["actions"][0]["choose"][0]["conditions"]
        self.assertEqual((arrive.count(self.work.GUARD), arrive.count(self.night.GUARD)), (1, 1))
        self.assertNotIn(self.work.GUARD, again["actions"][0]["choose"][1]["conditions"])    # leaving still switches off
        self.assertEqual(again["description"].count("input_boolean.night_work_mode"), 1)

    def test_the_automation_only_darkens_the_room_and_ends_at_half_past_nine(self):
        start, morning = self.work.AUTOMATION["actions"][0]["choose"]
        self.assertEqual([step["action"] for step in start["sequence"]], ["light.turn_off"])
        self.assertEqual(start["sequence"][0]["target"]["entity_id"], list(night_work.ROOM_LIGHTS))
        self.assertEqual(morning["sequence"][0]["target"]["entity_id"], night_work.SWITCH)
        self.assertIn({"trigger": "time", "at": "09:30:00", "id": "morning"}, self.work.AUTOMATION["triggers"])


if __name__ == "__main__":
    unittest.main()
