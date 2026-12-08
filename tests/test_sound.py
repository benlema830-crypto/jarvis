"""Any speaker by name (sound.py), and the two tools that reach it (tools.media_control, tools.set_volume)."""
import unittest
from unittest import mock

import sound
import tools


class Level:
    def __init__(self, level, muted=False):
        self.level, self.muted = level, muted

    def GetMasterVolumeLevelScalar(self):
        return self.level

    def SetMasterVolumeLevelScalar(self, level, _):
        self.level = level

    def GetMute(self):
        return int(self.muted)

    def SetMute(self, muted, _):
        self.muted = bool(muted)


class Device:
    def __init__(self, name, level):
        self.FriendlyName, self.id, self.EndpointVolume = name, name, Level(level)


BOSE, HEADSET, PROJECTOR, MONITOR = ("Speakers (Bose Micro SoundLink)", "Headphones (2- INZONE H5)",
                                     "Dangbei (NVIDIA High Definition Audio)", "Q27GAZD (NVIDIA High Definition Audio)")
VOICE = "Headphones (2- INZONE H5)"


class Room(unittest.TestCase):
    """The desk as it was on 2026-12-07: the PC's sound on the Bose, Jarvis's voice on the headset."""

    def setUp(self):
        self.devices = [Device(BOSE, .08), Device(HEADSET, .5), Device(PROJECTOR, 1.0), Device(MONITOR, 1.0)]
        self.default = BOSE
        patch = mock.patch.object(sound, "_devices", lambda: (self.devices, self.default))
        patch.start()
        self.addCleanup(patch.stop)

    def level(self, name):
        return round(next(d for d in self.devices if d.FriendlyName == name).EndpointVolume.level * 100)


class Speakers(Room):
    def test_every_output_with_what_plays_through_it(self):
        found = {item["name"]: item for item in sound.outputs(VOICE)}
        self.assertEqual(found[BOSE], {"name": BOSE, "volume": 8, "muted": False, "default": True, "voice": False})
        self.assertTrue(found[HEADSET]["voice"])
        self.assertFalse(found[HEADSET]["default"])
        said = sound.describe(VOICE)
        self.assertTrue(said.startswith(f"Outputs: {BOSE} 8% (the PC's sound plays here)"))
        self.assertIn(f"{HEADSET} 50% (your voice plays here)", said)

    def test_where_one_programs_sound_is_going_and_how_loud_at_its_loudest(self):
        # 2026-12-08: the morning's music was "started" and nobody could say whether any of it had left the PC.
        readings = iter([[(BOSE, 0.0)], [(BOSE, 0.41), (PROJECTOR, 0.0)], [(BOSE, 0.2)]])
        with mock.patch.object(sound, "_sessions", lambda program: next(readings)):
            found = sound.from_program("Spotify.exe", readings=3, gap=0)
        self.assertEqual(found[0], {"name": BOSE, "volume": 8, "muted": False, "default": True, "voice": False,
                                    "peak": 0.41})
        self.assertEqual((found[1]["name"], found[1]["peak"]), (PROJECTOR, 0.0))     # a stream open, and silent
        with mock.patch.object(sound, "_sessions", lambda program: []):
            self.assertEqual(sound.from_program("Spotify.exe", readings=1, gap=0), [])

    def test_the_volume_with_no_speaker_named_is_where_the_pcs_sound_plays(self):
        said = sound.set("", change=15, voice=VOICE)
        self.assertEqual((self.level(BOSE), self.level(HEADSET)), (23, 50))      # not the headset his voice uses
        self.assertTrue(said.startswith(f"Confirmed: {BOSE} is at 23% (was 8%). The PC's sound plays through it."))
        self.assertIn(f"Other outputs: {HEADSET} 50% (your voice plays here)", said)

    def test_a_speaker_by_what_a_person_calls_it(self):
        found = sound.outputs(VOICE)
        for said, name in (("speaker", BOSE), ("the speaker", BOSE), ("bluetooth speaker", BOSE), ("Bose", BOSE),
                           ("headset", HEADSET), ("my headphones", HEADSET), ("inzone", HEADSET),
                           ("projector", PROJECTOR), ("dangbei", PROJECTOR), ("Q27", MONITOR),
                           ("computer", BOSE), ("", BOSE), ("voice", HEADSET)):
            self.assertEqual(sound.pick(found, said, VOICE)["name"], name, said)

    def test_a_named_speaker_is_set_exactly_and_the_others_are_left(self):
        said = sound.set("speaker", level=70, voice=VOICE)
        self.assertEqual((self.level(BOSE), self.level(HEADSET), self.level(PROJECTOR)), (70, 50, 100))
        self.assertIn("is at 70% (was 8%)", said)

    def test_one_the_pcs_sound_does_not_play_through_says_so(self):
        said = sound.set("projector", level=40, voice=VOICE)
        self.assertEqual(self.level(PROJECTOR), 40)
        self.assertIn("NOTE: the PC's sound does not play through this one.", said)

    def test_it_stays_between_nothing_and_full(self):
        sound.set("speaker", change=500)
        self.assertEqual(self.level(BOSE), 100)
        sound.set("speaker", change=-500)
        self.assertEqual(self.level(BOSE), 0)

    def test_mute_and_back_and_a_new_level_unmutes(self):
        self.assertIn("muted.", sound.set("speaker", mute=True))
        self.assertTrue(self.devices[0].EndpointVolume.muted)
        self.assertIn("not muted.", sound.set("speaker", mute=False))
        self.devices[0].EndpointVolume.muted = True
        sound.set("speaker", level=30)
        self.assertFalse(self.devices[0].EndpointVolume.muted)

    def test_a_name_nothing_has_and_a_name_two_have_are_said(self):
        with self.assertRaisesRegex(ValueError, "No live output is called \"kitchen\". There are: Speakers"):
            sound.set("kitchen", level=10)
        with self.assertRaisesRegex(ValueError, "fits more than one output"):
            sound.set("nvidia", level=10)
        self.assertEqual((self.level(PROJECTOR), self.level(MONITOR)), (100, 100))

    def test_with_no_voice_named_the_default_is_also_his_voice(self):
        self.assertEqual(sound.pick(sound.outputs(""), "voice")["name"], BOSE)


def player(ident, app, title, state="playing"):
    return {"id": ident, "session": ident, "app": app, "title": title, "artist": "", "state": state,
            "position": None, "length": None, "next": False, "previous": False}


class TheTools(Room):
    def setUp(self):
        super().setUp()
        import remote
        self.items = [player("chrome.exe", "Chrome", "Home - YouTube TV"), player("wall", "On the wall", "Bengals highlights"),
                      player("spotify", "Spotify", "Thunderstruck", "paused")]
        self.pressed = []

        def press(action, target="", value=None):
            self.pressed.append((action, target))
            return "it is paused." if action == "pause" else "it is playing."
        for owner, name, value in ((remote, "playing", lambda: list(self.items)), (remote, "press", press),
                                   (tools, "VOICE", mock.Mock(output=VOICE))):
            patch = mock.patch.object(owner, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_volume_up_by_an_amount_moves_what_is_heard_once(self):
        said = tools.media_control("volume_up", amount=15)
        self.assertEqual((self.level(BOSE), self.level(HEADSET)), (23, 50))
        self.assertIn("Bose Micro SoundLink) is at 23% (was 8%)", said)
        tools.media_control("volume_down")
        self.assertEqual(self.level(BOSE), 13)

    def test_the_named_speaker(self):
        self.assertIn("is at 70%", tools.set_volume(70, "speaker"))
        self.assertEqual(self.level(BOSE), 70)
        tools.media_control("mute", device="headset")
        self.assertTrue(self.devices[1].EndpointVolume.muted)
        self.assertTrue(tools.set_volume(20, "kitchen").startswith("NOT DONE: No live output is called"))

    def test_pause_goes_to_the_player_that_was_named(self):
        self.assertEqual(tools.media_control("pause", target="youtube tv"), "Confirmed: it is paused.")
        self.assertEqual(tools.media_control("pause", target="YouTubeTV"), "Confirmed: it is paused.")
        self.assertEqual(tools.media_control("pause", target="the wall"), "Confirmed: it is paused.")
        self.assertEqual(tools.media_control("play", target="spotify"), "Confirmed: it is playing.")
        self.assertEqual(self.pressed, [("pause", "chrome.exe"), ("pause", "chrome.exe"), ("pause", "wall"), ("play", "spotify")])

    def test_a_player_that_is_not_there_is_said_with_what_is(self):
        said = tools.media_control("pause", target="netflix")
        self.assertTrue(said.startswith("NOT DONE: nothing called \"netflix\" is playing or paused. Players: Chrome"))
        self.assertEqual(self.pressed, [])

    def test_with_nobody_named_the_remote_picks_and_play_pause_asks_for_one_of_them(self):
        tools.media_control("pause")
        tools.media_control("play_pause")                        # the first player is playing: pause it, never a toggle key
        self.items[0]["state"] = "paused"
        tools.media_control("play_pause")
        self.assertEqual(self.pressed, [("pause", ""), ("pause", "chrome.exe"), ("play", "chrome.exe")])

    def test_a_press_that_did_not_happen_is_passed_on(self):
        import remote
        with mock.patch.object(remote, "press", lambda *a, **k: "NOT DONE: nothing is playing."):
            self.assertEqual(tools.media_control("pause"), "NOT DONE: nothing is playing.")

    def test_status_names_the_players_and_every_speaker(self):
        said = tools.media_control("status")
        self.assertIn("Players: Chrome \"Home - YouTube TV\" (playing); On the wall", said)
        self.assertIn("Outputs: Speakers (Bose Micro SoundLink) 8% (the PC's sound plays here)", said)

    def test_the_projectors_own_volume_says_when_nobody_hears_it(self):
        import projector
        with mock.patch.object(projector, "control", return_value="Confirmed: the projector's volume is 55%."):
            said = tools.projector("volume", "55")
            self.assertIn("NOTE: the PC's sound is playing through Speakers (Bose Micro SoundLink), not the projector's", said)
            self.default = PROJECTOR
            self.assertEqual(tools.projector("volume", "55"), "Confirmed: the projector's volume is 55%.")


if __name__ == "__main__":
    unittest.main()
