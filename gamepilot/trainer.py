"""Train the fast driving model from the owner's recordings (recorder.py).

It learns: this picture -> steering, gas, brake. How, and why it is built this way (measured 2026-11-30 on the
first 28-minute recording, see README.md):

- The owner steers in quick taps, so "the exact stick position a fifth of a second later" is mostly noise, and a
  model scored on it does best by never steering. The target here is the AVERAGE stick position over the next
  0.4 s (and, as extra practice, each 0.2 s step out to one second).
- A network trained from the pixels up memorised the recording and was at a coin flip on driving it had not seen.
  So the picture is read by a vision model that is never trained here (drivenet.Eyes) and only a small head is.
- Every picture is also used mirrored, with the steering reversed: twice the driving, and no left or right habit.
- Only driving counts, so walking and menus are left out: he is on the gas or the brake, or between two presses
  no more than four seconds apart (coasting into a corner is driving; the PC sees his triggers as only on or
  off, so easing off reads as letting go). Steering is not learned from moments where the brake is down
  (reversing turns the wheel the other way).
- The honest score: the recording is cut into one-minute blocks, and five times over a fifth of the blocks is
  held back, the model is trained on the rest, and it is scored on the held-back fifth. Every minute is scored
  once by a model that never saw it. The model that is saved is then trained on everything.

    python -m gamepilot.trainer                 # all sessions -> data/gamepilot/models/drive.pt and drive.json
    python -m gamepilot.trainer --fresh         # read every picture again instead of using data/gamepilot/cache
"""
from __future__ import annotations

import argparse
import copy
import csv
import hashlib
import json
import pathlib
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import cv2
import numpy as np
import torch
import torch.nn.functional as F

from .drivenet import BACKBONE, CHANNELS, DATA, DEPLOY, GRID, HORIZON, LAYER, RECORD_SIZE, SIZE, Eyes, Head, drive, find_picture, steering
from .policy import FORMAT, GOOD_ENOUGH, may_drive

HZ = 20                  # frames a second in a recording
STEP = 4                 # frames in one 0.2 s step of the steering target
FUTURE = HORIZON * STEP  # how far past a frame its targets reach
BEFORE, AFTER = 5, 4     # he must also be driving this many frames before and after, so getting in and out is left out
COAST = 4 * HZ           # off the gas and brake for up to this long between two presses still counts as driving
BLOCK = 60 * HZ          # held-back parts are whole minutes: neighbouring frames are near copies of each other
FOLDS = 5
EPOCHS, BATCH, RATE, DECAY = 8, 256, 1e-3, 0.05
STEP_WEIGHT = (1.0, 1.0, 0.7, 0.5, 0.4)   # the next 0.4 s matters most
FIRM = 0.3               # a "firm turn": the owner's average stick over 0.4 s is beyond this


@dataclass
class Session:
    name: str
    frames: int
    picture: tuple[int, int, int, int]   # where the game picture is in a recorded frame
    idx: np.ndarray                      # the frames that are learned from
    target: np.ndarray                   # per learned frame: HORIZON steering steps, gas, brake, steering counts
    features: np.ndarray                 # 2 (as seen, mirrored) x frames x 384 x 5 x 8, float16, on disk


def read_actions(folder: pathlib.Path) -> dict:
    """actions.csv as arrays. A last line cut off by a recorder that is still running is dropped."""
    names, rows = [], []
    with (folder / "actions.csv").open(newline="") as f:
        for r in csv.DictReader(f):
            try:
                rows.append((float(r["t"]), float(r["lx"]), float(r["lt"]), float(r["rt"])))
                names.append(r["frame"])
            except (TypeError, ValueError, KeyError):
                break
    a = np.array(rows, np.float64).reshape(-1, 4)
    return {"frame": names, "t": a[:, 0], "lx": a[:, 1], "lt": a[:, 2], "rt": a[:, 3]}


def driving_indices(t: np.ndarray, lt: np.ndarray, rt: np.ndarray) -> np.ndarray:
    """Frames to learn from: driving now and a moment before and after, with no pause in the recording between.

    Driving is: on the gas or brake, or coasting between two presses at most COAST apart. In the second recording
    (2026-11-30, careful driving) half of the time on the road was off the gas, in 790 short lift-offs; gaps over
    eight seconds were the petrol station and a crash, and in the first recording gaps of four to eight were
    mostly the map and getting out. So four seconds.
    """
    n = len(t)
    if n <= BEFORE + FUTURE:
        return np.zeros(0, np.int64)
    part = np.concatenate([[0], np.cumsum(np.diff(t) > 4 / HZ)])   # a gap in time (F10, another window) starts a new part
    on = (rt > 0.1) | (lt > 0.1)
    frame = np.arange(n)
    before = np.maximum.accumulate(np.where(on, frame, -1))                     # the last press at or before each frame
    after = np.minimum.accumulate(np.where(on, frame, n)[::-1])[::-1]           # the next press at or after it
    pressed = (before >= 0) & (after < n)
    b, a = np.clip(before, 0, n - 1), np.clip(after, 0, n - 1)
    driving = pressed & (a - b <= COAST) & (part[b] == part[a])
    i = np.arange(BEFORE, n - FUTURE)
    return i[driving[i] & driving[i - BEFORE] & driving[i + AFTER] & (part[i - BEFORE] == part[i + FUTURE])]


def targets(lx: np.ndarray, lt: np.ndarray, rt: np.ndarray, idx: np.ndarray) -> np.ndarray:
    """For each learned frame: mean steering in each of the next HORIZON 0.2 s steps, gas and brake over the
    next 0.4 s, and whether its steering counts (no brake in that 0.4 s)."""
    total = np.concatenate([[0.0], np.cumsum(lx)])
    steer = np.stack([(total[idx + STEP * (k + 1)] - total[idx + STEP * k]) / STEP for k in range(HORIZON)], 1)
    soon = idx[:, None] + np.arange(DEPLOY * STEP)
    braking = lt[soon].max(1) > 0.1
    return np.concatenate([steer, rt[soon].mean(1, keepdims=True), braking[:, None], ~braking[:, None]], 1).astype(np.float32)


def fold_masks(sessions: list[Session], fold: int, folds: int = FOLDS) -> tuple[np.ndarray, np.ndarray]:
    """(train, held back) over all learned frames. Blocks are dealt out in turn; a frame whose own picture or
    targets reach into a block of the other kind is used for neither."""
    train, held, first_block = [], [], 0
    for s in sessions:
        kind = lambda frame: ((first_block + frame // BLOCK) % folds) == fold  # noqa: E731
        a, b, c = kind(s.idx - BEFORE), kind(s.idx), kind(s.idx + FUTURE)
        held.append(a & b & c)
        train.append(~a & ~b & ~c)
        first_block += s.frames // BLOCK + 1
    return np.concatenate(train), np.concatenate(held)


def score(pred: np.ndarray, target: np.ndarray, average: float) -> dict:
    """How close `pred` (steer, gas, brake per frame) is to what the owner did. `average` is the owner's average
    steering on the frames trained on: "always do that" is the bar to beat."""
    counts = target[:, HORIZON + 2] > 0.5
    did, said = target[counts, :DEPLOY].mean(1), pred[counts, 0]
    firm = np.abs(did) > FIRM
    out = {
        "frames": int(counts.sum()),
        "direction_right": float((np.sign(said[firm]) == np.sign(did[firm])).mean()) if firm.any() else 0.0,
        "steer_explained": float(1 - ((said - did) ** 2).mean() / max(1e-9, ((average - did) ** 2).mean())),
        "steer_correlation": float(np.corrcoef(said, did)[0, 1]) if said.std() > 1e-6 and did.std() > 1e-6 else 0.0,
        "steer_error": float(np.abs(said - did).mean()),
        "average_steer_error": float(np.abs(average - did).mean()),
        "turn_strength": float(np.abs(said[firm]).mean() / np.abs(did[firm]).mean()) if firm.any() else 0.0,
    }
    braked, guess = target[:, HORIZON + 1] > 0.5, pred[:, 2]
    if braked.any() and not braked.all():  # the chance a braking moment is rated above a non-braking one
        rank = np.empty(len(guess))
        rank[np.argsort(guess)] = np.arange(1, len(guess) + 1)
        out["brake_ranked_right"] = float((rank[braked].sum() - braked.sum() * (braked.sum() + 1) / 2) / (braked.sum() * (~braked).sum()))
    return out


# --- reading the recordings ----------------------------------------------------------------------------------
def picture_of(folder: pathlib.Path, names: list[str]) -> tuple[int, int, int, int]:
    pick = [names[i] for i in np.linspace(0, len(names) - 1, min(300, len(names))).astype(int)]
    grays = [g for g in (cv2.imread(str(folder / "frames" / n), cv2.IMREAD_GRAYSCALE) for n in pick) if g is not None]
    if grays and all(g.shape == grays[0].shape for g in grays):
        found = find_picture(np.stack(grays))
        if found:
            return found
    print(f"  {folder.name}: could not tell where the game picture is; using the whole frame")
    return 0, 0, RECORD_SIZE[0], RECORD_SIZE[1]


def read_features(folder: pathlib.Path, names: list[str], idx: np.ndarray, picture: tuple, eyes_box: list, dev: str, fresh: bool) -> np.ndarray:
    """The frozen vision model's features for the learned frames, as seen and mirrored. Kept on disk, because
    reading the pictures is the slow part and a recording never changes."""
    cache = DATA / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    made_from = json.dumps([FORMAT, BACKBONE, LAYER, SIZE, GRID, list(picture), len(idx), int(idx[0]), int(idx[-1])])
    path = cache / f"{folder.name}-{hashlib.sha1(made_from.encode()).hexdigest()[:10]}.npy"
    if path.exists() and not fresh:
        return np.load(path, mmap_mode="r")
    for old in cache.glob(f"{folder.name}-*.npy"):   # made with other settings: no longer of use
        old.unlink()
    if not eyes_box:
        eyes_box.append(Eyes(dev))
    eyes = eyes_box[0]
    x0, y0, x1, y1 = picture
    part = path.with_suffix(".part")
    out = np.lib.format.open_memmap(part, "w+", np.float16, (2, len(idx), CHANNELS, *GRID))
    missing = 0

    def load(i: int) -> np.ndarray:
        img = cv2.imread(str(folder / "frames" / names[i]))
        if img is None or img.shape[0] < y1 or img.shape[1] < x1:
            return np.zeros((y1 - y0, x1 - x0, 3), np.uint8)
        return img[y0:y1, x0:x1]

    with ThreadPoolExecutor(8) as pool:
        for a in range(0, len(idx), 128):
            pics = np.stack(list(pool.map(load, idx[a:a + 128])))
            missing += int((pics.reshape(len(pics), -1).max(1) == 0).sum())
            x = torch.from_numpy(pics).to(dev)
            out[0, a:a + len(pics)] = eyes(x).cpu().numpy()
            out[1, a:a + len(pics)] = eyes(x, mirror=True).cpu().numpy()
    out.flush()
    del out
    part.replace(path)
    if missing:
        print(f"  {folder.name}: {missing} frames were missing or black")
    return np.load(path, mmap_mode="r")


def load_session(folder: pathlib.Path, eyes_box: list, dev: str, fresh: bool) -> Session | None:
    a = read_actions(folder)
    n = len(a["t"])
    if n > 1 and abs(float(np.median(np.diff(a["t"]))) * HZ - 1) > 0.25:
        print(f"{folder.name}: not recorded at {HZ} frames a second; left out")
        return None
    idx = driving_indices(a["t"], a["lt"], a["rt"])
    if len(idx) < 200:
        print(f"{folder.name}: {n} frames, almost no driving; left out")
        return None
    t0 = time.time()
    picture = picture_of(folder, a["frame"])
    feats = read_features(folder, a["frame"], idx, picture, eyes_box, dev, fresh)
    took = time.time() - t0
    print(f"{folder.name}: {n} frames, {len(idx)} driving ({len(idx) / HZ / 60:.1f} min), game picture at x {picture[0]}-{picture[2]}, "
          f"y {picture[1]}-{picture[3]}" + (f", pictures read in {took:.0f}s" if took > 3 else ""), flush=True)
    return Session(folder.name, n, picture, idx, targets(a["lx"], a["lt"], a["rt"], idx), feats)


# --- fitting ---------------------------------------------------------------------------------------------------
class Store:
    """All learned frames of all sessions behind one numbering."""

    def __init__(self, sessions: list[Session], dev: str) -> None:
        self.dev, self.maps = dev, [s.features for s in sessions]
        self.session = np.concatenate([np.full(len(s.idx), k) for k, s in enumerate(sessions)])
        self.row = np.concatenate([np.arange(len(s.idx)) for s in sessions])
        self.target = torch.from_numpy(np.concatenate([s.target for s in sessions])).to(dev)

    def features(self, ids: np.ndarray, mirrored: np.ndarray) -> torch.Tensor:
        out = np.empty((len(ids), CHANNELS, *GRID), np.float16)
        sess, rows = self.session[ids], self.row[ids]
        for k in np.unique(sess):
            for m in (0, 1):
                at = np.flatnonzero((sess == k) & (mirrored == m))
                if len(at):
                    at = at[np.argsort(rows[at])]   # in file order: quicker from disk
                    out[at] = self.maps[k][m][rows[at]]
        return torch.from_numpy(out).to(self.dev)


def fit(store: Store, ids: np.ndarray, epochs: int, seed: int) -> Head:
    """A head trained on the learned frames `ids`."""
    dev = store.dev
    torch.manual_seed(seed)
    rng = np.random.default_rng(seed)
    head = Head().to(dev)
    smooth = copy.deepcopy(head)  # a running average of the weights: steadier than wherever the last step landed
    opt = torch.optim.AdamW(head.parameters(), lr=RATE, weight_decay=DECAY)
    steps = max(1, epochs * (len(ids) // BATCH))
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, RATE, total_steps=steps, pct_start=0.15)
    weight = torch.tensor(STEP_WEIGHT, device=dev)
    done = 0
    head.train()
    for _ in range(epochs):
        order = rng.permutation(ids)
        for a in range(0, len(order) - BATCH + 1, BATCH):
            b = order[a:a + BATCH]
            mirrored = rng.random(BATCH) < 0.5
            y = store.target[torch.from_numpy(b).to(dev)]
            sign = torch.from_numpy(np.where(mirrored, -1.0, 1.0).astype(np.float32)).to(dev)
            out = head(store.features(b, mirrored))
            miss = (((steering(out) - y[:, :HORIZON] * sign[:, None]) ** 2) * weight).sum(1) / weight.sum()
            counts = y[:, HORIZON + 2]
            loss = 4 * (miss * counts).sum() / counts.sum().clamp(min=1) + 0.3 * (
                F.binary_cross_entropy_with_logits(out[:, HORIZON], y[:, HORIZON])
                + F.binary_cross_entropy_with_logits(out[:, HORIZON + 1], y[:, HORIZON + 1]))
            opt.zero_grad(set_to_none=True)
            loss.backward()
            opt.step()
            if done < steps:
                sched.step()
            done += 1
            keep = min(0.995, (1 + done) / (10 + done))
            with torch.no_grad():
                for s, p in zip(smooth.parameters(), head.parameters()):
                    s.lerp_(p, 1 - keep)
                for s, p in zip(smooth.buffers(), head.buffers()):
                    s.copy_(p)
    return smooth.eval()


@torch.no_grad()
def predict(head: Head, store: Store, ids: np.ndarray) -> np.ndarray:
    """(steer, gas, brake) for the learned frames `ids`, as seen (not mirrored)."""
    head.eval()
    out = [drive(head(store.features(ids[a:a + 1024], np.zeros(len(ids[a:a + 1024]), bool)))).cpu().numpy() for a in range(0, len(ids), 1024)]
    return np.concatenate(out) if out else np.zeros((0, 3), np.float32)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--epochs", type=int, default=EPOCHS)
    ap.add_argument("--fresh", action="store_true", help="read every picture again instead of using the cache")
    a = ap.parse_args()
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    rec = DATA / "recordings"
    folders = sorted(p for p in rec.iterdir() if (p / "actions.csv").exists()) if rec.exists() else []
    if not folders:
        print("no recordings yet")
        return 1

    t0, eyes_box = time.time(), []
    sessions = [s for s in (load_session(f, eyes_box, dev, a.fresh) for f in folders) if s]
    eyes_box.clear()
    used = sum(len(s.idx) for s in sessions)
    if used < 3000:
        print(f"not enough driving frames to train on ({used}; it needs 3000, about two and a half minutes on the gas)")
        return 1
    store = Store(sessions, dev)
    target = store.target.cpu().numpy()
    everything = np.arange(used)
    counts = target[:, HORIZON + 2] > 0.5
    print(f"{used} driving frames ({used / HZ / 60:.1f} min) from {len(sessions)} recording(s); training on {dev}", flush=True)

    # The honest score: five models, each scored on the fifth of the minutes it never saw.
    preds, parts = np.zeros((used, 3), np.float32), []
    scored = np.zeros(used, bool)
    for fold in range(FOLDS):
        train, held = fold_masks(sessions, fold)
        if held.sum() < 100 or train.sum() < 1000:
            continue
        head = fit(store, everything[train], a.epochs, seed=fold)
        preds[held] = predict(head, store, everything[held])
        scored |= held
        average = float(target[train & counts, :DEPLOY].mean())
        s = score(preds[held], target[held], average)
        parts.append(s)
        print(f"  held-back part {fold + 1} of {FOLDS}: turn direction right {100 * s['direction_right']:.0f}%, "
              f"steering explained {100 * s['steer_explained']:.0f}% ({s['frames']} frames)", flush=True)
    if len(parts) < 2:
        print("not enough separate minutes of driving to hold some back and check; record more")
        return 1
    average = float(target[counts, :DEPLOY].mean())
    total = score(preds[scored], target[scored], average)

    head = fit(store, everything, a.epochs, seed=FOLDS)   # the one that is saved has seen all of it
    out = DATA / "models"
    out.mkdir(parents=True, exist_ok=True)
    torch.save({"format": FORMAT, "head": head.state_dict()}, out / "drive.pt")
    last = sessions[-1]
    meta = {
        "format": FORMAT, "trained": time.strftime("%Y-%m-%d %H:%M"), "sessions": [s.name for s in sessions],
        "driving_frames": used, "driving_minutes": round(used / HZ / 60, 1),
        "eyes": {"model": BACKBONE, "layer": LAYER, "size": list(SIZE), "grid": list(GRID)},
        "record_size": list(RECORD_SIZE),
        # where the game picture was in the latest recording, as shares of the frame: the pilot starts from this
        "picture": [last.picture[0] / RECORD_SIZE[0], last.picture[1] / RECORD_SIZE[1], last.picture[2] / RECORD_SIZE[0], last.picture[3] / RECORD_SIZE[1]],
        "scores": {k: round(v, 4) if isinstance(v, float) else v for k, v in total.items()},
        "parts": [{k: round(v, 4) if isinstance(v, float) else v for k, v in p.items()} for p in parts],
        "good_enough": GOOD_ENOUGH,
    }
    meta["may_drive"] = may_drive(meta)
    (out / "drive.json").write_text(json.dumps(meta, indent=1))

    lo, hi = min(p["direction_right"] for p in parts), max(p["direction_right"] for p in parts)
    print(f"\nOn driving it never trained on ({total['frames']} frames, {len(parts)} held-back parts together):")
    print(f"  turn direction right on your firm turns: {100 * total['direction_right']:.0f}% (a coin flip is 50%; the parts ran {100 * lo:.0f}% to {100 * hi:.0f}%)")
    print(f"  your steering explained: {100 * total['steer_explained']:.0f}% (always doing your average is 0%; it may drive from {100 * GOOD_ENOUGH:.0f}%)")
    print(f"  steering error {total['steer_error']:.3f} against {total['average_steer_error']:.3f} for always doing your average")
    print(f"  how hard it turns on your firm turns: {100 * total['turn_strength']:.0f}% of what you did")
    if "brake_ranked_right" in total:
        print(f"  tells a braking moment from a non-braking one: {100 * total['brake_ranked_right']:.0f}% (a coin flip is 50%)")
    print(("Good enough: the pilot will let it steer." if meta["may_drive"] else "Not good enough yet: the pilot will not use it. More recorded driving is what helps.")
          + f" Model in {out / 'drive.pt'} ({time.time() - t0:.0f}s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
