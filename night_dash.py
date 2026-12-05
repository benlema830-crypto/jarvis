"""The night display's data: what the laptop on the shelf shows after dark (hud/night.html).

brain.py serves snapshot() at /night-data. It answers at once from what it already holds; anything that needs the
network (the forecast, the next rocket launch, the space station's path, Home Assistant) is fetched in the
background and kept, so a slow or dead source never holds the page up and only leaves its plate out.

    place    where the PC is (the same lookup the spoken forecast uses), for the sun's position and the station
    weather  Open-Meteo: now, today's high and low, wind, what is falling and how hard
    launch   the next rocket launch (Launch Library 2, thespacedevs.com)
    iss      the space station's ground track for the next hour and a half (wheretheiss.at): time, latitude,
             longitude, miles up, miles an hour
    room     Home Assistant: is anyone in the bedroom, and are its lights on
    wake     the morning alarm as it is set now (morning_wakeup): the last one and the next one
    night    should the laptop be showing the night display rather than the agent board (Mode below)

Nothing sent to the outside services names the owner: a latitude and longitude to the forecast, nothing at all to
the other two.
"""
import datetime
import os
import threading
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent
AGENT = {"User-Agent": "night-display/1.0"}
ROOM = "binary_sensor.bedroom_occupied"                  # every sensor's answer together (presence_greeting.ROOM)
LIGHTS = ("light.ceiling_light", "light.bedroom_lamp")   # the room's own lights (lights_out.ROOM_LIGHTS)
NIGHT_MODE = "input_boolean.night_mode"                  # night_mode.py: on means the night display, whatever the hour
ISS_STEP, ISS_BACK, ISS_AHEAD = 120, 600, 6000           # seconds: one point every two minutes, ten back, 100 ahead
ISS_PER_CALL = 10                                        # the most timestamps wheretheiss.at takes at once

EVENING = datetime.time(20, 0)      # the night display may come on from here, once the room is dark
LATE = datetime.time(23, 0)         # ...and from here even when Home Assistant can't say whether it is
MORNING = datetime.time(5, 0)       # lights on after this are someone getting up, not someone still up
FREE_MORNING_END = datetime.time(9, 30)   # a day without an alarm: back to the agent board by now at the latest
AFTER_WAKE = datetime.timedelta(minutes=45)   # an alarm day: the display stays this long after the alarm
FREE_STAY_SECONDS = 45 * 60         # a day without an alarm: this long after the lights come on
BOUNCE_SECONDS = 120                # lights on for less than this at night (a trip to the bathroom) changes nothing


class Kept:
    """A value fetched in the background and kept. get() never waits: it hands back what is held (None until the
    first fetch lands) and starts a refresh when the value is older than `seconds`. A failed fetch keeps the old
    value and tries again after `retry` seconds."""

    def __init__(self, fetch, seconds, retry=120, keep=None):
        self.fetch, self.seconds, self.retry = fetch, seconds, retry
        self.keep = keep if keep is not None else seconds * 6   # how long a stale value is still worth showing
        self.value, self.at, self.next, self.busy = None, 0.0, 0.0, False
        self.lock = threading.Lock()

    def get(self, now=None):
        now = now or time.time()
        with self.lock:
            due = now >= self.next and not self.busy
            if due:
                self.busy = True
            value = self.value if now - self.at <= self.keep else None
        if due:
            threading.Thread(target=self._run, daemon=True, name="night-data").start()
        return value

    def _run(self):
        try:
            value, ok = self.fetch(), True
        except Exception:
            value, ok = None, False
        with self.lock:
            if ok and value is not None:
                self.value, self.at = value, time.time()
            self.next = time.time() + (self.seconds if ok else self.retry)
            self.busy = False


def _json(url, params=None, timeout=10):
    session = requests.Session()
    try:
        response = session.get(url, params=params, timeout=timeout, headers=AGENT)
        response.raise_for_status()
        return response.json()
    finally:
        session.close()


# ---------- where the PC is ----------

def _place():
    import context
    loc = context._location()
    lat, lon = (round(float(part), 2) for part in loc["loc"].split(","))
    return {"lat": lat, "lon": lon, "city": str(loc.get("city") or ""),
            "fahrenheit": loc.get("country") in ("US", "LR", "MM")}


# ---------- the forecast ----------

def _weather():
    place = PLACE.get() or _place()
    fahrenheit = place["fahrenheit"]
    data = _json("https://api.open-meteo.com/v1/forecast", {
        "latitude": place["lat"], "longitude": place["lon"], "timezone": "auto", "forecast_days": 2,
        "current": "temperature_2m,apparent_temperature,weather_code,wind_speed_10m,wind_direction_10m,"
                   "wind_gusts_10m,precipitation,rain,showers,snowfall,cloud_cover,is_day",
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code",
        "temperature_unit": "fahrenheit" if fahrenheit else "celsius",
        "wind_speed_unit": "mph" if fahrenheit else "kmh"})
    return shape_weather(data, fahrenheit)


def shape_weather(data, fahrenheit):
    """Open-Meteo's answer cut down to what the weather plate draws. Rain is mm an hour, snow cm an hour."""
    import context
    cur, day = data["current"], data["daily"]

    def number(value, default=0.0):
        return float(value) if isinstance(value, (int, float)) else default
    # After the evening the plate talks about tomorrow: by then today's high is behind you.
    hour = datetime.datetime.fromisoformat(str(cur.get("time"))).hour if cur.get("time") else 0
    ahead = 1 if hour >= 18 and len(day["temperature_2m_max"]) > 1 else 0
    code = int(number(cur.get("weather_code")))
    day_code = int(number(day["weather_code"][ahead]))
    return {
        "temp": round(number(cur.get("temperature_2m"))), "feels": round(number(cur.get("apparent_temperature"))),
        "unit": "F" if fahrenheit else "C", "speed_unit": "mph" if fahrenheit else "km/h",
        "code": code, "words": context._describe(code),
        "wind": round(number(cur.get("wind_speed_10m"))), "gusts": round(number(cur.get("wind_gusts_10m"))),
        "wind_from": round(number(cur.get("wind_direction_10m"))),
        "rain": round(number(cur.get("rain")) + number(cur.get("showers")), 2),
        "snow": round(number(cur.get("snowfall")), 2), "cloud": round(number(cur.get("cloud_cover"))),
        "day": {"label": "tomorrow" if ahead else "today", "high": round(number(day["temperature_2m_max"][ahead])),
                "low": round(number(day["temperature_2m_min"][ahead])), "words": context._describe(day_code),
                "falling": "snow" if day_code in range(71, 78) or day_code in (85, 86) else "rain",
                "chance": round(number(day["precipitation_probability_max"][ahead]))}}


# ---------- the next launch ----------

def _launch():
    data = _json("https://ll.thespacedevs.com/2.3.0/launches/upcoming/",
                 {"limit": 6, "hide_recent_previous": "true"}, timeout=15)
    return pick_launch(data.get("results") or [], time.time())


def pick_launch(results, now):
    """The first launch that has a real time and hasn't flown: {"name", "rocket", "mission", "net", "site", ...}."""
    for item in results:
        try:
            net = datetime.datetime.fromisoformat(str(item["net"]).replace("Z", "+00:00")).timestamp()
        except (KeyError, ValueError):
            continue
        status = str((item.get("status") or {}).get("abbrev") or "")
        if net < now - 120 or status in ("Success", "Failure", "Partial Failure", "In Flight"):
            continue
        rocket = str(((item.get("rocket") or {}).get("configuration") or {}).get("name") or "")
        mission = str((item.get("mission") or {}).get("name") or "")
        name = str(item.get("name") or "")
        if not rocket or not mission:   # "Falcon 9 Block 5 | CHORUS"
            left, _, right = name.partition("|")
            rocket, mission = rocket or left.strip(), mission or right.strip()
        pad = item.get("pad") or {}
        return {"id": str(item.get("id") or ""), "name": name, "rocket": rocket, "mission": mission, "net": net, "status": status,
                "exact": str((item.get("net_precision") or {}).get("abbrev") or "") in ("SEC", "MIN"),
                "pad": str(pad.get("name") or ""), "site": str((pad.get("location") or {}).get("name") or ""),
                "provider": str((item.get("launch_service_provider") or {}).get("name") or "")}
    return None


# ---------- the space station ----------

def _iss():
    start = int(time.time()) - ISS_BACK
    stamps = list(range(start, start + ISS_BACK + ISS_AHEAD + 1, ISS_STEP))
    track = []
    for at in range(0, len(stamps), ISS_PER_CALL):
        if at:
            time.sleep(1.2)   # the service allows about one request a second
        rows = _json("https://api.wheretheiss.at/v1/satellites/25544/positions",
                     {"timestamps": ",".join(map(str, stamps[at:at + ISS_PER_CALL])), "units": "miles"})
        track += [[int(row["timestamp"]), round(float(row["latitude"]), 3), round(float(row["longitude"]), 3),
                   round(float(row["altitude"])), round(float(row.get("velocity") or 0))] for row in rows]
    return {"track": track} if len(track) >= 2 else None


# ---------- the room ----------

def _home_state(entity):
    import home_assistant
    if not os.getenv("HA_URL"):   # brain.py never loads .env; take only what Home Assistant needs from it
        from dotenv import dotenv_values
        saved = dotenv_values(ROOT / ".env")
        for key in ("HA_URL", "HA_TOKEN"):
            if saved.get(key):
                os.environ.setdefault(key, saved[key])
    return home_assistant._api("GET", f"/api/states/{entity}")


def _room():
    def state(entity):
        try:
            return str(_home_state(entity).get("state"))
        except Exception:
            return ""
    occupied = {"on": True, "off": False}.get(state(ROOM))
    lights = [state(light) for light in LIGHTS]
    lit = True if "on" in lights else False if all(s == "off" for s in lights) else None
    return {"occupied": occupied, "lights": lit, "night_mode": state(NIGHT_MODE) == "on"}


# ---------- the alarm ----------

def wake(now):
    """The alarm either side of `now` (a local datetime): {"prev", "next"} as timestamps, plus today's alarm as a
    datetime under "today" when today has one. Read from the saved setting each time, so a change the owner
    asks Jarvis for shows on the display within seconds."""
    import morning_wakeup
    found = morning_wakeup.around(now)
    return {"prev": found["prev"].timestamp() if found["prev"] else None,
            "next": found["next"].timestamp() if found["next"] else None, "today": found["today"]}


# ---------- night display or agent board ----------

class Mode:
    """Whether the laptop should be showing the night display. It comes on when the room goes dark in the evening
    and stays through the night; a light on for a couple of minutes before 5 AM (someone is up) hands the screen
    back to the agent board. In the morning it stays through the alarm and for 45 minutes after it, so the
    display is there to wake up to; on a day without an alarm it stays 45 minutes after the lights come on."""

    def __init__(self):
        self.on, self.lit_since = False, None

    def decide(self, now, lights, wake_today=None, night_mode=False):
        """now: a local datetime. lights: True, False, or None when Home Assistant can't say. night_mode: the
        owner turned night mode on (night_mode.py), which means the night display at any hour."""
        if night_mode:
            self.on, self.lit_since = True, None
            return True
        t = now.time()
        end = (wake_today + AFTER_WAKE).time() if wake_today else FREE_MORNING_END
        if not (t >= EVENING or t < end):
            self.on, self.lit_since = False, None
            return False
        if lights is None:
            self.on = self.on or t >= LATE or t < end
            return self.on
        if not lights:
            self.on, self.lit_since = True, None
            return True
        self.lit_since = self.lit_since or now
        lit = (now - self.lit_since).total_seconds()
        if not self.on:
            return False
        if MORNING <= t < end:
            self.on = bool(wake_today) or lit < FREE_STAY_SECONDS
        else:
            self.on = lit < BOUNCE_SECONDS
        return self.on


PLACE = Kept(_place, 24 * 3600, retry=300, keep=30 * 24 * 3600)
WEATHER = Kept(_weather, 600, keep=3 * 3600)
LAUNCH = Kept(_launch, 1800, retry=900, keep=6 * 3600)
ISS = Kept(_iss, 2700, retry=300, keep=5400)
ROOM_STATE = Kept(_room, 8, retry=8, keep=120)
MODE = Mode()


def snapshot(now=None):
    """Everything the night display reads, in one answer."""
    now = now or time.time()
    local = datetime.datetime.fromtimestamp(now)
    alarm = wake(local)
    room = ROOM_STATE.get(now) or {"occupied": None, "lights": None}
    place = PLACE.get(now)
    return {"now": now, "utc_offset": local.astimezone().utcoffset().total_seconds(),
            "place": {key: place[key] for key in ("lat", "lon", "city", "fahrenheit")} if place else None,
            "weather": WEATHER.get(now), "launch": LAUNCH.get(now), "iss": ISS.get(now), "room": room,
            "wake": {"prev": alarm["prev"], "next": alarm["next"]},
            "night": MODE.decide(local, room.get("lights"), alarm["today"], bool(room.get("night_mode")))}


def note(now=None):
    """What a display running by itself needs from the PC before the PC goes to sleep: the place, the clock's
    offset and the alarm. The bedroom projector shows the night display that way (projector.night); "own" tells
    the page to fetch the forecast, the launch and the station itself (hud/night-own.js)."""
    now = now or time.time()
    local = datetime.datetime.fromtimestamp(now)
    try:
        place = PLACE.value or _place()
    except Exception:
        place = None        # no sun, no forecast; the clock, the launch and the station still show
    alarm = wake(local)
    return {"own": True, "now": now, "utc_offset": local.astimezone().utcoffset().total_seconds(), "place": place,
            "wake": {"prev": alarm["prev"], "next": alarm["next"]}}
