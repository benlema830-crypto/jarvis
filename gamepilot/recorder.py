"""Record the owner driving: the picture and what their controller is doing, 20 times a second.

The owner's controller has to be connected to this PC (USB or Bluetooth) and they play through the stream,
so both halves are here. Each session is a folder in data/gamepilot/recordings with small JPEG frames and
actions.csv (one row per frame). This is the training data for the fast driving model.

    python -m gamepilot.recorder            # F8 pauses and resumes, F9 ends (F10 and F12 too, but not in a browser:
                                            # F10 takes the focus off the stream page, F12 opens the developer tools)
    python -m gamepilot.recorder --check    # only say which controllers are visible
"""
from __future__ import annotations

import argparse
import csv
import pathlib
import time

import cv2
import win32api

from . import capture, xinput

OUT = pathlib.Path(__file__).resolve().parent.parent / "data" / "gamepilot" / "recordings"
SIZE = (384, 216)
VK_F8, VK_F9, VK_F10, VK_F12 = 0x77, 0x78, 0x79, 0x7B
END_KEYS = (VK_F9, VK_F12)


def active(s: dict | None) -> bool:
    return bool(s) and (s["buttons"] != 0 or max(abs(s["lx"]), abs(s["ly"]), abs(s["rx"]), abs(s["ry"]), s["lt"], s["rt"]) > 0.25)


def find_owner_slot(wait: float) -> int | None:
    """The slot someone is actually using. Jarvis's idle virtual controller never qualifies."""
    end = time.perf_counter() + wait
    while time.perf_counter() < end:
        for slot in xinput.connected():
            if active(xinput.read(slot)):
                return slot
        time.sleep(0.02)
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--hz", type=float, default=20.0)
    ap.add_argument("--title", default=capture.STREAM_TITLES)
    a = ap.parse_args()

    slots = xinput.connected()
    print(f"controllers this PC can see: {slots}")
    if a.check:
        return 0
    print("Press any button or move a stick on YOUR controller so I know which one is yours (60 s)...", flush=True)
    slot = find_owner_slot(60)
    if slot is None:
        print("No controller input seen. Is your controller connected to this PC (not only the Xbox)?")
        return 1
    win = capture.find_window(a.title)
    if not win:
        print("the stream window is not open")
        return 1
    hwnd = win[0]
    folder = OUT / time.strftime("%Y%m%d-%H%M%S")
    (folder / "frames").mkdir(parents=True)
    grab = capture.Grabber(capture.client_rect(hwnd))
    print(f"recording your controller (slot {slot}) to {folder}\nF8 pauses, F9 ends.", flush=True)

    n, paused, keys, t_start, last_note, step = 0, False, dict.fromkeys((VK_F8, VK_F9, VK_F10, VK_F12), False), time.time(), time.time(), 1 / a.hz
    with (folder / "actions.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["t", "frame", "lx", "ly", "rx", "ry", "lt", "rt", "buttons"])
        nxt = time.perf_counter()
        while True:
            stop = False
            for vk in keys:
                down = bool(win32api.GetAsyncKeyState(vk) & 0x8000)
                if down and not keys[vk]:
                    if vk in END_KEYS:
                        stop = True
                    else:
                        paused = not paused
                        print("paused" if paused else "recording", flush=True)
                keys[vk] = down
            if stop:
                break
            s = xinput.read(slot)
            if s is None:
                print("your controller disconnected; ending")
                break
            if not paused and capture.is_foreground(hwnd):
                frame = cv2.resize(grab.grab(), SIZE, interpolation=cv2.INTER_AREA)
                name = f"{n:07d}.jpg"
                cv2.imwrite(str(folder / "frames" / name), frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
                w.writerow([f"{time.time():.3f}", name, f"{s['lx']:.3f}", f"{s['ly']:.3f}", f"{s['rx']:.3f}", f"{s['ry']:.3f}",
                            f"{s['lt']:.3f}", f"{s['rt']:.3f}", s["buttons"]])
                n += 1
            if time.time() - last_note > 30:
                last_note = time.time()
                f.flush()
                print(f"{n} frames, {n / a.hz / 60:.1f} minutes of driving recorded", flush=True)
            nxt += step
            time.sleep(max(0.0, nxt - time.perf_counter()))
    print(f"saved {n} frames ({n / a.hz / 60:.1f} minutes) in {folder} after {(time.time() - t_start) / 60:.1f} minutes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
