import tempfile
import unittest
from pathlib import Path
from unittest import mock

import cinema
import screen_sync
import wall


class MovieNight(unittest.TestCase):
    """Nothing here reaches the room: Home Assistant, the strips, the monitors and the wall are all stand-ins."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.did = []
        self.lit = {"light.ceiling_light": True, "light.bedroom_lamp": False, cinema.DESK: True}
        self.syncing, self.projector, self.film, self.night = True, True, None, False

        def home(method, path, body=None):
            if method == "GET":
                return {"state": "on" if self.lit[path.rsplit("/", 1)[1]] else "off", "attributes": {}}
            entities = body["entity_id"] if isinstance(body["entity_id"], list) else [body["entity_id"]]
            for entity in entities:
                self.lit[entity] = path.endswith("turn_on")
            self.did.append((path.rsplit("/", 1)[1], tuple(entities)))
            return []

        def sync(action):
            self.syncing = action == "on"
            return f"sync {action}."

        def played(action, target=""):
            self.film = target if action == "play" else None
            return f"{action} {target}".strip() + "."

        for owner, name, stand_in in (
                (cinema, "PATH", Path(folder.name) / "movie-night.json"), (cinema, "_home", home), (cinema, "_night", lambda: self.night),
                (cinema, "_sync_running", lambda: self.syncing), (cinema, "_default_sound", lambda: "Speakers (Bose)"),
                (cinema, "_monitors", lambda dark: self.did.append(("monitors", dark)) or ("black." if dark else "back.")),
                (cinema, "_sound", lambda name: self.did.append(("sound", name)) or True),
                (screen_sync, "fit", lambda aim="monitors", projector=None: self.did.append(("fit", aim)) or f"fit {aim}."),
                (screen_sync, "control", sync), (wall, "projector_lit", lambda: self.projector),
                (wall, "control", played), (wall, "state", lambda now=None: {"film": self.film}),
                (wall, "describe", lambda: "The wall is playing.")):
            patch = mock.patch.object(owner, name, stand_in)
            patch.start()
            self.addCleanup(patch.stop)

    def test_on_darkens_the_room_and_off_puts_back_only_what_was_on(self):
        said = cinema.control("on", "Heat.mp4")
        self.assertIn("Confirmed: the room lights are off", said)
        self.assertEqual((self.lit["light.ceiling_light"], self.film, cinema.is_on()), (False, "Heat.mp4", True))
        self.assertIn(("fit", "picture"), self.did)
        self.assertIn(("monitors", True), self.did)
        self.assertNotIn(("sound", cinema.PROJECTOR_SOUND), self.did)      # sound stays where it was unless asked
        self.did.clear()
        said = cinema.control("off")
        self.assertIn("Confirmed: the room lights are on", said)
        self.assertIn(("turn_on", ("light.ceiling_light",)), self.did)      # the lamp was off before: it stays off
        self.assertEqual((self.lit["light.bedroom_lamp"], self.film, cinema.is_on()), (False, None, False))
        self.assertEqual([d for d in self.did if d[0] in ("fit", "monitors")], [("monitors", False), ("fit", "monitors")])
        self.assertEqual(cinema.control("off"), "Movie night wasn't on, so nothing changed.")

    def test_ending_at_bedtime_leaves_the_room_dark(self):
        cinema.control("on")
        self.night = True
        self.assertIn("The room lights stay off: night mode is on.", cinema.control("off"))
        self.assertFalse(self.lit["light.ceiling_light"])

    def test_asked_twice_it_still_puts_back_how_the_room_was_first(self):
        cinema.start()
        cinema.start(lights="dim")
        self.assertFalse(self.syncing)
        self.assertIn(("turn_on", (cinema.DESK,)), self.did)
        cinema.stop()
        self.assertTrue(self.lit["light.ceiling_light"])
        self.assertTrue(self.syncing)                                        # screen sync was on before the first

    def test_the_projectors_speakers_only_when_asked(self):
        self.assertIn("Sound is on the projector's speakers", cinema.start(sound="projector"))
        self.assertIn(("sound", "Dangbei"), self.did)

    def test_with_the_projector_off_nothing_is_touched(self):
        self.projector = False
        with self.assertRaises(ValueError):
            cinema.start("Heat.mp4")
        self.assertEqual((self.did, cinema.is_on()), ([], False))
        with self.assertRaises(ValueError):
            cinema.start(lights="disco")
        with self.assertRaises(ValueError):
            cinema.control("sideways")

    def test_a_services_film_gets_a_dim_glow_since_its_picture_cannot_be_followed(self):
        said = cinema.start("interstellar on netflix")
        self.assertIn("dim amber", said)
        self.assertIn("protects its picture", said)
        self.assertNotIn(("fit", "picture"), self.did)

    def test_a_film_that_will_not_start_is_said_so(self):
        with mock.patch.object(wall, "control", side_effect=ValueError("That file isn't there.")):
            self.assertIn("NOT DONE: the film was not started (That file isn't there.)", cinema.start("gone.mp4"))


if __name__ == "__main__":
    unittest.main()
