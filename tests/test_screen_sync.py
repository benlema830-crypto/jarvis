import unittest
from unittest import mock

import screen_sync as sync
import truth_guard

HOSTS = {"ASUS (left)": "10.0.0.2", "OLED (right)": "10.0.0.3"}


class ScreenSyncTest(unittest.TestCase):
    def setUp(self):
        self.running = True
        self.live = {h: True for h in HOSTS.values()}
        self.on = {h: True for h in HOSTS.values()}
        self.rpc_calls, self.posts = [], []
        for name, value in (("controllers", lambda: dict(HOSTS)), ("_rpc", self.fake_rpc),
                            ("_controller", self.fake_controller), ("_start", self.fake_start)):
            p = mock.patch.object(sync, name, side_effect=value)
            p.start()
            self.addCleanup(p.stop)
        for name, value in (("CONFIRM_SECONDS", 0.2), ("POLL", 0.01)):
            p = mock.patch.object(sync, name, value)
            p.start()
            self.addCleanup(p.stop)
        session = mock.MagicMock()
        session.__enter__.return_value.post.side_effect = lambda url, **kw: self.posts.append((url, kw["json"]))
        p = mock.patch.object(sync, "_session", return_value=session)
        p.start()
        self.addCleanup(p.stop)

    def fake_rpc(self, body):
        self.rpc_calls.append(body)
        if not self.running:
            return None
        if body["command"] == "componentstate":
            state = body["componentstate"]["state"]
            for h in self.live:
                self.live[h] = state if h not in getattr(self, "stuck", ()) else self.live[h]
        return {"success": True, "info": {"instance": getattr(self, "instances", [])}}

    def fake_controller(self, host):
        return self.live[host], self.on[host]

    def fake_start(self):
        self.running = True
        self.started = True

    def test_off_is_confirmed_from_the_controllers(self):
        out = sync.control("off")
        self.assertTrue(out.startswith("Confirmed:"), out)
        self.assertEqual(truth_guard.classify("screen_sync", True, out), truth_guard.CONFIRMED)

    def test_off_when_hyperhdr_is_not_running_changes_nothing(self):
        self.running = False
        out = sync.control("off")
        self.assertIn("already off", out)
        self.assertEqual(self.rpc_calls, [{"command": "serverinfo"}])

    def test_on_starts_hyperhdr_when_it_is_not_running(self):
        self.running = False
        self.live = {h: False for h in HOSTS.values()}
        out = sync.control("on")
        self.assertTrue(getattr(self, "started", False))
        self.assertIn("Confirmed: ASUS (left), OLED (right) now follow the screen.", out)

    def test_on_switches_on_a_strip_that_is_off(self):
        self.live = {h: False for h in HOSTS.values()}
        self.on["10.0.0.3"] = False
        out = sync.control("on")
        self.assertEqual(self.posts, [("http://10.0.0.3/json/state", {"on": True})])
        self.assertIn("switched on OLED (right)", out)

    def test_a_controller_that_never_follows_is_not_confirmed(self):
        self.live = {h: False for h in HOSTS.values()}
        self.stuck = {"10.0.0.2"}
        out = sync.control("on")
        self.assertIn("NOT CONFIRMED", out)
        self.assertIn("ASUS (left) did not start", out)
        self.assertEqual(truth_guard.classify("screen_sync", True, out), truth_guard.UNKNOWN)

    def test_outputs_left_off_after_a_sleep_are_switched_back_on(self):
        self.live = {h: False for h in HOSTS.values()}
        self.stuck = set(HOSTS.values())            # "ALL on" alone changes nothing
        self.instances = [{"instance": 0}, {"instance": 1}]
        hosts = list(HOSTS.values())

        def post(url, **kw):
            body = kw["json"]
            self.posts.append(body)
            if body["command"] == "instance":
                self.current = body["instance"]
            elif body["componentstate"]["component"] == "LEDDEVICE":
                self.live[hosts[self.current]] = True
        sync._session.return_value.__enter__.return_value.post.side_effect = post
        out = sync.control("on")
        self.assertIn("Confirmed: ASUS (left), OLED (right) now follow the screen.", out)
        self.assertNotIn("NOT CONFIRMED", out)
        self.assertEqual([b["instance"] for b in self.posts if b["command"] == "instance"], [0, 1])
        self.assertEqual({b["componentstate"]["component"] for b in self.posts if b["command"] == "componentstate"},
                         {"LEDDEVICE", "SYSTEMGRABBER"})

    def test_status_is_a_look_up_not_an_action(self):
        out = sync.control("status")
        self.assertTrue(out.startswith("Status:"), out)
        self.assertIsNone(truth_guard.classify("screen_sync", True, out))

    def test_unknown_action_is_refused(self):
        with self.assertRaises(sync.SyncError):
            sync.control("blink")


class WhereTheStripsLook(unittest.TestCase):
    """The two-monitor layout as HyperHDR held it: the OLED's strip over x 0 to 0.3846 and y 0 to 0.625, the ASUS's
    over the rest."""
    BASE = {0: [{"hmin": 0.3846, "hmax": 0.4338, "vmin": 0.9375, "vmax": 1.0, "group": 0},      # ASUS, bottom left
                {"hmin": 0.9508, "hmax": 1.0, "vmin": 0.0, "vmax": 0.06, "group": 0}],           # ASUS, top right
            1: [{"hmin": 0.0, "hmax": 0.0308, "vmin": 0.5859, "vmax": 0.625, "group": 0},        # OLED, bottom left
                {"hmin": 0.3538, "hmax": 0.3846, "vmin": 0.0, "vmax": 0.04, "group": 0}]}        # OLED, top right

    def test_without_the_projector_nothing_moves(self):
        self.assertEqual(sync.layouts(self.BASE, False), self.BASE)

    def test_with_the_projector_each_strip_stays_on_its_own_monitor(self):
        made = sync.layouts(self.BASE, True)
        oled, asus, projector = (sync._rects(True)[name] for name in ("oled", "asus", "projector"))
        self.assertEqual([round(v, 4) for v in oled + asus[:1]], [0.0, 0.0, 0.2439, 0.625, 0.2439])
        self.assertAlmostEqual(projector[0], 0.6341, places=4)
        for led in made[0]:
            self.assertTrue(asus[0] - 1e-4 <= led["hmin"] < led["hmax"] <= asus[2] + 1e-4, led)
        for led in made[1]:
            self.assertTrue(led["hmax"] <= oled[2] + 1e-4 and led["vmax"] <= 0.625 + 1e-4, led)
        self.assertEqual(made[0][1]["group"], 0)

    def test_for_a_film_the_left_monitor_takes_the_pictures_left_half(self):
        made = sync.layouts(self.BASE, True, "picture")
        left, top, right, bottom = sync._rects(True)["projector"]
        middle = (left + right) / 2
        for led in made[0] + made[1]:
            self.assertTrue(left - 1e-4 <= led["hmin"] < led["hmax"] <= right + 1e-4 and top < led["vmin"] < led["vmax"] <= bottom + 1e-4, led)
        self.assertLess(made[0][0]["hmax"], middle)        # the ASUS's left edge: the far left of the picture
        self.assertGreater(made[1][1]["hmin"], middle)     # the OLED's right edge: the far right
        with self.assertRaises(sync.SyncError):
            sync.layouts(self.BASE, False, "picture")


class HeldForAProtectedFilm(unittest.TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.running, self.did = True, []
        for name, value in (("HELD", Path(folder.name) / "held.json"),
                            ("_rpc", lambda body: {"info": {}} if self.running else None),
                            ("_stop", lambda: self.did.append("stop") or setattr(self, "running", False)),
                            ("_start", lambda: self.did.append("start") or setattr(self, "running", True)),
                            ("_wake_outputs", lambda: self.did.append("wake"))):
            patch = mock.patch.object(sync, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_stopped_for_the_film_and_started_again_after(self):
        self.assertTrue(sync.hold_capture())
        self.assertTrue(sync.hold_capture())            # asked twice: still one hold
        self.assertEqual(self.did, ["stop"])
        self.assertTrue(sync.release_capture())
        self.assertEqual(self.did, ["stop", "start", "wake"])
        self.assertFalse(sync.release_capture())        # nothing left to put back

    def test_screen_sync_that_was_off_stays_off(self):
        self.running = False
        self.assertFalse(sync.hold_capture())
        self.assertFalse(sync.release_capture())
        self.assertEqual(self.did, [])


if __name__ == "__main__":
    unittest.main()
