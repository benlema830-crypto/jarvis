"""Read the controllers Windows can see (XInput slots 0-3).

Used to prove the virtual controller is live, and later to record the owner's own controller
and to notice the owner picking theirs up.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes


class _Gamepad(ctypes.Structure):
    _fields_ = [
        ("wButtons", wintypes.WORD), ("bLeftTrigger", ctypes.c_ubyte), ("bRightTrigger", ctypes.c_ubyte),
        ("sThumbLX", ctypes.c_short), ("sThumbLY", ctypes.c_short),
        ("sThumbRX", ctypes.c_short), ("sThumbRY", ctypes.c_short),
    ]


class _State(ctypes.Structure):
    _fields_ = [("dwPacketNumber", wintypes.DWORD), ("Gamepad", _Gamepad)]


_dll = ctypes.WinDLL("xinput1_4.dll")
_dll.XInputGetState.argtypes = [wintypes.DWORD, ctypes.POINTER(_State)]
_dll.XInputGetState.restype = wintypes.DWORD


def read(slot: int) -> dict | None:
    """The state of one slot, or None when no controller is there."""
    s = _State()
    if _dll.XInputGetState(slot, ctypes.byref(s)) != 0:
        return None
    g = s.Gamepad
    return {
        "packet": s.dwPacketNumber, "buttons": g.wButtons,
        "lx": g.sThumbLX / 32767, "ly": g.sThumbLY / 32767,
        "rx": g.sThumbRX / 32767, "ry": g.sThumbRY / 32767,
        "lt": g.bLeftTrigger / 255, "rt": g.bRightTrigger / 255,
    }


def connected() -> list[int]:
    return [i for i in range(4) if read(i) is not None]
