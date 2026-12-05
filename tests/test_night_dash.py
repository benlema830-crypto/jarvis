"""The night display's data: when the laptop shows it, the alarm either side of now,
which launch is next, and that a slow source never holds the page up."""
import datetime
import os
import threading
import time
import unittest
from unittest import mock

os.environ.setdefault("JARVIS_UNDER_TEST", "1")
import night_dash  # noqa: E402


def at(text):
    return datetime.datetime.fromisoformat(text)


def setUpModule():
    """The alarm as it comes: 6:40 on weekdays, not whatever the owner has it set to today."""
    import tempfile
    from pathlib import Path
    import morning_wakeup
    folder = tempfile.TemporaryDirectory()
    patcher = mock.patch.object(morning_wakeup, "PATH", Path(folder.name) / "wake.json")
    patcher.start()
    Path(folder.name, "alarm.json").write_text('{"time": "06:40"}', encoding="utf-8")   # these were written at 6:40
    unittest.addModuleCleanup(patcher.stop)
    unittest.addModuleCleanup(folder.cleanup)


class ModeTest(unittest.TestCase):
    """2026-12-02 is a Wednesday (an alarm day at 6:40), 2026-12-05 a Saturday."""

    def wake(self, text):
        return datetime.datetime.combine(at(text).date(), datetime.time(6, 40))

    def test_daytime_is_the_boards(self):
        mode = night_dash.Mode()
        self.assertFalse(mode.decide(at("2026-12-02T14:00"), False, self.wake("2026-12-02T14:00")))

    def test_evening_waits_for_the_lights_to_go_off(self):
        mode = night_dash.Mode()
        self.assertFalse(mode.decide(at("2026-12-02T21:30"), True))
        self.assertTrue(mode.decide(at("2026-12-02T22:15"), False))

    def test_a_short_light_in_the_night_changes_nothing_and_a_long_one_hands_back_the_board(self):
        mode = night_dash.Mode()
        mode.decide(at("2026-12-03T01:00"), False, self.wake("2026-12-03T01:00"))
        self.assertTrue(mode.decide(at("2026-12-03T02:00:00"), True, self.wake("2026-12-03T02:00")))
        self.assertTrue(mode.decide(at("2026-12-03T02:01:30"), True, self.wake("2026-12-03T02:00")))
        self.assertFalse(mode.decide(at("2026-12-03T02:02:30"), True, self.wake("2026-12-03T02:00")))
        self.assertTrue(mode.decide(at("2026-12-03T02:30"), False, self.wake("2026-12-03T02:00")))   # dark again

    def test_it_stays_through_the_alarm_and_for_45_minutes_after(self):
        mode, wake = night_dash.Mode(), self.wake("2026-12-03T06:00")
        mode.decide(at("2026-12-03T06:00"), False, wake)
        self.assertTrue(mode.decide(at("2026-12-03T06:41"), True, wake))    # the alarm switched the lights on
        self.assertTrue(mode.decide(at("2026-12-03T07:20"), True, wake))
        self.assertFalse(mode.decide(at("2026-12-03T07:26"), True, wake))
        self.assertFalse(mode.decide(at("2026-12-03T07:26"), False, wake))  # daytime, whatever the lights do

    def test_a_day_without_an_alarm_stays_45_minutes_after_the_lights_come_on(self):
        mode = night_dash.Mode()
        mode.decide(at("2026-12-05T07:00"), False)
        self.assertTrue(mode.decide(at("2026-12-05T08:00"), True))
        self.assertTrue(mode.decide(at("2026-12-05T08:40"), True))
        self.assertFalse(mode.decide(at("2026-12-05T08:46"), True))
        self.assertFalse(night_dash.Mode().decide(at("2026-12-05T09:45"), False))   # never past 9:30

    def test_without_home_assistant_it_goes_by_the_clock(self):
        mode = night_dash.Mode()
        self.assertFalse(mode.decide(at("2026-12-02T21:00"), None))
        self.assertTrue(mode.decide(at("2026-12-02T23:05"), None))
        self.assertTrue(mode.decide(at("2026-12-03T03:00"), None, self.wake("2026-12-03T03:00")))


class WakeTest(unittest.TestCase):
    def test_the_alarm_either_side_of_now(self):
        found = night_dash.wake(at("2026-12-03T02:10"))                     # Thursday, before the alarm
        self.assertEqual(datetime.datetime.fromtimestamp(found["next"]), at("2026-12-03T06:40"))
        self.assertEqual(datetime.datetime.fromtimestamp(found["prev"]), at("2026-12-02T06:40"))
        self.assertEqual(found["today"], at("2026-12-03T06:40"))

    def test_the_weekend_has_no_alarm(self):
        found = night_dash.wake(at("2026-12-05T02:10"))                     # Saturday
        self.assertIsNone(found["today"])
        self.assertEqual(datetime.datetime.fromtimestamp(found["next"]), at("2026-12-07T06:40"))
        self.assertEqual(datetime.datetime.fromtimestamp(found["prev"]), at("2026-12-04T06:40"))


    def test_the_time_the_owner_asked_for(self):
        import morning_wakeup
        self.addCleanup(lambda: morning_wakeup.PATH.with_name("alarm.json").write_text('{"time": "06:40"}', encoding="utf-8"))
        morning_wakeup.set_alarm("06:00", "next", now=at("2026-12-02T23:40"), api=lambda *_: {})
        found = night_dash.wake(at("2026-12-03T02:10"))
        self.assertEqual(datetime.datetime.fromtimestamp(found["next"]), at("2026-12-03T06:00"))
        self.assertEqual(found["today"], at("2026-12-03T06:00"))


class LaunchTest(unittest.TestCase):
    ITEM = {"name": "Falcon 9 Block 5 | CHORUS", "net": "2026-12-04T12:55:00Z", "status": {"abbrev": "Go"},
            "net_precision": {"abbrev": "MIN"}, "rocket": {"configuration": {"name": "Falcon 9"}},
            "mission": {"name": "CHORUS"}, "pad": {"name": "Space Launch Complex 40",
                                                   "location": {"name": "Cape Canaveral SFS, FL, USA"}}}

    def test_the_first_launch_still_to_fly(self):
        now = at("2026-12-03T00:00+00:00").timestamp()
        flown = {**self.ITEM, "name": "Old", "net": "2026-12-02T10:00:00Z", "status": {"abbrev": "Success"}}
        found = night_dash.pick_launch([flown, {"name": "No time"}, self.ITEM], now)
        self.assertEqual((found["rocket"], found["mission"], found["status"], found["exact"]), ("Falcon 9", "CHORUS", "Go", True))
        self.assertEqual(found["net"], at("2026-12-04T12:55+00:00").timestamp())
        self.assertEqual(found["site"], "Cape Canaveral SFS, FL, USA")

    def test_names_come_from_the_title_when_the_parts_are_missing(self):
        bare = {"name": "Electron | The Moon God Awakens", "net": "2026-12-09T01:00:00Z"}
        found = night_dash.pick_launch([bare], at("2026-12-03T00:00+00:00").timestamp())
        self.assertEqual((found["rocket"], found["mission"], found["exact"]), ("Electron", "The Moon God Awakens", False))

    def test_nothing_to_show(self):
        self.assertIsNone(night_dash.pick_launch([], time.time()))


class WeatherTest(unittest.TestCase):
    def test_shaped_for_the_plate(self):
        data = {"current": {"time": "2026-12-02T23:15", "temperature_2m": 20.6, "apparent_temperature": 11.8,
                            "weather_code": 73, "wind_speed_10m": 13.6, "wind_direction_10m": 314, "wind_gusts_10m": 24.2,
                            "rain": 0, "showers": 0, "snowfall": 0.63, "cloud_cover": 100},
                "daily": {"temperature_2m_max": [30.1, 27.6], "temperature_2m_min": [18.0, 13.9],
                          "precipitation_probability_max": [80, 60], "weather_code": [73, 71]}}
        found = night_dash.shape_weather(data, True)
        self.assertEqual((found["temp"], found["feels"], found["unit"], found["words"]), (21, 12, "F", "snow"))
        self.assertEqual((found["wind"], found["wind_from"], found["snow"], found["rain"]), (14, 314, 0.63, 0.0))
        self.assertEqual(found["day"], {"label": "tomorrow", "high": 28, "low": 14, "words": "snow", "falling": "snow",
                                        "chance": 60})                       # at night it is tomorrow that matters

    def test_before_the_evening_it_is_today(self):
        data = {"current": {"time": "2026-12-03T06:45", "temperature_2m": 15, "weather_code": 0},
                "daily": {"temperature_2m_max": [30, 27], "temperature_2m_min": [18, 13],
                          "precipitation_probability_max": [10, 60], "weather_code": [1, 71]}}
        found = night_dash.shape_weather(data, True)
        self.assertEqual((found["day"]["label"], found["day"]["high"], found["day"]["falling"]), ("today", 30, "rain"))
        self.assertEqual(found["feels"], 0)                                   # a missing reading is a number, not a crash


class KeptTest(unittest.TestCase):
    def test_asking_never_waits_and_a_failure_keeps_the_last_value(self):
        release, calls = threading.Event(), []

        def fetch():
            calls.append(1)
            release.wait(5)
            if len(calls) > 1:
                raise OSError("down")
            return "first"
        kept = night_dash.Kept(fetch, seconds=60, retry=30)
        began = time.time()
        self.assertIsNone(kept.get())                  # the fetch is still running
        self.assertIsNone(kept.get())                  # and isn't started twice
        self.assertLess(time.time() - began, 1)
        release.set()
        for _ in range(100):
            if kept.value:
                break
            time.sleep(.02)
        self.assertEqual(kept.get(), "first")
        self.assertEqual(len(calls), 1)
        self.assertIsNone(kept.get(now=time.time() + 61 * 60))   # too old to show; and that asks again
        for _ in range(100):
            if not kept.busy:
                break
            time.sleep(.02)
        self.assertEqual(len(calls), 2)
        self.assertEqual(kept.get(), "first")          # the failed refresh kept what it had


class SnapshotTest(unittest.TestCase):
    def test_one_answer_with_everything_even_when_nothing_has_arrived(self):
        with mock.patch.object(night_dash, "PLACE", mock.Mock(get=lambda now=None: None)), \
             mock.patch.object(night_dash, "WEATHER", mock.Mock(get=lambda now=None: None)), \
             mock.patch.object(night_dash, "LAUNCH", mock.Mock(get=lambda now=None: None)), \
             mock.patch.object(night_dash, "ISS", mock.Mock(get=lambda now=None: None)), \
             mock.patch.object(night_dash, "ROOM_STATE", mock.Mock(get=lambda now=None: None)), \
             mock.patch.object(night_dash, "MODE", night_dash.Mode()):
            found = night_dash.snapshot(at("2026-12-03T02:10").timestamp())
        self.assertEqual(set(found), {"now", "utc_offset", "place", "weather", "launch", "iss", "room", "wake", "night"})
        self.assertEqual(found["room"], {"occupied": None, "lights": None})
        self.assertTrue(found["night"])                 # 2 AM, Home Assistant silent: by the clock
        self.assertEqual(datetime.datetime.fromtimestamp(found["wake"]["next"]), at("2026-12-03T06:40"))

    def test_the_note_for_a_display_that_runs_by_itself(self):
        place = {"lat": 45.0, "lon": -93.0, "city": "Somewhere", "fahrenheit": True}
        with mock.patch.object(night_dash, "PLACE", mock.Mock(value=None)),              mock.patch.object(night_dash, "_place", lambda: place):
            found = night_dash.note(at("2026-12-03T02:10").timestamp())
        self.assertTrue(found["own"])                   # the page fetches the forecast, the launch and the station
        self.assertEqual(found["place"], place)
        self.assertEqual(datetime.datetime.fromtimestamp(found["wake"]["next"]), at("2026-12-03T06:40"))
        self.assertNotIn("weather", found)

        def lost():
            raise OSError("no network")
        with mock.patch.object(night_dash, "PLACE", mock.Mock(value=None)), mock.patch.object(night_dash, "_place", lost):
            self.assertIsNone(night_dash.note()["place"])      # the clock still shows

    def test_the_page_and_its_data_are_served(self):
        import brain
        for route in ("/night", "/night.css", "/night.js", "/night-kit.js", "/night-land.js", "/night-clocks.js",
                      "/night-own.js"):
            self.assertTrue((brain.ROOT / "hud" / brain.ASSETS[route][0]).is_file(), route)
        page = (brain.ROOT / "hud" / "night.html").read_text(encoding="utf-8")
        for script in ("/night-land.js", "/night-kit.js", "/night-clocks.js", "/night-own.js", "/night.js"):
            self.assertIn(f'src="{script}"', page)
        self.assertNotIn("shell-orb", page)             # the orb is not part of the night display


if __name__ == "__main__":
    unittest.main()
