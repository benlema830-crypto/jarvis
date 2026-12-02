"""Car mode: the Siri Shortcut that loops in CarPlay posts to /car. Fake requests only; nothing is spoken."""
import http.client
import json
import threading
from urllib.parse import unquote
import unittest
from unittest import mock

import jarvis
import phone_bridge


class CarRouteTest(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.bridge = phone_bridge.Bridge()
        self.bridge.token = "secret-token"
        self.bridge.speak = lambda text: phone_bridge.to_wav(phone_bridge.np.zeros(24, "float32"), 24000)

        def on_message(text, reply, voice, car=False):
            self.calls.append((text, voice, car))
            reply("echo: " + text)
        self.bridge.on_message = on_message
        self.server = phone_bridge.ThreadingHTTPServer(("127.0.0.1", 0), phone_bridge.make_handler(self.bridge))
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        patcher = mock.patch.object(phone_bridge, "owner_login", return_value="")
        patcher.start()
        self.addCleanup(patcher.stop)

    def post(self, route, text, token="secret-token"):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        try:
            connection.request("POST", route, json.dumps({"text": text}),
                               {"Content-Type": "application/json", "Authorization": f"Bearer {token}"})
            response = connection.getresponse()
            body = response.read()
            return (response.status, response.getheader("Content-Type"),
                    unquote(response.getheader("X-Jarvis-Reply") or ""), body)
        finally:
            connection.close()

    def test_car_answers_out_loud_and_tells_jarvis_the_owner_is_driving(self):
        status, kind, said, body = self.post("/car", "how far is home")
        self.assertEqual((status, kind, said), (200, "audio/wav", "echo: how far is home"))
        self.assertTrue(body.startswith(b"RIFF"))
        self.assertEqual(self.calls, [("how far is home", True, True)])

    def test_the_ordinary_voice_route_is_not_car_mode(self):
        self.post("/voice", "hi")
        self.assertEqual(self.calls, [("hi", True, False)])

    def test_goodbye_is_answered_at_once_without_a_turn(self):
        for said in ("Goodbye.", "goodbye Friday", "Okay, bye", "That's all, thanks"):
            status, kind, reply, body = self.post("/car", said)
            self.assertEqual((status, kind), (200, "audio/wav"), said)
            self.assertIn("later", reply)
        self.assertEqual(self.calls, [])
        self.post("/car", "tell mom goodbye for me")  # a request that only mentions it still gets a real answer
        self.post("/voice", "goodbye")                # and outside the car a goodbye is an ordinary message
        self.assertEqual([c[0] for c in self.calls], ["tell mom goodbye for me", "goodbye"])

    def test_car_conversations_reach_the_app_feed(self):
        self.post("/car", "remind me to get gas")
        self.assertEqual([(i["who"], i["text"]) for i in self.bridge.inbox_after(0)["items"]],
                         [("you", "remind me to get gas"), ("jarvis", "echo: remind me to get gas")])

    def test_the_car_route_needs_the_key_like_every_other(self):
        status, kind, _, body = self.post("/car", "hi", token="nope")
        self.assertEqual(status, 401)
        self.assertFalse(body.startswith(b"RIFF"))
        self.assertEqual(self.calls, [])


class CarPromptTest(unittest.TestCase):
    def ask(self, item):
        seen = []
        with mock.patch.object(jarvis, "respond", side_effect=lambda b, v, prompt, say: seen.append(prompt)), \
                mock.patch.object(jarvis, "phone_persona", return_value=("FRIDAY", "kokoro:bf_emma")), \
                mock.patch.object(jarvis.hud, "emit"):
            jarvis.respond_phone(mock.Mock(), mock.Mock(), {"phone": lambda reply, wav: None, **item})
        return seen[0]

    def test_a_car_request_is_marked_as_driving(self):
        self.assertEqual(self.ask({"prompt": "[Via Phone] call it a day", "car": True}),
                         "[Via Phone as FRIDAY, in the car] call it a day")
        self.assertEqual(self.ask({"prompt": "[Via Phone] call it a day"}), "[Via Phone as FRIDAY] call it a day")

    def test_the_marker_is_still_stripped_from_a_reply_and_the_rules_explain_it(self):
        self.assertEqual(jarvis.without_marker("[Via Phone as FRIDAY, in the car] On it."), "On it.")
        self.assertIn("in the car]", jarvis.SYSTEM_PROMPT)


if __name__ == "__main__":
    unittest.main()
