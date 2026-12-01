"""The fast director: one frame in, one choice out, a couple of times a second.

A small vision model is poor at inventing stick positions and good at picking from a list, so it picks:
what it sees, where to steer, how fast, and at most one button. Code turns the picks into the controller.
A slower coach (strategist.py) can add a line of advice, and the loop tells it when the picture has stopped changing.
"""
from __future__ import annotations

import json
from dataclasses import dataclass

import numpy as np

from . import vlm

SITUATIONS = ("on_foot", "driving", "menu", "cutscene", "loading")
STEER = {"hard_left": -1.0, "left": -0.45, "straight": 0.0, "right": 0.45, "hard_right": 1.0}
SPEEDS = ("stop", "slow", "cruise", "fast", "reverse")
PRESS = ("none", "enter_exit", "jump", "accept", "back", "up", "down", "left", "right")

SYSTEM = """\
You are the hands of a careful, skilled Grand Theft Auto VI player. Each turn you get one frame from behind the
player's character and you choose what to do for the next second. A new frame follows immediately.

Look first. The character is in the middle of the frame. "driving" means he is in or on any vehicle: car, motorbike,
bicycle, boat, jet ski. "on_foot" means he is walking. A list of options over a dimmed picture is "menu". Black bars
or no HUD with people talking is "cutscene".

Driving: follow the road you can see ahead. Steer toward where the road goes, not toward buildings, water edges,
walls, trains or oncoming cars. Use "slow" when turning, in traffic or near people, "cruise" on a clear road,
"stop" when something is directly ahead and close. If told you are STUCK, use "reverse" with a steer, then turn away.
On foot: "steer" turns him, "speed" is how fast he walks ("cruise" walks, "fast" runs). Walk along pavements and
paths and around obstacles. "enter_exit" gets in a vehicle he is standing beside, or out of one.
Menu: use "press" up/down/left/right/accept/back, with steer "straight" and speed "stop".
Cutscene or loading: steer "straight", speed "stop", press "none".
Never hit people. Only pick a "press" other than "none" when the goal or the screen calls for it.

Answer with one JSON object, keys in this order, nothing else:
{"see": "what is ahead, in under 10 words", "situation": "on_foot|driving|menu|cutscene|loading",
 "steer": "hard_left|left|straight|right|hard_right", "speed": "stop|slow|cruise|fast|reverse",
 "press": "none|enter_exit|jump|accept|back|up|down|left|right"}

Examples:
{"see": "clear two-lane road curving right", "situation": "driving", "steer": "right", "speed": "cruise", "press": "none"}
{"see": "parked car directly ahead, pavement to the left", "situation": "on_foot", "steer": "left", "speed": "cruise", "press": "none"}
{"see": "stopped traffic close ahead at a junction", "situation": "driving", "steer": "straight", "speed": "stop", "press": "none"}
"""


@dataclass
class Choice:
    see: str = ""
    situation: str = "loading"
    steer: str = "straight"
    speed: str = "stop"
    press: str = "none"

    def line(self) -> str:
        return f"[{self.situation}] {self.steer}, {self.speed}, press {self.press}: {self.see}"


def parse(text: str) -> Choice:
    """The model's JSON as a Choice; anything unknown falls back to doing nothing."""
    d = json.loads(text)

    def pick(key, allowed, default):
        v = str(d.get(key, default)).strip().lower().replace(" ", "_")
        return v if v in allowed else default

    return Choice(see=str(d.get("see", ""))[:80], situation=pick("situation", SITUATIONS, "loading"),
                  steer=pick("steer", STEER, "straight"), speed=pick("speed", SPEEDS, "stop"), press=pick("press", PRESS, "none"))


def decide(frame: np.ndarray, goal: str, history: list[str], coach: str = "", stuck: int = 0,
           width: int = 640) -> tuple[Choice, dict]:
    parts = [f"GOAL: {goal}"]
    if coach:
        parts.append(f"COACH: {coach}")
    if history:
        parts.append("YOUR LAST CHOICES, oldest first:\n" + "\n".join(history[-3:]))
    if stuck >= 2:
        parts.append(f"STUCK: the picture has barely changed for {stuck} choices. What you were doing is not working. Do something different.")
    parts.append("Choose. JSON only.")
    text, timing = vlm.ask(frame, "\n".join(parts), system=SYSTEM, width=width, max_tokens=70, json_mode=True)
    choice = parse(text)
    # Getting in or out of a vehicle changes everything, and the small model does it on a whim (it tried to
    # take a police car in the first run). It only happens when the goal or the coach asked for it.
    if choice.press == "enter_exit" and not wants_vehicle_change(goal + " " + coach):
        choice.press = "none"
    return choice, timing


def wants_vehicle_change(text: str) -> bool:
    t = text.lower()
    return any(w in t for w in ("get in", "get into", "get on", "get out", "get off", "enter the", "exit the", "steal", "take the", "take a", "press y"))


def controls(c: Choice) -> dict:
    """A Choice as controller state: axes, held buttons and tapped buttons."""
    s = STEER[c.steer]
    out = {"lx": 0.0, "ly": 0.0, "rx": 0.0, "ry": 0.0, "lt": 0.0, "rt": 0.0, "hold": set(), "tap": []}
    if c.situation == "driving":
        out["lx"] = s
        if c.speed == "stop":
            out["lt"] = 1.0
        elif c.speed == "reverse":
            out["lt"], out["lx"] = 1.0, -s  # backing up swings the nose the other way
        else:
            out["rt"] = {"slow": 0.4, "cruise": 0.65, "fast": 1.0}[c.speed]
    elif c.situation == "on_foot":
        out["rx"] = s * 0.7  # turn the camera; he walks where it points
        out["ly"] = {"stop": 0.0, "slow": 0.6, "cruise": 1.0, "fast": 1.0, "reverse": -1.0}[c.speed]
        if c.speed == "fast":
            out["hold"] = {"a"}
    tap = {"enter_exit": "y", "jump": "x", "accept": "a", "back": "b"}.get(c.press, c.press)
    if tap != "none" and (c.situation in ("on_foot", "driving", "menu") or tap in ("a", "b")):
        out["tap"] = [tap]
    return out
