"""See traffic: cars, trucks, buses, motorbikes, bicycles and people in the game picture, and slow down for
whatever is in the car's way.

Two parts. `Eyes` is an object detector (YOLO11, trained by Ultralytics on everyday photographs; GTA VI looks
enough like them that it finds the game's vehicles and people). `judge` is plain geometry on its boxes: which of
them stand in the strip of road the car is about to drive over, how near the nearest one is, and from that how
much gas is allowed and how hard to brake.

It only slows and stops. It does not steer around anything, and it knows nothing of traffic lights or signs.
Positions were measured on the recordings of 2026-11-30 (see README.md); everything is in shares of the game
picture, so it holds at any size.
"""
from __future__ import annotations

import os
import pathlib
from dataclasses import dataclass, field

import numpy as np

MODELS = pathlib.Path(__file__).resolve().parent.parent / "data" / "gamepilot" / "models"
WEIGHTS = "yolo11m.pt"            # 40 MB, fetched once; 8 ms a frame on the RTX 5070 Ti
KINDS = {0: "person", 1: "bicycle", 2: "car", 3: "motorcycle", 5: "bus", 7: "truck"}   # the detector's numbers for them

# With the camera behind the car (measured over 26,000 recorded driving frames):
OWN = (0.385, 0.525, 0.615, 0.82)  # the player's own car: left, top, right, bottom
HORIZON = 0.425                    # where far-off things stand
# How tall each kind is next to a car's width (1.9 m), for judging distance from size: a thing as tall as this
# share of the picture is as far from the camera as the player's own car.
PICTURE_SHAPE = 204 / 350          # the picture's height over its width
TALL = {"person": 1.75, "bicycle": 1.6, "motorcycle": 1.5, "car": 1.45, "bus": 3.2, "truck": 3.0}
CAR_WIDE = 1.9

# "How near" is a ratio: 1 = level with the player's car, 2 = twice as far from the camera, and so on. The camera
# rides about 6 m behind the car, so 2 is roughly a car length ahead and 5 about 25 m.
STOP, EASE, WATCH = 2.3, 3.4, 5.5  # nearer than STOP: full brake. Up to EASE: off the gas, some brake. Up to WATCH: little gas.
LANE = 1.25                        # the strip is this many car widths wide
SWING = 0.12                       # how far the strip's far end swings sideways at full steering lock


@dataclass
class Thing:
    kind: str
    sure: float
    x0: float
    y0: float
    x1: float
    y1: float
    near: float = 99.0             # filled in by judge()
    in_way: bool = False


@dataclass
class Traffic:
    brake: float = 0.0             # 0..1 to put on the brake
    gas: float = 1.0               # the most gas allowed, as a share of what the driver wanted
    near: float = 99.0             # the nearest thing in the way (the ratio above); 99 = nothing
    what: str = ""                 # what that thing is
    things: list = field(default_factory=list)
    at: float = 0.0                # when this was seen (the pilot's clock)


def own_car(things: list[Thing]) -> list[Thing]:
    """The player's own car among the things seen. The detector often boxes it twice (as a car and as a motorbike,
    or the whole and a part), so this is every vehicle that covers the spot where the car always is, and every
    box that lies mostly inside the car's usual place."""
    cx, cy = (OWN[0] + OWN[2]) / 2, (OWN[1] + OWN[3]) / 2 + 0.03
    mine = []
    for t in things:
        covers = t.kind != "person" and t.x0 < cx < t.x1 and t.y0 < cy < t.y1 and t.x1 - t.x0 > 0.12
        inside = max(0.0, min(t.x1, OWN[2]) - max(t.x0, OWN[0])) * max(0.0, min(t.y1, OWN[3] + 0.05) - max(t.y0, OWN[1]))
        low = (t.y0 + t.y1) / 2 > OWN[1] + 0.05   # a vehicle just ahead reaches down to the car's roof, but its middle is above it
        if covers or (low and inside > 0.6 * (t.x1 - t.x0) * (t.y1 - t.y0)):
            mine.append(t)
    return mine


def how_near(t: Thing) -> float:
    """How far a thing is from the camera, against the player's own car (1 = level with it)."""
    by_ground = (OWN[3] - HORIZON) / max(t.y1 - HORIZON, 0.01)       # where it stands on the road
    by_size = (OWN[2] - OWN[0]) * TALL[t.kind] / CAR_WIDE / PICTURE_SHAPE / max(t.y1 - t.y0, 0.01)   # how tall it looks
    hidden = t.y1 >= OWN[1] - 0.03 and t.x0 < OWN[2] and t.x1 > OWN[0] and t.y0 < OWN[1]
    if hidden and t.kind not in ("person", "bicycle", "motorcycle"):
        # Its wheels are behind the player's car, so where it "stands" and how tall it looks are both cut short.
        # Its width is not: a vehicle as wide in the picture as the player's car is level with it.
        return float(max(1.0, min(by_size, (OWN[2] - OWN[0]) / max(t.x1 - t.x0, 0.01))))
    return float(max(1.0, min(by_ground, by_size)))


def judge(things: list[Thing], steer: float = 0.0) -> Traffic:
    """What the traffic calls for. `things` is everything the detector found (the player's car included; it is
    taken out here), `steer` the current steering -1..1, which bends the strip of road that is looked at."""
    mine = own_car(things)
    out = Traffic(things=things)
    for t in things:
        if any(t is m for m in mine) or t.y1 > 0.97 and t.y0 > OWN[1]:   # the player's car, or something already beside or behind it
            continue
        t.near = how_near(t)
        middle = 0.5 + SWING * steer * (1 - 1 / t.near)
        half = (OWN[2] - OWN[0]) / 2 * LANE / t.near
        over = min(t.x1, middle + half) - max(t.x0, middle - half)   # how much of the strip it covers
        t.in_way = over > 0.3 * min(2 * half, t.x1 - t.x0)
        if t.in_way and t.near < out.near:
            out.near, out.what = t.near, t.kind
    if out.near < STOP:
        out.brake, out.gas = 1.0, 0.0
    elif out.near < EASE:
        out.brake, out.gas = 0.35 * (EASE - out.near) / (EASE - STOP), 0.0
    elif out.near < WATCH:
        out.gas = 0.35 + 0.65 * (out.near - EASE) / (WATCH - EASE)
    return out


class Eyes:
    """The detector. Loaded once; `see` takes the game picture and returns the things in it."""

    def __init__(self) -> None:
        os.environ.setdefault("YOLO_AUTOINSTALL", "False")   # it must never install packages by itself
        from ultralytics import YOLO, settings

        if settings.get("sync", True):
            settings.update({"sync": False})                 # no usage reports to Ultralytics
        MODELS.mkdir(parents=True, exist_ok=True)
        self.net = YOLO(str(MODELS / WEIGHTS))               # a first run downloads the weights to that place
        self.see(np.zeros((360, 640, 3), np.uint8))          # the slow first run happens now, not on the road

    def see(self, picture: np.ndarray) -> list[Thing]:
        r = self.net.predict(picture, imgsz=640, conf=0.3, verbose=False, classes=list(KINDS))[0].boxes
        return [Thing(KINDS[int(c)], float(p), *(float(v) for v in xy)) for c, p, xy in zip(r.cls, r.conf, r.xyxyn)]


HOLD = 0.5   # seconds a call for braking or less gas stays in force after the thing was last seen in the way


class Steady:
    """Takes the flicker out: the detector misses a thing for a frame now and then, and a brake that comes and
    goes ten times a second is worse than none. Braking starts at once and is kept for HOLD after the last call."""

    def __init__(self) -> None:
        self._calls: list[tuple[float, float, float]] = []   # (when, brake, gas)

    def take(self, seen: Traffic, now: float) -> Traffic:
        self._calls = [c for c in self._calls if now - c[0] <= HOLD] + [(now, seen.brake, seen.gas)]
        seen.brake, seen.gas, seen.at = max(c[1] for c in self._calls), min(c[2] for c in self._calls), now
        return seen
