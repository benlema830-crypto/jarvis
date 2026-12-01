"""Steer from the minimap: follow the route line, with no model and no training.

GTA VI's minimap (bottom left) turns with the car, so "ahead" is always up, and the car's arrow always sits at
the same spot. With a waypoint set the route is a bright cyan line that starts at the arrow. Steering is then
geometry: walk a fixed distance along the line from the car and turn toward that point (pure pursuit).

The minimap is first brought to one working size, so the same numbers hold on a small recorded frame and on the
full-size live picture. Positions and colours were measured on the recordings of 2026-11-30 (see README.md).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import cv2
import numpy as np

# Where the minimap and the car's arrow are, as shares of the game picture (x0, y0, x1, y1) and (x, y).
MAP = (0.0171, 0.8137, 0.1743, 0.9706)
ARROW = (0.0957, 0.9380)
WIDTH = 110        # the minimap is worked on at this width (pixels); every length below is in these pixels

# The route line's colour in OpenCV's HSV (hue 0-179; low and high bounds for hue, saturation, value).
# SURE is what only the line has: its core measured hue 83-88, saturation about 150, value about 200; a dim
# stretch still has saturation 110 and value 140. LIKELY is the line's faint edges and thin far end, counted only
# where they hang together with sure pixels. Night-time land has this hue but is dark (value under 111), the
# "keep left" banner sits at hue 81-82, and of 4.3 million daytime map pixels 502 passed SURE.
SURE = ((83, 110, 135), (89, 255, 255))
LIKELY = ((81, 75, 120), (92, 255, 255))

LOOK = 22          # aim this far along the route from the car
FAR = 55           # and look this far along it to see how much turning is coming
BELOW = 4          # rows below the car that are still looked at
MIN_LINE = 12      # a route is at least this long; smaller cyan things are icons
MAX_THICK = 11     # and no thicker than this anywhere; wider cyan things are water or panels
GAIN = 1.2         # steering per radian of angle to the aim point (first guess, not tuned in the game yet)
KEEP_RIGHT = 2.0   # aim this far to the right of the line: it runs down the middle of the road


@dataclass
class Reading:
    seen: bool = False       # a route line was found
    steer: float = 0.0       # -1 (full left) .. 1 (full right)
    angle: float = 0.0       # radians to the aim point, 0 = straight ahead, positive = right
    bend: float = 0.0        # radians to the point FAR along the route: how much turning is coming
    off: float = 0.0         # how far the route is from the car at its nearest, in working pixels
    length: float = 0.0      # how much route is visible, in working pixels


def crop(picture: np.ndarray) -> np.ndarray:
    """The minimap cut out of the game picture (any size)."""
    h, w = picture.shape[:2]
    return picture[round(MAP[1] * h):round(MAP[3] * h), round(MAP[0] * w):round(MAP[2] * w)]


def arrow_in(picture_shape: tuple) -> tuple[float, float]:
    """The arrow's position inside a minimap cut out by crop(), as shares of that cut-out's width and height."""
    h, w = picture_shape[:2]
    x0, y0, x1, y1 = round(MAP[0] * w), round(MAP[1] * h), round(MAP[2] * w), round(MAP[3] * h)
    return (ARROW[0] * w - x0) / (x1 - x0), (ARROW[1] * h - y0) / (y1 - y0)


def working(minimap: np.ndarray) -> np.ndarray:
    """The minimap at the working width."""
    h, w = minimap.shape[:2]
    if w == WIDTH:
        return minimap
    return cv2.resize(minimap, (WIDTH, max(1, round(h * WIDTH / w))), interpolation=cv2.INTER_AREA if w > WIDTH else cv2.INTER_LINEAR)


def route_mask(small: np.ndarray) -> np.ndarray:
    """Pixels of a working-size minimap that belong to the route line."""
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    sure = cv2.inRange(hsv, *SURE) > 0
    keep = np.zeros(sure.shape, bool)
    if sure.sum() < 4:
        return keep
    colour = cv2.morphologyEx(cv2.inRange(hsv, *LIKELY), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))  # heal one-pixel breaks
    count, labels, stats, _ = cv2.connectedComponentsWithStats(colour, connectivity=8)
    thick = cv2.distanceTransform(colour, cv2.DIST_L2, 3) * 2
    for k in range(1, count):
        if max(stats[k, cv2.CC_STAT_WIDTH], stats[k, cv2.CC_STAT_HEIGHT]) < MIN_LINE:
            continue    # an icon
        part = labels == k
        if (sure & part).sum() < 4:
            continue    # nothing in it is certainly the line
        if thick[part].max() > MAX_THICK:
            continue    # water, a banner
        keep |= part
    return keep


_CROSS = cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3))
_SQUARE = np.ones((3, 3), np.uint8)


def along(mask: np.ndarray, start: tuple[int, int], limit: int) -> np.ndarray:
    """How far each route pixel is from `start` (x, y) when walking along the route, up to `limit`; -1 = not reached.

    The route can double back beside itself (a U-turn, the far side of a divided road). The straight-line
    distance would jump across to the wrong stretch there; walking along the line does not.
    """
    dist = np.full(mask.shape, -1, np.int32)
    front = np.zeros(mask.shape, np.uint8)
    front[start[1], start[0]] = 1
    reached = front.copy()
    m8 = mask.astype(np.uint8)
    dist[start[1], start[0]] = 0
    for step in range(1, limit + 1):
        grown = cv2.dilate(front, _CROSS if step % 2 else _SQUARE) & m8 & (1 - reached)   # alternating shapes: near-round steps
        if not grown.any():
            break
        dist[grown > 0] = step
        reached |= grown
        front = grown
    return dist


def read(minimap: np.ndarray, arrow: tuple[float, float], look: float = LOOK, gain: float = GAIN, keep_right: float = KEEP_RIGHT) -> Reading:
    """Where the route goes, from one minimap picture. `arrow` is the car's place in it as shares (arrow_in)."""
    small = working(minimap)
    ax, ay = arrow[0] * small.shape[1], arrow[1] * small.shape[0]
    mask = route_mask(small[:int(ay) + BELOW])      # the strip under the car holds the street-name banner, not the way ahead
    if not mask.any():
        return Reading()
    ys, xs = np.nonzero(mask)
    gap = np.hypot(xs - ax, ys - ay)
    first = int(np.argmin(gap))                     # where the route is nearest the car: the walk starts there
    off = float(gap[first])
    dist = along(mask, (int(xs[first]), int(ys[first])), FAR + 8)
    d = dist[ys, xs]
    length = float(d.max())

    def toward(reach: float) -> float:
        """The angle from the car to the first place, walking along the route, that is `reach` away from the car
        in a straight line (or to the route's end, when all of it is nearer)."""
        out = (gap >= reach) & (d >= 0)
        at = out & (d <= d[out].min() + 2) if out.any() else d == d.max()
        return math.atan2(float(xs[at].mean()) + keep_right - ax, ay - float(ys[at].mean()))

    angle = toward(look)
    bend = toward(FAR)
    return Reading(True, float(np.clip(gain * angle, -1.0, 1.0)), angle, bend, off, length)


MAX_OFF = 30       # a line further than this from the car is not followed (far-off cyan is mostly shoreline)
SMOOTH = 0.12      # seconds the steering is eased over
HOLD = 0.4         # seconds the last reading is kept when the line drops out of sight for a moment


def throttle(r: Reading) -> float:
    """How much of the allowed gas to use, 0.45 .. 1: less when the route turns now or soon."""
    return float(np.clip(1.15 - 0.9 * max(abs(r.angle), 0.7 * abs(r.bend)), 0.45, 1.0))


class Follower:
    """The route reading made into steady steering, one live game picture at a time."""

    def __init__(self) -> None:
        self.reading = Reading()
        self._at, self._seen_at = None, -1e9

    def act(self, picture: np.ndarray, now: float) -> Reading:
        """`picture` is the game picture (any size), `now` a clock in seconds. Returns what to do; .seen says
        whether there is a route to follow at all."""
        r = read(crop(picture), arrow_in(picture.shape))
        step = 0.2 if self._at is None else min(0.2, max(0.0, now - self._at))
        self._at = now
        if r.seen and r.off <= MAX_OFF:
            was = self.reading.steer if self.reading.seen else r.steer
            r.steer = was + (1 - math.exp(-step / SMOOTH)) * (r.steer - was)
            self.reading, self._seen_at = r, now
        elif now - self._seen_at > HOLD:
            self.reading = Reading()
        return self.reading
