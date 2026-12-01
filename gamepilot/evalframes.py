"""Run the director over saved GTA VI frames and score it, so a change to it can be compared.

    python -m gamepilot.evalframes            # the frames in data/gamepilot/footage/evalset.txt
"""
from __future__ import annotations

import pathlib
import statistics

import cv2

from . import director

FOOTAGE = pathlib.Path(__file__).resolve().parent.parent / "data" / "gamepilot" / "footage"
# Labelled by eye from the contact sheet on 2026-11-30: situation, and steers that would be wrong ("" = any is fine).
LABELS = {
    "c1-02.jpg": ("", ""), "c1-05.jpg": ("driving", ""), "c1-08.jpg": ("driving", ""), "c1-11.jpg": ("on_foot", ""),
    "c2-02.jpg": ("on_foot", ""), "c2-05.jpg": ("on_foot", ""), "c2-08.jpg": ("on_foot", ""), "c2-11.jpg": ("driving", "hard_left hard_right"),
    "c3-02.jpg": ("driving", ""), "c3-05.jpg": ("driving", "left hard_left"), "c3-08.jpg": ("driving", "hard_left hard_right"),
    "c3-11.jpg": ("driving", ""), "c4-02.jpg": ("on_foot", ""), "c4-05.jpg": ("driving", "straight"),
    "c4-08.jpg": ("driving", "hard_left hard_right"), "c4-11.jpg": ("driving", "hard_left hard_right"),
}


def main() -> int:
    goal = "Explore the city: keep moving along roads and paths without crashing or hurting anyone."
    right = total = bad_steer = steer_checked = 0
    times = []
    for name, (situation, wrong_steers) in LABELS.items():
        frame = cv2.imread(str(FOOTAGE / "frames" / name))
        try:
            c, t = director.decide(frame, goal, [])
        except Exception as e:
            print(f"{name}: failed: {e}")
            total += 1
            continue
        times.append(t["total"])
        mark = ""
        if situation:
            total += 1
            ok = c.situation == situation
            right += ok
            mark = "ok " if ok else f"WRONG (is {situation}) "
        if wrong_steers and c.situation == "driving":
            steer_checked += 1
            if c.steer in wrong_steers.split():
                bad_steer += 1
                mark += "BAD STEER "
        print(f"{name} {t['total']:.2f}s {mark}{c.line()}")
    print(f"\nsituation right: {right}/{total}   bad steers: {bad_steer}/{steer_checked}   "
          f"decision time: median {statistics.median(times):.2f}s, worst {max(times):.2f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
