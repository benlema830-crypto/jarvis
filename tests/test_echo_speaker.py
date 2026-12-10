"""2026-12-09: Jarvis speaks through the Echo, and through the projector while the Echo isn't connected."""
import threading
import unittest
from unittest import mock

import voice

ECHO = "Headphones (Echo-1X2)"
PROJECTOR = "Dangbei (NVIDIA High Definition"


def outputs(*names):
    return list(enumerate(names, 4))


class FallbackTest(unittest.TestCase):
    def test_a_missing_speaker_falls_back_to_the_named_one(self):
        with mock.patch.dict("os.environ", {"JARVIS_FALLBACK_OUTPUT": "Dangbei"}), \
                mock.patch("voice.output_devices", return_value=outputs(PROJECTOR, "Headphones (2- INZONE H5)")):
            self.assertEqual(voice.stand_in(), PROJECTOR)

    def test_no_fallback_named_or_present_means_the_windows_default(self):
        with mock.patch("voice.output_devices", return_value=outputs("Headphones (2- INZONE H5)")):
            with mock.patch.dict("os.environ", {"JARVIS_FALLBACK_OUTPUT": ""}):
                self.assertEqual(voice.stand_in(), "")
            with mock.patch.dict("os.environ", {"JARVIS_FALLBACK_OUTPUT": "Dangbei"}):
                self.assertEqual(voice.stand_in(), "")

    def test_a_dropped_echo_moves_the_voice_to_the_projector_and_waits_for_the_echo(self):
        v = voice.Voice.__new__(voice.Voice)
        v.output, v.wanted_output = ECHO, ""
        v.stop = mock.Mock()
        v._player, v._player_lock = mock.Mock(), threading.Lock()
        opened = []
        with mock.patch.dict("os.environ", {"JARVIS_FALLBACK_OUTPUT": "Dangbei"}), \
                mock.patch("voice.output_devices", return_value=outputs(PROJECTOR)), \
                mock.patch("voice._Player", side_effect=lambda rate, device: opened.append(device) or
                           mock.Mock(device_name=PROJECTOR)), \
                mock.patch("voice.voice_health"):
            said = v.recover_output()
        self.assertEqual(opened, [4])
        self.assertEqual((v.output, v.wanted_output), (PROJECTOR, ECHO))
        self.assertIn(PROJECTOR, said)

    def idle_voice(self, output):
        v = voice.Voice.__new__(voice.Voice)
        v.output, v.wanted_output = output, ""
        v._idle = threading.Event()
        v._idle.set()
        v.switched = []

        def set_output(name):
            v.switched.append(name)
            v.output = name
            return name or "the Windows default output"
        v.set_output = set_output
        return v

    def test_an_echo_that_drops_while_he_runs_hands_the_voice_to_the_projector(self):
        # 2026-12-09: Echo-3VC dropped off when the Dot paired; he stayed set to it, speaking into nothing.
        v = self.idle_voice(ECHO)
        live = {PROJECTOR}
        with mock.patch.dict("os.environ", {"JARVIS_FALLBACK_OUTPUT": "Dangbei"}), \
                mock.patch("voice.output_devices", return_value=outputs(ECHO, PROJECTOR)), \
                mock.patch("builtins.print"):
            self.assertTrue(v.leave_missing_output(lambda name: name in live))
        self.assertEqual((v.output, v.wanted_output), (PROJECTOR, ECHO))

    def test_a_connected_speaker_is_left_alone(self):
        v = self.idle_voice(ECHO)
        self.assertFalse(v.leave_missing_output(lambda name: True))
        self.assertEqual(v.switched, [])

    def test_the_windows_default_is_left_alone(self):
        v = self.idle_voice("")
        self.assertFalse(v.leave_missing_output(lambda name: False))
        self.assertEqual(v.switched, [])

    def test_never_in_the_middle_of_a_sentence(self):
        v = self.idle_voice(ECHO)
        v._idle.clear()
        self.assertFalse(v.leave_missing_output(lambda name: False))
        self.assertEqual(v.switched, [])

    def test_a_gone_projector_means_the_windows_default(self):
        v = self.idle_voice(ECHO)
        with mock.patch.dict("os.environ", {"JARVIS_FALLBACK_OUTPUT": "Dangbei"}), \
                mock.patch("voice.output_devices", return_value=outputs(ECHO, PROJECTOR)), \
                mock.patch("builtins.print"):
            self.assertTrue(v.leave_missing_output(lambda name: False))
        self.assertEqual((v.output, v.wanted_output), ("", ECHO))

    def test_the_echo_is_what_jarvis_calls_a_speaker(self):
        import sound
        found = [{"name": "Headphones (Echo-1X2)", "volume": 50, "muted": False, "default": False, "voice": True},
                 {"name": "Headphones (2- INZONE H5)", "volume": 50, "muted": False, "default": False, "voice": False}]
        self.assertEqual(sound.pick(found, "the echo")["name"], "Headphones (Echo-1X2)")
        self.assertEqual(sound.pick(found, "alexa")["name"], "Headphones (Echo-1X2)")


if __name__ == "__main__":
    unittest.main()
