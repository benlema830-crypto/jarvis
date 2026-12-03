"""2026-12-02: fixes from reading ten days of logs and conversations.

On 2026-11-26 the PC had no internet from before 6:40 until noon. Every wake-up check was answered with
"My Claude brain broke", and the local model on the same PC was never used."""
import threading
import unittest
from unittest import mock

import context
import jarvis
import model_provider
import phone_bridge


def claude_brain(error=None):
    brain = jarvis.Brain.__new__(jarvis.Brain)
    brain.config, brain.system, brain.messages = {"provider": "claude_code", "model": "claude"}, "", []
    brain.cancel, brain._tool = threading.Event(), None
    brain._compose = mock.Mock(return_value="prompt")
    brain._claude_code_brain = mock.Mock(ask=mock.Mock(side_effect=error, return_value="From Claude."))
    return brain


class OfflineTest(unittest.TestCase):
    def setUp(self):
        self.local = mock.Mock()
        self.local.__name__ = "local_brain"
        self.local.models.return_value = ["qwen", "other"]
        self.local.Conversation.return_value.ask.return_value = "From the local model."
        patches = [mock.patch.dict("sys.modules", {"local_brain": self.local}), mock.patch.object(jarvis, "hud"),
                   mock.patch("builtins.print"), mock.patch.object(jarvis.voice_health, "api_state")]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def run_turn(self, brain, online):
        heard = []
        with mock.patch.object(jarvis, "online", return_value=online):
            brain._run_claude_code(heard.append)
        return heard

    def test_no_internet_hands_the_turn_to_the_local_model_and_says_so_once(self):
        brain = claude_brain(RuntimeError("Claude Code could not complete the turn (success): Connection error."))
        heard = self.run_turn(brain, online=False)
        self.assertEqual(len(heard), 1)
        self.assertIn("internet is down", heard[0])
        self.assertEqual(self.local.Conversation.return_value.ask.call_args.args[0], "qwen")  # not Claude's model name
        self.assertEqual(brain.messages[-1], {"role": "assistant", "content": "From the local model."})
        # Still down: Claude isn't tried again, and the notice isn't repeated.
        brain._claude_code_brain.ask.reset_mock()
        self.assertEqual(self.run_turn(brain, online=False), [])
        brain._claude_code_brain.ask.assert_not_called()

    def test_back_online_returns_to_claude_and_frees_the_local_model(self):
        brain = claude_brain(RuntimeError("down"))
        self.run_turn(brain, online=False)
        brain._claude_code_brain.ask.side_effect = None
        done = threading.Event()
        self.local.release.side_effect = lambda model: done.set()
        self.run_turn(brain, online=True)
        self.assertFalse(brain._offline)
        self.assertEqual(brain.messages[-1]["content"], "From Claude.")
        self.assertTrue(done.wait(2))
        self.local.release.assert_called_once_with("qwen")

    def test_a_broken_turn_with_the_internet_up_is_still_reported_as_broken(self):
        brain = claude_brain(RuntimeError("boom"))
        with self.assertRaises(model_provider.ProviderError) as caught:
            self.run_turn(brain, online=True)
        self.assertIn("brain broke", str(caught.exception))
        self.local.Conversation.assert_not_called()

    def test_no_internet_and_no_local_model_says_the_real_cause(self):
        self.local.models.return_value = []
        brain = claude_brain(RuntimeError("down"))
        with self.assertRaises(model_provider.ProviderError) as caught:
            self.run_turn(brain, online=False)
        self.assertIn("internet is down", str(caught.exception))
        self.assertNotIn("sign", str(caught.exception).lower())

    def test_online_needs_only_one_address_to_answer(self):
        tried = []

        def connect(address, timeout):
            tried.append(address[0])
            if address[0] != "1.1.1.1":
                raise OSError("no route")
            return mock.Mock()
        with mock.patch.object(jarvis.socket, "create_connection", connect), \
                mock.patch.object(jarvis, "saved_provider", return_value="claude_code"):
            self.assertTrue(jarvis.online())
        self.assertEqual(tried, ["api.anthropic.com", "1.1.1.1"])
        with mock.patch.object(jarvis.socket, "create_connection", side_effect=OSError), \
                mock.patch.object(jarvis, "saved_provider", return_value="claude_code"):
            self.assertFalse(jarvis.online())


class SecondTryTest(unittest.TestCase):
    def test_one_dropped_request_is_tried_again(self):
        answers = [context.requests.ConnectionError("not up yet"), "the forecast"]
        with mock.patch.object(context.requests, "get", side_effect=answers) as get, \
                mock.patch.object(context.time, "sleep") as sleep:
            self.assertEqual(context._get("https://example.com", timeout=6), "the forecast")
        self.assertEqual(get.call_count, 2)
        sleep.assert_called_once()

    def test_two_failures_are_a_failure(self):
        with mock.patch.object(context.requests, "get", side_effect=context.requests.Timeout("slow")), \
                mock.patch.object(context.time, "sleep"):
            with self.assertRaises(context.requests.Timeout):
                context._get("https://example.com")

    def test_a_failed_briefing_source_is_logged_without_its_address(self):
        def weather():
            raise context.requests.ConnectionError("https://example.com/SECRET")
        with mock.patch("builtins.print") as printed:
            self.assertEqual(jarvis._safe(weather), "Unavailable (ConnectionError).")
        line = printed.call_args.args[0]
        self.assertIn("weather unavailable: ConnectionError", line)
        self.assertNotIn("SECRET", line)


class PhoneHungUpTest(unittest.TestCase):
    def setUp(self):
        self.bridge = phone_bridge.Bridge()
        self.bridge.late_reply = mock.Mock()
        self.bridge._alert = mock.Mock()

    def test_an_answer_the_app_never_got_goes_to_its_feed_and_an_alert(self):
        with mock.patch("builtins.print"):
            self.bridge.undelivered("Done, sir.", "app")
        self.bridge.late_reply.assert_called_once_with("Done, sir.")

    def test_a_shortcut_answer_is_already_in_the_feed_so_only_the_alert_goes(self):
        with mock.patch("builtins.print"):
            self.bridge.undelivered("Done, sir.", "shortcut")
        self.bridge.late_reply.assert_not_called()
        self.bridge._alert.assert_called_once()

    def test_still_working_is_not_an_answer(self):
        self.bridge.undelivered("Still working on that. I'll send the answer to your phone when it's done.", "app")
        self.bridge.late_reply.assert_not_called()

    def test_a_dropped_connection_is_reported_not_raised(self):
        handler = phone_bridge.make_handler(self.bridge).__new__(phone_bridge.make_handler(self.bridge))
        handler.send_response, handler.send_header = mock.Mock(), mock.Mock()
        handler.end_headers = mock.Mock()
        handler.wfile = mock.Mock(write=mock.Mock(side_effect=ConnectionAbortedError(10053, "aborted")))
        self.assertFalse(handler.reply(200, {"reply": "Done, sir."}))
        self.assertTrue(handler.close_connection)
        handler.wfile = mock.Mock()
        self.assertTrue(handler.reply(200, {"reply": "Done, sir."}))


class ChosenSpeakerTest(unittest.TestCase):
    """The Bose is off at startup (Bluetooth drops in sleep) and used to be forgotten for the whole run."""

    def voice(self, idle=True):
        import voice
        v = voice.Voice.__new__(voice.Voice)
        v.output, v.wanted_output = "", "Speakers (Bose Micro SoundLink)"
        v._idle = threading.Event()
        if idle:
            v._idle.set()
        v.switched = []

        def set_output(name):
            v.switched.append(name)
            v.output = name
            return name
        v.set_output = set_output
        return v

    def test_it_goes_back_when_the_speaker_connects(self):
        v = self.voice()
        with mock.patch("builtins.print"):
            self.assertFalse(v.reclaim_output(lambda name: False))
            self.assertEqual(v.switched, [])
            self.assertTrue(v.reclaim_output(lambda name: True))
        self.assertEqual(v.output, "Speakers (Bose Micro SoundLink)")
        self.assertEqual(v.wanted_output, "")

    def test_never_in_the_middle_of_a_sentence(self):
        v = self.voice(idle=False)
        self.assertFalse(v.reclaim_output(lambda name: True))
        self.assertEqual(v.switched, [])

    def test_a_speaker_the_audio_library_cannot_see_yet_is_tried_again_later(self):
        v = self.voice()
        v.set_output = mock.Mock(side_effect=ValueError("No audio output matches"))
        self.assertFalse(v.reclaim_output(lambda name: True))
        self.assertEqual(v.wanted_output, "Speakers (Bose Micro SoundLink)")

    def test_he_can_say_which_speaker_the_default_is(self):
        import tools
        fake = mock.Mock(output="", wanted_output="Speakers (Bose Micro SoundLink)")
        with mock.patch.object(tools, "VOICE", fake),                 mock.patch("voice.output_devices", return_value=[(3, "Speakers (Realtek)")]),                 mock.patch.object(tools, "_speaker_volume", return_value=(None, "Speakers (Realtek(R) Audio)")):
            said = tools.audio_output.func("list") if hasattr(tools.audio_output, "func") else tools.audio_output("list")
        self.assertIn("which is Speakers (Realtek(R) Audio) right now", said)
        self.assertIn("isn't connected", said)


if __name__ == "__main__":
    unittest.main()
