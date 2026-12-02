"""The room camera (2026-12-01): Jarvis can look at the room, and a person seen while the owner is out is sent
to their phone with a picture."""
import base64
import io
import pathlib
import tempfile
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
    def setUp(self):
        room_camera._aimed = ("room", 0.0)   # resting on the whole room, as the camera does when left alone

    def test_the_brain_gets_the_picture_shrunk_and_told_where_it_is_from(self):
        with mock.patch.object(room_camera, "picture", return_value=jpeg()), \
                mock.patch.object(room_camera, "_state", return_value="day"):
            image, words = room_camera.look()
        self.assertEqual(image["source"]["media_type"], "image/jpeg")
        shown = Image.open(io.BytesIO(base64.b64decode(image["source"]["data"])))
        self.assertEqual(shown.size, (898, 1600))   # turned upright (the camera lies on its side) and shrunk
        self.assertIn("bookcase in the window corner", words["text"])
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

    def test_a_named_aim_turns_the_camera_waits_and_says_what_that_aim_shows(self):
        with mock.patch.object(room_camera, "picture", return_value=jpeg((640, 360))), \
                mock.patch.object(room_camera, "_state", return_value="day"), \
                mock.patch.object(home_assistant, "_api") as api, \
                mock.patch.object(room_camera.time, "sleep") as wait:
            words = room_camera.look("Desk")[1]["text"]
            self.assertEqual(api.call_args.args[2], {"entity_id": room_camera.AIM, "option": "Desk"})
            self.assertEqual(wait.call_count, 1)
            self.assertIn("aimed at 'desk'", words)
            self.assertIn("from straight above", words)
            self.assertIn("bedroom door", words)             # what no aim can see is always said
            room_camera.look("desk")                         # again straight away: already there, nothing to wait for
            self.assertEqual(wait.call_count, 1)
            room_camera.look()                               # the whole room again: it has to turn back
            self.assertEqual(api.call_args.args[2]["option"], "Room")
            self.assertEqual(wait.call_count, 2)
            room_camera.look()                               # and now it is resting there
            self.assertEqual(api.call_count, 3)

    def test_a_plain_look_never_moves_a_resting_camera_and_an_unknown_aim_is_refused(self):
        with mock.patch.object(room_camera, "picture", return_value=jpeg((640, 360))), \
                mock.patch.object(room_camera, "_state", return_value="day"), \
                mock.patch.object(home_assistant, "_api") as api:
            self.assertIn("aimed at 'room'", room_camera.look()[1]["text"])
            refused = room_camera.look("door")               # it could see the door until it was laid on its side
            self.assertIn("room, bed, closet, desk", refused)
            self.assertIn("bedroom door", refused)
            api.assert_not_called()

    def test_a_closer_look_is_one_part_of_the_aim_at_full_detail(self):
        with mock.patch.object(room_camera, "picture", return_value=jpeg()), \
                mock.patch.object(room_camera, "_state", return_value="day"), \
                mock.patch.object(home_assistant, "_api"), mock.patch.object(room_camera.time, "sleep"):
            image, words = room_camera.look("desk", "Bottom")
            shown = Image.open(io.BytesIO(base64.b64decode(image["source"]["data"])))
            self.assertEqual(shown.size, (1600, 1283))      # 45% of the height, nearly unshrunk: twice the detail
            self.assertIn("only the bottom part", words["text"])
            self.assertIn("top, middle or bottom", room_camera.look("desk", "left"))

    def test_all_gives_every_aim_named_for_finding_something(self):
        with mock.patch.object(room_camera, "picture", return_value=jpeg((640, 360))), \
                mock.patch.object(room_camera, "_state", return_value="day"), \
                mock.patch.object(home_assistant, "_api") as api, mock.patch.object(room_camera.time, "sleep"):
            blocks = room_camera.look("all")
        self.assertEqual([b["type"] for b in blocks], ["text", "image"] * 4 + ["text"])
        self.assertEqual([b["text"].split("'")[1] for b in blocks[0:8:2]], ["room", "bed", "closet", "desk"])
        self.assertEqual([c.args[2]["option"] for c in api.call_args_list], ["Bed", "Closet", "Desk"])
        self.assertIn("which aim shows it", blocks[-1]["text"])

    def test_the_bed_is_one_word_from_one_picture_and_an_empty_bed_is_looked_at_twice(self):
        answers = iter(["EMPTY", "ASLEEP", "The bed is EMPTY.", "empty", "no idea", "AWAKE"])
        with mock.patch.object(room_camera, "_shot", side_effect=lambda view: Image.new("RGB", (90, 160))) as shot, \
                mock.patch.object(room_camera, "ask_codex", side_effect=lambda path, prompt: next(answers)), \
                mock.patch.object(room_camera.time, "sleep") as wait:
            self.assertEqual(room_camera.bed_state(confirm_empty=True), "asleep")   # the second look overrules
            self.assertEqual(room_camera.bed_state(confirm_empty=True), "empty")
            self.assertEqual(wait.call_count, 2)
            self.assertIsNone(room_camera.bed_state())                              # no clear word: can't say
            self.assertEqual(room_camera.bed_state(), "awake")
            self.assertEqual(shot.call_args.args, ("bed",))
        with mock.patch.object(room_camera, "_shot", side_effect=home_assistant.HomeError("privacy mode")):
            self.assertIsNone(room_camera.bed_state())

    def test_anyone_is_yes_no_or_cant_say(self):
        answers = iter(["PERSON", "Nobody.", "UNSURE", ""])
        with mock.patch.object(room_camera, "_shot", side_effect=lambda view: Image.new("RGB", (90, 160))), \
                mock.patch.object(room_camera, "ask_codex", side_effect=lambda path, prompt: next(answers)):
            self.assertEqual([room_camera.anyone() for _ in range(4)], [True, False, None, None])
        with mock.patch.object(room_camera, "_shot", side_effect=home_assistant.HomeError("privacy mode")):
            self.assertIsNone(room_camera.anyone())

    def test_a_real_question_is_never_sent_from_a_test_run(self):
        self.assertEqual(room_camera.ask_codex("bed.jpg", "anyone?"), "")

    def test_the_siren_and_privacy_say_what_was_confirmed(self):
        states = {room_camera.SIREN: "unknown", room_camera.PRIVACY: "off"}
        with mock.patch.object(room_camera, "_state", side_effect=states.get), \
                mock.patch.object(room_camera, "_switch") as switch, mock.patch.object(room_camera.time, "sleep"):
            self.assertIn("not confirmed", room_camera.control("siren on"))
            self.assertEqual(switch.call_args.args, ("siren", "turn_on", {"entity_id": room_camera.SIREN,
                                                                         "duration": room_camera.SIREN_SECONDS}))
            self.assertIn("NOT CONFIRMED", room_camera.privacy(True))     # the switch never came on
            states.update({room_camera.PRIVACY: "on", room_camera.SIREN: "unavailable"})
            self.assertTrue(room_camera.privacy(True).startswith("Confirmed"))
            switch.reset_mock()
            self.assertIn("privacy mode", room_camera.siren(True))        # no siren while it is private
            switch.assert_not_called()
            self.assertIn("Unknown action", room_camera.control("explode"))

    def test_an_alert_picture_is_kept_upright(self):
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(room_camera, "FOLDER", pathlib.Path(folder)):
            path = room_camera._keep(jpeg((640, 360)), 1796173050)
            with Image.open(path) as kept:
                self.assertEqual(kept.size, (360, 640))

    def test_looking_at_the_room_is_a_tool_that_only_looks(self):
        self.assertIn("look_at_room", tools.TOOLS_BY_NAME)
        self.assertTrue(tools.READ_ONLY.search("look_at_room"))
        self.assertIn("look_at_room", truth_guard.READ_TOOLS)


class House:
    """A fake Home Assistant and phone: what the camera's person sensor and the owner's phone say."""

    def __init__(self, phone="not_home", clip=None):
        self.person, self.phone, self.private, self.now = "off", phone, "off", 1000.0
        self.sent, self.camera_works, self.saved = [], True, {}
        self.watcher = room_camera.Watcher(self.read, self.take, lambda path, caption: self.sent.append((path, caption)),
                                           keep=lambda data, now: "kept.jpg", clock=lambda: self.now,
                                           record=clip, set_privacy=self.set_privacy, saved=self.saved)

    def read(self, entity):
        if entity == room_camera.PRIVACY:
            return {"state": self.private}
        if entity == room_camera.PERSON_SEEN:   # in privacy mode the camera's sensors go offline
            return {"state": "unavailable" if self.private == "on" else self.person}
        return {"state": self.phone}

    def set_privacy(self, on):
        self.private = "on" if on else "off"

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

    def test_a_clip_follows_the_picture_and_the_alert_offers_the_siren(self):
        house = House(clip=lambda now: "next.mp4")
        house.sees("off")
        house.sees("on")
        self.assertEqual([path for path, _ in house.sent], ["kept.jpg", "next.mp4"])
        self.assertIn('Reply "siren"', house.sent[0][1])
        broken = House(clip=mock.Mock(side_effect=RuntimeError("no ffmpeg")))
        broken.sees("off")
        self.assertEqual(broken.sees("on"), "alerted")      # the picture still went
        self.assertEqual(len(broken.sent), 1)

    def test_privacy_mode_lifts_when_the_phone_leaves_and_returns_when_it_comes_home(self):
        house = House(phone="home")
        house.private = "on"
        house.sees("off")
        house.phone = "not_home"
        house.watcher.poll()
        self.assertEqual((house.private, house.saved["restore_privacy"]), ("off", True))
        house.sees("off")
        self.assertEqual(house.sees("on"), "alerted")       # so the away alert works
        house.phone = "home"
        self.assertEqual(house.watcher.poll(), "privacy restored")
        self.assertEqual((house.private, house.saved["restore_privacy"]), ("on", False))

    def test_a_camera_left_watching_is_not_made_private_on_the_way_home(self):
        house = House(phone="home")
        house.sees("off")
        house.phone = "not_home"
        house.sees("off")
        house.phone = "home"
        house.sees("off")
        self.assertEqual((house.private, house.saved), ("off", {}))


if __name__ == "__main__":
    unittest.main()
