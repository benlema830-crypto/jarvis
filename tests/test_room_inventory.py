"""The room inventory (2026-12-01): what is in the bedroom and where, remembered between looks with the camera."""
import datetime
import pathlib
import tempfile
import unittest
from unittest import mock

from PIL import Image

import home_assistant
import room_camera
import room_inventory
import tools
import truth_guard

NOON = datetime.datetime(2026, 12, 2, 12, 0).timestamp()
FIRST = [("black over-ear headphones", "on the desk, left of the mouse", "desk"),
         ("white-backed phone", "on the bed, below the pillows", "bed"),
         ("silver table lamp", "on the dresser", "bed")]


class ParseTest(unittest.TestCase):
    def test_lines_become_things_and_anything_else_is_dropped(self):
        found = room_inventory.parse("Here is the list:\n"
                                     "name | where | aim\n"
                                     "- black mouse | on the mouse pad | Desk\n"
                                     "2. red book | on the bed | under the bed\n"
                                     "black mouse | on the floor | room\n"
                                     "a line with no bars\n"
                                     " | nowhere | desk\n")
        self.assertEqual(found, [("black mouse", "on the mouse pad", "desk"), ("red book", "on the bed", "room")])


class MergeTest(unittest.TestCase):
    def test_the_first_look_is_the_list_and_changes_nothing(self):
        data, changes = room_inventory.merge({}, FIRST, NOON)
        self.assertEqual(changes, [])
        self.assertEqual([item["name"] for item in data["items"]], [name for name, _, _ in FIRST])
        self.assertEqual(data["items"][0]["first"], data["items"][0]["seen"])

    def test_a_second_look_tells_moved_new_and_no_longer_in_view_apart(self):
        data, _ = room_inventory.merge({}, FIRST, NOON)
        second = [("Black over-ear headphones", "on the bed, by the pillows", "bed"),   # moved; a capital is no new thing
                  ("silver table lamp", "on the dresser", "bed"),                       # as it was
                  ("brown leather wallet", "on the desk, by the keyboard", "desk")]     # new
        data, changes = room_inventory.merge(data, second, NOON + 3600)
        self.assertEqual(changes, [
            "moved: black over-ear headphones, from on the desk, left of the mouse to on the bed, by the pillows",
            "first noticed: brown leather wallet, on the desk, by the keyboard",
            "no longer in view: white-backed phone (it was on the bed, below the pillows)"])
        phone = [item for item in data["items"] if item["name"] == "white-backed phone"][0]
        self.assertEqual((phone["where"], phone["seen"]), ("on the bed, below the pillows", "2026-12-02T12:00:00"))
        self.assertEqual(phone["gone"], "2026-12-02T13:00:00")
        self.assertEqual([entry["what"] for entry in data["changes"]], changes)

    def test_a_thing_out_of_view_is_said_once_comes_back_and_is_forgotten_after_two_weeks(self):
        data, _ = room_inventory.merge({}, FIRST, NOON)
        data, changes = room_inventory.merge(data, FIRST[:2], NOON + 3600)
        self.assertEqual(len(changes), 1)
        data, changes = room_inventory.merge(data, FIRST[:2], NOON + 7200)
        self.assertEqual(changes, [])                                    # still out of view: not news again
        back, changes = room_inventory.merge(data, FIRST, NOON + 9000)
        self.assertEqual(changes, ["back in view: silver table lamp, on the dresser"])
        self.assertNotIn("gone", back["items"][2])
        later, _ = room_inventory.merge(data, FIRST[:2], NOON + 15 * 86400)
        self.assertEqual(len(later["items"]), 2)


class ScanTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = pathlib.Path(folder.name) / "room-inventory.json"
        self.answers, self.asked = [], []
        for patch in (mock.patch.object(room_inventory, "PATH", self.path),
                      mock.patch.object(room_inventory, "RETRY_SECONDS", 0),
                      mock.patch.object(room_camera, "_shot", side_effect=lambda view: Image.new("RGB", (90, 160))),
                      mock.patch.object(room_camera, "_state", return_value="day"),
                      mock.patch.object(room_camera, "ask_codex", side_effect=self.ask)):
            patch.start()
            self.addCleanup(patch.stop)

    def ask(self, images, question, seconds):
        self.asked.append(([pathlib.Path(image).name for image in images], question))
        return self.answers.pop(0)

    @staticmethod
    def lines(things):
        return "\n".join(" | ".join(thing) for thing in things)

    def test_a_look_sends_every_aim_and_the_list_from_last_time(self):
        more = [(f"thing {n}", "on the dresser", "room") for n in range(4)]
        self.answers = [self.lines(FIRST + more), self.lines(FIRST[1:] + more)]
        said = room_inventory.scan(NOON)
        self.assertIn("7 things in view", said)
        self.assertIn("first look", said)
        self.assertEqual(self.asked[0][0], [f"{view}.jpg" for view in room_camera.VIEWS])
        self.assertNotIn("last time", self.asked[0][1])
        said = room_inventory.scan(NOON + 3600)
        self.assertIn("black over-ear headphones | on the desk, left of the mouse | desk", self.asked[1][1])
        self.assertIn("no longer in view: black over-ear headphones", said)
        remembered = room_inventory.remembered(NOON + 3600 + 600)
        self.assertIn("- white-backed phone: on the bed, below the pillows [bed]", remembered)
        self.assertIn("- black over-ear headphones: on the desk, left of the mouse, last seen today at 12:00 PM",
                      remembered)
        self.assertIn("today at 1:00 PM (10 minutes ago)", remembered)
        self.assertIn("no longer in view: black over-ear headphones", room_inventory.changes(NOON + 4200))

    def test_no_answer_or_no_picture_leaves_the_list_as_it_was(self):
        self.answers = [self.lines(FIRST + [(f"thing {n}", "on the dresser", "room") for n in range(4)]), ""]
        room_inventory.scan(NOON)
        kept = self.path.read_text(encoding="utf-8")
        self.assertTrue(room_inventory.scan(NOON + 3600).startswith("NOT DONE"))
        with mock.patch.object(room_camera, "_shot", side_effect=home_assistant.HomeError("It is in privacy mode.")):
            self.assertEqual(room_inventory.scan(NOON + 7200), "NOT DONE: It is in privacy mode.")
        self.assertEqual(self.path.read_text(encoding="utf-8"), kept)

    def test_one_missed_picture_is_taken_again(self):
        self.answers = [self.lines(FIRST + [(f"thing {n}", "on the dresser", "room") for n in range(4)])]
        shots = [home_assistant.HomeError("The room camera gave no picture.")] + [Image.new("RGB", (90, 160))] * 4
        with mock.patch.object(room_camera, "_shot", side_effect=shots):
            self.assertIn("7 things in view", room_inventory.scan(NOON))

    def test_before_the_first_look_it_says_there_is_no_list(self):
        self.assertIn("haven't looked round", room_inventory.remembered(NOON))
        self.assertIn("haven't looked round", room_inventory.changes(NOON))


class WatcherTest(unittest.TestCase):
    def setUp(self):
        self.now, self.room, self.last, self.dark, self.on, self.looks = NOON, "on", 0.0, False, True, 0
        self.watcher = room_inventory.Watcher(self.read, self.look, lambda: self.last, lambda: self.dark,
                                              enabled=lambda: self.on, clock=lambda: self.now)

    def read(self, entity):
        if self.room is None:
            raise home_assistant.HomeError("The Pi is away.")
        return {"state": self.room}

    def look(self):
        self.looks += 1
        self.last = self.now
        return "Looked round the room."

    def becomes(self, room, seconds=20):
        self.room, self.now = room, self.now + seconds
        return self.watcher.poll()

    def test_it_looks_when_the_room_goes_empty_and_only_then(self):
        self.assertIsNone(self.watcher.poll())                 # someone is in
        self.assertEqual(self.becomes("off"), "Looked round the room.")
        self.assertIsNone(self.becomes("off"))                 # still empty: one look
        self.assertIsNone(self.becomes("on"))
        self.assertIsNone(self.becomes("off", 600))            # out again ten minutes later: too soon
        self.becomes("on")
        self.assertEqual(self.becomes("off", room_inventory.MIN_GAP_SECONDS), "Looked round the room.")
        self.assertEqual(self.looks, 2)

    def test_an_empty_room_at_the_start_is_not_someone_leaving(self):
        self.room = "off"
        self.assertIsNone(self.watcher.poll())
        self.assertIsNone(self.becomes("off"))

    def test_an_unreadable_sensor_does_not_lose_the_moment(self):
        self.watcher.poll()
        self.assertIsNone(self.becomes(None))
        self.assertIsNone(self.becomes("unavailable"))
        self.assertEqual(self.becomes("off"), "Looked round the room.")

    def test_not_in_night_vision_and_not_when_switched_off(self):
        self.watcher.poll()
        self.dark = True
        self.assertIsNone(self.becomes("off"))
        self.dark, self.on = False, False
        self.becomes("on")
        self.assertIsNone(self.becomes("off"))
        self.assertEqual(self.looks, 0)


class ToolTest(unittest.TestCase):
    def test_the_inventory_is_a_tool_that_only_looks(self):
        self.assertIn("room_inventory", tools.TOOLS_BY_NAME)
        self.assertTrue(tools.READ_ONLY.search("room_inventory"))
        self.assertIn("room_inventory", truth_guard.READ_TOOLS)

    def test_the_camera_switches_turn_it_on_and_off(self):
        with mock.patch.object(room_inventory, "switch", return_value="Confirmed: off.") as switch:
            self.assertEqual(room_camera.control("inventory off"), "Confirmed: off.")
            switch.assert_called_once_with(False)


if __name__ == "__main__":
    unittest.main()
