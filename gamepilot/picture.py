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


def quick_picture(gray: np.ndarray, frame_shape: tuple) -> tuple[float, float, float, float] | None:
    """The picture's place from ONE grey frame, in that frame's pixels, or None when it cannot be told.

    The stream is a 16:9 picture that sits on the bottom edge of the page with equal black bars left and right
    (a maximised window), or fills everything (full screen). So the bars give the width and 16:9 gives the height.
    `frame_shape` is the live frame's real size, for the proportions. A black screen, or bars that are not
    equal (a dark night scene at one edge), give None.
    """
    h, w = gray.shape
    dark = (gray < 12).mean(0) > 0.75                    # a bar column: mostly black (the toolbar is above it, a panel may sit on it)

    def bar(cols: np.ndarray) -> int:
        """How far the black bar reaches in from this edge. The outermost pixels may be the window's own border."""
        start = next((i for i in range(max(2, round(0.02 * w))) if cols[i]), None)
        if start is None:
            return 0
        rest = cols[start:]
        return w if rest.all() else start + int(np.argmin(rest))

    left, right = bar(dark), bar(dark[::-1])
    if left < 0.02 * w and right < 0.02 * w:
        left = right = 0                                 # full screen; a sliver of dark scenery at the edge is not a bar
    if left + right > 0.5 * w or abs(left - right) > 0.015 * w:
        return None
    wide = (w - left - right) / w * frame_shape[1]       # the picture's real width in screen pixels
    tall = wide * 9 / 16 / frame_shape[0] * h            # its height in this grey frame's rows
    if tall > h * 1.01:
        return None                                      # bars above and below instead: not a layout seen so far
    return float(left), float(max(0.0, h - tall)), float(w - right), float(h)


class PictureWatch:
    """Keeps track of where the game picture is while the pilot plays.

    Two ways of telling. The quick one reads the black bars off single frames and is believed when three in a row
    agree (a second and a half): going full screen is picked up at once. The slow one finds the part of the
    window that changes over the last minute and a half, and takes three agreeing checks; it covers layouts the
    quick one cannot read. `picture` is in recorded-frame pixels; `sure` says whether either has confirmed it
    for the window as it is now, and until then nothing should be steered by positions inside the picture.
    """

    def __init__(self, start: tuple[float, float, float, float] = USUAL) -> None:
        self.picture = tuple(float(v) for v in start)
        self.sure = False
        self._grays: collections.deque = collections.deque(maxlen=LOOKS)
        self._quick: collections.deque = collections.deque(maxlen=3)
        self._shape, self._last_look, self._last_check, self._candidate, self._seen = None, -1e9, -1e9, None, 0
        self._last_gray = -1e9

    def update(self, frame_bgr: np.ndarray, now: float) -> None:
        """Call with every live frame; it only looks once a second."""
        if frame_bgr.shape != self._shape:  # another window size: what was seen so far no longer applies
            self._shape, self._candidate, self._seen, self.sure = frame_bgr.shape, None, 0, False
            self._grays.clear()
            self._quick.clear()
        if now - self._last_look < (LOOK_EVERY if self.sure else LOOK_EVERY / 2):
            return
        self._last_look = now
        gray = cv2.cvtColor(cv2.resize(frame_bgr, (RECORD_SIZE[0] * FINE, RECORD_SIZE[1] * FINE), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
        same = lambda a, b: a is not None and b is not None and max(abs(p - q) for p, q in zip(a, b)) <= CLOSE  # noqa: E731

        quick = quick_picture(gray, frame_bgr.shape)
        self._quick.append(tuple(v / FINE for v in quick) if quick else None)
        agreed = len(self._quick) == 3 and all(same(q, self._quick[0]) for q in self._quick)
        if agreed:
            if not same(self._quick[-1], self.picture):
                self._moved(self._quick[-1])
            self.sure = True

        if now - self._last_gray >= LOOK_EVERY:
            self._last_gray = now
            self._grays.append(gray)
        if agreed or len(self._grays) < 30 or now - self._last_check < 10.0:
            return      # the quick way is certain, or there is not enough to go on yet
        self._last_check = now
        found = find_picture(np.stack(self._grays))
        if found is not None:
            found = tuple(v / FINE for v in found)
        if found is None:
            self._candidate, self._seen = None, 0
        elif same(found, self.picture):
            self._candidate, self._seen, self.sure = None, 0, True
        elif same(found, self._candidate):
            self._seen += 1
            if self._seen >= 3:
                self._moved(found)
                self._candidate, self._seen, self.sure = None, 0, True
        else:
            self._candidate, self._seen = found, 1

    def _moved(self, to: tuple) -> None:
        print(f"the game picture is at x {to[0]:.0f}-{to[2]:.0f}, y {to[1]:.0f}-{to[3]:.0f} of {RECORD_SIZE[0]} x {RECORD_SIZE[1]}", flush=True)
        self.picture = tuple(float(v) for v in to)

    def cut(self, frame_bgr: np.ndarray) -> np.ndarray:
        """The game picture out of a live frame of any size."""
        h, w = frame_bgr.shape[:2]
        x0, y0, x1, y1 = self.picture
        return frame_bgr[round(y0 * h / RECORD_SIZE[1]):round(y1 * h / RECORD_SIZE[1]), round(x0 * w / RECORD_SIZE[0]):round(x1 * w / RECORD_SIZE[0])]

    def recorded(self) -> tuple[int, int, int, int]:
        """The place as whole recorded-frame pixels (what the driving model's crop uses)."""
        x0, y0, x1, y1 = self.picture
        return round(x0), round(y0), round(x1), round(y1)
