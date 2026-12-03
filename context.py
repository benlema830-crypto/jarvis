"""Live information Jarvis can look up: calendar, weather, system status."""

import datetime
import functools
import os
import time
from urllib.parse import urlsplit

import icalendar
import psutil
import recurring_ical_events
import requests

import worksafe
import preferences


def _fmt_time(dt: datetime.datetime) -> str:
    return dt.strftime("%I:%M %p").lstrip("0")


def _day_label(d: datetime.date) -> str:
    today = datetime.date.today()
    if d == today:
        return "Today"
    if d == today + datetime.timedelta(days=1):
        return "Tomorrow"
    return d.strftime("%A %b %d")


def calendar_urls() -> list[str]:
    """ICS links from Outlook, Google, iCloud, etc. (GOOGLE_CALENDAR_ICS_URL is the old name)."""
    saved = preferences.read()
    if "calendar_urls" in saved:
        return saved["calendar_urls"]
    raw = ",".join(os.getenv(k, "") for k in ("CALENDAR_ICS_URLS", "GOOGLE_CALENDAR_ICS_URL"))
    urls = [u.strip() for u in raw.split(",") if u.strip()]
    return ["https://" + u[len("webcal://"):] if u.lower().startswith("webcal://") else u for u in urls]


def _get(url, tries=2, pause=2.0, **kwargs):
    """requests.get that tries once more after a short pause. The 6:40 briefing runs seconds after the PC wakes,
    and a single attempt lost the forecast on 2026-11-24 and 11-27; the calendar feed dropped single requests
    about seventy times in three weeks."""
    for attempt in range(tries):
        try:
            return requests.get(url, **kwargs)
        except requests.RequestException:
            if attempt == tries - 1:
                raise
            time.sleep(pause)


def fetch_calendar(url):
    """Read a bounded calendar feed. Never include its private URL in errors."""
    try:
        with _get(url, timeout=(5, 10), stream=True) as response:
            response.raise_for_status()
            content = bytearray()
            for chunk in response.iter_content(65536):
                content.extend(chunk)
                if len(content) > 5 * 1024 * 1024:
                    raise ValueError("Calendar is larger than the 5 MB limit.")
        if not bytes(content).lstrip().startswith(b"BEGIN:VCALENDAR"):
            raise ValueError("That is not an ICS calendar feed. Copy the ICS link, not the HTML link.")
        return icalendar.Calendar.from_ical(bytes(content))
    except requests.RequestException:
        raise ValueError("Could not reach the calendar feed. Check the ICS link and internet connection.") from None


def connect_calendar(url):
    url = url.strip()
    if url.lower().startswith("webcal://"):
        url = "https://" + url[len("webcal://"):]
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        raise ValueError("Paste a complete HTTPS calendar subscription link.")
    fetch_calendar(url)  # Keep the previous working connection if validation fails.
    preferences.update(calendar_urls=[url])


def upcoming_events(days: int = 1, open_outlook: bool = False) -> str:
    """Events from now until the end of the day `days` days from today.

    Background reads never automate Outlook. An explicit open_outlook=True retains
    the existing window-based reader for callers that deliberately request it."""
    urls = calendar_urls()
    if not urls and open_outlook and worksafe.outlook_allowed():
        import outlook_calendar  # only loaded when used: it sets up UI Automation
        return outlook_calendar.upcoming(days, launch=open_outlook)
    if not urls:
        return "Calendar not connected. Use Connect calendar in the Schedule panel to add your Outlook ICS link."

    events = event_list(days)
    if not events:
        return "Nothing scheduled."
    lines = []
    for ev in events[:15]:
        start = ev["start"]
        when = f"{_day_label(start.date())} (all day)" if ev["all_day"] else f"{_day_label(start.date())} {_fmt_time(start)}"
        lines.append(f"  - {when}: {ev['title']}" + (f" @ {ev['location']}" if ev["location"] else ""))
    return "\n".join(lines)


def event_list(days: int = 1) -> list[dict]:
    """Subscribed-calendar events from now until the end of the day `days` days from today, soonest first,
    as {"start": aware datetime (midnight for all-day), "title", "location", "all_day"}."""
    now = datetime.datetime.now().astimezone()
    end = datetime.datetime.combine(
        now.date() + datetime.timedelta(days=days), datetime.time.max
    ).astimezone()
    events = []
    for url in calendar_urls():
        for ev in recurring_ical_events.of(fetch_calendar(url)).between(now, end):
            start = ev.get("DTSTART").dt
            all_day = not isinstance(start, datetime.datetime)
            if all_day:
                start = datetime.datetime.combine(start, datetime.time.min).astimezone()
            else:
                start = start.astimezone()  # naive times are treated as local
            events.append({"start": start, "title": str(ev.get("SUMMARY", "Untitled event")),
                           "location": str(ev.get("LOCATION", "")).strip(), "all_day": all_day})
    events.sort(key=lambda e: e["start"])
    return events


def starting_soon(minutes: int = 15) -> list[tuple[datetime.datetime, str]]:
    """Timed events (not all-day) starting within the next `minutes`, as (start, title)."""
    now = datetime.datetime.now().astimezone()
    soon = []
    for url in calendar_urls():
        for ev in recurring_ical_events.of(fetch_calendar(url)).between(now, now + datetime.timedelta(minutes=minutes)):
            start = ev.get("DTSTART").dt
            if isinstance(start, datetime.datetime) and start.astimezone() >= now:
                soon.append((start.astimezone(), str(ev.get("SUMMARY", "Untitled event"))))
    return sorted(soon)


@functools.lru_cache(maxsize=1)
def _location() -> dict:
    return _get("https://ipinfo.io/json", timeout=5).json()


def _describe(code: int) -> str:
    for codes, text in [
        ((0,), "clear skies"), ((1,), "mostly clear"), ((2,), "partly cloudy"), ((3,), "overcast"),
        ((45, 48), "foggy"), (range(51, 58), "drizzle"), (range(61, 68), "rain"),
        (range(71, 78), "snow"), (range(80, 83), "rain showers"), ((85, 86), "snow showers"),
        (range(95, 100), "thunderstorms"),
    ]:
        if code in codes:
            return text
    return "unsettled weather"


def _feel(temperature, fahrenheit):
    """A plain word for how cold or hot a temperature is, so "21 degrees" is never met with "a light jacket"
    (the local brain's morning briefing, 2026-11-13). Empty for ordinary temperatures."""
    f = temperature if fahrenheit else temperature * 9 / 5 + 32
    for limit, word in ((0, "dangerously cold"), (20, "bitterly cold, well below freezing"), (32, "below freezing"),
                        (45, "cold")):
        if f <= limit:
            return word
    return "very hot" if f >= 95 else "hot" if f >= 85 else ""


def weather() -> str:
    loc = _location()
    lat, lon = loc["loc"].split(",")
    fahrenheit = loc.get("country") in ("US", "LR", "MM")
    unit = "F" if fahrenheit else "C"
    speed = "mph" if fahrenheit else "km/h"
    data = _get(
        "https://api.open-meteo.com/v1/forecast",
        params={
            "latitude": lat, "longitude": lon, "timezone": "auto", "forecast_days": 2,
            "current": "temperature_2m,apparent_temperature,weather_code,wind_speed_10m",
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code",
            "temperature_unit": "fahrenheit" if fahrenheit else "celsius",
            "wind_speed_unit": "mph" if fahrenheit else "kmh",
        },
        timeout=6,
    ).json()
    cur, day = data["current"], data["daily"]
    now, feels = cur["temperature_2m"], cur.get("apparent_temperature")
    felt = f", feels like {feels:.0f}°{unit}" if feels is not None and abs(feels - now) >= 4 else ""
    word = _feel(now, fahrenheit)
    wind = cur.get("wind_speed_10m")
    windy = f", wind {wind:.0f} {speed}" if wind is not None and wind >= (15 if fahrenheit else 24) else ""

    def falling(code, chance):
        kind = "snow" if code in range(71, 78) or code in (85, 86) else "rain"
        return f"{chance}% chance of {kind}"
    return (
        f"{loc.get('city', 'Your area')}: now {now:.0f}°{unit}{' (' + word + ')' if word else ''}{felt}, "
        f"{_describe(cur['weather_code'])}{windy}. "
        f"Today {_describe(day['weather_code'][0])}, high {day['temperature_2m_max'][0]:.0f}°{unit} / "
        f"low {day['temperature_2m_min'][0]:.0f}°{unit}, "
        f"{falling(day['weather_code'][0], day['precipitation_probability_max'][0])}. "
        f"Tomorrow {_describe(day['weather_code'][1])}, high {day['temperature_2m_max'][1]:.0f}°{unit}, "
        f"{falling(day['weather_code'][1], day['precipitation_probability_max'][1])}."
    )


def system_status() -> str:
    cpu = psutil.cpu_percent(interval=0.3)
    mem = psutil.virtual_memory().percent
    disk = psutil.disk_usage("C:\\").percent
    uptime = datetime.datetime.now() - datetime.datetime.fromtimestamp(psutil.boot_time())
    battery = psutil.sensors_battery()
    batt = f", battery {battery.percent:.0f}%{' charging' if battery.power_plugged else ''}" if battery else ""
    return (
        f"CPU {cpu}%, memory {mem}%, C: drive {disk}% full{batt}, "
        f"up for {uptime.seconds // 3600 + uptime.days * 24}h {uptime.seconds % 3600 // 60}m"
    )
