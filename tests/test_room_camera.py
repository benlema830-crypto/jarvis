"""The room camera (2026-12-01): Jarvis can look at the room, and a person seen while the owner is out is sent
to their phone with a picture."""
import io
import unittest
from unittest import mock

from PIL import Image

import home_assistant
import room_camera
import tools
import truth_guard


def jpeg(size=(2880, 1616)):
    buf = io.BytesIO()
    Image.new("RGB", size, "grey").save(buf, format="JPEG")
    return buf.getvalue()


class LookTest(unittest.TestCase):
    def test_the_brain_gets_the_picture_shrunk_and_told_where_it_is_from(self):
        with mock.patch.object(room_camera, "picture", return_value=jpeg()), \
                mock.patch.object(room_camera, "_state", return_value="day"):
            image, words = room_camera.look()
        self.assertEqual(image["source"]["media_type"], "image/jpeg")
        self.assertIn("shelf in the corner", words["text"])
        self.assertNotIn("night vision", words["text"])

    def test_night_vision_is_said_so_colours_arent_guessed(self):
        with mock.patch.object(room_camera, "picture", return_value=jpeg((640, 360))), \
                mock.patch.object(room_camera, "_state", return_value="night"):
            self.assertIn("night vision", room_camera.look()[1]["text"])

    def test_no_picture_is_a_plain_sentence_and_privacy_mode_is_named(self):
        with mock.patch.object(room_camera, "_state", return_value="on"):
            reason = room_camera._why_no_picture()
        self.assertIn("privacy mode", reason)
        with mock.patch.object(room_camera, "picture", side_effect=home_assistant.HomeError(reason)):
            self.assertEqual(room_camera.look(), reason)
        with mock.patch.object(room_camera, "_state", return_value="off"):
            self.assertIn("unplugged", room_camera._why_no_picture())

    def test_looking_at_the_room_is_a_tool_that_only_looks(self):
        self.assertIn("look_at_room", tools.TOOLS_BY_NAME)
        self.assertTrue(tools.READ_ONLY.search("look_at_room"))
        self.assertIn("look_at_room", truth_guard.READ_TOOLS)


class House:
    """A fake Home Assistant and phone: what the camera's person sensor and the owner's phone say."""

    def __init__(self, phone="not_home"):
        self.person, self.phone, self.now = "off", phone, 1000.0
        self.sent, self.camera_works = [], True
        self.watcher = room_camera.Watcher(self.read, self.take, lambda path, caption: self.sent.append((path, caption)),
                                           keep=lambda data, now: "kept.jpg", clock=lambda: self.now)

    def read(self, entity):
        return {"state": self.person if entity == room_camera.PERSON_SEEN else self.phone}

    def take(self):
        if not self.camera_works:
            raise home_assistant.HomeError("no picture")
        return b"jpeg"

    def sees(self, person, minutes_later=0):
        self.person, self.now = person, self.now + minutes_later * 60
        return self.watcher.poll()


class WatcherTest(unittest.TestCase):
    def test_a_person_appearing_while_the_phone_is_away_sends_the_picture(self):
        house = House()
        self.assertIsNone(house.sees("off"))
        self.assertEqual(house.sees("on"), "alerted")
        path, caption = house.sent[0]
        self.assertEqual(path, "kept.jpg")
        self.assertIn("Someone is in your room", caption)
        self.assertIsNone(house.sees("on"))          # still the same person: one alert
        self.assertEqual(len(house.sent), 1)

    def test_nothing_is_sent_while_the_owner_is_home_or_the_phone_cant_say(self):
        for phone in ("home", "unknown", "unavailable"):
            house = House(phone)
            house.sees("off")
            self.assertIn("home", house.sees("on"))
            self.assertEqual(house.sent, [])

    def test_someone_already_there_at_startup_or_after_a_gap_is_not_news(self):
        house = House()
        self.assertIsNone(house.sees("on"))           # Jarvis started with a person already in view
        house.sees("off")
        self.assertIsNone(house.sees("unavailable"))  # privacy mode or the camera dropped off
        self.assertIsNone(house.sees("on"))
        self.assertEqual(house.sent, [])

    def test_walking_in_and_out_is_one_alert_for_ten_minutes(self):
        house = House()
        house.sees("off")
        self.assertEqual(house.sees("on"), "alerted")
        house.sees("off", minutes_later=1)
        self.assertEqual(house.sees("on", minutes_later=1), "cooldown")
        house.sees("off", minutes_later=1)
        self.assertEqual(house.sees("on", minutes_later=10), "alerted")
        self.assertEqual(len(house.sent), 2)

    def test_without_a_picture_the_words_still_go_and_say_so(self):
        house = House()
        house.camera_works = False
        house.sees("off")
        self.assertEqual(house.sees("on"), "alerted")
        path, caption = house.sent[0]
        self.assertIsNone(path)
        self.assertIn("couldn't get a picture", caption)


if __name__ == "__main__":
    unittest.main()
