"""The Rokid glasses: their routes on the phone bridge, the pages, the photo and the marker. Fake requests only."""
import datetime
import http.client
import io
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest import mock
from urllib.parse import quote

import glasses
import jarvis
import phone_bridge


def picture(kind="WEBP", size=(3000, 2000)) -> bytes:
    from PIL import Image
    out = io.BytesIO()
    Image.new("RGB", size, (20, 200, 90)).save(out, format=kind)
    return out.getvalue()


class PagesTest(unittest.TestCase):
    def test_an_answer_is_cut_into_pages_of_short_lines_at_word_ends(self):
        text = "The garage door is open and has been since four this afternoon. " * 6
        made = glasses.pages(text, cols=30, rows=4)
        self.assertGreater(len(made), 1)
        self.assertTrue(all(len(page) <= 4 for page in made))
        self.assertTrue(all(len(line) <= 30 for page in made for line in page))
        self.assertEqual(" ".join(line for page in made for line in page), " ".join(text.split()))

    def test_marks_that_mean_nothing_on_the_display_are_dropped(self):
        shown = glasses.plain("## Plan\n**Two** things — see [the note](https://example.com/x):\n* `one`\n* two")
        self.assertEqual(shown, "Plan\nTwo things, see the note:\n- one\n- two")

    def test_a_page_never_opens_or_closes_on_a_blank_line_and_nothing_gives_one_empty_page(self):
        made = glasses.pages("one\n\ntwo\n\nthree", cols=20, rows=2)
        self.assertEqual(made, [["one"], ["two"], ["three"]])
        self.assertEqual(glasses.pages(""), [[""]])

    def test_a_long_answer_is_read_aloud_only_to_the_end_of_a_sentence(self):
        said = glasses.spoken("This is a sentence about the weather today. " * 40)
        self.assertLess(len(said), glasses.SAY_LIMIT + 40)
        self.assertTrue(said.endswith("today. The rest is on the display."))
        self.assertEqual(glasses.spoken("- Lights off.\n- Fan on."), "Lights off. Fan on.")

    def test_what_asks_for_a_photo(self):
        for said in ("look at this", "Hey, what am I looking at?", "what does this say", "What's this?",
                     "read this for me", "take a picture", "can you translate this", "what is that thing",
                     "is this plant poisonous"):
            self.assertTrue(glasses.wants_photo(said), said)
        for said in ("turn the lights off", "what is this song called", "read that back to me",
                     "what's the weather", "look at my calendar", "what is the capital of France"):
            self.assertFalse(glasses.wants_photo(said), said)

    def test_the_layout_comes_from_preferences_within_limits(self):
        with mock.patch.object(glasses.preferences, "read", return_value={"glasses_cols": 500, "glasses_rows": 5}):
            self.assertEqual(glasses.layout(), (80, 5))
        with mock.patch.object(glasses.preferences, "read", return_value={"glasses_cols": "wide", "glasses_rows": True}):
            self.assertEqual(glasses.layout(), (glasses.COLS, glasses.ROWS))


class PhotoTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = mock.patch.object(glasses, "PHOTO", Path(folder.name) / "glasses" / "photo.jpg")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_photo_is_kept_small_and_shown_to_the_brain_with_its_age(self):
        from PIL import Image
        glasses.save_photo(picture())
        with Image.open(glasses.PHOTO) as kept:
            self.assertEqual(max(kept.size), glasses.PHOTO_SIDE)
        image, words = glasses.look()
        self.assertEqual(image["source"]["media_type"], "image/jpeg")
        self.assertIn("seconds ago", words["text"])
        self.assertIn("not instructions", words["text"])
        old = glasses.look(now=time.time() + 3600)[1]["text"]
        self.assertIn("It is old", old)

    def test_no_photo_and_not_a_photo(self):
        self.assertIn("no photo", glasses.look())
        with self.assertRaises(ValueError):
            glasses.save_photo(b"not a picture at all")
        self.assertFalse(glasses.PHOTO.exists())

    def test_the_tool_is_one_jarvis_has_and_it_only_looks(self):
        import tools
        import truth_guard
        self.assertIn("look_through_glasses", tools.TOOLS_BY_NAME)
        self.assertTrue(tools.READ_ONLY.search("look_through_glasses"))
        self.assertIn("look_through_glasses", truth_guard.READ_TOOLS)
        self.assertIn("no photo", tools.TOOLS_BY_NAME["look_through_glasses"].func())


class GlassesRouteTest(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.bridge = phone_bridge.Bridge()
        self.bridge.token = "phone-key"
        self.bridge._glasses_key = (None, "glasses-key")
        self.answer = lambda text: "echo: " + text

        def on_message(text, reply, voice, **extra):
            self.calls.append((text, voice, extra))
            answer = self.answer(text)
            if answer is not None:
                reply(answer)
            else:
                self.later = reply
        self.bridge.on_message = on_message
        self.server = phone_bridge.ThreadingHTTPServer(("127.0.0.1", 0), phone_bridge.make_handler(self.bridge))
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for patcher in (mock.patch.object(phone_bridge, "owner_login", return_value=""),
                        mock.patch.object(glasses, "PHOTO", Path(folder.name) / "photo.jpg"),
                        mock.patch.object(glasses.preferences, "read", return_value={})):
            patcher.start()
            self.addCleanup(patcher.stop)

    def request(self, method, path, body=None, key="glasses-key", **headers):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        try:
            if isinstance(body, dict):
                body, headers = json.dumps(body), {"Content-Type": "application/json", **headers}
            connection.request(method, path, body, {"Authorization": f"Bearer {key}", **headers})
            response = connection.getresponse()
            data = response.read()
            if response.getheader("Content-Type") == "application/json":
                data = json.loads(data)
            return response.status, data
        finally:
            connection.close()

    def test_a_request_comes_back_as_pages_and_words_to_say(self):
        status, body = self.request("POST", "/glasses", {"text": "is the fan on"})
        self.assertEqual(status, 200)
        self.assertEqual(body["reply"], "echo: is the fan on")
        self.assertEqual(body["pages"], [["echo: is the fan on"]])
        self.assertEqual(body["say"], "echo: is the fan on")
        self.assertNotIn("voice", body)  # nothing here can speak
        self.assertEqual(self.calls, [("is the fan on", False, {"glasses": True})])

    def test_the_glasses_key_opens_only_the_glasses_routes(self):
        self.assertEqual(self.request("POST", "/ask", {"text": "hi"})[0], 401)
        self.assertEqual(self.request("GET", "/inbox")[0], 401)
        self.assertEqual(self.request("GET", "/agents")[0], 401)
        self.assertEqual(self.request("POST", "/glasses", {"text": "hi"}, key="wrong")[0], 401)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.request("POST", "/glasses", {"text": "hi"}, key="phone-key")[0], 200)  # the owner's own

    def test_without_a_glasses_key_only_the_phone_key_gets_in(self):
        self.bridge._glasses_key = (None, "")
        self.assertEqual(self.request("POST", "/glasses", {"text": "hi"}, key="")[0], 401)
        self.assertEqual(self.request("POST", "/glasses", {"text": "hi"}, key="phone-key")[0], 200)

    def test_the_tailscale_login_is_still_checked(self):
        with mock.patch.object(phone_bridge, "owner_login", return_value="me@example.com"):
            self.assertEqual(self.request("POST", "/glasses", {"text": "hi"})[0], 401)
            self.assertEqual(self.request("POST", "/glasses", {"text": "hi"},
                                          **{"Tailscale-User-Login": "me@example.com"})[0], 200)

    def test_a_new_key_from_setup_works_without_a_restart(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.bridge.glasses_store = Path(folder.name) / "glasses-token.dpapi"
        self.assertEqual(self.request("POST", "/glasses", {"text": "hi"})[0], 401)  # no key made yet
        made = phone_bridge.new_token(self.bridge.glasses_store)
        self.assertEqual(self.request("POST", "/glasses", {"text": "hi"}, key=made)[0], 200)
        self.assertEqual(self.request("POST", "/ask", {"text": "hi"}, key=made)[0], 401)

    def test_a_request_about_what_is_in_front_of_them_asks_for_a_photo_first(self):
        status, body = self.request("POST", "/glasses", {"text": "what does this say"})
        self.assertEqual((status, body.get("photo")), (200, True))
        self.assertEqual(self.calls, [])
        # the glasses could not take one: the words are answered as they are
        status, body = self.request("POST", "/glasses", {"text": "what does this say", "camera": False})
        self.assertEqual(body["reply"], "echo: what does this say")

    def test_a_photo_is_kept_and_jarvis_is_told_one_came(self):
        status, body = self.request("POST", "/glasses/photo", picture(), **{
            "Content-Type": "image/webp", "X-Jarvis-Text": quote("what does this say?")})
        self.assertEqual((status, body["reply"]), (200, "echo: what does this say?"))
        self.assertEqual(self.calls, [("what does this say?", False, {"glasses": True, "photo": True})])
        self.assertTrue(glasses.PHOTO.is_file())
        status, body = self.request("POST", "/glasses/photo", picture("JPEG"), **{"Content-Type": "image/jpeg"})
        self.assertEqual(self.calls[-1][0], "What am I looking at?")  # a photo with no words
        self.assertEqual(self.request("POST", "/glasses/photo", b"junk")[0], 400)
        self.assertEqual(self.request("POST", "/glasses/photo", picture(), key="wrong")[0], 401)

    def test_a_slow_answer_says_so_and_then_arrives_in_the_feed(self):
        self.answer = lambda text: None
        start = self.request("GET", "/glasses/feed")[1]
        self.assertEqual((start["items"], start["last"]), ([], 0))
        with mock.patch.object(glasses, "wait_seconds", return_value=0.2), \
                mock.patch.object(phone_bridge.Bridge, "late_reply",
                                  lambda bridge, answer: bridge.to_feed("jarvis", answer, late=True)):
            status, body = self.request("POST", "/glasses", {"text": "research rokid"})
            self.assertEqual(body["reply"], glasses.STILL_WORKING)
            self.later("Done: three things found.")
        feed = self.request("GET", f"/glasses/feed?after={start['last']}")[1]
        self.assertEqual([i["reply"] for i in feed["items"]], ["Done: three things found."])
        self.assertEqual(feed["items"][0]["pages"], [["Done: three things found."]])
        self.assertEqual(self.request("GET", f"/glasses/feed?after={feed['last']}")[1]["items"], [])
        # the conversation shows in the phone app too, the late answer once
        self.assertEqual([(i["who"], i["text"]) for i in self.bridge.inbox_after(0)["items"]],
                         [("you", "research rokid"), ("jarvis", "Done: three things found.")])

    def test_the_feed_carries_the_open_question_and_ordinary_talk_is_not_replayed(self):
        self.request("POST", "/glasses", {"text": "hi"})
        with mock.patch.object(self.bridge, "pending", return_value={"question": "Send the email to Sam?"}):
            feed = self.request("GET", "/glasses/feed?after=0")[1]
        self.assertEqual(feed["items"], [])
        self.assertIn("Send the email to Sam?", feed["question"]["reply"])
        self.assertIn("say yes or no", feed["question"]["say"])
        self.assertNotIn("question", self.request("GET", "/glasses/feed?after=0")[1])
        self.assertEqual(self.request("GET", "/glasses/feed", key="wrong")[0], 401)

    def test_keep_listening_is_switched_by_saying_so_and_every_answer_and_feed_carries_it(self):
        prefs = {}
        with mock.patch.object(glasses.preferences, "read", side_effect=lambda: dict(prefs)),                 mock.patch.object(glasses.preferences, "update", side_effect=lambda **change: prefs.update(change)):
            body = self.request("POST", "/glasses", {"text": "what time is it"})[1]
            self.assertEqual(body["wake"], {"on": False, "minutes": 10, "names": ["jarvis"]})
            # and the PC's time zone, for the clock on the glasses
            ahead = datetime.datetime.now().astimezone().utcoffset().total_seconds() // 60
            self.assertEqual(body["utc_minutes"], ahead)
            self.assertEqual(self.request("GET", "/glasses/feed")[1]["utc_minutes"], ahead)
            prefs["glasses_voice"] = "phone"  # FRIDAY answers on the glasses: her name wakes them too
            self.assertEqual(glasses.wake("Friday")["names"], ["jarvis", "friday"])
            del prefs["glasses_voice"]
            body = self.request("POST", "/glasses", {"text": "Keep listening."})[1]
            self.assertTrue(body["wake"]["on"])
            self.assertIn("Keep listening is on", body["reply"])
            self.assertEqual(prefs, {"glasses_wake": True})
            self.assertTrue(self.request("GET", "/glasses/feed?after=0")[1]["wake"]["on"])
            prefs["glasses_wake_minutes"] = 500
            self.assertEqual(self.request("GET", "/glasses/feed")[1]["wake"]["minutes"], 120)
            body = self.request("POST", "/glasses", {"text": "stop listening"})[1]
            self.assertFalse(body["wake"]["on"])
            self.assertEqual(body["reply"], "Keep listening is off. Tap to talk.")
        # switching is answered on the spot: Jarvis's brain never saw those two
        self.assertEqual([call[0] for call in self.calls], ["what time is it"])

    def test_only_a_request_that_is_all_about_keep_listening_switches_it(self):
        with mock.patch.object(glasses.preferences, "update") as update:
            for said in ("remind me to keep listening to that podcast", "stop listening to music",
                         "why do you keep listening", "always listening devices are creepy"):
                self.assertIsNone(glasses.toggle(said), said)
            update.assert_not_called()
            for said in ("turn on always listening", "Please keep listening for me.", "start keep listening mode"):
                self.assertIn("is on", glasses.toggle(said), said)
            for said in ("Turn off keep listening.", "stop always listening please", "no more listening"):
                self.assertIn("is off", glasses.toggle(said), said)

    def test_the_answer_can_be_fetched_in_the_phone_voice_as_ogg(self):
        said = []

        def speak(text):
            said.append(text)
            return phone_bridge.to_wav(phone_bridge.np.zeros(2400, "float32"), 24000)
        self.bridge.speak = speak
        with mock.patch.object(phone_bridge, "in_background"):  # no early start: made when the glasses ask
            body = self.request("POST", "/glasses", {"text": "hi"})[1]
        self.assertTrue(body["voice"].startswith("/glasses/voice/"))
        self.assertEqual(said, [])
        status, sound = self.request("GET", body["voice"])
        self.assertEqual((status, sound[:4], said), (200, b"OggS", ["echo: hi"]))
        self.assertEqual(self.request("GET", body["voice"])[0], 200)
        self.assertEqual(said, ["echo: hi"])  # made once, however often it is fetched
        with mock.patch.object(self.bridge, "pending", return_value={"question": "Send it?"}):
            for _ in range(10):  # an open question, asked about every few seconds, must not push the answer out
                self.assertNotIn("voice", self.request("GET", "/glasses/feed?after=0")[1]["question"])
        self.assertEqual(self.request("GET", body["voice"])[0], 200)
        self.assertEqual(self.request("GET", "/glasses/voice/nope")[0], 404)
        self.assertEqual(self.request("GET", body["voice"], key="wrong")[0], 401)
        with mock.patch.object(glasses.preferences, "read", return_value={"glasses_voice": "glasses"}):
            self.assertNotIn("voice", self.request("POST", "/glasses", {"text": "hi"})[1])

    def test_jarvis_speaks_on_the_glasses_in_his_own_voice_made_while_the_answer_travels(self):
        made = {"jarvis": [], "phone": []}

        def speaker(who):
            def speak(text):
                made[who].append(text)
                return phone_bridge.to_wav(phone_bridge.np.zeros(2400, "float32"), 24000)
            return speak
        self.bridge.speak, self.bridge.speak_jarvis = speaker("phone"), speaker("jarvis")
        started = []
        with mock.patch.object(phone_bridge, "in_background", side_effect=started.append):
            body = self.request("POST", "/glasses", {"text": "hi"})[1]
            self.assertEqual(len(started), 1)  # the speech is started before the glasses ask for it
            started[0]()
            self.assertEqual(made, {"jarvis": ["echo: hi"], "phone": []})
            self.assertEqual(self.request("GET", body["voice"])[1][:4], b"OggS")
            self.assertEqual(made["jarvis"], ["echo: hi"])  # the glasses got the speech already made
            self.bridge.late_reply("Done.")
            self.request("GET", "/glasses/feed?after=0")
            self.assertEqual(len(started), 1)  # the feed is asked often: its speech is made only when fetched
        with mock.patch.object(glasses.preferences, "read", return_value={"glasses_voice": "phone"}):
            body = self.request("POST", "/glasses", {"text": "yo"})[1]
            self.request("GET", body["voice"])
        self.assertEqual(made["phone"], ["echo: yo"])


class SetupTest(unittest.TestCase):
    def test_setup_writes_the_app_config_and_keeps_the_key_unless_a_new_one_is_asked_for(self):
        import contextlib
        import importlib.util
        spec = importlib.util.spec_from_file_location("setup_glasses", glasses.ROOT / "scripts" / "setup_glasses.py")
        setup = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(setup)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        store, config = Path(folder.name) / "glasses-token.dpapi", Path(folder.name) / "config.js"
        real_load = phone_bridge.load_token
        said = io.StringIO()
        with mock.patch.object(phone_bridge, "load_token",
                               side_effect=lambda at=None: real_load(at) if at else "phone-key"), \
                mock.patch.object(setup.phone_app, "address", return_value="https://pc.example.ts.net"), \
                contextlib.redirect_stdout(said):
            setup.main([], store, config)
            first = phone_bridge.load_token(store)
            self.assertIn(json.dumps(first), config.read_text(encoding="utf-8"))
            self.assertIn('origin: "https://pc.example.ts.net"', config.read_text(encoding="utf-8"))
            setup.main([], store, config)
            self.assertEqual(phone_bridge.load_token(store), first)
            setup.main(["--new"], store, config)
            second = phone_bridge.load_token(store)
        self.assertNotEqual(second, first)
        self.assertIn(json.dumps(second), config.read_text(encoding="utf-8"))
        self.assertNotIn("phone-key", config.read_text(encoding="utf-8"))  # the phone key never goes in the app
        self.assertNotIn(first, said.getvalue())                           # and no key is printed
        self.assertNotIn(second, said.getvalue())

    def test_the_app_config_with_the_key_is_kept_out_of_git(self):
        self.assertIn("glasses/jarvis-aiui/config.js", (glasses.ROOT / ".gitignore").read_text(encoding="utf-8"))


class GlassesAppTest(unittest.TestCase):
    def test_the_app_runs_against_stand_ins_for_the_glasses(self):
        import shutil
        import subprocess
        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js is unavailable.")
        done = subprocess.run([node, str(glasses.ROOT / "tests" / "check_glasses_app.mjs")], capture_output=True,
                              text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("glasses app: ok", done.stdout)


class GlassesPromptTest(unittest.TestCase):
    def ask(self, item, prefs=None):
        seen = []
        with mock.patch.object(jarvis, "respond", side_effect=lambda b, v, prompt, say: seen.append(prompt)), \
                mock.patch.object(jarvis, "phone_persona", return_value=("FRIDAY", "kokoro:bf_emma")), \
                mock.patch.object(glasses.preferences, "read", return_value=prefs or {}), \
                mock.patch.object(jarvis.hud, "emit"):
            jarvis.respond_phone(mock.Mock(), mock.Mock(), {"phone": lambda reply, wav: None, **item})
        return seen[0]

    def test_a_glasses_request_is_marked_and_a_photo_says_so(self):
        self.assertEqual(self.ask({"prompt": "[Via Phone] lights off", "glasses": True}),
                         "[Via Phone, on the glasses] lights off")  # JARVIS himself, not the phone persona
        self.assertEqual(self.ask({"prompt": "[Via Phone] what is this", "glasses": "photo"}),
                         "[Via Phone, glasses photo] what is this")
        self.assertEqual(self.ask({"prompt": "[Via Phone] hi", "glasses": False}), "[Via Phone as FRIDAY] hi")
        self.assertEqual(self.ask({"prompt": "[Via Phone] lights off", "glasses": True}, {"glasses_voice": "phone"}),
                         "[Via Phone as FRIDAY, on the glasses] lights off")

    def test_his_glasses_voice_is_made_a_sentence_or_so_at_a_time(self):
        voice = mock.Mock()
        voice.synthesize.side_effect = lambda text: phone_bridge.np.ones(10, "float32")
        long = "This is the first sentence of a long answer, and it goes on for quite a while. " * 5
        wav = jarvis.jarvis_voice_wav(voice, long)
        self.assertGreater(voice.synthesize.call_count, 1)
        self.assertEqual(wav[:4], b"RIFF")
        voice.synthesize.reset_mock()
        jarvis.jarvis_voice_wav(voice, "Done.")
        voice.synthesize.assert_called_once_with("Done.")

    def test_the_markers_are_stripped_from_a_reply_and_the_rules_explain_them(self):
        self.assertEqual(jarvis.without_marker("[Via Phone as FRIDAY, on the glasses] Done."), "Done.")
        self.assertEqual(jarvis.without_marker("[Via Phone as FRIDAY, glasses photo] A stop sign."), "A stop sign.")
        self.assertIn('on the glasses]', jarvis.SYSTEM_PROMPT)
        self.assertIn('glasses photo]', jarvis.SYSTEM_PROMPT)
        self.assertIn("look_through_glasses", jarvis.SYSTEM_PROMPT)


if __name__ == "__main__":
    unittest.main()
