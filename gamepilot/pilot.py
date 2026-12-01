"""The pilot: watch the stream, decide, hold the controller.

Two speeds. The director (the local vision model) looks at a frame a couple of times a second and
says what the hands should be doing for the next moment. The hands run 30 times a second: they hold
that until it expires, ease back to neutral when the director falls behind, and let go at once when
the owner takes over.

    python -m gamepilot.pilot --goal "drive to the yellow marker on the minimap"
    python -m gamepilot.pilot --dry --title "^XBOX$"     # no controller: print decisions only

F8 hands the wheel over and takes it back, F9 ends. Touching the owner's controller at all makes the pilot let
go for three seconds. (F10 and F12 still work, but not in a browser: there F10 moves the focus to the browser's
menu, and the stream page stops passing the controller on until it is clicked; F12 opens the developer tools.
A button combination on the controller was tried and dropped: clicking both sticks is a move in the game.)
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

from . import capture, route, strategist, traffic, xinput
from . import director as director_mod
from .pad import BUTTONS
from .picture import RECORD_SIZE, PictureWatch

DATA = pathlib.Path(__file__).resolve().parent.parent / "data" / "gamepilot"
VK_F8, VK_F9, VK_F10, VK_F12 = 0x77, 0x78, 0x79, 0x7B
PAUSE_KEYS, END_KEYS = (VK_F8, VK_F10), (VK_F9, VK_F12)
MAX_HOLD = 1.5  # seconds the hands will hold one decision without a newer one
# "Stuck" is: he chose to move and the picture stayed the same. The backing-out reflex needs that this many choices
# in a row (about 3 s), and nothing counts in the first seconds after he takes the controller or after a reflex.
# With 3 choices and no settling time, the first live run (2026-11-30) rocked back and forth on the spot for 14 s:
# a car pulling away from a standstill looks stuck for the first second and a half, and so does one that has just
# been thrown into reverse.
STUCK_CHOICES, SETTLE = 6, 3.0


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
                 play_seconds: float | None = None, paused: bool = False, follow: bool = True, record: bool = True,
                 see_traffic: bool = True) -> None:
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
        self.use_minimap, self.use_record, self.route_seconds = follow, record, 0.0
        # what the hands did on their last beat, for the flight recorder
        self.out = {"live": 0, "by": "", "lx": 0.0, "rt": 0.0, "lt": 0.0, "seen": 0, "curve": 0.0, "limit": 99.0, "side": 0.0,
                    "speed": -1.0, "target": 0.0, "route_m": 0.0,
                    "heading": 0.0, "arrow": 0, "t_brake": 0.0, "t_gas": 1.0, "t_near": 99.0, "t_what": ""}
        self.cruise = 12.0                       # m/s it holds on an open road (43 km/h)
        self.map_now: np.ndarray | None = None   # the minimap as last cut out, full size, for the flight recorder
        self.watch = PictureWatch()              # where the game picture is in the window
        self.use_traffic, self.traffic, self.traffic_seconds = see_traffic, traffic.Traffic(), 0.0
        self.traffic_log = None
        self.stuck = 0
        self.in_front = False
        self.moving_since = time.perf_counter()   # when he last took the controller, or finished backing out
        self.max_gas = 1.0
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
        warm_at, ready = -1e9, False
        while self.running:
            if self.paused or self.frame is None:
                # Waiting for the hand-over. The vision model drops out of the graphics card when it is not asked
                # anything for a while, and loading it again takes 40 seconds: ask it something every two minutes,
                # so the car moves the moment the wheel is handed over.
                if self.paused and self.frame is not None and time.perf_counter() - warm_at > 120:
                    warm_at = time.perf_counter()
                    try:
                        director_mod.decide(self.frame, self.goal, [], "", 0, self.width)
                        if not ready:
                            ready = True
                            print("READY: press F8 to hand over the wheel", flush=True)
                    except Exception as e:
                        print(f"the vision model did not answer ({e}); trying again in two minutes", flush=True)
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
            if time.perf_counter() - self.moving_since < SETTLE or self.out["live"] == 0:
                self.stuck = 0   # still pulling away, or not holding the controller at all
            if self.out["t_gas"] < 0.2:
                self.stuck = 0   # standing still on purpose: something is in the way
            # Reflex: that many choices in a row with no movement means he is against something. Back out, turning
            # the opposite way to the last steer, without waiting for the model (it kept pushing forward).
            if self.stuck >= STUCK_CHOICES and self.intent.situation == "driving":
                steer = -0.6 if self.intent.lx > 0.1 else 0.6 if self.intent.lx < -0.1 else 0.0
                self.intent = Intent(lx=steer, lt=1.0, seconds=1.5, situation="driving", why="backing out")
                self.history.append("[driving] RECOVERY: reversed for 1.5s because the car was stuck against something")
                print("REFLEX: backing out", flush=True)
                time.sleep(1.6)
                self.stuck, self._last_small, self._last_moving = 0, None, False
                self.moving_since = time.perf_counter()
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
                                       "model_s": round(self.model_seconds, 1), "model_steer": round(self.model_steer, 2),
                                       "route_s": round(self.route_seconds, 1), "by": self.out["by"], "out_lx": round(self.out["lx"], 2)}) + "\n")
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
        watch = self.watch
        driver = route.Driver() if self.use_minimap else None
        on_route, off_route, stopping_until = 0.0, 0.0, 0.0   # seconds following the line, seconds since it went, braking to a halt until
        if self.use_model:
            from .policy import DrivePolicy

            if DrivePolicy.available():
                self.policy = DrivePolicy(watch)
                print("driving model loaded: it steers while he drives and no route is set", flush=True)
        done_taps: Intent | None = None
        keys = dict.fromkeys(PAUSE_KEYS + END_KEYS, False)
        last = time.perf_counter()
        while self.running:
            now = time.perf_counter()
            tick, last = now - last, now
            for vk in keys:  # edge-triggered hotkeys
                down = bool(win32api.GetAsyncKeyState(vk) & 0x8000)
                if down and not keys[vk]:
                    if vk in END_KEYS:
                        self.running = False
                    else:
                        self.paused = not self.paused
                        print("paused" if self.paused else "handed over", flush=True)
                keys[vk] = down
            if self.owner_playing():
                self.takeover_until = now + 3.0
            it = self.intent
            frame = self.frame
            live = (not self.paused and now >= self.takeover_until and frame is not None
                    and getattr(self, "in_front", False) and now - it.born < it.seconds)
            plan, speed = None, None
            if frame is not None and self.in_front:   # only the stream itself says where the picture is, not what covers it
                watch.update(frame, now)
                if driver and watch.sure:  # on every beat, also while the owner drives: the flight recorder keeps it
                    plan = driver.act(watch.cut(frame), now)
                    speed, self.map_now = driver.speed, driver.map
            if live and not self.out["live"]:
                self.moving_since = now   # he has just taken the controller
            if frame is not None:
                self.status = ("paused" if self.paused else "you have the controller" if now < self.takeover_until
                               else "the stream window is not in front" if not getattr(self, "in_front", False) else "playing")
            lx, rt, lt = it.lx, it.rt, it.lt
            if live:
                self.played += tick
                if self.play_seconds and self.played >= self.play_seconds:
                    self.running = False
            # While he drives forward the steering comes from the route line on the minimap when there is one,
            # else from the trained model when that is switched on, else from the director. The director always
            # sets how fast he may go (its gas value is the ceiling) and owns braking, reversing and being on foot.
            forward = live and it.situation == "driving" and it.lt == 0 and it.why != "backing out"
            by = "director" if live else ""
            target = 0.0
            if forward and plan is not None and plan.seen:
                # The route line steers. With the speed known, the pedals hold a speed: the cruising speed (scaled
                # by how fast the director says he may go), or less for the bends and the end of the route ahead.
                lx, by = plan.steer, "route"
                if speed is not None:
                    target = min(self.cruise * it.rt / 0.65, plan.limit)
                    rt, brake = route.pedals(speed, target, self.max_gas, lx)
                    lt = max(lt, brake)
                else:
                    rt = 0.6 * it.rt   # blind to its own speed: gently
                self.route_seconds += tick
                on_route, off_route = on_route + tick, 0.0
            elif forward and on_route > 3.0 and now >= stopping_until:
                # It was following the line and the line is gone: he has arrived (the game takes the route away at
                # the waypoint), or lost it. Either way the weak director must not take over at speed: stop, hand back.
                off_route += tick
                if off_route > 1.0:
                    stopping_until, on_route = now + 2.5, 0.0
                    print("the route ended: stopping and handing the wheel back (F8 to go on)", flush=True)
            elif forward and self.policy:
                steer, gas, _brake = self.policy.act(frame)
                lx, rt, by = steer, min(max(gas, 0.25), it.rt) if it.rt > 0 else 0.0, "model"
                self.model_steer = steer
                self.model_seconds += tick
            rt = min(rt, self.max_gas)
            if now < stopping_until:
                lx, rt, lt, by = 0.0, 0.0, 0.7, "arrived"
                if stopping_until - now < 0.1:
                    self.paused = True
            # Traffic has the last word on speed: less gas, or the brake, for whatever is in the car's way.
            seen = self.traffic
            fresh = now - seen.at < 0.6
            if forward and fresh:
                rt *= seen.gas
                if seen.brake > 0:
                    lt, rt = max(lt, seen.brake), 0.0
                    self.traffic_seconds += tick
            self.out = {"live": int(live), "by": by, "lx": lx if live else 0.0, "rt": rt if live else 0.0, "lt": lt if live else 0.0,
                        "t_brake": seen.brake if fresh else 0.0, "t_gas": seen.gas if fresh else 1.0,
                        "t_near": seen.near if fresh else 99.0, "t_what": seen.what if fresh else "",
                        "seen": int(bool(plan and plan.seen)), "curve": plan.curve if plan else 0.0,
                        "limit": plan.limit if plan else 99.0, "side": plan.side if plan else 0.0,
                        "route_m": plan.length if plan else 0.0, "speed": -1.0 if speed is None else speed, "target": target,
                        "heading": plan.heading if plan else 0.0, "arrow": int(bool(plan and plan.arrow))}
            if self.pad:
                if live:
                    self.pad.set(lx=lx, ly=it.ly, rx=it.rx, ry=it.ry, lt=lt, rt=rt, buttons=it.hold)
                    if it.tap and done_taps is not it:
                        done_taps = it
                        for name in it.tap:
                            self.pad.tap(name)
                else:
                    self.pad.neutral()
            time.sleep(1 / 30)
        if self.pad:
            self.pad.neutral()

    # --- traffic ------------------------------------------------------------------------------
    def seeing(self) -> None:
        """Look for vehicles and people in the game picture, about fifteen times a second, and keep what they
        call for in self.traffic. The hands apply it."""
        try:
            eyes = traffic.Eyes()
        except Exception as e:   # no detector: say so and drive without (the director still looks, twice a second)
            print(f"traffic: the detector could not be loaded ({e}); driving without it", flush=True)
            return
        print("traffic: watching for vehicles and people", flush=True)
        steady = traffic.Steady()
        while self.running:
            frame = self.frame
            if frame is None or not self.in_front or not self.watch.sure:
                time.sleep(0.05)
                continue
            t0 = time.perf_counter()
            picture = self.watch.cut(frame)
            if picture.shape[1] > 960:   # the detector works at 640 wide anyway; shrinking here is quicker
                picture = cv2.resize(picture, (960, round(picture.shape[0] * 960 / picture.shape[1])), interpolation=cv2.INTER_AREA)
            things = eyes.see(picture)
            if self.out["arrow"] and abs(self.out["heading"]) > 0.6:
                # The camera is not behind the car, so "ahead" is not up the picture and nothing can be judged
                # to be in the way. Go gently until it swings back.
                seen = traffic.Traffic(gas=0.5, things=things)
            else:
                seen = traffic.judge(things, self.out["lx"])
            self.traffic = steady.take(seen, time.perf_counter())
            if self.traffic_log:
                self.traffic_log.write(json.dumps({"t": round(time.time(), 3), "near": round(seen.near, 2), "what": seen.what, "brake": round(seen.brake, 2),
                                                   "gas": round(seen.gas, 2), "things": [[t.kind, round(t.sure, 2), round(t.x0, 3), round(t.y0, 3), round(t.x1, 3),
                                                                                         round(t.y1, 3), round(t.near, 2), int(t.in_way)] for t in things]}) + "\n")
            time.sleep(max(0.0, 1 / 15 - (time.perf_counter() - t0)))

    # --- flight recorder ----------------------------------------------------------------------
    def recording(self) -> None:
        """Everything about a run, 20 times a second, so it can be looked at afterwards: the picture, the owner's
        controller, and what the pilot did and why. Same layout as recorder.py (the trainer can read it), with
        the pilot's columns added. In data/gamepilot/runs/<time>."""
        import csv

        folder = DATA / "runs" / time.strftime("%Y%m%d-%H%M%S")
        (folder / "frames").mkdir(parents=True)
        (folder / "maps").mkdir()
        self.traffic_log = (folder / "traffic.jsonl").open("w", encoding="utf-8")   # every look of the traffic watch, with its boxes
        n, idle_since, nxt = 0, time.perf_counter(), time.perf_counter()
        with (folder / "actions.csv").open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["t", "frame", "lx", "ly", "rx", "ry", "lt", "rt", "buttons", "live", "by", "out_lx", "out_rt", "out_lt",
                        "seen", "curve", "limit", "side", "situation", "stuck", "paused", "heading", "arrow", "t_brake", "t_gas", "t_near", "t_what",
                        "speed", "target", "route_m"])
            while self.running:
                nxt = max(nxt + 1 / 20, time.perf_counter() - 0.5)
                time.sleep(max(0.0, nxt - time.perf_counter()))
                frame = self.frame
                if frame is None or not self.in_front:
                    continue
                owner = next((s for s in (xinput.read(slot) for slot in xinput.connected() if slot not in self.virtual_slots) if s), None)
                now = time.perf_counter()
                driving = owner and (owner["buttons"] or max(abs(owner["lx"]), owner["lt"], owner["rt"]) > 0.25)
                if not self.paused or (driving and self.out["seen"]):   # while paused, only the owner following a route is worth keeping
                    idle_since = now
                if now - idle_since > 5.0:   # paused and nothing to learn from
                    continue
                name = f"{n:07d}.jpg"
                cv2.imwrite(str(folder / "frames" / name), cv2.resize(frame, RECORD_SIZE, interpolation=cv2.INTER_AREA), [cv2.IMWRITE_JPEG_QUALITY, 85])
                o, out, small_map = owner or {}, self.out, self.map_now
                if small_map is not None and n % 2 == 0:   # the minimap at full size, ten times a second: what the follower read
                    cv2.imwrite(str(folder / "maps" / name), small_map, [cv2.IMWRITE_JPEG_QUALITY, 92])
                w.writerow([f"{time.time():.3f}", name] + [f"{o.get(k, 0.0):.3f}" for k in ("lx", "ly", "rx", "ry", "lt", "rt")] + [o.get("buttons", 0),
                           out["live"], out["by"], f"{out['lx']:.3f}", f"{out['rt']:.3f}", f"{out['lt']:.3f}", out["seen"], f"{out['curve']:.4f}",
                           f"{out['limit']:.1f}", f"{out['side']:.2f}", self.intent.situation, self.stuck, int(self.paused),
                           f"{out['heading']:.3f}", out["arrow"], f"{out['t_brake']:.2f}", f"{out['t_gas']:.2f}", f"{out['t_near']:.1f}", out["t_what"],
                           f"{out['speed']:.1f}", f"{out['target']:.1f}", f"{out['route_m']:.0f}"])
                n += 1
                if n % 100 == 0:
                    f.flush()
        log, self.traffic_log = self.traffic_log, None
        log.close()
        print(f"flight recorder: {n} frames in {folder}", flush=True)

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
                            "played_s": round(pilot.played, 1), "model_s": round(pilot.model_seconds, 1),
                            "route_s": round(pilot.route_seconds, 1), "by": pilot.out["by"], "route_seen": pilot.out["seen"],
                            "speed": round(pilot.out["speed"], 1), "target": round(pilot.out["target"], 1),
                            "traffic": {"near": round(pilot.out["t_near"], 1), "what": pilot.out["t_what"], "brake": round(pilot.out["t_brake"], 2)}})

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
        if self.use_traffic:
            threading.Thread(target=self.seeing, daemon=True).start()
        recorder = threading.Thread(target=self.recording) if self.use_record else None
        if recorder:
            recorder.start()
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
            if recorder:
                recorder.join(timeout=3)
            self.log.close()
            print(f"ended after {self.decisions} decisions and {self.played:.0f}s of play: {self.route_seconds:.0f}s steered by the route "
                  f"line, {self.model_seconds:.0f}s by the driving model, {self.traffic_seconds:.0f}s on the brake for traffic; last status: {self.status}")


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
    ap.add_argument("--no-minimap", action="store_true", help="do not steer by the route line on the minimap")
    ap.add_argument("--max-gas", type=float, default=1.0, help="never press the gas further than this (0..1)")
    ap.add_argument("--cruise", type=float, default=12.0, help="metres a second it holds on an open road when following a route (12 = 43 km/h)")
    ap.add_argument("--no-record", action="store_true", help="no flight recorder (data/gamepilot/runs)")
    ap.add_argument("--no-traffic", action="store_true", help="do not watch for vehicles and people")
    ap.add_argument("--no-coach", action="store_true", help="the fast director only, no Claude coach")
    ap.add_argument("--model", action="store_true", help="let the trained driving model steer (it failed its first live run "
                    "on 2026-11-30: off unless asked for)")
    a = ap.parse_args()
    pilot = Pilot(a.goal, a.title, a.dry, a.width, coach=not a.no_coach, model=a.model, play_seconds=a.play_seconds,
                  paused=a.start_paused, follow=not a.no_minimap, record=not a.no_record, see_traffic=not a.no_traffic)
    pilot.max_gas = max(0.0, min(1.0, a.max_gas))
    pilot.cruise = max(2.0, a.cruise)
    pilot.run(a.port, a.seconds)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
