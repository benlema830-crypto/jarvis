"""The trained driving model at play time: the latest frame in, steering, gas and brake out, in a few milliseconds.

The frame is put through exactly what a recorded frame went through before the trainer saw it (the recorder's
size and JPEG compression, then the crop to the game picture), so the model sees at play time what it learned from.
"""
from __future__ import annotations

import collections
import json
import pathlib
import time

import cv2
import numpy as np

# Nothing heavy is imported up here: the pilot asks available() before it decides to load the model at all.
MODEL = pathlib.Path(__file__).resolve().parent.parent / "data" / "gamepilot" / "models" / "drive.pt"
FORMAT = 2            # of drive.pt and drive.json; the first small network of 2026-11-30 was 1
GOOD_ENOUGH = 0.2     # may drive when it explains this share of the owner's steering on driving it never saw
LOOK_EVERY, LOOKS, CLOSE = 1.0, 90, 6   # picture check: a grey frame a second, 90 kept; edges within 6 pixels are "the same"


def may_drive(meta: dict) -> bool:
    """The gate: only this kind of model, and only one that passed on driving it never saw.

    The first trainer's rule was "beat always doing the owner's average by a fifth". That is kept, measured on
    squared error (the share of the steering explained) instead of plain error: the owner steers in taps, and on
    plain error a model that never steers scores well.
    """
    try:
        return meta["format"] == FORMAT and float(meta["scores"]["steer_explained"]) >= GOOD_ENOUGH
    except (KeyError, TypeError, ValueError):
        return False


class DrivePolicy:
    def __init__(self) -> None:
        import torch

        from .drivenet import RECORD_SIZE, Eyes, Head, drive

        self.torch, self.drive = torch, drive
        self.dev = "cuda" if torch.cuda.is_available() else "cpu"
        meta = json.loads(MODEL.with_suffix(".json").read_text())
        w, h = RECORD_SIZE
        x0, y0, x1, y1 = meta["picture"]
        self.picture = (round(x0 * w), round(y0 * h), round(x1 * w), round(y1 * h))  # where the game is in the frame
        self.eyes = Eyes(self.dev)
        self.head = Head().to(self.dev)
        self.head.load_state_dict(torch.load(MODEL, map_location=self.dev)["head"])
        self.head.eval()
        with torch.no_grad():  # the first run is slow (hundreds of ms); take it here, not on the road
            x0, y0, x1, y1 = self.picture
            self.head(self.eyes(torch.zeros((1, y1 - y0, x1 - x0, 3), dtype=torch.uint8, device=self.dev)))
        self._grays: collections.deque = collections.deque(maxlen=LOOKS)
        self._shape, self._last_look, self._last_check, self._candidate, self._seen = None, 0.0, 0.0, None, 0

    @staticmethod
    def available() -> bool:
        """Only a model that passed the trainer's check on driving it never saw may drive."""
        meta = MODEL.with_suffix(".json")
        if not (MODEL.exists() and meta.exists()):
            return False
        try:
            return may_drive(json.loads(meta.read_text()))
        except ValueError:
            return False

    def _watch_picture(self, small: np.ndarray, shape: tuple, now: float) -> None:
        """Notice when the game picture is somewhere else than in the recordings (the window was resized, the
        browser went full screen). The place only changes after three checks in a row agree on a new one."""
        from .drivenet import find_picture

        if shape != self._shape:  # another window size: what was seen so far no longer applies
            self._shape, self._candidate, self._seen = shape, None, 0
            self._grays.clear()
        if now - self._last_look < LOOK_EVERY:
            return
        self._last_look = now
        self._grays.append(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY))
        if len(self._grays) < 30 or now - self._last_check < 10.0:
            return
        self._last_check = now
        found = find_picture(np.stack(self._grays))
        same = lambda a, b: a is not None and b is not None and max(abs(p - q) for p, q in zip(a, b)) <= CLOSE  # noqa: E731
        if found is None or same(found, self.picture):
            self._candidate, self._seen = None, 0
        elif same(found, self._candidate):
            self._seen += 1
            if self._seen >= 3:
                print(f"driving model: the game picture moved to x {found[0]}-{found[2]}, y {found[1]}-{found[3]}", flush=True)
                self.picture, self._candidate, self._seen = found, None, 0
        else:
            self._candidate, self._seen = found, 1

    def act(self, frame_bgr: np.ndarray) -> tuple[float, float, float]:
        """(steer -1..1, gas 0..1, brake 0..1) for this frame."""
        from .drivenet import as_recorded

        small = as_recorded(frame_bgr)
        self._watch_picture(small, frame_bgr.shape, time.perf_counter())
        x0, y0, x1, y1 = self.picture
        pic = self.torch.from_numpy(np.ascontiguousarray(small[y0:y1, x0:x1])).to(self.dev).unsqueeze(0)
        with self.torch.no_grad():
            s, g, b = self.drive(self.head(self.eyes(pic)))[0].tolist()
        return s, g, b
