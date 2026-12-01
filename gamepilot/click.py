"""Click a point inside a window (client pixels), for getting the Remote Play picture started.

    python -m gamepilot.click --title "^XBOX$" 849 364
"""
from __future__ import annotations

import argparse
import time

import win32api
import win32con
import win32gui

from . import capture


def click(hwnd: int, x: int, y: int) -> None:
    sx, sy = win32gui.ClientToScreen(hwnd, (x, y))
    try:
        win32gui.SetForegroundWindow(hwnd)
    except Exception:
        pass
    time.sleep(0.15)
    win32api.SetCursorPos((sx, sy))
    time.sleep(0.1)
    win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0)
    time.sleep(0.05)
    win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("x", type=int)
    ap.add_argument("y", type=int)
    ap.add_argument("--title", default=capture.STREAM_TITLES)
    a = ap.parse_args()
    win = capture.find_window(a.title)
    if not win:
        print("no window matches", a.title)
        return 1
    click(win[0], a.x, a.y)
    print(f"clicked ({a.x}, {a.y}) in '{win[1]}'")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
