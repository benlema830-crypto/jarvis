"""Black out the monitors while a film is on the projector (cinema.py starts and stops this).

A plain black window over every screen except the projector, above everything else. A click or Esc on one of them
closes them all. Nothing on the PC is paused or closed: this only covers the screens."""
import ctypes
import sys
import tkinter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main():
    ctypes.windll.shcore.SetProcessDpiAwareness(2)      # so the windows are placed in real pixels on every screen
    import wall
    root = tkinter.Tk()
    root.withdraw()
    for screen in wall._screens():
        if wall.PROJECTOR in screen.get("Id", ""):
            continue
        left, top, right, bottom = screen["Monitor"]
        cover = tkinter.Toplevel(root)
        cover.overrideredirect(True)
        cover.configure(bg="black", cursor="none")
        cover.geometry(f"{right - left}x{bottom - top}+{left}+{top}")
        cover.attributes("-topmost", True)
        for event in ("<Button>", "<Escape>"):
            cover.bind(event, lambda _: root.destroy())
    root.mainloop()


if __name__ == "__main__":
    main()
