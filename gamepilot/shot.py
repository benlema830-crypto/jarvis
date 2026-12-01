"""Save a picture of a window (or of a monitor) to a file, for looking at what the pilot sees.

    python -m gamepilot.shot out.jpg                # the stream window
    python -m gamepilot.shot out.jpg --title Xbox   # a window by title
    python -m gamepilot.shot out.jpg --screen       # the primary monitor
"""
from __future__ import annotations

import argparse

import cv2
import numpy as np

from . import capture


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--title", default=capture.STREAM_TITLES)
    ap.add_argument("--screen", action="store_true")
    ap.add_argument("--width", type=int, default=1280)
    a = ap.parse_args()
    if a.screen:
        region, label = {"left": 0, "top": 0, "width": 2560, "height": 1440}, "primary monitor"
    else:
        win = capture.find_window(a.title)
        if not win:
            print("no window matches", a.title)
            return 1
        region, label = capture.client_rect(win[0]), f"'{win[1]}' in front={capture.is_foreground(win[0])}"
    frame = np.ascontiguousarray(capture.Grabber(region).grab())
    h, w = frame.shape[:2]
    if w > a.width:
        frame = cv2.resize(frame, (a.width, round(h * a.width / w)), interpolation=cv2.INTER_AREA)
    cv2.imwrite(a.out, frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
    print(f"{label} {region} -> {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
