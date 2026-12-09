"""The bedtime candle on the monitor strips (pc_lights.desk_candle), asked for 2026-12-09.

Home Assistant and screen sync are stand-ins: nothing real is touched."""
import unittest
from unittest import mock

import home_assistant
import pc_lights
import screen_sync


class Candle(unittest.TestCase):
    def setUp(self):
        self.calls, self.sync = [], True
        self.strips = {e: {"state": "on", "attributes": {"effect": "Solid", "rgb_color": [255, 255, 255],
                                                         "brightness": 255}} for e in pc_lights.STRIPS}
        self.takes = True

        def api(method, path, body=None):
            if method == "GET":
                return self.strips[path.rsplit("/", 1)[1]]
            self.calls.append((path.rsplit("/", 2)[-2] + "." + path.rsplit("/", 1)[1], body))
            if path.endswith("light/turn_on") and self.takes:
                for entity in body["entity_id"]:
                    self.strips[entity]["attributes"] = {"effect": "Candle", "rgb_color": [255, 0, 0], "brightness": 13}
            return {}

        def control(action):
            self.calls.append(("sync", action))
            self.sync = action == "on"
            return f"sync {action}"
        for owner, name, value in ((home_assistant, "_api", api), (screen_sync, "running", lambda: self.sync),
                                   (screen_sync, "control", control)):
            patch = mock.patch.object(owner, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_sync_stopped_override_released_then_red_candle_read_back(self):
        said = pc_lights.desk_candle()
        self.assertEqual(self.calls[0], ("sync", "off"))
        selects = [body["entity_id"] for kind, body in self.calls if kind == "select.select_option"]
        self.assertEqual(selects, ["select.monitor_1_oled_live_override", "select.monitor_2_live_override"])
        self.assertTrue(all(body["option"] == "0" for kind, body in self.calls if kind == "select.select_option"))
        lit = [body for kind, body in self.calls if kind == "light.turn_on"]
        self.assertEqual(lit, [{"entity_id": list(pc_lights.STRIPS), "rgb_color": [255, 0, 0], "brightness_pct": 5,
                                "effect": "Candle"}])
        self.assertIn("Confirmed red at 5% on the Candle effect", said)

    def test_strips_that_do_not_read_back_are_not_claimed(self):
        self.takes = False
        said = pc_lights.desk_candle(seconds=0)
        self.assertIn("NOT CONFIRMED", said)
        self.assertNotIn("Confirmed red", said)

    def test_kept_only_when_screen_sync_came_back(self):
        self.sync = False
        self.assertEqual(pc_lights.keep_candle(), "")
        self.assertEqual(self.calls, [])
        self.sync = True
        self.assertIn("Confirmed", pc_lights.keep_candle())


if __name__ == "__main__":
    unittest.main()
