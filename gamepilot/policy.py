"""The trained driving model at play time: the latest frame in, steering, gas and brake out, in a few milliseconds.

The frame is put through exactly what a recorded frame went through before the trainer saw it (the recorder's
size and JPEG compression, then the crop to the game picture), so the model sees at play time what it learned from.
"""
from __future__ import annotations

import json
import pathlib
import time

import numpy as np

from .picture import RECORD_SIZE, PictureWatch

# Nothing heavy is imported up here: the pilot asks available() before it decides to load the model at all.
MODEL = pathlib.Path(__file__).resolve().parent.parent / "data" / "gamepilot" / "models" / "drive.pt"
FORMAT = 2            # of drive.pt and drive.json; the first small network of 2026-11-30 was 1
GOOD_ENOUGH = 0.2     # may drive when it explains this share of the owner's steering on driving it never saw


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
    def __init__(self, watch: PictureWatch | None = None) -> None:
        import torch

        from .drivenet import Eyes, Head, drive

        self.torch, self.drive = torch, drive
        self.dev = "cuda" if torch.cuda.is_available() else "cpu"
        if watch is None:  # start from where the game picture was in the latest recording
            meta = json.loads(MODEL.with_suffix(".json").read_text())
            w, h = RECORD_SIZE
            x0, y0, x1, y1 = meta["picture"]
            watch = PictureWatch((x0 * w, y0 * h, x1 * w, y1 * h))
        self.watch = watch
        self.eyes = Eyes(self.dev)
        self.head = Head().to(self.dev)
        self.head.load_state_dict(torch.load(MODEL, map_location=self.dev)["head"])
        self.head.eval()
        with torch.no_grad():  # the first run is slow (hundreds of ms); take it here, not on the road
            x0, y0, x1, y1 = self.watch.recorded()
            self.head(self.eyes(torch.zeros((1, y1 - y0, x1 - x0, 3), dtype=torch.uint8, device=self.dev)))

    @property
    def picture(self) -> tuple[int, int, int, int]:
        return self.watch.recorded()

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

    def act(self, frame_bgr: np.ndarray) -> tuple[float, float, float]:
        """(steer -1..1, gas 0..1, brake 0..1) for this frame."""
        from .drivenet import as_recorded

        self.watch.update(frame_bgr, time.perf_counter())
        small = as_recorded(frame_bgr)
        x0, y0, x1, y1 = self.watch.recorded()
        pic = self.torch.from_numpy(np.ascontiguousarray(small[y0:y1, x0:x1])).to(self.dev).unsqueeze(0)
        with self.torch.no_grad():
            s, g, b = self.drive(self.head(self.eyes(pic)))[0].tolist()
        return s, g, b
