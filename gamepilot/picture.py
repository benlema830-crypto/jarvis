"""Where the game picture is inside the captured browser window, found and kept up to date. No heavy imports.

The browser's toolbar and the black bars beside the stream never change; the game does. So the picture is the
block of rows and columns that vary over time. The trainer uses this on a whole recording, the pilot on the last
minute and a half of play.
"""
from __future__ import annotations

import collections

import cv2
import numpy as np

RECORD_SIZE = (384, 216)   # width, height of a recorded frame (recorder.SIZE); picture places are in these pixels
STILL = 3.0                # a row or column that varies less than this (grey levels) is not the game
# Where the picture was in both recordings of 2026-11-30 (Edge, xbox.com/remoteplay, window maximised): x0, y0, x1, y1.
USUAL = (17.0, 12.0, 367.0, 216.0)
LOOK_EVERY, LOOKS, CLOSE = 1.0, 90, 6.0   # a grey frame a second, 90 kept; edges within 6 pixels are "the same place"
FINE = 2                   # the watch works at this many times the recorded size, so its edges are good to half a pixel


def find_picture(grays: np.ndarray) -> tuple[int, int, int, int] | None:
    """Where the game picture is inside the captured window: (x0, y0, x1, y1), end-exclusive.

    `grays` is a stack of grey frames spread over time (N x height x width). None when nothing moves enough to
    tell (a menu, a paused game).

    Measured on the first recording: rows and columns outside the picture vary by under 2.3 grey levels, the
    picture's own edge by 9 or more, its inside by 17 to 59. A bar relative to the busiest rows was tried first
    and cut the quiet bottom of the picture off in half of all 30-second stretches; the fixed one did not.
    """
    if len(grays) < 8:
        return None
    sd = np.asarray(grays, np.float32).std(0)

    def span(v: np.ndarray) -> tuple[int, int] | None:
        live = v > STILL
        best, start = None, None
        for i, on in enumerate(list(live) + [False]):   # the longest unbroken run
            if on and start is None:
                start = i
            elif not on and start is not None:
                if best is None or i - start > best[1] - best[0]:
                    best = (start, i)
                start = None
        return best

    ys, xs = span(sd.mean(1)), span(sd.mean(0))
    if not ys or not xs:
        return None
    h, w = sd.shape
    if ys[1] - ys[0] < 0.5 * h or xs[1] - xs[0] < 0.5 * w:
        return None
    return xs[0], ys[0], xs[1], ys[1]


class PictureWatch:
    """Keeps track of where the game picture is while the pilot plays.

    It starts from where the picture was in the recordings and moves only after three checks in a row agree on a
    new place (the window was resized, the browser went full screen). `picture` is in recorded-frame pixels.
    """

    def __init__(self, start: tuple[float, float, float, float] = USUAL) -> None:
        self.picture = tuple(float(v) for v in start)
        self._grays: collections.deque = collections.deque(maxlen=LOOKS)
        self._shape, self._last_look, self._last_check, self._candidate, self._seen = None, -1e9, -1e9, None, 0

    def update(self, frame_bgr: np.ndarray, now: float) -> None:
        """Call with every live frame; it only looks once a second."""
        if frame_bgr.shape != self._shape:  # another window size: what was seen so far no longer applies
            self._shape, self._candidate, self._seen = frame_bgr.shape, None, 0
            self._grays.clear()
        if now - self._last_look < LOOK_EVERY:
            return
        self._last_look = now
        small = cv2.resize(frame_bgr, (RECORD_SIZE[0] * FINE, RECORD_SIZE[1] * FINE), interpolation=cv2.INTER_AREA)
        self._grays.append(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY))
        if len(self._grays) < 30 or now - self._last_check < 10.0:
            return
        self._last_check = now
        found = find_picture(np.stack(self._grays))
        if found is not None:
            found = tuple(v / FINE for v in found)
        same = lambda a, b: a is not None and b is not None and max(abs(p - q) for p, q in zip(a, b)) <= CLOSE  # noqa: E731
        if found is None or same(found, self.picture):
            self._candidate, self._seen = None, 0
        elif same(found, self._candidate):
            self._seen += 1
            if self._seen >= 3:
                print(f"the game picture moved to x {found[0]:.0f}-{found[2]:.0f}, y {found[1]:.0f}-{found[3]:.0f}", flush=True)
                self.picture, self._candidate, self._seen = found, None, 0
        else:
            self._candidate, self._seen = found, 1

    def cut(self, frame_bgr: np.ndarray) -> np.ndarray:
        """The game picture out of a live frame of any size."""
        h, w = frame_bgr.shape[:2]
        x0, y0, x1, y1 = self.picture
        return frame_bgr[round(y0 * h / RECORD_SIZE[1]):round(y1 * h / RECORD_SIZE[1]), round(x0 * w / RECORD_SIZE[0]):round(x1 * w / RECORD_SIZE[0])]

    def recorded(self) -> tuple[int, int, int, int]:
        """The place as whole recorded-frame pixels (what the driving model's crop uses)."""
        x0, y0, x1, y1 = self.picture
        return round(x0), round(y0), round(x1), round(y1)
