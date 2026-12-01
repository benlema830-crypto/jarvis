"""The driving model itself, shared by the trainer (which fits it) and the policy (which drives with it).

Two parts. The eyes are a vision model that was trained by Meta on 142 million pictures (DINOv2, small) and is
never changed here: it turns the game picture into a 5 x 8 grid of features. The head is the small part that is
trained on the owner's recordings: features in, steering, gas and brake out. With under an hour of driving, a
network trained from the pixels up memorises the recording; a frozen one cannot.

Everything that has to be the same at training time and at play time lives in this file: where the game picture
is inside the browser window, how it is shrunk, and how the head's numbers become a steering value.
"""
from __future__ import annotations

import pathlib
import warnings

import cv2
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

DATA = pathlib.Path(__file__).resolve().parent.parent / "data" / "gamepilot"
HUB = DATA / "models" / "hub"          # the downloaded vision model (about 90 MB, fetched once)

RECORD_SIZE = (384, 216)               # width, height of a recorded frame (recorder.SIZE)
JPEG_QUALITY = 85                      # how the recorder saves frames
BACKBONE, LAYER = "dinov2_vits14_reg", 9   # features come out of the 9th of its 12 layers (scored best)
SIZE = (224, 392)                      # height, width the game picture is resized to (16 x 28 patches)
GRID = (5, 8)                          # the patch grid is averaged down to this
CHANNELS = 384
HORIZON = 5                            # the head predicts steering for this many 0.2 s steps ahead
DEPLOY = 2                             # the first two (the next 0.4 s) are averaged into the steering that is used
STILL = 3.0                            # a row or column that varies less than this (grey levels) is not the game

_MEAN = (0.406, 0.456, 0.485)          # ImageNet mean and deviation, in the BGR order OpenCV uses
_STD = (0.225, 0.224, 0.229)


def find_picture(grays: np.ndarray) -> tuple[int, int, int, int] | None:
    """Where the game picture is inside the captured window: (x0, y0, x1, y1), end-exclusive.

    The browser's toolbar and the black bars beside the stream never change; the game does. So the picture is
    the block of rows and columns that vary over time. `grays` is a stack of grey frames spread over time
    (N x height x width). None when nothing moves enough to tell (a menu, a paused game).

    Measured on the first recording: rows and columns outside the picture vary by under 2.3 grey levels, the
    picture's own edge by 9 or more, its inside by 17 to 59. A bar relative to the busiest rows was tried first
    and cut the quiet bottom of the picture off in half of all 30-second stretches; the fixed one did not.
    """
    if len(grays) < 8:
        return None
    sd = np.asarray(grays, np.float32).std(0)

    def span(v: np.ndarray) -> tuple[int, int] | None:
        live = v > STILL
        best, start = None, None
        for i, on in enumerate(list(live) + [False]):   # the longest unbroken run
            if on and start is None:
                start = i
            elif not on and start is not None:
                if best is None or i - start > best[1] - best[0]:
                    best = (start, i)
                start = None
        return best

    ys, xs = span(sd.mean(1)), span(sd.mean(0))
    if not ys or not xs:
        return None
    h, w = sd.shape
    if ys[1] - ys[0] < 0.5 * h or xs[1] - xs[0] < 0.5 * w:
        return None
    return xs[0], ys[0], xs[1], ys[1]


def as_recorded(frame_bgr: np.ndarray) -> np.ndarray:
    """A live frame made to look like a recorded one: the recorder's size and its JPEG compression."""
    small = cv2.resize(frame_bgr, RECORD_SIZE, interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
    return cv2.imdecode(buf, cv2.IMREAD_COLOR) if ok else small


class Eyes:
    """The frozen vision model: game pictures in, feature grids out. Never trained."""

    def __init__(self, device: str) -> None:
        self.device = device
        torch.hub.set_dir(str(HUB))
        local = HUB / "facebookresearch_dinov2_main"
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # it says xFormers is missing; it runs fine without
            if local.exists():               # already downloaded: no network needed
                net = torch.hub.load(str(local), BACKBONE, source="local")
            else:
                print("downloading the vision model (about 90 MB, once)...", flush=True)
                net = torch.hub.load("facebookresearch/dinov2", BACKBONE, trust_repo=True)
        net.blocks = net.blocks[:LAYER]      # the later layers are not used; dropping them saves a quarter of the time
        self.net = net.to(device).eval().requires_grad_(False)
        self.mean = torch.tensor(_MEAN, device=device).view(1, 3, 1, 1)
        self.std = torch.tensor(_STD, device=device).view(1, 3, 1, 1)

    @torch.no_grad()
    def __call__(self, pictures: torch.Tensor, mirror: bool = False) -> torch.Tensor:
        """Cropped game pictures (B x h x w x 3, BGR, uint8, on the device) -> features B x 384 x 5 x 8 (float16)."""
        x = pictures.permute(0, 3, 1, 2).float() / 255.0
        if mirror:
            x = x.flip(3)
        x = F.interpolate(x, size=SIZE, mode="bilinear", antialias=True, align_corners=False)
        x = ((x - self.mean) / self.std).flip(1)  # BGR -> RGB
        with torch.autocast(self.device, dtype=torch.float16, enabled=self.device == "cuda"):
            grid = self.net.get_intermediate_layers(x, n=[LAYER - 1], reshape=True, norm=True)[0]
        return F.adaptive_avg_pool2d(grid.float(), GRID).half()


class Head(nn.Module):
    """The trained part. Features in; out come HORIZON steering values, then gas and brake (before squashing)."""

    def __init__(self, reduce: int = 64, hidden: int = 256, drop: float = 0.3) -> None:
        super().__init__()
        self.reduce = nn.Sequential(nn.Dropout2d(drop / 2), nn.Conv2d(CHANNELS, reduce, 1, bias=False),
                                    nn.BatchNorm2d(reduce), nn.ReLU(inplace=True), nn.Flatten())
        self.out = nn.Sequential(nn.Dropout(drop), nn.Linear(reduce * GRID[0] * GRID[1], hidden), nn.ReLU(inplace=True),
                                 nn.Dropout(drop / 2), nn.Linear(hidden, HORIZON + 2))

    def forward(self, features: torch.Tensor) -> torch.Tensor:
        return self.out(self.reduce(features.float()))


def steering(out: torch.Tensor) -> torch.Tensor:
    """The head's output as steering per 0.2 s step ahead, each -1..1 (B x HORIZON)."""
    return torch.tanh(out[:, :HORIZON])


def drive(out: torch.Tensor) -> torch.Tensor:
    """The head's output as what the controller should do now: B x 3 of steer -1..1, gas 0..1, brake 0..1."""
    return torch.cat([steering(out)[:, :DEPLOY].mean(1, keepdim=True), torch.sigmoid(out[:, HORIZON:])], dim=1)
