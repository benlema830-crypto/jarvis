"""Checks for the minimap route follower and the picture watch, on drawn minimaps (no game, no recordings).

    gamepilot\\.venv\\Scripts\\python.exe -m unittest gamepilot.test_minimap
"""
from __future__ import annotations

import math
import unittest

import cv2
import numpy as np

from . import minimap as M
from .picture import RECORD_SIZE, USUAL, PictureWatch, quick_picture


def bgr(h: int, s: int, v: int) -> tuple[int, int, int]:
    return tuple(int(c) for c in cv2.cvtColor(np.uint8([[[h, s, v]]]), cv2.COLOR_HSV2BGR)[0, 0])


ROUTE, LAND, ROAD = bgr(86, 160, 210), bgr(86, 200, 45), (95, 90, 90)   # the line, night-time land, a road
ARROW = (0.5, 0.79)   # where the car sits in these drawings, as shares of the minimap


def drawing(points: list[tuple[float, float]], width: int = M.WIDTH, thick: float = 4.5, colour=ROUTE) -> np.ndarray:
    """A night-time minimap `width` pixels wide with a line through `points`. Points are (right, ahead) of the
    car in working pixels, so (0, 0) is the car and (0, 40) is 40 pixels straight ahead."""
    k = width / M.WIDTH
    h = round(64 * k)
    img = np.full((h, width, 3), LAND, np.uint8)
    cv2.rectangle(img, (round(40 * k), 0), (round(70 * k), h), ROAD, -1)
    if points:
        ax, ay = ARROW[0] * width, ARROW[1] * h
        pts = np.array([[ax + x * k, ay - y * k] for x, y in points], np.float32)
        cv2.polylines(img, [np.round(pts * 16).astype(np.int32)], False, colour, max(1, round(thick * k)), cv2.LINE_AA, shift=4)
    return img


class RouteReading(unittest.TestCase):
    def read(self, points, **kw):
        return M.read(drawing(points, **{k: v for k, v in kw.items() if k in ("width", "thick", "colour")}), ARROW,
                      **{k: v for k, v in kw.items() if k in ("keep_right", "gain")})

    def test_no_line_no_route(self):
        self.assertFalse(self.read([]).seen)

    def test_straight_ahead_means_no_steering(self):
        r = self.read([(0, 0), (0, 48)], keep_right=0.0)
        self.assertTrue(r.seen)
        self.assertAlmostEqual(r.angle, 0.0, delta=0.06)
        self.assertAlmostEqual(r.bend, 0.0, delta=0.06)
        self.assertLess(r.off, 3)

    def test_keeps_a_little_to_the_right_of_the_line(self):
        self.assertGreater(self.read([(0, 0), (0, 48)]).steer, 0.03)
        self.assertLess(self.read([(0, 0), (0, 48)]).steer, 0.2)

    def test_a_right_bend_steers_right_and_a_left_bend_left(self):
        right = self.read([(0, 0), (0, 12), (30, 30)], keep_right=0.0)
        left = self.read([(0, 0), (0, 12), (-30, 30)], keep_right=0.0)
        self.assertGreater(right.steer, 0.25)
        self.assertLess(left.steer, -0.25)
        self.assertAlmostEqual(right.angle, -left.angle, delta=0.08)

    def test_a_bend_further_on_shows_in_bend_before_it_shows_in_the_steering(self):
        r = self.read([(0, 0), (0, 32), (40, 44)], keep_right=0.0)
        self.assertLess(abs(r.angle), 0.15)
        self.assertGreater(r.bend, 0.3)
        self.assertLess(M.throttle(r), 1.0)

    def test_the_line_beside_the_car_pulls_it_back(self):
        r = self.read([(10, -3), (10, 48)], keep_right=0.0)   # the route runs 10 pixels to the right of the car
        self.assertGreater(r.steer, 0.3)
        self.assertAlmostEqual(r.off, 10, delta=3)

    def test_a_route_that_doubles_back_does_not_pull_it_across(self):
        # up the right side, a U-turn at the top, back down 14 pixels to the left: the car is on the first stretch
        r = self.read([(0, 0), (0, 44), (-14, 44), (-14, 2)], keep_right=0.0)
        self.assertTrue(r.seen)
        self.assertLess(abs(r.angle), 0.2)

    def test_an_icon_is_not_a_route(self):
        img = drawing([])
        cv2.circle(img, (80, 20), 4, ROUTE, -1)
        self.assertFalse(M.read(img, ARROW).seen)

    def test_water_is_not_a_route(self):
        img = drawing([])
        cv2.rectangle(img, (70, 5), (108, 40), ROUTE, -1)
        self.assertFalse(M.read(img, ARROW).seen)

    def test_the_wrong_cyan_is_not_a_route(self):
        self.assertFalse(self.read([(0, 0), (0, 48)], colour=bgr(81, 140, 160)).seen)    # the "keep left" banner's hue
        self.assertFalse(self.read([(0, 0), (0, 48)], colour=bgr(91, 100, 200)).seen)    # daytime water
        self.assertFalse(self.read([(0, 0), (0, 48)], colour=LAND).seen)

    def test_the_banner_strip_under_the_car_is_ignored(self):
        img = drawing([])
        h = img.shape[0]
        cv2.line(img, (10, h - 4), (100, h - 4), ROUTE, 3)   # cyan lettering in the street-name bar
        self.assertFalse(M.read(img, ARROW).seen)

    def test_the_same_at_recorded_size_and_at_full_size(self):
        pts = [(0, 0), (0, 14), (26, 34)]
        small, big = self.read(pts, width=55, keep_right=0.0), self.read(pts, width=367, keep_right=0.0)
        self.assertTrue(small.seen and big.seen)
        self.assertAlmostEqual(small.angle, big.angle, delta=0.12)
        self.assertAlmostEqual(small.bend, big.bend, delta=0.12)

    def test_gas_eases_off_for_turns(self):
        self.assertEqual(M.throttle(M.Reading(True, 0.0, 0.0, 0.0)), 1.0)
        self.assertEqual(M.throttle(M.Reading(True, 1.0, 1.2, 1.2)), 0.45)
        self.assertLess(M.throttle(M.Reading(True, 0.0, 0.0, 0.9)), 0.7)


def full_size(points, nose: float, night: bool = False, width: int = 402) -> np.ndarray:
    """A full-size minimap: land, a line through `points` (right, ahead of the car in working pixels, map
    directions), and the car's disc with its white triangle pointing `nose` degrees clockwise from up."""
    k = width / M.WIDTH
    h = round(64 * k)
    img = np.full((h, width, 3), LAND if night else (190, 205, 200), np.uint8)
    ax, ay = ARROW[0] * width, ARROW[1] * h
    if points:
        pts = np.array([[ax + x * k, ay - y * k] for x, y in points], np.float32)
        cv2.polylines(img, [np.round(pts * 16).astype(np.int32)], False, ROUTE, round(4.5 * k), cv2.LINE_AA, shift=4)
    cv2.circle(img, (round(ax), round(ay)), round(0.0275 * width), (20, 20, 20), -1, cv2.LINE_AA)
    cv2.circle(img, (round(ax), round(ay)), round(0.0235 * width), (95, 95, 95), -1, cv2.LINE_AA)
    a = math.radians(nose)
    f, side = np.array([math.sin(a), -math.cos(a)]), np.array([math.cos(a), math.sin(a)])
    c, long, wide = np.array([ax, ay]), M.ARROW_LONG * width, M.ARROW_WIDE * width
    tri = np.array([c + f * long * 2 / 3, c - f * long / 3 + side * wide / 2, c - f * long / 3 - side * wide / 2])
    cv2.fillPoly(img, [np.round(tri * 16).astype(np.int32)], (250, 250, 250), cv2.LINE_AA, shift=4)
    return cv2.GaussianBlur(img, (0, 0), 0.6)


class CarDirection(unittest.TestCase):
    def test_reads_which_way_the_arrow_points(self):
        for night in (False, True):
            for width in (402, 302):
                for nose in range(-175, 180, 25):
                    got = M.heading(full_size([], nose, night, width), ARROW)
                    self.assertIsNotNone(got, (night, width, nose))
                    off = abs((math.degrees(got) - nose + 180) % 360 - 180)
                    self.assertLess(off, 6, (night, width, nose))

    def test_says_nothing_on_a_recorded_size_minimap_or_without_an_arrow(self):
        self.assertIsNone(M.heading(full_size([], 30, width=55), ARROW))
        bare = np.full((230, 402, 3), (190, 205, 200), np.uint8)
        self.assertIsNone(M.heading(bare, ARROW))

    def test_a_route_along_the_cars_nose_needs_no_steering_whatever_the_camera_does(self):
        # the camera looks at the car from its left side: on the map the car points right, and so does the route
        r = M.read(full_size([(0, 0), (40, 0)], 90), ARROW, keep_right=0.0)
        self.assertTrue(r.seen and r.arrow)
        self.assertAlmostEqual(r.angle, 0.0, delta=0.12)
        self.assertLess(abs(r.steer), 0.15)

    def test_steering_is_measured_from_the_cars_nose(self):
        up_route = [(0, 0), (0, 40)]
        self.assertAlmostEqual(M.read(full_size(up_route, 0), ARROW, keep_right=0.0).angle, 0.0, delta=0.1)
        self.assertLess(M.read(full_size(up_route, 40), ARROW, keep_right=0.0).angle, -0.5)   # car points right of the route: steer left
        self.assertGreater(M.read(full_size(up_route, -40), ARROW, keep_right=0.0).angle, 0.5)


def picture_with(minimap: np.ndarray, size: tuple[int, int] = (1200, 2000)) -> np.ndarray:
    """A game picture (height, width) with `minimap` pasted where the game draws it."""
    pic = np.full((*size, 3), 60, np.uint8)
    h, w = size
    x0, y0, x1, y1 = round(M.MAP[0] * w), round(M.MAP[1] * h), round(M.MAP[2] * w), round(M.MAP[3] * h)
    pic[y0:y1, x0:x1] = cv2.resize(minimap, (x1 - x0, y1 - y0), interpolation=cv2.INTER_LINEAR)
    return pic


class Following(unittest.TestCase):
    def test_the_arrow_is_inside_the_cut_out_minimap(self):
        ax, ay = M.arrow_in((1200, 2000))
        self.assertAlmostEqual(ax, 0.5, delta=0.02)
        self.assertTrue(0.7 < ay < 0.85)
        self.assertEqual(M.crop(np.zeros((1200, 2000, 3), np.uint8)).shape[:2], (round(M.MAP[3] * 1200) - round(M.MAP[1] * 1200), round(M.MAP[2] * 2000) - round(M.MAP[0] * 2000)))

    def test_follows_a_route_in_a_whole_game_picture(self):
        f = M.Follower()
        r = f.act(picture_with(drawing([(0, 0), (0, 12), (30, 30)], width=330)), 0.0)
        self.assertTrue(r.seen)
        self.assertGreater(r.steer, 0.2)

    def test_steering_is_eased_not_jumped(self):
        f = M.Follower()
        straight, right = picture_with(drawing([(0, 0), (0, 48)], width=330)), picture_with(drawing([(0, 0), (0, 12), (30, 30)], width=330))
        f.act(straight, 0.0)
        first = f.act(right, 0.033).steer
        later = [f.act(right, 0.033 * k).steer for k in range(2, 20)][-1]
        self.assertLess(first, 0.5 * later)
        self.assertGreater(later, 0.25)

    def test_a_moment_without_the_line_is_bridged_and_a_longer_one_is_not(self):
        f = M.Follower()
        route, bare = picture_with(drawing([(0, 0), (0, 12), (30, 30)], width=330)), picture_with(drawing([], width=330))
        f.act(route, 0.0)
        self.assertTrue(f.act(bare, 0.2).seen)
        self.assertFalse(f.act(bare, 0.2 + M.HOLD + 0.1).seen)

    def test_a_line_far_from_the_car_is_not_followed(self):
        f = M.Follower()
        self.assertFalse(f.act(picture_with(drawing([(44, 10), (44, 44)], width=330)), 0.0).seen)


class Watch(unittest.TestCase):
    SIZE = (696, 1280)                       # a maximised browser window's proportions (2560 x 1392), scaled down
    WINDOWED = (57, 39, 1223, 696)           # the stream in it: toolbar above, equal black bars left and right

    def frame(self, rng, box: tuple[int, int, int, int] | None, size=SIZE) -> np.ndarray:
        """A browser window: a bright toolbar, black around, and a busy game picture in `box` (None = everywhere)."""
        if box is None:
            return rng.integers(0, 255, (*size, 3)).astype(np.uint8)
        f = np.zeros((*size, 3), np.uint8)
        f[:30] = 235
        x0, y0, x1, y1 = box
        f[y0:y1, x0:x1] = rng.integers(0, 255, (y1 - y0, x1 - x0, 3))
        return f

    def test_one_frame_is_enough_for_the_two_usual_layouts(self):
        rng = np.random.default_rng(0)
        grey = lambda f: cv2.cvtColor(cv2.resize(f, (768, 432), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)  # noqa: E731
        x0, y0, x1, y1 = quick_picture(grey(self.frame(rng, self.WINDOWED)), (*self.SIZE, 3))
        self.assertAlmostEqual(x0 / 2, 17, delta=1)
        self.assertAlmostEqual(y0 / 2, 12, delta=1)
        self.assertAlmostEqual(x1 / 2, 367, delta=1)
        self.assertEqual(y1 / 2, 216)
        self.assertEqual(quick_picture(grey(self.frame(rng, None, (720, 1280))), (720, 1280, 3)), (0.0, 0.0, 768.0, 432.0))

    def test_a_black_screen_or_a_dark_edge_says_nothing(self):
        rng = np.random.default_rng(0)
        self.assertIsNone(quick_picture(np.zeros((432, 768), np.uint8), (696, 1280, 3)))
        f = cv2.cvtColor(cv2.resize(self.frame(rng, self.WINDOWED), (768, 432)), cv2.COLOR_BGR2GRAY)
        f[:, :120] = 0                       # night: the left of the game picture is black too, the right is not
        self.assertIsNone(quick_picture(f, (696, 1280, 3)))

    def test_is_sure_of_the_recorded_layout_within_two_seconds_and_stays(self):
        rng, w = np.random.default_rng(0), PictureWatch()
        self.assertFalse(w.sure)
        for k in range(4):
            w.update(self.frame(rng, self.WINDOWED), k * 0.5)
        self.assertTrue(w.sure)
        for k in range(4, 160):
            w.update(self.frame(rng, self.WINDOWED), k * 0.5)
        self.assertEqual(w.recorded(), (17, 12, 367, 216))

    def test_going_full_screen_is_picked_up_at_once(self):
        rng, w = np.random.default_rng(1), PictureWatch()
        for k in range(6):
            w.update(self.frame(rng, self.WINDOWED), k * 0.5)
        self.assertTrue(w.sure)
        w.update(self.frame(rng, None, (720, 1280)), 3.0)
        self.assertFalse(w.sure)             # another window size: nothing is known until it has looked again
        for k in range(1, 4):
            w.update(self.frame(rng, None, (720, 1280)), 3.0 + k * 0.5)
        self.assertTrue(w.sure)
        self.assertEqual(w.recorded(), (0, 0, 384, 216))
        self.assertEqual(w.cut(np.zeros((1440, 2560, 3), np.uint8)).shape[:2], (1440, 2560))

    def test_a_layout_the_bars_cannot_explain_is_found_the_slow_way(self):
        rng, w = np.random.default_rng(2), PictureWatch()
        box = (100, 120, 1100, 640)          # unequal bars, not on the bottom edge
        for k in range(35):
            w.update(self.frame(rng, box), float(k))
        self.assertFalse(w.sure)
        self.assertEqual(w.picture, USUAL)   # one or two slow checks are not enough
        for k in range(35, 75):
            w.update(self.frame(rng, box), float(k))
        self.assertTrue(w.sure)
        x0, y0, x1, y1 = w.picture
        self.assertAlmostEqual(x0, 100 * 384 / 1280, delta=1)
        self.assertAlmostEqual(y0, 120 * 216 / 696, delta=1)
        self.assertAlmostEqual(x1, 1100 * 384 / 1280, delta=1)
        self.assertAlmostEqual(y1, 640 * 216 / 696, delta=1)
        cut = w.cut(self.frame(rng, box))
        self.assertGreater(cut.std(), 60)    # all game, no bars

    def test_cut_scales_to_any_frame_size(self):
        w = PictureWatch()
        self.assertEqual(w.cut(np.zeros((1392, 2560, 3), np.uint8)).shape[:2],
                         (1392 - round(12 * 1392 / RECORD_SIZE[1]), round(367 * 2560 / RECORD_SIZE[0]) - round(17 * 2560 / RECORD_SIZE[0])))


if __name__ == "__main__":
    unittest.main()
