"""Open the night display in headless Chrome against stand-in data and check every plate draws.

Nothing here talks to the running assistant, Home Assistant or the internet: a small server hands the page its own
files and a made-up /night-data (snow in Rosemount at 2:10 on a December night, a launch in a day and a half, a
space station track). Run:

    .venv\\Scripts\\python.exe tests\\check_night_browser.py                 prints PASS or what failed
    .venv\\Scripts\\python.exe tests\\check_night_browser.py --shots DIR     also saves a picture of each plate
    ... --at 2026-12-03T06:30 --weather rain                                another hour, another sky
"""
import argparse
import datetime
import json
import math
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = {"/night": ("night.html", "text/html"), "/night.css": ("night.css", "text/css"),
         "/night.js": ("night.js", "text/javascript"), "/night-kit.js": ("night-kit.js", "text/javascript"),
         "/night-land.js": ("night-land.js", "text/javascript"),
         "/night-clocks.js": ("night-clocks.js", "text/javascript"),
         "/night-own.js": ("night-own.js", "text/javascript")}
PLATES = ("clock", "horizon", "weather", "launch", "station")
FACES = ("stars", "drums", "dial", "sand", "words", "tunnel", "blinds")     # the looks the clock takes in turn
SKIES = {"snow": (73, "snow", 0.6, 0.0), "rain": (63, "rain", 0.0, 3.2), "clear": (0, "clear skies", 0.0, 0.0),
         "storm": (95, "thunderstorms", 0.0, 6.0), "fog": (45, "foggy", 0.0, 0.0)}


def station_track(start):
    """A made-up but station-like path: 51.6 degrees of tilt, once round in 92.7 minutes, the Earth turning under it."""
    tilt, track = math.radians(51.6), []
    for at in range(int(start) - 600, int(start) + 6001, 120):
        u = 2 * math.pi * (at % 5560) / 5560
        lat = math.degrees(math.asin(math.sin(tilt) * math.sin(u)))
        lon = (math.degrees(math.atan2(math.cos(tilt) * math.sin(u), math.cos(u))) - 100 - 360 * (at - start) / 86164 + 540) % 360 - 180
        track.append([at, round(lat, 3), round(lon, 3), 261, 17136])
    return track


def night_data(now, sky="snow", occupied=True):
    local = datetime.datetime.fromtimestamp(now)
    wake = datetime.datetime.combine(local.date(), datetime.time(6, 40))
    code, words, snow, rain = SKIES[sky]
    return {"now": now, "utc_offset": local.astimezone().utcoffset().total_seconds(),
            "place": {"lat": 44.7, "lon": -93.1, "city": "Rosemount"},
            "weather": {"temp": 21, "feels": 12, "unit": "F", "speed_unit": "mph", "code": code, "words": words,
                        "wind": 14, "gusts": 24, "wind_from": 315, "rain": rain, "snow": snow, "cloud": 100 if code else 8,
                        "day": {"label": "today", "high": 28, "low": 14, "words": "snow", "falling": "snow", "chance": 60}},
            "launch": {"name": "Falcon 9 Block 5 | CHORUS", "rocket": "Falcon 9", "mission": "CHORUS", "net": now + 38 * 3600 + 7 * 60,
                       "status": "Go", "exact": True, "pad": "Space Launch Complex 40", "site": "Cape Canaveral SFS, FL, USA",
                       "provider": "SpaceX"},
            "iss": {"track": station_track(now)}, "room": {"occupied": occupied, "lights": False},
            "wake": {"prev": (wake - datetime.timedelta(days=1)).timestamp() if wake > local else wake.timestamp(),
                     "next": wake.timestamp() if wake > local else (wake + datetime.timedelta(days=1)).timestamp()},
            "night": True}


def note(now):
    """What the PC leaves a display that runs by itself (night_dash.note), written an hour ago."""
    full = night_data(now)
    return {"own": True, "now": now - 3600, "utc_offset": full["utc_offset"], "wake": full["wake"],
            "place": dict(full["place"], fahrenheit=True)}


def outside(route):
    """Stand-ins for the three services the page asks itself when it runs alone, in the shapes they answer in."""
    address, now = route.request.url, time.time()
    if "open-meteo" in address:
        body = {"current": {"time": "2026-12-03T02:00", "temperature_2m": 20.6, "apparent_temperature": 12.2,
                            "weather_code": 73, "wind_speed_10m": 14.1, "wind_direction_10m": 315, "wind_gusts_10m": 24,
                            "precipitation": 0.4, "rain": 0, "showers": 0, "snowfall": 0.6, "cloud_cover": 100, "is_day": 0},
                "daily": {"temperature_2m_max": [28.2, 30], "temperature_2m_min": [14.1, 12],
                          "precipitation_probability_max": [60, 20], "weather_code": [73, 3]}}
    elif "thespacedevs" in address:
        net = datetime.datetime.fromtimestamp(now + 38 * 3600, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        body = {"results": [{"id": "a", "name": "Falcon 9 Block 5 | CHORUS", "net": net, "status": {"abbrev": "Go"},
                             "net_precision": {"abbrev": "SEC"}, "mission": {"name": "CHORUS"},
                             "rocket": {"configuration": {"name": "Falcon 9"}},
                             "pad": {"name": "Space Launch Complex 40", "location": {"name": "Cape Canaveral SFS, FL, USA"}},
                             "launch_service_provider": {"name": "SpaceX"}}]}
    else:
        asked = [int(stamp) for stamp in address.split("timestamps=")[1].split("&")[0].split(",")]
        path = {row[0]: row for row in station_track(asked[0] + 600)}
        body = [{"timestamp": at, "latitude": path[at][1], "longitude": path[at][2], "altitude": 261.4, "velocity": 17136.2}
                for at in asked if at in path]
    route.fulfill(status=200, content_type="application/json", headers={"Access-Control-Allow-Origin": "*"},
                  body=json.dumps(body))


def serve(state):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            route = self.path.split("?")[0]
            if route in FILES:
                name, kind = FILES[route]
                body = (ROOT / "hud" / name).read_bytes()
            elif route == "/night-data":
                answer = note(time.time()) if state.get("own") else night_data(state["now"], state["sky"], state["occupied"])
                body, kind = json.dumps(answer).encode(), "application/json"
            elif route == "/ui-version":
                body, kind = b'{"version": "check"}', "application/json"
            else:
                return self.send_error(404)
            self.send_response(200)
            self.send_header("Content-Type", kind + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


LIT = """() => { const c = document.getElementById('sky'), x = c.getContext('2d'), d = x.getImageData(0, 0, c.width, c.height).data;
  let lit = 0; for (let i = 0; i < d.length; i += 4 * 97) if (d[i] > 40) lit++; return lit; }"""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--shots")
    parser.add_argument("--at", default="2026-12-03T02:10")
    parser.add_argument("--weather", default="snow", choices=sorted(SKIES))
    parser.add_argument("--size", default="1600x900")
    parser.add_argument("--wait", type=float, default=7.0)
    parser.add_argument("--only")
    parser.add_argument("--face", choices=FACES, help="only this face of the clock")
    args = parser.parse_args()
    from playwright.sync_api import sync_playwright
    width, height = map(int, args.size.split("x"))
    state = {"now": datetime.datetime.fromisoformat(args.at).timestamp(), "sky": args.weather, "occupied": True}
    server = serve(state)
    base = f"http://127.0.0.1:{server.server_address[1]}"
    problems = []
    with sync_playwright() as play:
        browser = play.chromium.launch(channel="chrome", args=["--enable-unsafe-swiftshader"])
        page = browser.new_page(viewport={"width": width, "height": height})
        page.on("pageerror", lambda error: problems.append(f"script error: {error}"))
        page.on("console", lambda message: problems.append(f"console {message.type}: {message.text}")
                if message.type == "error" and "404" not in message.text else None)
        views = [("clock", args.face)] if args.face else [(args.only, None)] if args.only else \
            [(plate, None) for plate in PLATES] + [("clock", face) for face in FACES[1:]]
        for plate, face in views:
            name = f"clock-{face}" if face else plate
            page.goto(f"{base}/night?plate={plate}&at={args.at}" + (f"&face={face}" if face else ""))
            page.wait_for_function("window.nightDisplay && window.nightDisplay.data.weather")
            page.wait_for_timeout(int(args.wait * 1000))
            if page.evaluate("window.nightDisplay.stage.plate.id") != plate:
                problems.append(f"{name}: the page is showing {page.evaluate('window.nightDisplay.stage.plate.id')}")
            if face and page.evaluate("window.nightDisplay.face") != face:
                problems.append(f"{name}: the clock is wearing {page.evaluate('window.nightDisplay.face')}")
            if page.evaluate(LIT) < 40:
                problems.append(f"{name}: almost nothing is drawn")
            if args.shots:
                Path(args.shots).mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(Path(args.shots) / f"{name}.png"))
        if not args.only and not args.face:
            # The room empties: the screen goes black.
            page.goto(f"{base}/night?stay&at={args.at}")
            page.wait_for_function("window.nightDisplay && window.nightDisplay.data.weather")
            state["occupied"] = False
            page.wait_for_timeout(1000)
            page.evaluate("fetch('/night-data').then(r => r.json()).then(d => Object.assign(window.nightDisplay.data.room, d.room))")
            page.wait_for_timeout(13000)
            if page.evaluate(LIT) != 0:
                problems.append("the room is empty and the screen is not black")
            # By itself, as on the projector: the PC left a note an hour ago and answers nothing else. The page keeps
            # its own time and fetches the forecast, the launch and the station from the services themselves.
            state["own"] = True
            page.route(re.compile(r"open-meteo|thespacedevs|wheretheiss"), outside)
            page.goto(f"{base}/night")
            try:
                page.wait_for_function("window.nightDisplay && window.nightDisplay.data.weather && "
                                       "window.nightDisplay.data.launch && window.nightDisplay.data.iss", timeout=40000)
            except Exception:
                problems.append("by itself: the forecast, the launch or the station never arrived")
            else:
                got = page.evaluate("window.nightDisplay.data")
                if (got["weather"]["temp"], got["weather"]["words"], got["weather"]["snow"]) != (21, "snow", 0.6):
                    problems.append(f"by itself: the forecast came out as {got['weather']}")
                if got["launch"]["mission"] != "CHORUS" or not got["launch"]["exact"]:
                    problems.append(f"by itself: the launch came out as {got['launch']}")
                if len(got["iss"]["track"]) != 56:
                    problems.append(f"by itself: the station's path has {len(got['iss']['track'])} points")
                if got["room"] != {}:
                    problems.append("by itself: the page thinks it knows whether the room is empty")
                page.wait_for_timeout(1500)
                near = {(datetime.datetime.now() + datetime.timedelta(seconds=s)).strftime("%I:%M %p").lstrip("0") for s in (-60, 0)}
                if page.inner_text("#say") not in near:
                    problems.append(f"by itself: the clock says {page.inner_text('#say')!r}, an hour-old note's time, not now")
                if page.evaluate(LIT) < 40:
                    problems.append("by itself: almost nothing is drawn")
        browser.close()
    server.shutdown()
    print("PASS" if not problems else "FAIL\n" + "\n".join(dict.fromkeys(problems)))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
