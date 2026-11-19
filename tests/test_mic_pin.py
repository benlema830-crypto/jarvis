"""Two faults behind "Jarvis keeps opening Rocket Frontier" (2026-11-18):

1. Whisper hands its own hint words back for unclear sound. On the PC's microphone that transcript
   ("Jarvis, Rocket Frontier, Roblox") passed as a command, and its "Jarvis" let a stranger's voice past the lock.
2. The headset changed how it was connected. The reopened "headset" stream was the webcam's microphone, so the
   owner's muted headset changed nothing and a video in the room was heard.
"""
import os
import queue
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest import mock

import numpy as np

os.environ.setdefault("JARVIS_UNDER_TEST", "1")
import ears  # noqa: E402
import voice_health as health  # noqa: E402

HINTS = {"JARVIS_STT_HOTWORDS": "Jarvis, Rocket Frontier, Roblox"}


def transcriber(heard):
    made = ears.Transcriber.__new__(ears.Transcriber)  # no Whisper model: only the filtering is exercised
    made._run = lambda audio: heard
    return made


class QuietLog(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.log = os.path.join(folder.name, "ears.log")
        patch = mock.patch.object(ears, "EARS_LOG", self.log)
        patch.start()
        self.addCleanup(patch.stop)

    def logged(self):
        if not os.path.exists(self.log):
            return ""
        with open(self.log, encoding="utf-8") as file:
            return file.read()


class HintEchoTest(QuietLog):
    def test_hint_words_handed_back_are_not_speech(self):
        with mock.patch.dict(os.environ, HINTS):
            for heard in ("Jarvis, Rocket Frontier, Roblox", "Jarvis, Rocket Frontier", "Rocket Frontier, Roblox."):
                self.assertEqual(transcriber(heard)(np.zeros(160, np.float32)), "", heard)
            self.assertIn("Rocket Frontier, Roblox", self.logged())  # left for diagnosis

    def test_a_real_request_naming_the_project_still_gets_through(self):
        with mock.patch.dict(os.environ, HINTS):
            for heard in ("Jarvis, open Rocket Frontier", "Jarvis", "Hey Jarvis"):
                self.assertEqual(transcriber(heard)(np.zeros(160, np.float32)), heard)

    def test_a_hint_echo_does_not_let_a_near_match_voice_through(self):
        # ears.log, 22:36:28: "near match 0.57 accepted, his name was said" / heard 'Jarvis, Rocket Frontier, Roblox'
        listening = ears.Ears.__new__(ears.Ears)
        listening._phrases = queue.Queue()
        listening._phrases.put((np.zeros(16000, np.int16), False, 0.0, 0.0))
        listening.voiceprint, listening.threshold = np.ones(4), 0.62
        listening._owner_check = lambda audio: 0.57
        listening.pool = ThreadPoolExecutor(max_workers=1)
        self.addCleanup(listening.pool.shutdown)
        listening.transcribe = transcriber("Jarvis, Rocket Frontier, Roblox")
        with mock.patch.dict(os.environ, HINTS), mock.patch("builtins.print"):
            self.assertIsNone(listening.listen(timeout=1))
        self.assertNotIn("accepted", self.logged())


class PinnedMicTest(QuietLog):
    def ears(self):
        made = ears.Ears.__new__(ears.Ears)
        made._blocks, made._phrases, made._busy_phrases = queue.Queue(), queue.Queue(), queue.Queue()
        import threading
        made._input_lock = threading.Lock()
        made.stream, made.mic = mock.Mock(), "Headset Microphone (INZONE H5 -"
        return made

    def test_a_changed_microphone_list_is_never_opened_by_its_old_position(self):
        made = self.ears()
        with mock.patch.object(ears, "listed_inputs", return_value=["Webcam", "Headset Microphone (INZONE H5 -"]), \
                mock.patch.object(ears, "system_inputs", return_value=["Microphone (INZONE H5)", "Webcam"]), \
                mock.patch.object(ears.sd, "InputStream") as opened:
            with self.assertRaises(OSError) as raised:
                made.recover_input()
        opened.assert_not_called()
        self.assertFalse(getattr(raised.exception, "missing", False))  # restarting PortAudio is the cure for this one

    def test_a_missing_pinned_microphone_is_not_replaced_by_another(self):
        made = self.ears()
        with mock.patch.dict(os.environ, {"JARVIS_INPUT_DEVICE": "INZONE H5"}), \
                mock.patch.object(ears, "listed_inputs", return_value=["Webcam"]), \
                mock.patch.object(ears, "system_inputs", return_value=["Webcam"]), \
                mock.patch.object(ears, "find_input", return_value=None), \
                mock.patch.object(ears.sd, "InputStream") as opened:
            with self.assertRaises(ears.MicMissing):
                made.recover_input()
        opened.assert_not_called()
        self.assertEqual(made.mic, "INZONE H5 (not connected)")

    def test_the_pinned_microphone_is_reopened_when_the_list_is_true(self):
        made = self.ears()
        with mock.patch.dict(os.environ, {"JARVIS_INPUT_DEVICE": "INZONE H5"}), \
                mock.patch.object(ears, "listed_inputs", return_value=["Microphone (INZONE H5)", "Webcam"]), \
                mock.patch.object(ears, "system_inputs", return_value=["Microphone (INZONE H5)", "Webcam"]), \
                mock.patch.object(ears, "find_input", return_value=1), \
                mock.patch.object(ears.sd, "query_devices", return_value={"name": "Microphone (INZONE H5)"}), \
                mock.patch.object(ears.sd, "InputStream") as opened:
            self.assertEqual(made.recover_input(), "Microphone reconnected: Microphone (INZONE H5)")
        self.assertEqual(opened.call_args.kwargs["device"], 1)
        opened.return_value.start.assert_called_once()

    def test_windows_and_portaudio_agree_on_this_machine(self):
        self.assertEqual(ears.listed_inputs(), ears.system_inputs())


class RecoveryTest(unittest.TestCase):
    def test_a_missing_microphone_does_not_restart_portaudio(self):
        # Restarting it cuts off whatever Jarvis is saying, and cannot conjure an unplugged microphone.
        device = SimpleNamespace(recover_input=mock.Mock(side_effect=ears.MicMissing("gone")), mic="INZONE H5")
        speaker = SimpleNamespace(refresh_outputs=mock.Mock())
        with mock.patch.multiple(health, _ears=device, _voice=speaker, _recoveries={}):
            self.assertEqual(health.recover("microphone")["status"], "failed")
        speaker.refresh_outputs.assert_not_called()

    def test_a_restart_that_leaves_the_microphone_closed_is_not_called_recovered(self):
        device = SimpleNamespace(recover_input=mock.Mock(side_effect=OSError), mic="INZONE H5 (not connected)",
                                 stream=SimpleNamespace(active=False))
        speaker = SimpleNamespace(refresh_outputs=mock.Mock())
        with mock.patch.multiple(health, _ears=device, _voice=speaker, _recoveries={}):
            self.assertEqual(health.recover("microphone")["status"], "failed")
        speaker.refresh_outputs.assert_called_once()

    def test_the_speaker_still_switches_when_the_microphone_cannot_reopen(self):
        import threading
        import voice
        speaking = voice.Voice.__new__(voice.Voice)
        speaking._player_lock, speaking._player, speaking.output = threading.Lock(), mock.Mock(), ""
        speaking._player.close.return_value = []
        speaking.on_refresh = mock.Mock(side_effect=ears.MicMissing("gone"))
        with mock.patch.object(voice.sd, "_terminate"), mock.patch.object(voice.sd, "_initialize"), \
                mock.patch.object(voice, "_Player") as player, mock.patch.object(voice, "find_output", return_value=None), \
                mock.patch("builtins.print"):
            speaking.refresh_outputs()
        self.assertIs(speaking._player, player.return_value)


if __name__ == "__main__":
    unittest.main()
