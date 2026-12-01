"""How long from a button press to the picture changing (console + stream + capture, end to end).

Flicks the camera stick and times the first frame that differs from the still picture by more than
the scene's own idle movement. Run it with the game on screen, standing still, in a quiet spot.

    python -m gamepilot.latency            # camera flick (in a game)
    python -m gamepilot.latency --dpad     # d-pad right/left (on the Xbox home screen)
"""
from __future__ import annotations

import argparse
import statistics
import time

import cv2
import numpy as np

from . import capture
from .pad import Pad


def _small(frame: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(cv2.resize(frame, (160, 90), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY).astype(np.int16)


def _diff(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.abs(a - b).mean())


def measure(grab: capture.Grabber, act, undo, tries: int = 12, timeout: float = 1.0) -> list[float]:
    times: list[float] = []
    for _ in range(tries):
        time.sleep(0.8)
        ref = _small(grab.grab())
        noise, end = 0.0, time.perf_counter() + 0.4
        while time.perf_counter() < end:  # how much the picture moves by itself
            noise = max(noise, _diff(ref, _small(grab.grab())))
        ref = _small(grab.grab())
        threshold = max(3.0, noise * 2.5)
        t0 = time.perf_counter()
        act()
        hit = None
        while time.perf_counter() - t0 < timeout:
            if _diff(ref, _small(grab.grab())) > threshold:
                hit = time.perf_counter() - t0
                break
        undo()
        if hit is not None:
            times.append(hit)
    return times


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dpad", action="store_true")
    ap.add_argument("--title", default=capture.STREAM_TITLES)
    a = ap.parse_args()
    win = capture.find_window(a.title)
    if not win:
        print("the stream window is not open")
        return 1
    hwnd, title = win
    if not capture.is_foreground(hwnd):
        print(f"'{title}' is not in front, so it would not pass the controller on. Click it and run again.")
        return 1
    from .padserver import RemotePad

    pad = RemotePad() if RemotePad.available() else Pad()  # the controller the game already knows, when there is one
    grab = capture.Grabber(capture.client_rect(hwnd))
    print(f"capture: {grab.benchmark(1.0):.0f} frames a second, so each reading is good to about {1000 / grab.benchmark(0.5):.0f} ms")
    if a.dpad:
        flip = {"dir": "right"}

        def act():
            pad.press(flip["dir"])

        def undo():
            pad.release(flip["dir"])
            flip["dir"] = "left" if flip["dir"] == "right" else "right"
    else:
        flip = {"x": 1.0}

        def act():
            pad.set(rx=flip["x"])

        def undo():
            pad.set(rx=0.0)
            flip["x"] = -flip["x"]

    times = measure(grab, act, undo)
    pad.neutral()
    if not times:
        print("the picture never changed: is the game taking the controller?")
        return 1
    ms = sorted(t * 1000 for t in times)
    print(f"press to picture: median {statistics.median(ms):.0f} ms, best {ms[0]:.0f}, worst {ms[-1]:.0f} ({len(ms)} of 12 flicks seen)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
