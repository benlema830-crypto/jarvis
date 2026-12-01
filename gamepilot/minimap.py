"""Steer from the minimap: follow the route line, with no model and no training.

On GTA VI's minimap (bottom left) the car's arrow always sits at the same spot and shows which way the car
points. With a waypoint set the route is a bright cyan line that starts at the arrow. Steering is then geometry:
walk a fixed distance along the line from the car and turn toward that point, measured from where the arrow
points (pure pursuit).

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
    angle: float = 0.0       # radians from the car's nose to the aim point, 0 = straight ahead, positive = right
    bend: float = 0.0        # the same to the point FAR along the route: how much turning is coming
    off: float = 0.0         # how far the route is from the car at its nearest, in working pixels
    length: float = 0.0      # how much route is visible, in working pixels
    heading: float = 0.0     # which way the arrow points on the map (0 = up); 0 too when it could not be read
    arrow: bool = False      # the arrow was read (else the car is taken to point up the map)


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
    # thickness: twice the distance to the nearest pixel that is not line. A black frame is put round it first,
    # or a line lying along the edge of what is looked at measures far too thick and is thrown out as water.
    thick = cv2.distanceTransform(cv2.copyMakeBorder(colour, 1, 1, 1, 1, cv2.BORDER_CONSTANT, value=0), cv2.DIST_L2, 3)[1:-1, 1:-1] * 2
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


def along(mask: np.ndarray, start: tuple[int, int] | np.ndarray, limit: int) -> np.ndarray:
    """How far each route pixel is from `start` when walking along the route, up to `limit`; -1 = not reached.
    `start` is one pixel (x, y), or a mask of pixels to start from together (the whole near end of the line).

    The route can double back beside itself (a U-turn, the far side of a divided road). The straight-line
    distance would jump across to the wrong stretch there; walking along the line does not.
    """
    dist = np.full(mask.shape, -1, np.int32)
    if isinstance(start, tuple):
        front = np.zeros(mask.shape, np.uint8)
        front[start[1], start[0]] = 1
    else:
        front = (start & mask).astype(np.uint8)
    reached = front.copy()
    m8 = mask.astype(np.uint8)
    dist[front > 0] = 0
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

    nose = heading(minimap, arrow)                 # from the full-size minimap: the triangle is tiny
    turn = nose or 0.0

    def toward(reach: float) -> float:
        """The angle from the car's nose to the first place, walking along the route, that is `reach` away from
        the car in a straight line (or to the route's end, when all of it is nearer)."""
        out = (gap >= reach) & (d >= 0)
        at = out & (d <= d[out].min() + 2) if out.any() else d == d.max()
        dx, dy = float(xs[at].mean()) - ax, ay - float(ys[at].mean())            # on the map: right, up
        right = dx * math.cos(turn) - dy * math.sin(turn)                        # seen from the car: right, ahead
        ahead = dx * math.sin(turn) + dy * math.cos(turn)
        return math.atan2(right + keep_right, ahead)

    angle = toward(look)
    bend = toward(FAR)
    return Reading(True, float(np.clip(gain * angle, -1.0, 1.0)), angle, bend, off, length, turn, nose is not None)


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


# --- which way the car points ---------------------------------------------------------------------------------
# The map turns with the CAMERA, not with the car: with the camera behind the car "ahead" is up, but in a turn
# the camera trails the car, and when the owner has looked around it can be anywhere. The car's own direction is
# the white triangle in the dark disc at ARROW. Measured on a full-size frame (minimap 402 pixels wide, 2026-11-30):
# the triangle is 12.5 long and 12.4 wide, so only a little longer than it is wide; which corner is the tip is
# decided by matching the whole shape, not by its corners.
ARROW_LONG, ARROW_WIDE = 0.0311, 0.0308     # the triangle's length and width, in minimap widths
_PATCH, _SPAN = 48, 0.075                   # it is compared on a 48-pixel patch that covers this share of the width
_TURNS = np.arange(0, 360, 5)


def _triangle(deg: float) -> np.ndarray:
    k = _PATCH / _SPAN
    long, wide, c = ARROW_LONG * k, ARROW_WIDE * k, (_PATCH - 1) / 2
    a = math.radians(deg)
    fwd, side = np.array([math.sin(a), -math.cos(a)]), np.array([math.cos(a), math.sin(a)])
    pts = np.array([c + fwd * long * 2 / 3, c - fwd * long / 3 + side * wide / 2, c - fwd * long / 3 - side * wide / 2])
    img = np.zeros((_PATCH, _PATCH), np.float32)
    cv2.fillPoly(img, [np.round(pts * 16).astype(np.int32)], 1.0, cv2.LINE_AA, shift=4)
    img = cv2.GaussianBlur(img, (0, 0), 1.2)
    return (img - img.mean()) / (img.std() + 1e-6)


_SHAPES = np.stack([_triangle(d).ravel() for d in _TURNS])


def heading(minimap: np.ndarray, arrow: tuple[float, float]) -> float | None:
    """Which way the car's arrow points on the minimap: radians, 0 = up, positive = to the right.
    None when the arrow cannot be made out (a minimap too small to show it, something drawn over it)."""
    h, w = minimap.shape[:2]
    if ARROW_LONG * w < 6:
        return None                              # a recorded frame: the triangle is under two pixels there
    cx, cy, half = arrow[0] * w, arrow[1] * h, max(8, round(0.06 * w))
    x0, y0 = max(0, round(cx) - half), max(0, round(cy) - half)
    win = minimap[y0:round(cy) + half + 1, x0:round(cx) + half + 1]
    hsv = cv2.cvtColor(win, cv2.COLOR_BGR2HSV)
    sat, val = hsv[..., 1].astype(np.float32), hsv[..., 2].astype(np.float32)
    white = ((val >= 170) & (sat <= 80)).astype(np.uint8)
    count, labels, stats, cents = cv2.connectedComponentsWithStats(white, connectivity=8)
    size = 0.5 * ARROW_LONG * ARROW_WIDE * w * w
    best, best_gap = 0, 0.035 * w
    for k in range(1, count):                    # the triangle is the white patch at the arrow's place, cut off from
        gap = math.hypot(cents[k][0] + x0 - cx, cents[k][1] + y0 - cy)   # everything else by the dark disc around it
        if 0.3 * size <= stats[k, cv2.CC_STAT_AREA] <= 3 * size and gap < best_gap:
            best, best_gap = k, gap
    if not best:
        return None
    part = cv2.dilate((labels == best).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    soft = np.clip((val - 120) / 90, 0, 1) * np.clip((110 - sat) / 70, 0, 1) * part
    m = cv2.moments(soft)
    if m["m00"] <= 0:
        return None
    mx, my = m["m10"] / m["m00"], m["m01"] / m["m00"]
    k = _PATCH / (_SPAN * w)                     # onto the patch, with the triangle's centre in the middle
    patch = cv2.warpAffine(soft, np.float32([[k, 0, (_PATCH - 1) / 2 - k * mx], [0, k, (_PATCH - 1) / 2 - k * my]]), (_PATCH, _PATCH), flags=cv2.INTER_LINEAR)
    v = patch.ravel()
    v = (v - v.mean()) / (v.std() + 1e-6)
    score = _SHAPES @ v / v.size
    i = int(np.argmax(score))
    if score[i] < 0.6:
        return None
    a, b, c = score[i - 1], score[i], score[(i + 1) % len(score)]
    fine = 0.5 * (a - c) / (a - 2 * b + c) if (a - 2 * b + c) != 0 else 0.0     # between the 5-degree steps
    deg = (_TURNS[i] + 5 * fine + 180) % 360 - 180
    return math.radians(deg)
