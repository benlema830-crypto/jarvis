"""Laptop bridge: key + Tailscale login, the dashboard passed through to a (fake) Brain server, one-time pairing
codes, the room microphone's name check, and the PC answering what both microphones heard."""
import http.client
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

os.environ.setdefault("JARVIS_UNDER_TEST", "1")
import desk_bridge  # noqa: E402
import phone_bridge  # noqa: E402

HOST = "draco420.tailf4c37e.ts.net:8443"
OWNER = {"Tailscale-User-Login": "me@example.com", "Host": HOST}


class FakeBrain(BaseHTTPRequestHandler):
    seen = []

    def log_message(self, *args):
        pass

    def do_GET(self):
        FakeBrain.seen.append((self.command, self.path, self.headers.get("Host"), self.headers.get("Origin")))
        if self.path == "/events":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for n in range(3):
                self.wfile.write(f"data: {n}\n\n".encode())
                self.wfile.flush()
            return
        body = b"<html>brain page</html>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        size = int(self.headers.get("Content-Length", 0))
        FakeBrain.seen.append((self.command, self.path, self.headers.get("Host"), self.headers.get("Origin"),
                               self.rfile.read(size)))
        body = b'{"ok": true}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class DeskBridgeTest(unittest.TestCase):
    def setUp(self):
        FakeBrain.seen = []
        self.brain = ThreadingHTTPServer(("127.0.0.1", 0), FakeBrain)
        threading.Thread(target=self.brain.serve_forever, daemon=True).start()
        self.addCleanup(self.brain.server_close)
        self.addCleanup(self.brain.shutdown)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for name, value in (("BRAIN_PORT", self.brain.server_port), ("PAIR", Path(folder.name) / "pair.json"),
                            ("SPEAKER", Path(folder.name) / "speaker.json")):
            patcher = mock.patch.object(desk_bridge, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(phone_bridge, "owner_login", return_value="me@example.com")
        patcher.start()
        self.addCleanup(patcher.stop)
        desk_bridge._heard_at_pc.clear()
        patcher = mock.patch.object(desk_bridge, "ROOM_MIC", True)  # the room-mic tests below; off is tested on its own
        patcher.start()
        self.addCleanup(patcher.stop)
        self.bridge = desk_bridge.Bridge()
        self.bridge.token = "laptop-key"
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), desk_bridge.make_handler(self.bridge))
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def request(self, method, path, body=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        try:
            connection.request(method, path, body, {**OWNER, **(headers or {})})
            response = connection.getresponse()
            return response.status, response.read(), response
        finally:
            connection.close()

    def key(self, key="laptop-key"):
        return {"Authorization": "Bearer " + key}

    # ---------- the gate ----------
    def test_the_page_needs_the_key_and_the_owners_login(self):
        status, _, response = self.request("GET", "/")
        self.assertEqual((status, response.headers["Location"]), (303, "/login"))
        self.assertEqual(self.request("GET", "/brain-data", headers=self.key("wrong"))[0], 401)
        self.assertEqual(self.request("GET", "/brain-data", headers={**self.key(), "Tailscale-User-Login": "x@y.z"})[0], 401)
        self.assertEqual(self.request("GET", "/", headers=self.key())[1], b"<html>brain page</html>")

    def test_the_laptop_opens_on_the_agent_board(self):
        status, _, response = self.request("GET", "/board")
        self.assertEqual((status, response.headers["Location"]), (303, "/login"))  # signed out: sign in first
        self.assertIn(b"location.replace('/board')", self.request("GET", "/login")[1])
        self.assertEqual(self.request("GET", "/board", headers=self.key())[0], 200)

    def test_login_sets_a_strict_cookie_that_opens_the_page(self):
        status, _, response = self.request("POST", "/login", json.dumps({"key": "laptop-key"}), {"Content-Type": "application/json"})
        cookie = response.headers["Set-Cookie"]
        self.assertEqual(status, 200)
        for part in ("Secure", "HttpOnly", "SameSite=Strict"):
            self.assertIn(part, cookie)
        self.assertEqual(self.request("GET", "/", headers={"Cookie": cookie.split(";")[0]})[0], 200)
        self.assertEqual(self.request("POST", "/login", json.dumps({"key": "nope"}), {"Content-Type": "application/json"})[0], 401)

    def test_lockout_after_repeated_wrong_keys(self):
        for _ in range(desk_bridge.LOCKOUT_FAILS):
            self.request("GET", "/x", headers=self.key("wrong"))
        self.assertEqual(self.request("GET", "/x", headers=self.key())[0], 401)

    # ---------- the dashboard ----------
    def test_requests_reach_brain_as_if_from_the_pc(self):
        origin = f"https://{HOST}"
        status, body, _ = self.request("POST", "/command", '{"text": "hi"}',
                                       {**self.key(), "Content-Type": "application/json", "Origin": origin})
        self.assertEqual((status, json.loads(body)), (200, {"ok": True}))
        method, path, host, sent_origin, sent = FakeBrain.seen[-1]
        self.assertEqual((path, host, sent_origin, sent), ("/command", f"127.0.0.1:{self.brain.server_port}",
                                                          f"http://127.0.0.1:{self.brain.server_port}", b'{"text": "hi"}'))

    def test_other_websites_are_refused(self):
        status, _, _ = self.request("POST", "/command", '{"text": "hi"}',
                                    {**self.key(), "Content-Type": "application/json", "Origin": "https://evil.example"})
        self.assertEqual(status, 403)
        self.assertEqual(FakeBrain.seen, [])

    def test_the_live_event_stream_passes_through(self):
        status, body, _ = self.request("GET", "/events", headers=self.key())
        self.assertEqual((status, body), (200, b"data: 0\n\ndata: 1\n\ndata: 2\n\n"))

    # ---------- pairing ----------
    def test_a_code_works_once(self):
        code = desk_bridge.new_pair_code()
        pair = lambda c: self.request("POST", "/laptop/pair", json.dumps({"code": c}), {"Content-Type": "application/json"})
        self.assertEqual(pair("000000" if code != "000000" else "111111")[0], 403)
        status, body, _ = pair(code)
        self.assertEqual((status, json.loads(body)), (200, {"key": "laptop-key"}))
        self.assertEqual(pair(code)[0], 403)

    def test_an_old_code_or_another_login_fails(self):
        code = desk_bridge.new_pair_code()
        data = json.loads(desk_bridge.PAIR.read_text())
        self.assertNotIn(code, json.dumps(data))  # only its hash is kept
        status, _, _ = self.request("POST", "/laptop/pair", json.dumps({"code": code}),
                                    {"Content-Type": "application/json", "Tailscale-User-Login": "x@y.z"})
        self.assertEqual(status, 403)
        data["until"] = time.time() - 1
        desk_bridge.PAIR.write_text(json.dumps(data))
        self.assertEqual(self.request("POST", "/laptop/pair", json.dumps({"code": code}), {"Content-Type": "application/json"})[0], 403)

    def test_setup_files_are_public_linux_files_with_this_pcs_address(self):
        status, body, _ = self.request("GET", "/laptop")
        self.assertEqual(status, 200)
        self.assertIn(f'URL="https://{HOST}"'.encode(), body)
        self.assertNotIn(b"\r\n", body)
        self.assertNotIn(b"laptop-key", body)
        status, body, _ = self.request("GET", "/laptop/satellite.py")
        self.assertEqual(status, 200)
        self.assertNotIn(b"\r\n", body)

    # ---------- the room microphone ----------
    def listen(self, heard, followup=False):
        self.bridge.transcribe = lambda audio: heard
        self.bridge.speak = lambda text: phone_bridge.to_wav(phone_bridge.np.zeros(160, "float32"), 16000)
        self.bridge.on_message = lambda text, reply: reply("Done: " + text, None)
        wav = phone_bridge.to_wav(phone_bridge.np.zeros(1600, "float32"), 16000)
        with mock.patch.object(desk_bridge.time, "sleep"):
            return self.request("POST", "/room/listen" + ("?followup=1" if followup else ""), wav,
                                {**self.key(), "Content-Type": "audio/wav"})

    def test_only_his_name_wakes_the_room_mic(self):
        self.assertEqual(json.loads(self.listen("Friday, lights off")[1]), {"ignored": True})
        self.assertEqual(json.loads(self.listen("Hey Jarvis.")[1]), {"awake": True})
        status, body, response = self.listen("Jarvis, lights off")
        self.assertEqual((status, body[:4], response.headers["X-Jarvis-Reply"]), (200, b"RIFF", "Done%3A%20lights%20off"))

    def test_the_room_mic_always_needs_his_name(self):
        # No voice check at the laptop: on 2026-11-15 stray sound in the follow-up window ("Cut!", "Thanks for
        # listening.") became requests, each answer opened the window again, and it looped.
        for heard in ("and the fan", "Cut!", "Thanks for listening.", "Go to www.btistudios.com"):
            self.assertEqual(json.loads(self.listen(heard, followup=True)[1]), {"ignored": True}, heard)

    def test_his_name_alone_then_the_request(self):
        # "Jarvis" ... chime ... "what time is it": the next clip is the request, once, and only for a few seconds.
        self.assertEqual(json.loads(self.listen("Jarvis.")[1]), {"awake": True})
        status, body, response = self.listen("what time is it", followup=True)
        self.assertEqual((status, response.headers["X-Jarvis-Reply"]), (200, "Done%3A%20what%20time%20is%20it"))
        self.assertEqual(json.loads(self.listen("and the fan", followup=True)[1]), {"ignored": True})
        self.assertEqual(json.loads(self.listen("Jarvis.")[1]), {"awake": True})
        self.assertEqual(json.loads(self.listen("Thank you.", followup=True)[1]), {"ignored": True})  # a cough
        self.assertEqual(json.loads(self.listen("Jarvis.")[1]), {"awake": True})
        with mock.patch.object(desk_bridge.time, "time", return_value=time.time() + 60):
            self.assertEqual(json.loads(self.listen("what time is it", followup=True)[1]), {"ignored": True})

    # ---------- the laptop mic is off for good (owner, 2026-11-17): a clip is dropped without being transcribed ----------
    def test_with_the_room_mic_off_no_clip_is_transcribed(self):
        heard = []
        self.bridge.transcribe = lambda audio: heard.append(1) or "Jarvis, open Rocket Frontier"
        self.bridge.on_message = lambda text, reply: reply("Done", None)
        wav = phone_bridge.to_wav(phone_bridge.np.zeros(1600, "float32"), 16000)
        with mock.patch.object(desk_bridge, "ROOM_MIC", False):
            status, body, _ = self.request("POST", "/room/listen", wav, {**self.key(), "Content-Type": "audio/wav"})
        self.assertEqual((status, json.loads(body), heard), (200, {"ignored": True, "mic": "off"}, []))
        self.assertIn("\nROOM_MIC = False ", Path(desk_bridge.__file__).read_text(encoding="utf-8"))  # shipped off

    # ---------- "Speak on laptop": the board's switch; the laptop plays what the PC plays ----------
    def test_speak_on_laptop(self):
        sound = phone_bridge.np.full(2400, 0.1, "float32")
        self.bridge.to_laptop(sound, 24000)   # switched off: nothing is kept
        ping = json.loads(self.request("GET", "/room/ping", headers=self.key())[1])
        self.assertIs(ping["speaker"], False)
        self.assertEqual(json.loads(self.request("GET", "/room/voice", headers=self.key())[1]), {"next": 0})

        status, body, _ = self.request("POST", "/room/speaker", b'{"on": true}', self.key())
        self.assertEqual((status, json.loads(body)), (200, {"speaker": True}))
        self.assertTrue(desk_bridge.Bridge().speaker_on)   # kept across a restart
        self.assertEqual(self.request("POST", "/room/speaker", b'{"on": true}')[0], 401)   # needs the key

        self.bridge.to_laptop(sound, 24000)
        status, body, response = self.request("GET", "/room/voice?after=0", headers=self.key())
        self.assertEqual((status, response.headers["Content-Type"], response.headers["X-Jarvis-Sound"]), (200, "audio/wav", "1"))
        self.assertEqual(body[:4], b"RIFF")
        # A page that just opened starts from now, and an old sound is skipped
        self.assertEqual(json.loads(self.request("GET", "/room/voice", headers=self.key())[1]), {"next": 1})
        self.bridge.to_laptop(sound, 24000)
        with mock.patch.object(desk_bridge.time, "time", return_value=time.time() + desk_bridge.STALE_SECONDS + 1):
            self.assertEqual(self.bridge.next_sound(1, wait=0), (2, None))

        self.request("POST", "/room/speaker", b'{"on": false}', self.key())
        self.bridge.to_laptop(sound, 24000)
        self.assertEqual(self.bridge.next_sound(2, wait=0), (2, None))

    # ---------- headset on at the PC: the laptop neither listens nor speaks (owner's choice "A", 2026-11-16) ----------
    def test_the_headset_in_use_pauses_the_room_mic(self):
        heard = []
        self.bridge.headset_heard = lambda: time.time() - 30   # the PC's headset mic carried sound half a minute ago
        self.bridge.transcribe = lambda audio: heard.append(1) or "Jarvis, lights off"
        self.bridge.on_message = lambda text, reply: reply("Done", None)
        wav = phone_bridge.to_wav(phone_bridge.np.zeros(1600, "float32"), 16000)
        status, body, _ = self.request("POST", "/room/listen", wav, {**self.key(), "Content-Type": "audio/wav"})
        self.assertEqual((status, json.loads(body)), (200, {"ignored": True, "headset": True}))
        self.assertEqual(heard, [])  # not even transcribed
        self.assertEqual(json.loads(self.request("GET", "/room/ping", headers=self.key())[1]), {"ok": True, "headset": True, "speaker": False})

    def test_the_laptop_listens_again_once_the_headset_has_been_flat_for_a_while(self):
        self.bridge.headset_heard = lambda: time.time() - desk_bridge.HEADSET_SECONDS - 5
        self.assertEqual(json.loads(self.request("GET", "/room/ping", headers=self.key())[1]), {"ok": True, "headset": False, "speaker": False})
        self.assertEqual(self.listen("Jarvis, lights off")[0], 200)
        self.bridge.headset_heard = None   # no PC microphone (text mode): the laptop listens
        self.assertFalse(self.bridge.headset_on())
        self.bridge.headset_heard = lambda: 1 / 0   # a broken reading never silences the laptop
        self.assertFalse(self.bridge.headset_on())

    def test_the_laptop_program_asks_about_the_headset(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("satellite", desk_bridge.LAPTOP / "satellite.py")
        satellite = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(satellite)
        url = f"http://127.0.0.1:{self.server.server_port}"
        self.bridge.headset_heard = lambda: time.time()
        with mock.patch.object(desk_bridge.Bridge, "owner_ok", return_value=True):
            self.assertIs(satellite.headset_on(url, "laptop-key"), True)
            self.bridge.headset_heard = None
            self.assertIs(satellite.headset_on(url, "laptop-key"), False)
            self.assertIsNone(satellite.headset_on(url, "wrong-key"))  # can't tell: keep listening as before

    def test_a_quiet_answer_is_not_spoken(self):
        self.bridge.transcribe = lambda audio: "Jarvis, never mind that"
        self.bridge.speak = lambda text: phone_bridge.to_wav(phone_bridge.np.zeros(160, "float32"), 16000)
        self.bridge.on_message = lambda text, reply: reply("(quiet)", None)
        wav = phone_bridge.to_wav(phone_bridge.np.zeros(1600, "float32"), 16000)
        with mock.patch.object(desk_bridge.time, "sleep"):
            body = self.request("POST", "/room/listen", wav, {**self.key(), "Content-Type": "audio/wav"})[1]
        self.assertEqual(json.loads(body), {"ignored": True})

    def test_the_recognisers_own_hint_words_are_never_a_request(self):
        # 2026-11-15: unclear sound at the laptop came back as the hint words and opened Roblox four times.
        with mock.patch.dict(os.environ, {"JARVIS_STT_HOTWORDS": "Jarvis, Rocket Frontier, Roblox"}):
            for heard in ("Rocket Frontier, Roblox", "Roblox.", "Jarvis, Rocket Frontier, Roblox"):
                self.assertEqual(json.loads(self.listen(heard, followup=True)[1]), {"ignored": True}, heard)
            self.assertEqual(self.listen("Jarvis, open Rocket Frontier")[0], 200)
            self.assertEqual(json.loads(self.listen("Hey Jarvis.")[1]), {"awake": True})

    def test_what_the_pc_already_heard_is_answered_once(self):
        desk_bridge.pc_heard("Jarvis, turn the lights off")
        self.assertEqual(json.loads(self.listen("Jarvis, turn the lights off.")[1]),
                         {"ignored": True, "why": "heard at the PC"})
        self.assertEqual(self.listen("Jarvis, what's the weather")[0], 200)


if __name__ == "__main__":
    unittest.main()
