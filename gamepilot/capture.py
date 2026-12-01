"""Frames of the Remote Play window.

Finds the window by title, and grabs its client area from the screen (the window has to be
visible, which it is anyway: it only forwards the controller while it is in front).
"""
from __future__ import annotations

import ctypes
import re
import time

import mss
import numpy as np
import win32gui

ctypes.windll.shcore.SetProcessDpiAwareness(2)  # real pixels on scaled monitors

# Window titles a Remote Play picture can be in: the Xbox app, or xbox.com/play in a browser.
STREAM_TITLES = r"(remote play|xbox\.com/play|xbox cloud gaming|play\W+xbox.*edge)"


def find_window(pattern: str = STREAM_TITLES) -> tuple[int, str] | None:
    """The first visible top-level window whose title matches."""
    rx = re.compile(pattern, re.I)
    found: list[tuple[int, str]] = []

    def each(hwnd, _):
        if win32gui.IsWindowVisible(hwnd) and not win32gui.IsIconic(hwnd):
            title = win32gui.GetWindowText(hwnd)
            if title and rx.search(title):
                found.append((hwnd, title))

    win32gui.EnumWindows(each, None)
    return found[0] if found else None


def client_rect(hwnd: int) -> dict:
    """The window's client area in screen pixels, as an mss region."""
    left, top, right, bottom = win32gui.GetClientRect(hwnd)
    x, y = win32gui.ClientToScreen(hwnd, (left, top))
    return {"left": x, "top": y, "width": right - left, "height": bottom - top}


def is_foreground(hwnd: int) -> bool:
    return win32gui.GetForegroundWindow() == hwnd


class Grabber:
    """Grabs one region of the screen as BGR numpy frames."""

    def __init__(self, region: dict) -> None:
        self.region = region
        self._sct = mss.mss()

    def grab(self) -> np.ndarray:
        shot = self._sct.grab(self.region)
        return np.asarray(shot)[:, :, :3]  # BGRA -> BGR (a view, no copy)

    def benchmark(self, seconds: float = 2.0) -> float:
        """Grabs per second."""
        n, end = 0, time.perf_counter() + seconds
        while time.perf_counter() < end:
            self.grab()
            n += 1
        return n / seconds
