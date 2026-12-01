"""The virtual Xbox 360 controller the pilot plays with.

Windows sees it as a real XInput controller, so the Remote Play window forwards it to the console.
Sticks are -1..1 (up and right positive), triggers 0..1. Everything is released on exit.
"""
from __future__ import annotations

import atexit
import pathlib
import sys
import threading
import time

sys.path.insert(0, str(pathlib.Path(__file__).parent / "_vendor"))
import vgamepad as vg  # noqa: E402  (vendored: its installer must never run, see README.md)

_B = vg.XUSB_BUTTON
BUTTONS = {
    "a": _B.XUSB_GAMEPAD_A, "b": _B.XUSB_GAMEPAD_B, "x": _B.XUSB_GAMEPAD_X, "y": _B.XUSB_GAMEPAD_Y,
    "lb": _B.XUSB_GAMEPAD_LEFT_SHOULDER, "rb": _B.XUSB_GAMEPAD_RIGHT_SHOULDER,
    "ls": _B.XUSB_GAMEPAD_LEFT_THUMB, "rs": _B.XUSB_GAMEPAD_RIGHT_THUMB,
    "up": _B.XUSB_GAMEPAD_DPAD_UP, "down": _B.XUSB_GAMEPAD_DPAD_DOWN,
    "left": _B.XUSB_GAMEPAD_DPAD_LEFT, "right": _B.XUSB_GAMEPAD_DPAD_RIGHT,
    "start": _B.XUSB_GAMEPAD_START, "back": _B.XUSB_GAMEPAD_BACK, "guide": _B.XUSB_GAMEPAD_GUIDE,
}
AXES = ("lx", "ly", "rx", "ry", "lt", "rt")


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(v)))


class Pad:
    def __init__(self) -> None:
        self._pad = vg.VX360Gamepad()
        self._lock = threading.Lock()
        self.axes = dict.fromkeys(AXES, 0.0)
        self.held: set[str] = set()
        atexit.register(self.neutral)
        time.sleep(0.5)  # Windows needs a moment to enumerate a new controller
        self.neutral()

    def _send(self) -> None:
        p, a = self._pad, self.axes
        p.reset()
        for name in self.held:
            p.press_button(button=BUTTONS[name])
        p.left_joystick_float(x_value_float=a["lx"], y_value_float=a["ly"])
        p.right_joystick_float(x_value_float=a["rx"], y_value_float=a["ry"])
        p.left_trigger_float(value_float=a["lt"])
        p.right_trigger_float(value_float=a["rt"])
        p.update()

    def set(self, buttons: set[str] | None = None, **axes: float) -> None:
        """Set any of lx ly rx ry lt rt, and (when given) the whole set of held buttons."""
        with self._lock:
            for k, v in axes.items():
                if k not in self.axes:
                    raise KeyError(k)
                self.axes[k] = _clamp(v, 0.0, 1.0) if k in ("lt", "rt") else _clamp(v, -1.0, 1.0)
            if buttons is not None:
                unknown = set(buttons) - BUTTONS.keys()
                if unknown:
                    raise KeyError(f"unknown buttons: {sorted(unknown)}")
                self.held = set(buttons)
            self._send()

    def press(self, name: str) -> None:
        with self._lock:
            if name not in BUTTONS:
                raise KeyError(name)
            self.held.add(name)
            self._send()

    def release(self, name: str) -> None:
        with self._lock:
            self.held.discard(name)
            self._send()

    def tap(self, name: str, hold: float = 0.08) -> None:
        self.press(name)
        time.sleep(hold)
        self.release(name)

    def neutral(self) -> None:
        with self._lock:
            self.axes = dict.fromkeys(AXES, 0.0)
            self.held = set()
            try:
                self._send()
            except Exception:
                pass
