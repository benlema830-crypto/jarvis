"""The coach: a stronger model that looks every twenty seconds or so and tells the fast director what to aim for.

It is Claude through Claude Code on the owner's Claude plan (`claude -p`), never an API key: the key is taken
out of the environment so a call can't be billed. It takes several seconds, so it never holds the controller;
its one or two sentences are added to the director's prompt as COACH.

    python -m gamepilot.strategist path\\to\\frame.jpg      # one call, timed
"""
from __future__ import annotations

import os
import pathlib
import shutil
import subprocess
import sys
import time

from .games import gta6

MODEL = "sonnet"
PROMPT = """\
Read the image file {path}. It is one frame from Grand Theft Auto VI, seen from behind the player's character.
A small, fast vision model is holding the controller. Each second it picks a steer (hard_left, left, straight, right,
hard_right), a speed (stop, slow, cruise, fast, reverse) and at most one button. You are its coach.

The player's goal: {goal}
Its last choices, oldest first:
{recent}

Controls, for reference:
{controls}
Reply with one or two short plain sentences telling it what to aim for over the next 20 seconds: where to head,
what to avoid, and what to change if its choices show it is stuck or going wrong. Name things it can see
(the road, a building, a colour, the minimap at the bottom left). No preamble, no lists, nothing else."""


def available() -> bool:
    return shutil.which("claude") is not None


def advise(frame_path: str | pathlib.Path, goal: str, recent: list[str], timeout: float = 75.0) -> str:
    """One or two sentences of coaching, or "" when the coach can't be reached."""
    prompt = PROMPT.format(path=pathlib.Path(frame_path).resolve(), goal=goal,
                           recent="\n".join(recent[-8:]) or "(none yet)", controls=gta6.CONTROLS)
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
    try:
        r = subprocess.run(
            ["claude", "-p", prompt, "--model", MODEL, "--allowedTools", "Read", "--max-turns", "4", "--output-format", "text"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, env=env,
            cwd=str(pathlib.Path(frame_path).resolve().parent), stdin=subprocess.DEVNULL,
        )
    except (subprocess.TimeoutExpired, OSError):
        return ""
    if r.returncode != 0:
        return ""
    return " ".join(r.stdout.split())[:400]


if __name__ == "__main__":
    t0 = time.perf_counter()
    said = advise(sys.argv[1], "Explore the city: keep moving along roads and paths without crashing or hurting anyone.",
                  ["[on_foot] left, cruise, press none: train on tracks, path curving left ahead"])
    print(f"{time.perf_counter() - t0:.1f}s: {said or '(no answer)'}")
