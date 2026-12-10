"""The screens kept dark for the night (pc_lights, asked for 2026-12-10). Nothing real is touched: the screens'
power message, the idle reading and the saved file are stand-ins."""
import datetime
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import pc_lights
import room_power


def at(*parts):
    return datetime.datetime(*parts).timestamp()


class WhenTheHoldEnds(unittest.TestCase):
    def test_the_alarm_ends_it_when_it_comes_before_half_past_nine(self):
        self.assertEqual(pc_lights.keep_dark_until(at(2026, 12, 10, 0, 12), alarm=datetime.time(6, 0)),
                         at(2026, 12, 10, 6, 0))

    def test_without_an_alarm_it_ends_at_half_past_nine(self):
        self.assertEqual(pc_lights.keep_dark_until(at(2026, 12, 9, 23, 0), alarm=False),
                         at(2026, 12, 10, 9, 30))

    def test_after_this_mornings_alarm_it_still_ends_at_half_past_nine(self):
        self.assertEqual(pc_lights.keep_dark_until(at(2026, 12, 10, 7, 0), alarm=datetime.time(6, 0)),
                         at(2026, 12, 10, 9, 30))


class EachLook(unittest.TestCase):
    def test_idle_for_two_minutes_switches_them_off_again(self):
        self.assertEqual(pc_lights.keep_look(100, 121, 200), "off")

    def test_someone_using_the_pc_is_left_alone(self):
        self.assertIsNone(pc_lights.keep_look(100, 5, 200))

    def test_its_time_up_ends_it(self):
        self.assertEqual(pc_lights.keep_look(200, 500, 200), "end")


class TheHold(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.sent = []
        for name, value in (("KEEP_DARK_PATH", Path(folder.name) / "keep-dark.json"),
                            ("KEEP_DARK_EVERY", .05), ("_idle_seconds", lambda: 600),
                            ("_screens_power", self.sent.append)):
            patch = mock.patch.object(pc_lights, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(pc_lights.end_keep_dark, log=lambda line: None)

    def test_off_holds_them_dark_and_on_ends_it(self):
        with mock.patch.object(pc_lights.ctypes, "windll") as windll:
            pc_lights.keep_dark(until=time.time() + 60, first=0, log=lambda line: None)
            time.sleep(.3)
            self.assertTrue(pc_lights.keeping_dark())
            self.assertGreaterEqual(self.sent.count(2), 2)          # sent again while nobody uses the PC
            self.assertTrue(pc_lights.KEEP_DARK_PATH.exists())
            pc_lights._screens(True)
        self.assertFalse(pc_lights.keeping_dark())
        self.assertFalse(pc_lights.KEEP_DARK_PATH.exists())
        windll.user32.mouse_event.assert_called()
        count = len(self.sent)
        time.sleep(.2)
        self.assertEqual(len(self.sent), count + 0, "the loop stopped")

    def test_it_survives_a_restart(self):
        pc_lights._save_hold(time.time() + 60)
        self.assertIsNotNone(pc_lights.resume_keep_dark())
        self.assertTrue(pc_lights.keeping_dark())

    def test_a_hold_whose_time_passed_is_not_resumed(self):
        pc_lights._save_hold(time.time() - 60)
        self.assertIsNone(pc_lights.resume_keep_dark())
        self.assertFalse(pc_lights.KEEP_DARK_PATH.exists())

    def test_a_walk_in_does_not_wake_them_while_it_holds(self):
        pc_lights.keep_dark(until=time.time() + 60, log=lambda line: None)
        with mock.patch.object(pc_lights, "_screens") as screens:
            room_power._screens()
        screens.assert_not_called()


if __name__ == "__main__":
    unittest.main()
