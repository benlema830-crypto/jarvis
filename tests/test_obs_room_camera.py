"""The room camera as an OBS source (2026-12-01): its live feed, turned upright, in a scene of its own."""
import unittest

from scripts import obs_room_camera as obs

URL = "rtsp://viewer:secret@192.168.0.18:554/h264Preview_01_main"
THEIRS = {"name": "Untitled", "resolution": {"x": 2560, "y": 1440}, "current_scene": "Scene",
          "scene_order": [{"name": "Scene"}],
          "sources": [{"id": "monitor_capture", "name": "Display Capture", "uuid": "display", "settings": {}},
                      {"id": "scene", "name": "Scene", "uuid": "scene", "canvas_uuid": "canvas",
                       "settings": {"id_counter": 1, "items": [{"name": "Display Capture", "source_uuid": "display"}]}}]}


class PlanTest(unittest.TestCase):
    def test_the_camera_gets_a_muted_source_and_a_scene_of_its_own(self):
        planned, changes = obs.plan(THEIRS, URL)
        self.assertEqual(len(changes), 2)
        self.assertEqual(planned["sources"][:2], THEIRS["sources"])          # the owner's scene is as it was
        self.assertEqual(planned["current_scene"], "Scene")
        source, scene = planned["sources"][2:]
        self.assertEqual((source["id"], source["name"], source["muted"]), ("ffmpeg_source", "Room camera feed", True))
        self.assertEqual((source["settings"]["input"], source["settings"]["is_local_file"]), (URL, False))
        self.assertEqual(source["settings"]["ffmpeg_options"], "rtsp_transport=tcp")
        self.assertEqual((scene["id"], scene["name"], scene["canvas_uuid"]), ("scene", "Room camera", "canvas"))
        self.assertNotEqual(source["name"], scene["name"])                  # one list of names in OBS: a clash loads no scene
        self.assertEqual(scene["settings"]["items"][0]["source_uuid"], source["uuid"])
        self.assertEqual(planned["scene_order"], [{"name": "Scene"}, {"name": "Room camera"}])

    def test_the_feed_fills_the_canvas_in_the_middle_unturned(self):
        item = obs.item("camera", (2560, 1440))
        self.assertEqual((item["rot"], item["align"]), (0.0, 5))
        self.assertAlmostEqual(item["scale"]["x"], 2560 / 2880)            # as wide as the canvas
        self.assertEqual(item["pos"], {"x": 0.0, "y": 1.78})                # 1436.4 high: a sliver above and below
        self.assertEqual(item["pos_rel"]["x"], -2560 / 1440)

    def test_a_feed_still_turned_from_when_the_camera_lay_on_its_side_is_put_right(self):
        planned, _ = obs.plan(THEIRS, URL)
        old = planned["sources"][3]["settings"]["items"][0]
        old.update(rot=90.0, pos={"x": 1684.0, "y": 0.0})
        fixed, changes = obs.plan(planned, URL)
        self.assertEqual(changes, ["the feed in the 'Room camera' scene, no longer turned (the camera stands upright)"])
        self.assertEqual(fixed["sources"][3]["settings"]["items"][0]["rot"], 0.0)
        self.assertEqual(obs.plan(fixed, URL)[1], [])

    def test_doing_it_twice_changes_nothing_and_a_new_address_changes_only_that(self):
        planned, _ = obs.plan(THEIRS, URL)
        again, changes = obs.plan(planned, URL)
        self.assertEqual((again, changes), (planned, []))
        moved, changes = obs.plan(planned, URL.replace("secret", "other"))
        self.assertEqual(changes, ["the 'Room camera feed' source's feed address"])
        self.assertEqual(len(moved["sources"]), 4)
        self.assertEqual(moved["sources"][2]["uuid"], planned["sources"][2]["uuid"])


if __name__ == "__main__":
    unittest.main()
