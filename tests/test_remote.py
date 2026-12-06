"""The phone's remote: which player a press goes to, and what it says. Windows, the wall and the speaker are fakes;
nothing here pauses anything real."""
import http.client
import json
import threading
import unittest
from unittest import mock

import phone_bridge
import remote
import wall

TV = "MSEdge.tv.youtube.com_/live.wallbrowser.Default"      # as Windows named YouTube TV in the wall's browser
SPOTIFY = "SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify"
CHROME = "Chrome"


def player(name, state="playing", title="", length=None, position=None, **more):
    return {"id": name, "title": title, "artist": "", "state": state, "position": position, "length": length,
            "next": False, "previous": False, **more}


class RemoteTest(unittest.TestCase):
    def setUp(self):
        self.players, self.film, self.asked, self.walled = [], None, [], []
        self.speaker = {"name": "Speakers (Bose)", "muted": False, "volume": 50}

        def ask(name, verb, value=None):
            self.asked.append((name, verb, value))
            found = next(p for p in self.players if p["id"] == name)
            if verb in ("play", "pause"):
                found["state"] = "playing" if verb == "play" else "paused"
            return found["state"]

        def sound(level=None, mute=None):
            if level is not None:
                self.speaker["volume"] = max(0, min(100, level))
            if mute is not None:
                self.speaker["muted"] = mute
            return dict(self.speaker)

        def control(action):
            self.walled.append(action)
            return "Confirmed: the film is paused." if action == "pause" else "Confirmed: the film is playing again."

        for target, name, fake in ((remote, "_look", lambda: [dict(p) for p in self.players]), (remote, "_ask", ask),
                                   (remote, "sound", sound), (wall, "state", lambda now=None: {"film": self.film}),
                                   (wall, "control", control)):
            patcher = mock.patch.object(target, name, side_effect=fake)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_the_wall_film_is_one_entry_and_is_paused_through_the_wall(self):
        self.film = {"kind": "web", "title": "tv.youtube.com", "paused": False}
        self.players = [player(SPOTIFY, "paused", "A song", 156.2, 23.0, next=True), player(TV, title="NFL Network")]
        shown = remote.state()["playing"]
        self.assertEqual([(i["id"], i["app"], i["title"], i["state"]) for i in shown],
                         [("wall", "On the wall", "NFL Network", "playing"), (SPOTIFY, "Spotify", "A song", "paused")])
        self.assertNotIn("session", shown[0])
        self.assertEqual(remote.press("pause"), "Confirmed: the film is paused.")      # no id: the one that is playing
        self.assertEqual((self.walled, self.asked), (["pause"], []))
        self.assertEqual(remote.press("play", "wall"), "Confirmed: the film is playing again.")
        self.assertEqual(self.walled, ["pause", "resume"])

    def test_a_film_in_the_walls_own_page_follows_the_walls_record_and_shows_before_its_page_has_sound(self):
        self.film = {"kind": "youtube", "title": "", "paused": True}
        self.players = [player(TV, "playing", "A video")]
        self.assertEqual(remote.playing()[0]["state"], "paused")
        self.players = []
        self.assertEqual([(i["id"], i["title"], i["state"]) for i in remote.playing()], [("wall", "A film", "paused")])

    def test_a_press_goes_to_the_named_player_and_asks_for_play_or_pause_never_a_toggle(self):
        self.players = [player(CHROME, title="A show"), player(SPOTIFY, title="A song")]
        self.assertEqual(remote.press("pause", SPOTIFY), "A song is paused.")
        self.assertEqual(self.asked, [(SPOTIFY, "pause", None)])
        self.assertEqual(remote.press("pause"), "A show is paused.")      # the film before the song
        self.assertEqual(remote.press("pause"), "NOT DONE: nothing is playing.")
        self.assertEqual(remote.press("play", "Gone"), "NOT DONE: that player is gone.")
        self.assertEqual(len(self.asked), 2)

    def test_a_player_that_does_not_do_it_is_said_so(self):
        self.players = [player(CHROME, title="A show")]
        with mock.patch.object(remote, "_ask", return_value="playing"):
            self.assertEqual(remote.press("pause", CHROME), "NOT DONE: asked A show to pause, and it is playing.")

    def test_skip_stays_inside_the_recording_and_a_live_channel_has_none(self):
        self.players = [player(CHROME, title="A show", length=600.0, position=595.0), player(TV, title="NFL Network")]
        self.assertEqual(remote.press("skip", CHROME, 30), "A show is at 9:59 of 10:00.")
        self.assertEqual(remote.press("skip", CHROME, -700), "A show is at 0:00 of 10:00.")
        self.assertEqual([a[1:] for a in self.asked], [("seek", 599.0), ("seek", 0.0)])
        self.assertTrue(remote.press("skip", TV, -10).startswith("NOT DONE: NFL Network has no length"))
        self.assertTrue(remote.press("next", CHROME).startswith("NOT DONE: A show has no next"))
        self.assertTrue(remote.press("skip", CHROME, "far").startswith("NOT DONE: skip takes"))

    def test_volume_and_mute(self):
        self.assertEqual(remote.press("volume", value="up"), "Speakers (Bose) is at 60%.")
        self.assertEqual(remote.press("volume", value=5), "Speakers (Bose) is at 5%.")
        self.assertEqual(remote.press("volume", value="down"), "Speakers (Bose) is at 0%.")
        self.assertTrue(remote.press("volume", value="loud").startswith("NOT DONE"))
        self.assertEqual(remote.press("mute"), "Speakers (Bose) is muted.")
        self.assertEqual(remote.press("mute"), "Speakers (Bose) is no longer muted.")
        self.assertTrue(remote.press("explode").startswith("NOT DONE"))

    def test_what_cannot_be_read_leaves_the_rest_working(self):
        with mock.patch.object(remote, "_look", side_effect=OSError("no media controls")), mock.patch("builtins.print"):
            self.assertEqual(remote.state(), {"playing": [], "sound": self.speaker})

    def test_names(self):
        self.assertEqual([remote._app(n) for n in (SPOTIFY, TV, "Chrome", "vlc.exe", "Contoso.Player_8wek!App", "")],
                         ["Spotify", "The wall", "Chrome", "VLC", "App", "A player"])
        self.assertEqual((remote._clock(59), remote._clock(3725)), ("0:59", "1:02:05"))


class RemoteOverThePhoneTest(unittest.TestCase):
    def setUp(self):
        self.bridge = phone_bridge.Bridge()
        self.bridge.token = "secret-token"
        self.server = phone_bridge.ThreadingHTTPServer(("127.0.0.1", 0), phone_bridge.make_handler(self.bridge))
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        for target, name, value in ((phone_bridge, "owner_login", ""), (remote, "state", {"playing": [], "sound": None})):
            patcher = mock.patch.object(target, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def request(self, method, body=None, token="secret-token"):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        try:
            connection.request(method, "/remote", None if body is None else json.dumps(body),
                               {"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def test_the_key_is_needed_to_look_and_to_press(self):
        with mock.patch.object(remote, "press") as press, mock.patch("builtins.print"):
            self.assertEqual(self.request("GET", token="nope")[0], 401)
            self.assertEqual(self.request("POST", {"action": "pause"}, token="nope")[0], 401)
            press.assert_not_called()
        self.assertEqual(self.request("GET"), (200, {"playing": [], "sound": None}))

    def test_a_press_answers_with_what_happened_and_the_new_state(self):
        with mock.patch.object(remote, "press", return_value="A show is paused.") as press:
            self.assertEqual(self.request("POST", {"action": "pause", "id": "Chrome"}),
                             (200, {"said": "A show is paused.", "ok": True, "playing": [], "sound": None}))
            press.assert_called_once_with("pause", "Chrome", None)
            self.request("POST", {"action": "skip", "id": "Chrome", "value": -10})
            press.assert_called_with("skip", "Chrome", -10)
        with mock.patch.object(remote, "press", side_effect=OSError("Windows said no")), mock.patch("builtins.print"):
            status, body = self.request("POST", {"action": "pause"})
            self.assertEqual((status, body["ok"]), (200, False))
        with mock.patch("builtins.print"):
            self.assertEqual(self.request("POST", ["pause"])[0], 400)

    def test_projector_presses_go_to_the_projector(self):
        import projector
        with mock.patch.object(projector, "control", side_effect=lambda *a: f"Confirmed: {a}") as control, \
                mock.patch.object(remote, "press") as press:
            self.assertTrue(self.request("POST", {"action": "projector", "value": "off"})[1]["ok"])
            self.request("POST", {"action": "projector", "value": "play"})
            self.assertEqual([c.args for c in control.call_args_list], [("off",), ("key", "play")])
            self.assertFalse(self.request("POST", {"action": "projector", "value": "standby"})[1]["ok"])
            self.assertEqual(control.call_count, 2)
            press.assert_not_called()


if __name__ == "__main__":
    unittest.main()
