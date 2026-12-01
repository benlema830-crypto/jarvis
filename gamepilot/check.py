"""Self-check: is the virtual controller live, how fast can we grab the screen, is the stream up.

    gamepilot\\.venv\\Scripts\\python.exe -m gamepilot.check
"""
from __future__ import annotations

import time

from . import capture, xinput


def main() -> int:
    before = xinput.connected()
    from .pad import Pad

    pad = Pad()
    time.sleep(0.3)
    after = xinput.connected()
    new = [s for s in after if s not in before]
    print(f"controllers before: {before}  after: {after}  virtual slot: {new}")
    ok = bool(new)
    if ok:
        slot = new[0]
        pad.set(lx=0.5, ly=-0.25, rt=1.0, buttons={"a", "lb"})
        time.sleep(0.1)
        s = xinput.read(slot)
        print(f"read back: lx={s['lx']:.2f} ly={s['ly']:.2f} rt={s['rt']:.2f} buttons={s['buttons']:#06x}")
        ok = abs(s["lx"] - 0.5) < 0.02 and abs(s["ly"] + 0.25) < 0.02 and s["rt"] > 0.98 and s["buttons"] == 0x1100
        pad.neutral()
        time.sleep(0.1)
        s = xinput.read(slot)
        ok = ok and s["buttons"] == 0 and abs(s["lx"]) < 0.01
        print("virtual controller:", "OK" if ok else "FAILED")

    for name, region in (("1920x1080", {"left": 0, "top": 0, "width": 1920, "height": 1080}),
                         ("1280x720", {"left": 0, "top": 0, "width": 1280, "height": 720})):
        print(f"screen grab {name}: {capture.Grabber(region).benchmark(1.5):.0f} per second")

    win = capture.find_window()
    if win:
        hwnd, title = win
        print(f"stream window: '{title}' {capture.client_rect(hwnd)} in front: {capture.is_foreground(hwnd)}")
    else:
        print("stream window: not open")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
