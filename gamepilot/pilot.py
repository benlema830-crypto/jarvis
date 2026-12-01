"""The pilot: watch the stream, decide, hold the controller.

Two speeds. The director (the local vision model) looks at a frame a couple of times a second and
says what the hands should be doing for the next moment. The hands run 30 times a second: they hold
that until it expires, ease back to neutral when the director falls behind, and let go at once when
the owner takes over.

    python -m gamepilot.pilot --goal "drive to the yellow marker on the minimap"
    python -m gamepilot.pilot --dry --title "^XBOX$"     # no controller: print decisions only

F10 pauses and resumes, F12 ends. Touching a real controller pauses for three seconds.
The same controls are on http://127.0.0.1:7790 (GET /status, POST /goal /pause /resume /stop).
"""
from __future__ import annotations

import argparse
import json
import pathlib
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cv2
import numpy as np
import win32api

from . import capture, strategist, xinput
from . import director as director_mod
from .pad import BUTTONS

DATA = pathlib.Path(__file__).resolve().parent.parent / "data" / "gamepilot"
VK_F10, VK_F12 = 0x79, 0x7B
MAX_HOLD = 1.5  # seconds the hands will hold one decision without a newer one


@dataclass
class Intent:
    lx: float = 0.0
    ly: float = 0.0
    rx: float = 0.0
    ry: float = 0.0
    lt: float = 0.0
    rt: float = 0.0
    hold: set = field(default_factory=set)
    tap: list = field(default_factory=list)
    seconds: float = 0.6
    situation: str = ""
    why: str = ""
    born: float = field(default_factory=time.perf_counter)


def parse_intent(text: str) -> Intent:
    """The director's JSON as an Intent. Anything missing or out of range is neutral."""
    d = json.loads(text)

    def num(key, lo, hi):
        try:
            return max(lo, min(hi, float(d.get(key, 0) or 0)))
        except (TypeError, ValueError):
            return 0.0

    def names(key):
        v = d.get(key) or []
        v = [v] if isinstance(v, str) else v
        return [str(b).lower() for b in v if str(b).lower() in BUTTONS]

    return Intent(
        lx=num("lx", -1, 1), ly=num("ly", -1, 1), rx=num("rx", -1, 1), ry=num("ry", -1, 1),
        lt=num("lt", 0, 1), rt=num("rt", 0, 1), hold=set(names("hold")), tap=names("tap"),
        seconds=max(0.15, min(MAX_HOLD, num("seconds", 0, MAX_HOLD) or 0.6)),
        situation=str(d.get("situation", ""))[:40], why=str(d.get("why", ""))[:160],
    )


class Pilot:
    def __init__(self, goal: str, title: str, dry: bool, width: int, coach: bool = True, model: bool = False,
                 play_seconds: float | None = None, paused: bool = False) -> None:
        self.goal, self.title, self.dry, self.width = goal, title, dry, width
        self.intent = Intent(seconds=0.0)
        self.frame: np.ndarray | None = None
        self.paused, self.running = paused, True
        self.takeover_until = 0.0
        self.status = "starting"
        self.history: list[str] = []
        self.decisions = 0
        self.pad = None
        self.virtual_slots: set[int] = set()
        self.coach = ""
        self.use_coach, self.coach_every = coach, 20.0
        self.use_model = model
        self.play_seconds, self.played, self.model_seconds, self.model_steer = play_seconds, 0.0, 0.0, 0.0
        self.stuck = 0
        self.in_front = False
        self._last_small: np.ndarray | None = None
        self._last_moving = False
        DATA.mkdir(parents=True, exist_ok=True)
        self.log = (DATA / time.strftime("session-%Y%m%d-%H%M%S.jsonl")).open("a", encoding="utf-8")

    # --- eyes -------------------------------------------------------------------------------
    def eyes(self) -> None:
        grab, hwnd = None, None
        while self.running:
            win = capture.find_window(self.title)
            if not win:
                self.status, self.frame, grab = "the stream window is not open", None, None
                time.sleep(1.0)
                continue
            if grab is None or win[0] != hwnd or grab.region != capture.client_rect(win[0]):
                hwnd = win[0]
                grab = capture.Grabber(capture.client_rect(hwnd))
            self.in_front = capture.is_foreground(hwnd)
            self.frame = np.ascontiguousarray(grab.grab())
            time.sleep(1 / 60)

    # --- director ---------------------------------------------------------------------------
    def director(self) -> None:
        while self.running:
            if self.paused or self.frame is None:
                time.sleep(0.1)
                continue
            frame = self.frame
            # Stuck: he chose to move last time and the picture is still the same.
            small = cv2.cvtColor(cv2.resize(frame, (96, 54), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY).astype(np.int16)
            if self._last_small is not None and self._last_moving and float(np.abs(small - self._last_small).mean()) < 2.0:
                self.stuck += 1
            else:
                self.stuck = 0
            self._last_small = small
            # Reflex: three choices in a row with no movement means he is against something. Back out, turning
            # the opposite way to the last steer, without waiting for the model (it kept pushing forward).
            if self.stuck >= 3 and self.intent.situation == "driving":
                steer = -0.6 if self.intent.lx > 0.1 else 0.6 if self.intent.lx < -0.1 else 0.0
                self.intent = Intent(lx=steer, lt=1.0, seconds=1.5, situation="driving", why="backing out")
                self.history.append("[driving] RECOVERY: reversed for 1.5s because the car was stuck against something")
                print("REFLEX: backing out", flush=True)
                time.sleep(1.6)
                self.stuck, self._last_small, self._last_moving = 0, None, False
                continue
            try:
                choice, t = director_mod.decide(frame, self.goal, self.history, self.coach, self.stuck, self.width)
            except Exception as e:  # a bad answer costs one beat, never the session
                self.status = f"director error: {e}"
                time.sleep(0.2)
                continue
            c = director_mod.controls(choice)
            self._last_moving = choice.situation in ("on_foot", "driving") and choice.speed != "stop"
            self.intent = Intent(lx=c["lx"], ly=c["ly"], rx=c["rx"], ry=c["ry"], lt=c["lt"], rt=c["rt"], hold=c["hold"],
                                 tap=c["tap"], seconds=1.2, situation=choice.situation, why=choice.see)
            self.decisions += 1
            line = choice.line()
            self.history.append(line)
            self.log.write(json.dumps({"t": time.time(), "think_s": round(t["total"], 3), "stuck": self.stuck,
                                       "coach": self.coach, "decision": line, "played_s": round(self.played, 1),
                                       "model_s": round(self.model_seconds, 1), "model_steer": round(self.model_steer, 2)}) + "\n")
            self.log.flush()
            if self.decisions % 20 == 1:  # a picture now and then, to review how he played
                cv2.imwrite(str(DATA / f"frame-{int(time.time())}.jpg"), cv2.resize(frame, (960, 540)), [cv2.IMWRITE_JPEG_QUALITY, 80])
            print(f"{t['total']:.2f}s  {'STUCK ' if self.stuck >= 2 else ''}{line}", flush=True)

    # --- coach ------------------------------------------------------------------------------
    def coaching(self, every: float) -> None:
        if not strategist.available():
            return
        while self.running:
            if self.paused or self.frame is None or self.decisions == 0:
                time.sleep(0.5)
                continue
            path = DATA / "coach-frame.jpg"
            cv2.imwrite(str(path), cv2.resize(self.frame, (1280, 720)), [cv2.IMWRITE_JPEG_QUALITY, 85])
            said = strategist.advise(path, self.goal, self.history)
            if said:
                self.coach = said
                print(f"COACH: {said}", flush=True)
            end = time.perf_counter() + every
            while self.running and time.perf_counter() < end and self.stuck < 4:  # sooner when he is badly stuck
                time.sleep(0.5)

    # --- hands ------------------------------------------------------------------------------
    def owner_playing(self) -> bool:
        for slot in xinput.connected():
            if slot in self.virtual_slots:
                continue
            s = xinput.read(slot)
            if s and (s["buttons"] or max(abs(s["lx"]), abs(s["ly"]), abs(s["rx"]), abs(s["ry"])) > 0.3 or max(s["lt"], s["rt"]) > 0.3):
                return True
        return False

    def hands(self) -> None:
        if not self.dry:
            from .padserver import RemotePad

            if RemotePad.available():  # the controller the browser already knows
                self.pad = RemotePad()
                slot = self.pad.slot()  # the owner's own controller can be on this PC too: only the server's slot is Jarvis's
                self.virtual_slots = {slot} if slot is not None else set(xinput.connected())
            else:
                before = xinput.connected()
                from .pad import Pad

                self.pad = Pad()
                self.virtual_slots = {s for s in xinput.connected() if s not in before}
        self.policy = None
        if self.use_model:
            from .policy import DrivePolicy

            if DrivePolicy.available():
                self.policy = DrivePolicy()
                print("driving model loaded: it steers while he drives", flush=True)
        done_taps: Intent | None = None
        keys = {VK_F10: False, VK_F12: False}
        last = time.perf_counter()
        while self.running:
            now = time.perf_counter()
            tick, last = now - last, now
            for vk in keys:  # edge-triggered hotkeys
                down = bool(win32api.GetAsyncKeyState(vk) & 0x8000)
                if down and not keys[vk]:
                    if vk == VK_F12:
                        self.running = False
                    else:
                        self.paused = not self.paused
                keys[vk] = down
            if self.owner_playing():
                self.takeover_until = now + 3.0
            it = self.intent
            live = (not self.paused and now >= self.takeover_until and self.frame is not None
                    and getattr(self, "in_front", False) and now - it.born < it.seconds)
            if self.frame is not None:
                self.status = ("paused" if self.paused else "you have the controller" if now < self.takeover_until
                               else "the stream window is not in front" if not getattr(self, "in_front", False) else "playing")
            lx, rt = it.lx, it.rt
            if live:
                self.played += tick
                if self.play_seconds and self.played >= self.play_seconds:
                    self.running = False
            # The trained model steers while he is driving forward; the director only sets how fast he may go
            # (its gas value is the ceiling) and still owns braking, reversing and everything on foot.
            if live and self.policy and it.situation == "driving" and it.lt == 0 and it.why != "backing out":
                steer, gas, _brake = self.policy.act(self.frame)
                lx, rt = steer, min(max(gas, 0.25), it.rt) if it.rt > 0 else 0.0
                self.model_steer = steer
                self.model_seconds += tick
            if self.pad:
                if live:
                    self.pad.set(lx=lx, ly=it.ly, rx=it.rx, ry=it.ry, lt=it.lt, rt=rt, buttons=it.hold)
                    if it.tap and done_taps is not it:
                        done_taps = it
                        for name in it.tap:
                            self.pad.tap(name)
                else:
                    self.pad.neutral()
            time.sleep(1 / 30)
        if self.pad:
            self.pad.neutral()

    # --- remote control ---------------------------------------------------------------------
    def serve(self, port: int) -> None:
        pilot = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, obj, code=200):
                body = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                self._send({"status": pilot.status, "goal": pilot.goal, "paused": pilot.paused,
                            "decisions": pilot.decisions, "last": pilot.history[-1] if pilot.history else "",
                            "played_s": round(pilot.played, 1), "model_s": round(pilot.model_seconds, 1)})

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}") if n else {}
                if self.path == "/goal" and body.get("goal"):
                    pilot.goal = str(body["goal"])[:400]
                elif self.path == "/pause":
                    pilot.paused = True
                elif self.path == "/resume":
                    pilot.paused = False
                elif self.path == "/stop":
                    pilot.running = False
                else:
                    return self._send({"error": "unknown"}, 404)
                self._send({"ok": True, "goal": pilot.goal, "paused": pilot.paused})

        srv = ThreadingHTTPServer(("127.0.0.1", port), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()

    def run(self, port: int, seconds: float | None) -> None:
        self.serve(port)
        for fn in (self.eyes, self.director):
            threading.Thread(target=fn, daemon=True).start()
        if self.use_coach:
            threading.Thread(target=self.coaching, args=(self.coach_every,), daemon=True).start()
        if seconds:
            timer = threading.Timer(seconds, lambda: setattr(self, "running", False))
            timer.daemon = True  # or the process lives on until it fires, after F12 or /stop already ended the run
            timer.start()
        try:
            self.hands()
        except KeyboardInterrupt:
            pass
        finally:
            self.running = False
            if self.pad:
                self.pad.neutral()
            self.log.close()
            print(f"ended after {self.decisions} decisions and {self.played:.0f}s of play, {self.model_seconds:.0f}s of it "
                  f"steered by the driving model; last status: {self.status}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--goal", default="Explore: walk or drive around the city without hurting anyone or crashing.")
    ap.add_argument("--title", default=capture.STREAM_TITLES)
    ap.add_argument("--dry", action="store_true", help="no controller; print decisions only")
    ap.add_argument("--width", type=int, default=640, help="frame width given to the director")
    ap.add_argument("--port", type=int, default=7790)
    ap.add_argument("--seconds", type=float, default=None, help="end by itself after this long")
    ap.add_argument("--play-seconds", type=float, default=None, help="end after this long of actually holding the controller")
    ap.add_argument("--start-paused", action="store_true", help="wait for F10 before taking the controller")
    ap.add_argument("--no-coach", action="store_true", help="the fast director only, no Claude coach")
    ap.add_argument("--model", action="store_true", help="let the trained driving model steer (it failed its first live run "
                    "on 2026-11-30: off unless asked for)")
    a = ap.parse_args()
    Pilot(a.goal, a.title, a.dry, a.width, coach=not a.no_coach, model=a.model, play_seconds=a.play_seconds,
          paused=a.start_paused).run(a.port, a.seconds)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
