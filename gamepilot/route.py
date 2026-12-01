"""The route on the minimap in real metres: where to steer, how fast the car is going, and how fast it may go.

The minimap is not a flat map. It is the ground seen from above and behind, so what is further ahead is drawn
smaller: at the car one metre of road is 4.6 pixels long (on a 402-pixel minimap), 30 m ahead it is 1.7, and 100 m
ahead 0.4. Measured on the first live drive (2026-11-30, run 20261130-213043): the game's own distance read-out
gave 20.5 m/s on a straight while the map slid past the car at 94 pixels a second, and things further up the map
slid slower in the way a ground plane does (the square of their distance below a horizon 200 pixels above the car).

With that the cyan line becomes a path in metres in front of the car, and three things follow:
- steering: aim at the point the car will reach in a little under a second, and turn on the circle through it;
- speed: how fast corners of the map slide past, turned back into metres a second;
- how fast it may go: slow enough for the sharpest bend ahead by the time it gets there, and to a stop at the end.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import cv2
import numpy as np

from . import minimap as M

# The minimap's view of the ground, in minimap widths (so it holds at any size). See the note above.
HORIZON_UP = 200 / 402      # the ground's vanishing line is this far above the car
AHEAD_PER_M = 4.6 / 402     # at the car, a metre along the road is this long on the map
ACROSS_PER_M = 7.5 / 402    # and a metre across it this wide (a 3.7 m lane is the cyan line's 28 pixels)
FAR_EDGE = 0.80             # nothing beyond this share of the way to the horizon is used: one pixel is many metres there
NEAR_CORNERS = 0.5          # the speed is read from corners no further up than half way to the horizon (about 45 m)

# Aim where the car will be in LOOK_TIME seconds, within these metres. This is the setting that decides between
# calm and wild. The second live drive (2026-11-30, run 20261130-215132) had 0.9 s and 6 m: the wheel went from
# lock to lock every three seconds and the car swung several lanes each way, because what it sees is about half a
# second old by the time the wheel has answered (the stream, the game's own slow steering) and it kept correcting
# for where it had been. A simulator with that delay showed the same and was used to choose these (README.md).
LOOK_TIME, LOOK_MIN, LOOK_MAX = 1.8, 8.0, 45.0
LOOK_BLIND = 16.0           # the aim distance when the speed is not known
FULL_LOCK = 7.0             # metres: the tightest circle the car turns with the stick hard over (first guess)
STEER_GAIN = 1.3            # how much of that turning is asked for
MOST_WHEEL = 0.85           # never quite full lock: with the gas on, full lock span the car round on the spot
AHEAD_OF_ITSELF = 0.5       # seconds: steer for where the car will be this much later (the delay in the loop)
SIDE_PULL, STOP_PULL = 2.6, 4.0   # m/s^2: how hard it may corner, and how hard it plans to brake for the route's end
NEAR, STEP = 8.0, 3.0       # the path is checked from this many metres ahead (or 0.8 s of driving), at points this far apart
IN_LANE = 1.5               # metres to either side of the line that are no reason to slow down
CORNER_REACH, EASE_PULL = 45.0, 2.5   # corners are looked for this far ahead, and slowed for at this many m/s^2
CORNER_PULL = 1.2           # m/s^2 sideways through a corner: slower than an open bend, so that it can aim nearer and cut less
SMOOTH = 0.12               # seconds the steering is eased over
HOLD = 0.4                  # seconds the last plan is kept when the line drops out of sight for a moment
MAX_OFF = 12.0              # metres: a line that starts further from the car than this is not followed


def ground(right: np.ndarray, up: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Map positions (right of the car, above the car, in minimap widths) as metres on the ground (right, ahead),
    for the camera's direction: what is straight up the map is straight ahead of the camera."""
    below = np.maximum(HORIZON_UP - np.asarray(up, float), 1e-3)          # how far under the horizon
    ahead = HORIZON_UP / AHEAD_PER_M * np.asarray(up, float) / below
    across = np.asarray(right, float) / (ACROSS_PER_M * below / HORIZON_UP)
    return across, ahead


@dataclass
class Plan:
    seen: bool = False          # there is a route to follow
    steer: float = 0.0          # -1 (full left) .. 1 (full right)
    curve: float = 0.0          # 1/metres of the circle to the aim point, + = right
    limit: float = 99.0         # m/s the car may be doing now, for the bends and the end of the route ahead
    length: float = 0.0         # metres of route in sight
    aim: float = 0.0            # metres ahead it is aiming
    side: float = 0.0           # metres from the car to where the line starts (+ = the line is to the right)
    heading: float = 0.0        # which way the arrow points on the map (0 = up)
    arrow: bool = False         # the arrow was read
    ends: bool = False          # the route stops inside the map: the destination is in sight
    path: np.ndarray = field(default_factory=lambda: np.zeros((0, 2)))   # the line in metres: right, ahead of the car


def path_of(minimap: np.ndarray, arrow: tuple[float, float]) -> tuple[np.ndarray, bool, float, bool] | None:
    """The cyan line as points in metres from the car (right, ahead), in order along the route; whether it stops
    inside the map; the arrow's direction; and whether the arrow was read. None when there is no line."""
    small = M.working(minimap)
    w = small.shape[1]
    ax, ay = arrow[0] * w, arrow[1] * small.shape[0]
    mask = M.route_mask(small[:int(ay) + M.BELOW])
    if not mask.any():
        return None
    ys, xs = np.nonzero(mask)
    gap = np.hypot(xs - ax, ys - ay)
    # Walk the line from its whole near end, not from the one pixel nearest the car: the line is a lane wide, and
    # from a corner of its end the first stretch of "middle of the line" comes out a metre to that side.
    near_end = np.zeros(mask.shape, bool)
    near_end[ys[gap <= gap.min() + 2.5], xs[gap <= gap.min() + 2.5]] = True
    dist = M.along(mask, near_end, 400)
    d = dist[ys, xs]
    ok = d >= 0
    xs, ys, d = xs[ok], ys[ok], d[ok]
    pts = []
    for lo in range(0, int(d.max()) + 1, 3):                    # the middle of the line, every three pixels along it
        at = (d >= lo) & (d < lo + 3)
        if at.any():
            pts.append((xs[at].mean(), ys[at].mean()))
    pts = np.array(pts)
    last = pts[-1]
    ends = bool(3 < last[0] < w - 4 and last[1] > 3)             # it stops short of the map's edge
    right, up = (pts[:, 0] - ax) / w, (ay - pts[:, 1]) / w
    keep = up < FAR_EDGE * HORIZON_UP
    if keep.sum() < 2:
        return None
    x, z = ground(right[keep], up[keep])
    nose = M.heading(minimap, arrow)
    turn = nose or 0.0                                           # from the camera's direction to the car's own
    c, s = math.cos(turn), math.sin(turn)
    path = np.stack([x * c - z * s, x * s + z * c], 1)
    return path, ends and bool(keep[-1]), turn, nose is not None


def decide(path: np.ndarray, ends: bool, speed: float | None, steering: float = 0.0) -> Plan:
    """Steering and speed limit for a path given in metres from the car (right, ahead), in order along the route.
    `steering` is what the wheel is being told now (-1..1)."""
    start = path[0]
    if speed and AHEAD_OF_ITSELF > 0:
        # What is seen is already old when the wheel answers (the stream, the game's own slow steering). Steer for
        # where the car will be by then: moved on along the circle it is turning now.
        gone = speed * AHEAD_OF_ITSELF
        turned = gone * steering / (FULL_LOCK * (1 + speed / 18.0))
        c, s_ = math.cos(turned), math.sin(turned)
        moved = path - np.array([gone * math.sin(turned / 2), gone * math.cos(turned / 2)])
        path = np.stack([moved[:, 0] * c - moved[:, 1] * s_, moved[:, 0] * s_ + moved[:, 1] * c], 1)
        path = path[np.argmax(path[:, 1] > 0.5):] if (path[:, 1] > 0.5).any() else path[-2:]
    line = np.vstack([[0.0, 0.0], path])                         # from the car to where the line begins, then along it
    seg = np.hypot(*np.diff(line, axis=0).T)
    run = np.concatenate([[0.0], np.cumsum(seg)])                # metres along it
    length = float(run[-1])
    if length < 3.0:
        return Plan()

    def at(metres: float) -> np.ndarray:
        return np.array([np.interp(metres, run, line[:, 0]), np.interp(metres, run, line[:, 1])])

    look = LOOK_BLIND if speed is None else float(np.clip(speed * LOOK_TIME, LOOK_MIN, LOOK_MAX))
    look = min(look, length)
    aim = at(look)
    reach = float(aim @ aim)
    curve = 2.0 * float(aim[0]) / reach if reach > 1.0 else 0.0   # the circle through the car, along its nose, and the aim point
    # How fast may it be going now? For every point of the route ahead: the circle from the car, starting along
    # its nose, that passes through that point. The tightest of those circles is the turning that is coming, and
    # it gets tighter as a corner comes nearer, so the limit falls smoothly on the way in. This uses where the
    # line IS, not how its direction changes from point to point, which far up the map is mostly noise.
    limit = 99.0
    marks = np.arange(max(NEAR, 0.8 * (speed or 0.0)), length + 1e-6, STEP)
    if len(marks):
        spots = np.stack([at(m) for m in marks])
        ahead = spots[:, 1] > 1.0
        if ahead.any():
            aside = np.maximum(np.abs(spots[ahead, 0]) - IN_LANE, 0.0)
            turn_needed = 2.0 * aside / (spots[ahead] ** 2).sum(1)                 # 1/metres
            limit = min(limit, math.sqrt(SIDE_PULL / max(float(turn_needed.max()), 1 / 600)))
        if (~ahead).any():
            limit = min(limit, 5.0)                                                # the route doubles back: a U-turn
    # A street corner is tighter than any circle from here to beyond it, so the nearer stretch (where the map is
    # sharp enough) is also checked for how quickly the line itself changes direction, with room to slow down.
    close = np.arange(0.0, min(length, CORNER_REACH) + 1e-6, STEP)
    if len(close) > 5:
        spots = np.stack([at(m) for m in close])
        way = np.unwrap(np.arctan2(spots[2:, 0] - spots[:-2, 0], spots[2:, 1] - spots[:-2, 1]))   # direction over 6 m
        for k in range(len(way) - 3):
            bend = abs(way[k + 3] - way[k]) / (3 * STEP)                                 # 1/metres
            if bend > 1 / 60:
                through = math.sqrt(CORNER_PULL / bend)
                limit = min(limit, math.sqrt(through ** 2 + 2 * EASE_PULL * max(0.0, close[k + 2] - 3.0)))
    if ends:
        limit = min(limit, math.sqrt(2 * STOP_PULL * max(0.0, length - 6.0)))      # and to a stop a little short of the end
    steer = float(np.clip(STEER_GAIN * FULL_LOCK * curve, -MOST_WHEEL, MOST_WHEEL))
    return Plan(True, steer, curve, float(limit), length, look, float(start[0]), 0.0, False, ends, path)


def plan(minimap: np.ndarray, arrow: tuple[float, float], speed: float | None = None, steering: float = 0.0) -> Plan:
    """What to do about the route in one minimap picture. `speed` (m/s) sets how far ahead it aims; `steering`
    is what the wheel is being told now."""
    got = path_of(minimap, arrow)
    if got is None:
        return Plan()
    path, ends, turn, read_arrow = got
    out = decide(path, ends, speed, steering)
    out.heading, out.arrow = turn, read_arrow
    return out


class Speed:
    """How fast the car is going, from how fast the map slides past it. Metres a second, or None when it cannot
    be told (a minimap too small, a map with nothing on it to follow)."""

    def __init__(self) -> None:
        self.value: float | None = None
        self._prev, self._prev_at, self._seen_at = None, 0.0, -1e9
        self._looks: list[float] = []                   # the last few single readings; their middle one is believed

    def take(self, minimap: np.ndarray, arrow: tuple[float, float], nose: float, now: float) -> float | None:
        h, w = minimap.shape[:2]
        if w < 250:
            return None
        grey = cv2.cvtColor(minimap, cv2.COLOR_BGR2GRAY)
        if self._prev is None or self._prev.shape != grey.shape or now - self._prev_at > 0.5:
            self._prev, self._prev_at = grey, now
            return self._fresh(now)
        dt = now - self._prev_at
        if dt < 0.08:                                   # too little has moved to measure yet
            return self._fresh(now)
        ax, ay = arrow[0] * w, arrow[1] * h
        mask = np.full((h, w), 255, np.uint8)           # corners of roads and blocks, not the game's own drawings on top
        edge = round(0.02 * w)
        mask[:edge] = mask[-2 * edge:] = 0
        mask[:, :edge] = mask[:, -edge:] = 0
        cv2.circle(mask, (round(ax), round(ay)), round(0.043 * w), 0, -1)           # the car's disc
        cv2.rectangle(mask, (0, 0), (round(0.28 * w), round(0.12 * w)), 0, -1)      # the distance read-out
        pts = cv2.goodFeaturesToTrack(self._prev, 120, 0.02, 0.015 * w, mask=mask)
        was, self._prev, self._prev_at = self._prev, grey, now
        if pts is None or len(pts) < 6:
            return self._fresh(now)
        nxt, st, _ = cv2.calcOpticalFlowPyrLK(was, grey, pts, None, winSize=(21, 21), maxLevel=2)
        back, st2, _ = cv2.calcOpticalFlowPyrLK(grey, was, nxt, None, winSize=(21, 21), maxLevel=2)
        good = (st.ravel() == 1) & (st2.ravel() == 1) & (np.abs(back - pts).reshape(-1, 2).max(1) < 1.0)
        p, moved = pts.reshape(-1, 2)[good], (nxt - pts).reshape(-1, 2)[good]
        below = HORIZON_UP - (ay - p[:, 1]) / w         # how far under the horizon each corner is
        use = (below > NEAR_CORNERS * HORIZON_UP) & (below < 1.15 * HORIZON_UP)       # near the car: a pixel is under a metre there
        if use.sum() < 5:
            return self._fresh(now)
        per_metre = AHEAD_PER_M * w * (below[use] / HORIZON_UP) ** 2                 # pixels a metre of road covers there
        ahead = float(np.median(moved[use, 1] / per_metre)) / dt                    # the ground slides back as the car goes on
        seen = max(0.0, ahead / max(0.5, math.cos(nose)))
        if seen > 90.0:
            return self._fresh(now)                     # the map jumped (a menu, a cut): not a speed
        if self.value is not None:                      # a car cannot gain or lose more than about 12 m/s in a second
            seen = float(np.clip(seen, self.value - 12 * dt - 1.5, self.value + 12 * dt + 1.5))
        self._looks = (self._looks + [seen])[-7:]
        self.value = float(np.median(self._looks))
        self._seen_at = now
        return self.value

    def _fresh(self, now: float) -> float | None:
        if now - self._seen_at > 1.5:
            self.value, self._looks = None, []
        return self.value


def pedals(speed: float, target: float, most_gas: float = 1.0, steer: float = 0.0) -> tuple[float, float]:
    """(gas, brake), each 0..1, to bring the car from `speed` to `target` (m/s). `steer` is the wheel, -1..1."""
    short = target - speed
    if short < -1.0:
        return 0.0, float(np.clip(0.12 * (-short - 1.0) + 0.08, 0.0, 0.9))
    if short < 0.0:
        return 0.0, 0.0                                                             # a little fast: just lift
    gas = 0.18 + 0.05 * short
    if speed < 2.0:
        gas = min(gas, 0.35)                # pulling away: gently, or a strong car spins its wheels
    gas = min(gas, 0.6 - 0.3 * abs(steer))  # and less with the wheel turned (0.5 of gas at full lock span it round on the spot)
    return float(np.clip(gas, 0.0, most_gas)), 0.0


class Driver:
    """The route made into steering and a speed to hold, one live game picture at a time."""

    def __init__(self) -> None:
        self.plan, self.speed = Plan(), None
        self._speedo = Speed()
        self._at, self._seen_at = None, -1e9
        self.map: np.ndarray | None = None     # the minimap as last cut out (for the flight recorder)

    def act(self, picture: np.ndarray, now: float) -> Plan:
        """`picture` is the game picture (any size), `now` a clock in seconds. .seen says whether there is a route."""
        self.map = M.crop(picture)
        arrow = M.arrow_in(picture.shape)
        seen = plan(self.map, arrow, self.speed, self.plan.steer if self.plan.seen else 0.0)
        self.speed = self._speedo.take(self.map, arrow, seen.heading if seen.seen else (M.heading(self.map, arrow) or 0.0), now)
        step = 0.2 if self._at is None else min(0.2, max(0.0, now - self._at))
        self._at = now
        if seen.seen and abs(seen.side) <= MAX_OFF:
            was = self.plan.steer if self.plan.seen else seen.steer
            seen.steer = was + (1 - math.exp(-step / SMOOTH)) * (seen.steer - was)
            if self.plan.seen:   # the limit drops at once but only rises 6 m/s in a second: one noisy look must not release the brake
                seen.limit = min(seen.limit, self.plan.limit + 6.0 * step)
            self.plan, self._seen_at = seen, now
        elif now - self._seen_at > HOLD:
            self.plan = Plan()
        return self.plan
