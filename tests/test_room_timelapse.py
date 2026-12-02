"""The room timelapse (2026-12-01): pictures until told to stop, then one video in Videos and on Telegram."""
import pathlib
import tempfile
import time
import unittest
from unittest import mock

import home_assistant
import room_camera
import room_timelapse


class TimelapseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        folder = pathlib.Path(self.tmp.name)
        self.built, self.sent = [], []
        for name, value in (("FOLDER", folder / "frames"), ("RUNNING", folder / "frames" / "running.json"),
                            ("VIDEOS", folder / "Videos"), ("EVERY", 0.01)):
            patcher = mock.patch.object(room_timelapse, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        for target, name, value in ((room_camera, "jpeg", lambda view="room", side=1280: b"jpeg"),
                                    (room_camera, "_send", lambda path, caption: self.sent.append(path) or "Sent."),
                                    (room_timelapse, "build", lambda frames, path, fps: self.built.append((len(frames), fps)))):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(room_timelapse._stop.set)

    def frames(self, at_least):
        deadline = time.time() + 5
        while len(room_timelapse._frames()) < at_least and time.time() < deadline:
            time.sleep(0.01)

    def test_start_takes_pictures_and_stop_makes_the_video_and_sends_it(self):
        self.assertIn("Started", room_timelapse.start("Desk"))
        self.assertIn("'desk' aim", room_timelapse.status())
        self.assertIn("Stop it before", room_timelapse.start())       # one at a time
        self.frames(12)
        said = room_timelapse.stop()
        self.assertIn("Stopped after", said)
        self.assertIn("Room timelapse", said)
        count, fps = self.built[0]
        self.assertGreaterEqual(count, 12)
        self.assertEqual(fps, max(2, count // 5))                      # a short one is slowed down
        self.assertLess(fps, room_timelapse.FPS)
        self.assertEqual((len(self.sent), room_timelapse._frames()), (1, []))
        self.assertEqual(room_timelapse.status(), "No timelapse is running.")
        self.assertEqual(room_timelapse.stop(), "No timelapse is running.")

    def test_too_few_pictures_is_said_and_no_video_is_made(self):
        with mock.patch.object(room_timelapse, "EVERY", 30):
            room_timelapse.start()
            self.assertIn("too few", room_timelapse.stop())
        self.assertEqual(self.built, [])

    def test_a_camera_that_cant_see_and_an_unknown_aim_dont_start_one(self):
        with mock.patch.object(room_camera, "jpeg", side_effect=home_assistant.HomeError("privacy mode")):
            self.assertEqual(room_timelapse.start(), "NOT STARTED: privacy mode")
        self.assertIn("isn't one", room_timelapse.start("garage"))
        self.assertEqual(room_timelapse.status(), "No timelapse is running.")

    def test_it_carries_on_after_a_restart_and_keeps_the_pictures_when_the_video_fails(self):
        self.assertFalse(room_timelapse.resume())
        room_timelapse.start()
        room_timelapse._stop.set()
        room_timelapse._thread.join(2)                                 # Jarvis "restarts"
        before = len(room_timelapse._frames())
        self.assertTrue(room_timelapse.resume())
        self.frames(before + 10)
        with mock.patch.object(room_timelapse, "build", side_effect=RuntimeError("ffmpeg couldn't make the video")):
            said = room_timelapse.stop()
        self.assertIn("NOT DONE", said)
        self.assertGreaterEqual(len(room_timelapse._frames()), before + 10)


if __name__ == "__main__":
    unittest.main()
