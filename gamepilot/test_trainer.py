"""Checks for the driving trainer's own logic (no recordings, no graphics card, no downloads).

    gamepilot\\.venv\\Scripts\\python.exe -m unittest gamepilot.test_trainer
"""
from __future__ import annotations

import unittest

import numpy as np
import torch

from . import trainer
from .drivenet import CHANNELS, DEPLOY, GRID, HORIZON, Head, drive, find_picture
from .policy import FORMAT, GOOD_ENOUGH, may_drive
from .trainer import AFTER, BEFORE, BLOCK, COAST, FUTURE, HZ, STEP, Session, driving_indices, fold_masks, score, targets


def clock(n: int) -> np.ndarray:
    return np.arange(n) / HZ


class DrivingFrames(unittest.TestCase):
    def test_only_frames_on_the_gas_or_brake_with_room_either_side(self):
        n = 600
        rt, lt = np.zeros(n), np.zeros(n)
        rt[100:200] = 1.0          # on the gas
        lt[400:450] = 1.0          # on the brake, ten seconds later: he was out of the car in between
        idx = driving_indices(clock(n), lt, rt)
        self.assertTrue(set(idx) <= set(range(100, 200)) | set(range(400, 450)))
        self.assertIn(150, idx)
        self.assertIn(420, idx)
        self.assertEqual(idx.min(), 100 + BEFORE)       # he must already have been driving a moment before
        self.assertNotIn(200 - AFTER, idx)              # and still be driving a moment after
        self.assertLess(idx.max(), n - FUTURE)

    def test_coasting_between_two_presses_is_driving(self):
        n = 600
        rt = np.zeros(n)
        rt[100:200] = 1.0
        rt[199 + COAST:400] = 1.0  # off the gas for just under four seconds, then back on
        idx = driving_indices(clock(n), np.zeros(n), rt)
        self.assertIn(240, idx)
        self.assertEqual(set(range(100 + BEFORE, 400 - AFTER)), set(idx))

    def test_a_longer_time_off_the_gas_is_not(self):
        n = 600
        rt = np.zeros(n)
        rt[100:200] = 1.0
        rt[201 + COAST:400] = 1.0  # just over four seconds
        idx = driving_indices(clock(n), np.zeros(n), rt)
        self.assertFalse(set(idx) & set(range(200, 201 + COAST)))
        self.assertIn(150, idx)
        self.assertIn(350, idx)

    def test_coasting_never_bridges_a_pause(self):
        n = 600
        t = clock(n)
        t[230:] += 30.0            # F10 while off the gas
        rt = np.zeros(n)
        rt[100:200] = 1.0
        rt[250:400] = 1.0
        idx = driving_indices(t, np.zeros(n), rt)
        self.assertFalse(set(idx) & set(range(200, 250)))

    def test_a_pause_in_the_recording_is_not_bridged(self):
        n = 400
        t = clock(n)
        t[200:] += 20.0            # F10 for twenty seconds
        idx = driving_indices(t, np.zeros(n), np.ones(n))
        self.assertFalse(((idx > 200 - FUTURE - 1) & (idx < 200 + BEFORE)).any())
        self.assertIn(200 - FUTURE - 1, idx)
        self.assertIn(200 + BEFORE, idx)

    def test_too_short_to_learn_from(self):
        self.assertEqual(len(driving_indices(clock(10), np.zeros(10), np.ones(10))), 0)


class Targets(unittest.TestCase):
    def test_steering_is_the_average_of_each_fifth_of_a_second(self):
        n = 100
        lx = np.zeros(n)
        lx[10:12] = 1.0            # a tap: two frames of full right inside the first step
        lx[14:18] = -1.0           # then a held left across the second step
        y = targets(lx, np.zeros(n), np.ones(n), np.array([10]))[0]
        self.assertAlmostEqual(y[0], 0.5)
        self.assertAlmostEqual(y[1], -1.0)
        self.assertAlmostEqual(y[2], 0.0)
        self.assertEqual(len(y), HORIZON + 3)
        self.assertEqual(STEP * HORIZON, FUTURE)

    def test_braking_soon_means_its_steering_does_not_count(self):
        n = 100
        lt = np.zeros(n)
        lt[20] = 1.0
        y = targets(np.zeros(n), lt, np.ones(n), np.array([10, 14, 21]))
        self.assertEqual(list(y[:, HORIZON + 1]), [0.0, 1.0, 0.0])   # brake within the next 0.4 s
        self.assertEqual(list(y[:, HORIZON + 2]), [1.0, 0.0, 1.0])   # steering counts
        self.assertTrue((y[:, HORIZON] == 1.0).all())                # gas


class HeldBackParts(unittest.TestCase):
    def sessions(self):
        out = []
        for name, frames in (("a", 7 * BLOCK + 300), ("b", 4 * BLOCK)):
            idx = np.arange(BEFORE, frames - FUTURE)
            out.append(Session(name, frames, (0, 0, 1, 1), idx, np.zeros((len(idx), HORIZON + 3), np.float32), np.zeros(0)))
        return out

    def test_every_frame_is_held_back_at_most_once_and_never_trained_on_then(self):
        sessions = self.sessions()
        n = sum(len(s.idx) for s in sessions)
        times_held = np.zeros(n, int)
        for fold in range(trainer.FOLDS):
            train, held = fold_masks(sessions, fold)
            self.assertFalse((train & held).any())
            self.assertGreater(held.sum(), 0)
            times_held += held
        self.assertLessEqual(times_held.max(), 1)
        self.assertGreater(times_held.mean(), 0.9)   # only the frames straddling two blocks are left out

    def test_no_trained_frame_reaches_into_a_held_back_minute(self):
        sessions = self.sessions()
        s = sessions[0]
        train, held = fold_masks(sessions, 0)
        train, held = train[:len(s.idx)], held[:len(s.idx)]
        held_frames = set()
        for i in s.idx[held]:
            held_frames.update(range(i - BEFORE, i + FUTURE + 1))
        for i in s.idx[train][::37]:
            self.assertFalse(held_frames & set(range(i - BEFORE, i + FUTURE + 1)))

    def test_a_second_recording_does_not_all_land_in_the_same_part(self):
        sessions = self.sessions()
        first = len(sessions[0].idx)
        parts_with_b = sum(bool(fold_masks(sessions, f)[1][first:].any()) for f in range(trainer.FOLDS))
        self.assertGreaterEqual(parts_with_b, 4)


class Scores(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(0)
        n = 4000
        did = np.clip(rng.normal(0, 0.5, n), -1, 1)
        self.target = np.zeros((n, HORIZON + 3), np.float32)
        self.target[:, :DEPLOY] = did[:, None]
        self.target[:, HORIZON + 2] = 1
        self.target[::9, HORIZON + 1] = 1    # he braked on these
        self.target[::9, HORIZON + 2] = 0    # so their steering does not count
        self.did = did

    def pred(self, steer, brake=None):
        p = np.zeros((len(self.did), 3), np.float32)
        p[:, 0] = steer
        p[:, 2] = self.target[:, HORIZON + 1] if brake is None else brake
        return p

    def test_doing_exactly_what_the_owner_did(self):
        s = score(self.pred(self.did), self.target, 0.0)
        self.assertAlmostEqual(s["direction_right"], 1.0)
        self.assertAlmostEqual(s["steer_explained"], 1.0, places=5)
        self.assertAlmostEqual(s["brake_ranked_right"], 1.0)
        self.assertEqual(s["frames"], int(self.target[:, HORIZON + 2].sum()))

    def test_always_doing_the_average_explains_nothing(self):
        average = float(self.did[self.target[:, HORIZON + 2] > 0.5].mean())
        s = score(self.pred(np.full(len(self.did), average)), self.target, average)
        self.assertAlmostEqual(s["steer_explained"], 0.0, places=5)
        self.assertAlmostEqual(s["steer_error"], s["average_steer_error"], places=5)

    def test_steering_the_wrong_way(self):
        s = score(self.pred(-self.did, brake=1 - self.target[:, HORIZON + 1]), self.target, 0.0)
        self.assertAlmostEqual(s["direction_right"], 0.0)
        self.assertLess(s["steer_explained"], 0.0)
        self.assertAlmostEqual(s["brake_ranked_right"], 0.0)

    def test_never_steering_does_not_pass_as_good(self):
        # The first trainer's measure (plain error) rated this close to the best; this one must not.
        s = score(self.pred(np.zeros(len(self.did))), self.target, 0.0)
        self.assertLess(s["steer_explained"], 0.01)
        self.assertEqual(s["direction_right"], 0.0)


class Gate(unittest.TestCase):
    def test_only_a_model_of_this_kind_that_passed(self):
        self.assertTrue(may_drive({"format": FORMAT, "scores": {"steer_explained": GOOD_ENOUGH}}))
        self.assertFalse(may_drive({"format": FORMAT, "scores": {"steer_explained": GOOD_ENOUGH - 0.01}}))
        self.assertFalse(may_drive({"format": FORMAT, "scores": {}}))
        # what the first trainer wrote on 2026-11-30
        self.assertFalse(may_drive({"trained": "2026-11-30 18:32", "test_steer_error": 0.3644, "average_steer_error": 0.3694}))


class Picture(unittest.TestCase):
    def frames(self, moving: bool) -> np.ndarray:
        rng = np.random.default_rng(1)
        g = np.zeros((40, 216, 384), np.uint8)
        g[:, :12] = 240                                   # the browser's toolbar: bright, never changes
        if moving:
            g[:, 12:215, 17:367] = rng.integers(0, 255, (40, 203, 350))
        else:
            g[:, 12:215, 17:367] = 90
        return g

    def test_finds_the_part_of_the_window_that_changes(self):
        self.assertEqual(find_picture(self.frames(True)), (17, 12, 367, 215))

    def test_says_nothing_when_nothing_moves(self):
        self.assertIsNone(find_picture(self.frames(False)))
        self.assertIsNone(find_picture(self.frames(True)[:3]))


class HeadOutput(unittest.TestCase):
    def test_shapes_and_ranges(self):
        torch.manual_seed(0)
        head = Head().eval()
        out = head(torch.randn(4, CHANNELS, *GRID).half())
        self.assertEqual(tuple(out.shape), (4, HORIZON + 2))
        d = drive(out * 50)                                # pushed hard: still inside what a controller takes
        self.assertEqual(tuple(d.shape), (4, 3))
        self.assertTrue(((d[:, 0] >= -1) & (d[:, 0] <= 1)).all())
        self.assertTrue(((d[:, 1:] >= 0) & (d[:, 1:] <= 1)).all())


if __name__ == "__main__":
    unittest.main()
