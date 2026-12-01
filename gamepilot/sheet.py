"""A numbered contact sheet of saved frames, for labelling what each one shows.

    python -m gamepilot.sheet out.jpg frame1.jpg frame2.jpg ...
"""
from __future__ import annotations

import sys

import cv2
import numpy as np


def sheet(paths: list[str], cols: int = 4, cell: tuple[int, int] = (480, 270)) -> np.ndarray:
    rows = -(-len(paths) // cols)
    out = np.zeros((rows * cell[1], cols * cell[0], 3), np.uint8)
    for i, p in enumerate(paths):
        img = cv2.resize(cv2.imread(p), cell, interpolation=cv2.INTER_AREA)
        cv2.rectangle(img, (0, 0), (46, 30), (0, 0, 0), -1)
        cv2.putText(img, str(i), (6, 23), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 255), 2)
        r, c = divmod(i, cols)
        out[r * cell[1]:(r + 1) * cell[1], c * cell[0]:(c + 1) * cell[0]] = img
    return out


if __name__ == "__main__":
    cv2.imwrite(sys.argv[1], sheet(sys.argv[2:]), [cv2.IMWRITE_JPEG_QUALITY, 82])
    print(f"{len(sys.argv) - 2} frames -> {sys.argv[1]}")
