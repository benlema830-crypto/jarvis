"""The room camera (2026-12-01): Jarvis can look at the room, and a person seen while the owner is out is sent
to their phone with a picture."""
import base64
import datetime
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


_folder = tempfile.TemporaryDirectory()


def setUpModule():
    """The camera's own folder (alert pictures, a stream hold) is a scratch one for these tests."""
    mock.patch.object(room_camera, "FOLDER", pathlib.Path(_folder.name)).start()


def tearDownModule():
    mock.patch.stopall()
    _folder.cleanup()


def jpeg(size=(2880, 1616)):
    buf = io.BytesIO()
    Image.new("RGB", size, "grey").save(buf, format="JPEG")
    return buf.getvalue()


class EarTest(unittest.TestCase):
    """2026-12-08: the alarm asks the camera's microphone whether the room can hear it."""

    def heard(self, stderr, ffmpeg="ffmpeg"):
        done = mock.Mock(stderr=stderr)
        with mock.patch.object(room_camera.shutil, "which", return_value=ffmpeg), \
                mock.patch.object(room_camera, "_stream_address", return_value="http://ha/stream"), \
                mock.patch.object(room_camera.subprocess, "run", return_value=done) as run:
            return room_camera.loudness(), run

    def test_the_rooms_level_is_read_from_a_few_seconds_of_the_stream(self):
        level, run = self.heard(b"[Parsed_volumedetect_0 @ 0a] mean_volume: -63.2 dB\n[x] max_volume: -34.8 dB\n")
        self.assertEqual(level, -63.2)
        command = run.call_args[0][0]
        self.assertIn("volumedetect", command)
        self.assertIn("-vn", command)             # the sound only

    def test_no_sound_to_read_is_none_not_a_number(self):
        self.assertIsNone(self.heard(b"Server returned 404 Not Found\n")[0])     # privacy mode, or unreachable
        self.assertIsNone(self.heard(b"", ffmpeg=None)[0])
        with mock.patch.object(room_camera.shutil, "which", return_value="ffmpeg"), \
                mock.patch.object(room_camera, "_stream_address", side_effect=OSError("Home Assistant is away")):
            self.assertIsNone(room_camera.loudness())


class LookTest(unittest.TestCase):
    def setUp(self):
        room_camera._aimed = ("room", 0.0)   # resting on the whole room, as the camera does when left alone

    def test_the_brain_gets_the_picture_shrunk_and_told_where_it_is_from(self):
        with mock.patch.object(room_camera, "picture", return_value=jpeg()), \
                mock.patch.object(room_camera, "_state", return_value="day"):
            image, words = room_camera.look()
        self.assertEqual(image["source"]["media_type"], "image/jpeg")
        shown = Image.open(io.BytesIO(base64.b64decode(image["source"]["data"])))
        self.assertEqual(shown.size, (1600, 898))   # shrunk, not turned: the camera stands upright
        self.assertIn("dresser beside the bed", words["text"])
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
            words = room_camera.look("Bed")[1]["text"]       # the bed aim is the preset saved as "Desk"
            self.assertEqual(api.call_args.args[2], {"entity_id": room_camera.AIM, "option": "Desk"})
            self.assertEqual(wait.call_count, 1)
            self.assertIn("aimed at 'bed'", words)
            self.assertIn("the whole bed seen from beside its head", words)
            self.assertIn("bedroom door", words)             # what no aim can see is always said
            room_camera.look("bed")                          # again straight away: already there, nothing to wait for
            self.assertEqual(wait.call_count, 1)
            room_camera.look()                               # the whole room again: it has to turn back
            self.assertEqual(api.call_args.args[2]["option"], "Bed")
            self.assertEqual(wait.call_count, 2)
            room_camera.look()                               # and now it is resting there
            self.assertEqual(api.call_count, 3)

    def test_a_plain_look_never_moves_a_resting_camera_and_an_unknown_aim_is_refused(self):
        with mock.patch.object(room_camera, "picture", return_value=jpeg((640, 360))), \
                mock.patch.object(room_camera, "_state", return_value="day"), \
                mock.patch.object(home_assistant, "_api") as api:
            self.assertIn("aimed at 'room'", room_camera.look()[1]["text"])
            refused = room_camera.look("closet")             # an aim from where the camera used to be
            self.assertIn("room, bed.", refused)
            self.assertIn("bedroom door", refused)
            api.assert_not_called()

    def test_a_closer_look_is_one_part_of_the_aim_at_full_detail(self):
        with mock.patch.object(room_camera, "picture", return_value=jpeg()), \
                mock.patch.object(room_camera, "_state", return_value="day"), \
                mock.patch.object(home_assistant, "_api"), mock.patch.object(room_camera.time, "sleep"):
            image, words = room_camera.look("bed", "Bottom")
            shown = Image.open(io.BytesIO(base64.b64decode(image["source"]["data"])))
            self.assertEqual(shown.size, (1600, 404))       # 45% of the height, at more detail than the whole
            self.assertIn("only the bottom part", words["text"])
            self.assertIn("top, middle or bottom", room_camera.look("bed", "left"))

    def test_all_gives_every_aim_named_for_finding_something(self):
        with mock.patch.object(room_camera, "picture", return_value=jpeg((640, 360))), \
                mock.patch.object(room_camera, "_state", return_value="day"), \
                mock.patch.object(home_assistant, "_api") as api, mock.patch.object(room_camera.time, "sleep"):
            blocks = room_camera.look("all")
        self.assertEqual([b["type"] for b in blocks], ["text", "image"] * 2 + ["text"])
        self.assertEqual([b["text"].split("'")[1] for b in blocks[0:4:2]], ["room", "bed"])
        self.assertEqual([c.args[2]["option"] for c in api.call_args_list], ["Desk"])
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
        with mock.patch.object(room_camera, "_shot", side_effect=lambda view: Image.new("RGB", (90, 160))) as shot, \
                mock.patch.object(room_camera, "ask_codex", side_effect=lambda path, prompt: next(answers)) as asked:
            self.assertEqual([room_camera.anyone() for _ in range(4)], [True, False, None, None])
        self.assertEqual([c.args[0] for c in shot.call_args_list[:2]], ["room", "bed"])   # the desk, then the bed
        self.assertEqual([p.name for p in asked.call_args_list[0].args[0]], ["room.jpg", "bed.jpg"])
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
                self.assertEqual(kept.size, (640, 360))

    def test_looking_at_the_room_is_a_tool_that_only_looks(self):
        self.assertIn("look_at_room", tools.TOOLS_BY_NAME)
        self.assertTrue(tools.READ_ONLY.search("look_at_room"))
        self.assertIn("look_at_room", truth_guard.READ_TOOLS)


class StreamTest(unittest.TestCase):
    """Held still for a live stream: OBS shows the camera's own feed, so Jarvis must not turn it."""

    def setUp(self):
        room_camera._aimed = ("room", 0.0)
        self.states = {room_camera.PRIVACY: "off", room_camera.GUARD: "on", room_camera.NIGHT: "day"}
        self.calls = []
        for patch in (mock.patch.object(room_camera, "_state", side_effect=lambda entity: self.states.get(entity)),
                      mock.patch.object(room_camera, "_switch", side_effect=self.switch),
                      mock.patch.object(home_assistant, "_api", side_effect=self.api),
                      mock.patch.object(room_camera, "picture", return_value=jpeg((640, 360))),
                      mock.patch.object(room_camera.time, "sleep")):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(lambda: (room_camera.FOLDER / room_camera.HOLD).unlink(missing_ok=True))

    def switch(self, domain, service, data):
        self.calls.append((domain, service, data.get("option", data["entity_id"])))
        if domain == "switch" and not self.stuck(data["entity_id"]):
            self.states[data["entity_id"]] = service.removeprefix("turn_")

    def stuck(self, entity):
        return False

    def api(self, method, path, data=None):
        self.calls.append(("api", path.rsplit("/", 1)[-1], (data or {}).get("option")))

    def test_a_hold_keeps_the_camera_on_one_aim_until_it_is_let_go(self):
        said = room_camera.control("stream on", "Room")
        self.assertTrue(said.startswith("Confirmed: the room camera is held on 'room'"), said)
        self.assertEqual(self.calls, [("switch", "turn_off", room_camera.GUARD), ("select", "select_option", "Bed")])
        self.assertEqual(room_camera.held(), "room")
        self.assertIn("held on its 'room' aim", room_camera.status())
        self.calls.clear()
        refused = room_camera.look("bed")                         # another aim: not turned, and told why
        self.assertIn("held on its 'room' aim for a live stream", refused)
        with mock.patch.object(room_camera, "ask_codex") as asked:
            self.assertIsNone(room_camera.bed_state())            # the bed check can't say; nothing is switched off
            asked.assert_not_called()
        self.assertIn("aimed at 'room'", room_camera.look("room")[1]["text"])   # the held aim still gives a picture
        self.assertEqual(self.calls, [])                          # and nothing turned the camera
        said = room_camera.control("stream_off")
        self.assertTrue(said.startswith("Confirmed: the stream hold is off"), said)
        self.assertEqual(self.calls, [("switch", "turn_on", room_camera.GUARD), ("select", "select_option", "Bed")])
        self.assertIsNone(room_camera.held())
        self.assertIn("wasn't being held", room_camera.control("stream_off"))

    def test_a_hold_lifts_privacy_mode_and_keeps_it_from_coming_back(self):
        self.states[room_camera.PRIVACY] = "on"
        watcher = mock.Mock(saved={"restore_privacy": True})
        with mock.patch.object(room_camera, "_watcher", watcher),                 mock.patch.object(room_camera, "_saved", return_value={"restore_privacy": True}),                 mock.patch.object(room_camera, "_save") as save:
            said = room_camera.stream(True)                       # no aim named: the room
        self.assertIn("held on 'room'", said)
        self.assertEqual(self.states[room_camera.PRIVACY], "off")
        self.assertEqual(watcher.saved, {})
        save.assert_called_once_with({})
        self.assertIn("stream shows nothing", room_camera.privacy(True))   # asked for by name: done, and said

    def test_a_hold_that_did_not_take_says_so(self):
        self.assertIn("NOT DONE", room_camera.stream(True, "door"))
        self.assertIsNone(room_camera.held())
        self.stuck = lambda entity: entity == room_camera.GUARD   # the camera never confirms it will stay put
        self.assertIn("NOT CONFIRMED", room_camera.stream(True, "bed"))

    def test_a_forgotten_hold_ends_when_obs_has_been_closed_or_after_twelve_hours(self):
        hold = {"view": "room", "since": 1000.0}
        self.assertEqual(room_camera.stream_over(hold, 1300.0, False, 0.0), (False, 0.0))     # OBS not opened yet
        self.assertEqual(room_camera.stream_over(hold, 1400.0, True, 0.0), (False, 1400.0))   # open
        self.assertEqual(room_camera.stream_over(hold, 1500.0, False, 1400.0), (False, 1400.0))   # just closed
        self.assertEqual(room_camera.stream_over(hold, 1400.0 + room_camera.OBS_GONE_SECONDS + 1, False, 1400.0),
                         (True, 1400.0))
        self.assertTrue(room_camera.stream_over(hold, 1000.0 + room_camera.HOLD_MAX_SECONDS + 1, True, 0.0)[0])


class House:
    """A fake Home Assistant and phone: what the camera's person sensor and the owner's phone say."""

    def __init__(self, phone="not_home", clip=None):
        self.person, self.phone, self.private, self.now = "off", phone, "off", 1000.0
        self.sent, self.camera_works, self.saved = [], True, {}
        self.phone_reported, self.last_input = None, None
        self.watcher = room_camera.Watcher(self.read, self.take, lambda path, caption: self.sent.append((path, caption)),
                                           keep=lambda data, now: "kept.jpg", clock=lambda: self.now,
                                           record=clip, set_privacy=self.set_privacy, saved=self.saved,
                                           pc_input=lambda: self.last_input)

    def read(self, entity):
        if entity == room_camera.PRIVACY:
            return {"state": self.private}
        if entity == room_camera.PERSON_SEEN:   # in privacy mode the camera's sensors go offline
            return {"state": "unavailable" if self.private == "on" else self.person}
        if self.phone_reported is None:
            return {"state": self.phone}
        reported = datetime.datetime.fromtimestamp(self.phone_reported, datetime.timezone.utc).isoformat()
        return {"state": self.phone, "last_updated": reported}

    def types(self, times=3):
        """The owner uses the PC: a separate input every poll for a few polls."""
        for _ in range(times):
            self.now += 5
            self.last_input = self.now - 1
            self.watcher.poll()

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

    def test_the_owner_at_the_pc_is_not_an_alert_when_the_phone_never_reported_coming_home(self):
        # 2026-12-08: the phone said "away" at 11:55 and never updated; the owner sat at the desk that afternoon
        house = House()
        house.phone_reported = house.now
        house.sees("off", minutes_later=60)
        house.types()
        self.assertIn("using the PC", house.sees("on"))
        house.sees("off", minutes_later=25)              # up from the desk for a while: still them
        self.assertIn("using the PC", house.sees("on"))
        self.assertEqual(house.sent, [])
        house.sees("off", minutes_later=10)              # half an hour without the PC: the phone decides again
        self.assertEqual(house.sees("on"), "alerted")

    def test_pc_use_before_the_phone_reported_leaving_does_not_count(self):
        house = House()
        house.sees("off")
        house.types()
        house.phone_reported = house.now + 60            # then the phone reported leaving home
        house.sees("off", minutes_later=5)
        self.assertEqual(house.sees("on"), "alerted")

    def test_one_injected_key_or_a_locked_pc_is_not_the_owner(self):
        house = House()
        house.phone_reported = house.now
        house.sees("off", minutes_later=60)
        house.last_input = house.now                     # one media key from Jarvis, then nothing
        house.types(0)
        for _ in range(3):
            house.sees("off", minutes_later=0.1)
        self.assertEqual(house.sees("on"), "alerted")
        locked = House()
        locked.phone_reported = locked.now
        locked.sees("off", minutes_later=60)
        locked.last_input = None                         # _pc_input says None at the lock screen
        for _ in range(3):
            locked.sees("off", minutes_later=0.1)
        self.assertEqual(locked.sees("on"), "alerted")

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
