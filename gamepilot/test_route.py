"""Checks for the route in metres: the ground view, the plan (steering and speed limit), the speed reading, the pedals.

    gamepilot\\.venv\\Scripts\\python.exe -m unittest gamepilot.test_route
"""
from __future__ import annotations

import math
import unittest

import cv2
import numpy as np

from . import route as R
from .test_minimap import ARROW, ROUTE


def on_map(right_m: np.ndarray, ahead_m: np.ndarray, width: int, height: int) -> np.ndarray:
    """Ground positions (metres right of and ahead of the car) as pixels of a minimap: the reverse of route.ground."""
    below = R.HORIZON_UP ** 2 / (np.asarray(ahead_m, float) * R.AHEAD_PER_M + R.HORIZON_UP)
    up = R.HORIZON_UP - below
    right = np.asarray(right_m, float) * R.ACROSS_PER_M * below / R.HORIZON_UP
    return np.stack([ARROW[0] * width + right * width, ARROW[1] * height - up * width], 1)


def drawn(points_m: list[tuple[float, float]], width: int = 402) -> np.ndarray:
    """A full-size daytime minimap with the cyan line through `points_m` (metres right of, ahead of the car), the
    car's disc and its arrow pointing up."""
    h = round(width * 226 / 402)
    img = np.full((h, width, 3), (190, 205, 200), np.uint8)
    if points_m:
        fine = []
        for (x0, z0), (x1, z1) in zip(points_m[:-1], points_m[1:]):       # straight on the ground is not straight on the map
            for k in np.linspace(0, 1, 30, endpoint=False):
                fine.append((x0 + k * (x1 - x0), z0 + k * (z1 - z0)))
        fine.append(points_m[-1])
        px = on_map(*np.array(fine).T, width, h)
        cv2.polylines(img, [np.round(px * 16).astype(np.int32)], False, ROUTE, round(0.045 * width), cv2.LINE_AA, shift=4)
    ax, ay = ARROW[0] * width, ARROW[1] * h
    cv2.circle(img, (round(ax), round(ay)), round(0.0275 * width), (20, 20, 20), -1, cv2.LINE_AA)
    cv2.circle(img, (round(ax), round(ay)), round(0.0235 * width), (95, 95, 95), -1, cv2.LINE_AA)
    long, wide = 0.0311 * width, 0.0308 * width
    tri = np.array([[ax, ay - long * 2 / 3], [ax + wide / 2, ay + long / 3], [ax - wide / 2, ay + long / 3]])
    cv2.fillPoly(img, [np.round(tri * 16).astype(np.int32)], (250, 250, 250), cv2.LINE_AA, shift=4)
    return cv2.GaussianBlur(img, (0, 0), 0.6)


class GroundView(unittest.TestCase):
    def test_the_car_is_at_nought_and_further_up_the_map_is_much_further_away(self):
        x, z = R.ground(np.array([0.0]), np.array([0.0]))
        self.assertAlmostEqual(float(x[0]), 0.0)
        self.assertAlmostEqual(float(z[0]), 0.0)
        _, z = R.ground(np.zeros(3), np.array([40, 80, 160]) / 402)
        self.assertAlmostEqual(float(z[1]), 29.0, delta=1.0)        # 80 pixels up a 402-pixel map: measured 29 m
        self.assertGreater(z[2] - z[1], 4 * (z[1] - z[0]))          # the second 80 pixels cover far more road than the first

    def test_sideways_is_the_same_left_and_right_and_wider_further_off(self):
        x, _ = R.ground(np.array([-0.05, 0.05, 0.05]), np.array([0.0, 0.0, 0.3]))
        self.assertAlmostEqual(float(x[0]), -float(x[1]))
        self.assertGreater(x[2], 2 * x[1])

    def test_there_and_back(self):
        want = np.array([[0.0, 10.0], [3.0, 25.0], [-6.0, 60.0]])
        px = on_map(want[:, 0], want[:, 1], 402, 226)
        x, z = R.ground((px[:, 0] - ARROW[0] * 402) / 402, (ARROW[1] * 226 - px[:, 1]) / 402)
        np.testing.assert_allclose(np.stack([x, z], 1), want, atol=1e-6)


class ThePlan(unittest.TestCase):
    def test_no_line_no_plan(self):
        self.assertFalse(R.plan(drawn([]), ARROW).seen)

    def test_a_straight_road_needs_no_steering_and_no_slowing(self):
        p = R.plan(drawn([(0, 6), (0, 160)]), ARROW, speed=15.0)
        self.assertTrue(p.seen and p.arrow)
        self.assertLess(abs(p.steer), 0.08)
        self.assertGreater(p.limit, 25.0)
        self.assertGreater(p.length, 90.0)
        self.assertFalse(p.ends)

    def test_a_junction_turn_slows_it_more_the_nearer_it_is(self):
        far = R.plan(drawn([(0, 6), (0, 70), (60, 70)]), ARROW, speed=15.0)
        near = R.plan(drawn([(0, 6), (0, 25), (60, 25)]), ARROW, speed=8.0)
        at_it = R.plan(drawn([(0, 3), (1.5, 6), (7, 9), (60, 9)]), ARROW, speed=4.0)   # in the corner: the line already leads off to the right
        self.assertLess(abs(far.steer), 0.15)                       # still straight on
        self.assertGreater(far.limit, near.limit)
        self.assertGreater(near.limit, at_it.limit)
        self.assertLess(at_it.limit, 7.0)                           # a street corner: walking-to-bicycle pace
        self.assertGreater(at_it.steer, 0.5)                        # and now it turns in, to the right

    def test_left_is_the_mirror_of_right(self):
        right = R.plan(drawn([(0, 3), (0, 5), (40, 20)]), ARROW, speed=8.0)
        left = R.plan(drawn([(0, 3), (0, 5), (-40, 20)]), ARROW, speed=8.0)
        self.assertGreater(right.steer, 0.2)
        self.assertAlmostEqual(right.steer, -left.steer, delta=0.12)
        self.assertAlmostEqual(right.limit, left.limit, delta=1.5)

    def test_it_aims_further_ahead_the_faster_it_goes(self):
        road = drawn([(0, 6), (0, 160)])
        self.assertLess(R.plan(road, ARROW, speed=5.0).aim, R.plan(road, ARROW, speed=25.0).aim)
        self.assertAlmostEqual(R.plan(road, ARROW, speed=20.0).aim, 20.0 * R.LOOK_TIME, delta=0.5)

    def test_a_line_beside_the_car_pulls_it_back_but_a_line_within_the_lane_does_not_slow_it(self):
        beside = R.plan(drawn([(3.0, 6), (3.0, 160)]), ARROW, speed=10.0)
        self.assertGreater(beside.steer, 0.15)
        self.assertAlmostEqual(beside.side, 3.0, delta=0.8)
        in_lane = R.plan(drawn([(0.5, 6), (0.5, 160)]), ARROW, speed=15.0)
        self.assertGreater(in_lane.limit, 25.0)

    def test_the_end_of_the_route_brings_it_to_a_stop(self):
        long_way = R.plan(drawn([(0, 6), (0, 80)]), ARROW, speed=12.0)
        nearly = R.plan(drawn([(0, 6), (0, 18)]), ARROW, speed=6.0)
        self.assertTrue(long_way.ends and nearly.ends)
        self.assertGreater(long_way.limit, 15.0)
        self.assertLess(nearly.limit, 12.0)
        at_the_end = R.plan(drawn([(0, 3), (0, 8)]), ARROW, speed=3.0)
        self.assertTrue(not at_the_end.seen or at_the_end.limit < 6.0)


class Speedo(unittest.TestCase):
    def world(self, gone: float, width: int = 402) -> np.ndarray:
        """A minimap of a town of small blocks, after the car has driven `gone` metres."""
        h = round(width * 226 / 402)
        img = np.full((h, width, 3), 120, np.uint8)
        rng = np.random.default_rng(3)
        xs, zs = rng.uniform(-45, 45, 900), rng.uniform(-10, 400, 900)
        shade = rng.integers(40, 230, 900)
        keep = (zs - gone > -6) & (zs - gone < 150)
        px = on_map(xs[keep], zs[keep] - gone, width, h)
        size = np.maximum(1.5, 5.0 * (R.HORIZON_UP ** 2 / ((zs[keep] - gone) * R.AHEAD_PER_M + R.HORIZON_UP)) / R.HORIZON_UP)
        for (x, y), s, c in zip(px, size, shade[keep]):
            if 0 <= x < width and 0 <= y < h:
                cv2.rectangle(img, (int(x - s), int(y - s * 0.6)), (int(x + s), int(y + s * 0.6)), int(c), -1)
        return cv2.GaussianBlur(img, (0, 0), 0.7)

    def drive(self, speed: float) -> float | None:
        meter, got = R.Speed(), None
        for k in range(14):
            got = meter.take(self.world(speed * k * 0.1), ARROW, 0.0, k * 0.1)
        return got

    def test_reads_the_speed_the_map_slides_at(self):
        for speed in (6.0, 14.0, 24.0):
            got = self.drive(speed)
            self.assertIsNotNone(got, speed)
            self.assertAlmostEqual(got, speed, delta=0.2 * speed, msg=speed)

    def test_standing_still_reads_nought(self):
        self.assertAlmostEqual(self.drive(0.0), 0.0, delta=0.3)

    def test_says_nothing_on_a_small_or_empty_map(self):
        meter = R.Speed()
        blank = np.full((226, 402, 3), 120, np.uint8)
        self.assertIsNone(meter.take(blank, ARROW, 0.0, 0.0))
        self.assertIsNone(meter.take(blank, ARROW, 0.0, 0.1))
        small = R.Speed()
        self.assertIsNone(small.take(self.world(0.0, 110), ARROW, 0.0, 0.0))
        self.assertIsNone(small.take(self.world(1.0, 110), ARROW, 0.0, 0.1))


class Pedals(unittest.TestCase):
    def test_gas_below_the_target_brake_well_above_it_neither_just_above(self):
        self.assertEqual(R.pedals(12.0, 12.5)[1], 0.0)
        self.assertGreater(R.pedals(4.0, 12.0)[0], R.pedals(11.0, 12.0)[0])
        self.assertEqual(R.pedals(12.5, 12.0), (0.0, 0.0))
        gas, brake = R.pedals(20.0, 8.0)
        self.assertEqual(gas, 0.0)
        self.assertGreater(brake, 0.8)
        self.assertLessEqual(R.pedals(0.0, 30.0, most_gas=0.5)[0], 0.5)

    def test_a_target_of_nought_stops_it(self):
        self.assertGreater(R.pedals(6.0, 0.0)[1], 0.5)
        self.assertEqual(R.pedals(6.0, 0.0)[0], 0.0)


class Driving(unittest.TestCase):
    def picture(self, minimap: np.ndarray) -> np.ndarray:
        from .test_minimap import picture_with

        return picture_with(minimap, (1440, 2560))

    def test_follows_a_bend_in_a_whole_game_picture_and_eases_the_wheel(self):
        d = R.Driver()
        straight, bend = self.picture(drawn([(0, 6), (0, 160)])), self.picture(drawn([(0, 3), (0, 5), (40, 20)]))
        self.assertLess(abs(d.act(straight, 0.0).steer), 0.1)
        first = d.act(bend, 0.033).steer
        later = [d.act(bend, 0.033 * k).steer for k in range(2, 20)][-1]
        self.assertGreater(later, 0.3)
        self.assertLess(first, 0.6 * later)
        self.assertIsNotNone(d.map)

    def test_a_moment_without_the_line_is_bridged_and_a_longer_one_is_not(self):
        d = R.Driver()
        route, bare = self.picture(drawn([(0, 6), (0, 160)])), self.picture(drawn([]))
        d.act(route, 0.0)
        self.assertTrue(d.act(bare, 0.2).seen)
        self.assertFalse(d.act(bare, 0.2 + R.HOLD + 0.1).seen)


def simulate(path: np.ndarray, start: tuple[float, float, float], delay: float = 0.35, lag: float = 0.3, lock: float = 7.0,
             seconds: float = 40.0, cruise: float = 12.0) -> dict:
    """A car follows `path` (metres east, north) with the pilot's own steering, speed limit and pedals, seeing the
    path as the pilot does: from 8 m ahead, in its own frame, with its speed known a third of a second late. The
    wheel answers `delay` seconds late and then eases over `lag` seconds, as through the stream and the game.
    Returns how far it strayed (after the first 6 s), how often the wheel changed side, and whether it got there."""
    dt = 1 / 30
    x, y, th, v, wheel, cmd, limit = start[0], start[1], start[2], 0.0, 0.0, 0.0, 99.0
    along = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(path, axis=0).T))])
    wheel_queue, speed_queue = [0.0] * max(1, round(delay / dt)), [0.0] * 10
    near, strayed, flips, last_side, t, full_lock_time = 0, [], 0, 0, 0.0, 0.0
    while t < seconds and near < len(path) - 12:
        d = np.hypot(path[near:near + 80, 0] - x, path[near:near + 80, 1] - y)
        near += int(np.argmin(d))
        if t > 6.0:
            strayed.append(float(d.min()))
        first, last = int(np.searchsorted(along, along[near] + 8.0)), int(np.searchsorted(along, along[near] + 150.0))
        seen = path[first:last:3] - (x, y)
        car = np.stack([seen[:, 0] * math.cos(th) - seen[:, 1] * math.sin(th), seen[:, 0] * math.sin(th) + seen[:, 1] * math.cos(th)], 1)
        speed_queue.append(v)
        read = speed_queue.pop(0)
        want = 0.0
        if len(car) >= 2:
            p = R.decide(car, last >= len(path) - 1, read, cmd)
            want, limit = p.steer, min(p.limit, limit + 6.0 * dt)
        cmd += (1 - math.exp(-dt / R.SMOOTH)) * (want - cmd)
        gas, brake = R.pedals(read, min(cruise, limit), 0.6, cmd)
        wheel_queue.append(cmd)
        wheel += (1 - math.exp(-dt / lag)) * (wheel_queue.pop(0) - wheel)
        curve = float(np.clip(wheel / (lock * (1 + v / 18.0)), -9.0 / max(v * v, 1.0), 9.0 / max(v * v, 1.0)))
        v = max(0.0, v + dt * (7.0 * gas - 9.0 * brake - 0.25 - 0.004 * v * v))
        th += v * curve * dt
        x, y, t = x + v * math.sin(th) * dt, y + v * math.cos(th) * dt, t + dt
        side = 1 if cmd > 0.15 else -1 if cmd < -0.15 else 0
        flips += bool(side and last_side and side != last_side)
        last_side = side or last_side
        full_lock_time += dt * (abs(cmd) > 0.95)
    return {"strayed": max(strayed) if strayed else 0.0, "flips_a_second": flips / max(t, dt), "arrived": near >= len(path) - 14,
            "full_lock": full_lock_time}


def road(*parts: tuple) -> np.ndarray:
    """A road from parts: ("straight", metres) or ("turn", radius, radians; + = right). Points a metre apart."""
    pts, h = [(0.0, 0.0)], 0.0
    for part in parts:
        if part[0] == "straight":
            for _ in range(int(part[1])):
                pts.append((pts[-1][0] + math.sin(h), pts[-1][1] + math.cos(h)))
        else:
            steps = max(2, int(abs(part[2]) * part[1]))
            for _ in range(steps):
                h += part[2] / steps
                pts.append((pts[-1][0] + math.sin(h) * abs(part[2]) * part[1] / steps, pts[-1][1] + math.cos(h) * abs(part[2]) * part[1] / steps))
    return np.array(pts)


class WithTheStreamsDelay(unittest.TestCase):
    """The second live drive (2026-11-30) swung from lock to lock every three seconds: it aimed 6 m ahead and
    corrected for where it had been half a second before. These hold the settings to what a delayed car can follow."""

    def test_it_settles_onto_the_line_from_four_metres_off_without_swinging(self):
        for delay, lag in ((0.25, 0.25), (0.45, 0.35)):
            got = simulate(road(("straight", 300)), (4.0, 0.0, 0.25), delay, lag)
            self.assertTrue(got["arrived"], (delay, got))
            self.assertLess(got["strayed"], 3.0, (delay, got))
            self.assertLess(got["flips_a_second"], 0.2, (delay, got))
            self.assertLess(got["full_lock"], 1.0, (delay, got))

    def test_the_settings_of_the_bad_drive_do_swing(self):
        # so that this test would notice them coming back
        keep = R.LOOK_TIME, R.LOOK_MIN, R.STEER_GAIN, R.AHEAD_OF_ITSELF
        try:
            R.LOOK_TIME, R.LOOK_MIN, R.STEER_GAIN, R.AHEAD_OF_ITSELF = 0.9, 6.0, 1.0, 0.0
            bad = simulate(road(("straight", 300)), (4.0, 0.0, 0.25), 0.45, 0.35)
        finally:
            R.LOOK_TIME, R.LOOK_MIN, R.STEER_GAIN, R.AHEAD_OF_ITSELF = keep
        good = simulate(road(("straight", 300)), (4.0, 0.0, 0.25), 0.45, 0.35)
        self.assertGreater(bad["flips_a_second"], 2 * good["flips_a_second"] + 0.1)

    def test_a_street_corner_a_bend_and_a_ramp(self):
        for name, parts, most in (("corner left", (("straight", 90), ("turn", 9, -math.pi / 2), ("straight", 100)), 3.0),
                                  ("corner right", (("straight", 90), ("turn", 9, math.pi / 2), ("straight", 100)), 3.0),
                                  ("s bend", (("straight", 60), ("turn", 45, 0.9), ("turn", 45, -1.8), ("turn", 45, 0.9), ("straight", 60)), 2.0),
                                  ("ramp", (("straight", 60), ("turn", 38, -math.pi), ("straight", 60)), 2.0)):
            got = simulate(road(*parts), (0.0, 0.0, 0.0), seconds=60.0)
            self.assertTrue(got["arrived"], (name, got))
            self.assertLess(got["strayed"], most, (name, got))
            self.assertLess(got["flips_a_second"], 0.2, (name, got))

    def test_a_car_that_turns_less_or_more_than_assumed_still_gets_round(self):
        for lock in (5.0, 9.0):
            got = simulate(road(("straight", 60), ("turn", 45, 0.9), ("turn", 45, -1.8), ("straight", 60)), (0.0, 0.0, 0.0), lock=lock, seconds=60.0)
            self.assertTrue(got["arrived"], (lock, got))
            self.assertLess(got["strayed"], 3.5, (lock, got))


if __name__ == "__main__":
    unittest.main()
