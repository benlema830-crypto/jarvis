"""The wall: what the bedroom projector shows (hud/wall.html), and how Jarvis changes it.

Asked for 2026-12-04, the day the Dangbei Mars Pro was bought: "stock dashboards, jarvis dashboard, and other
things that would be cool for the projector". The projector is a third screen of this PC; the wall is a page that
brain.py serves at /wall, shown full screen on it in a window of its own.

What the page shows is one small file, data/wall.json, written here and read by wall_dash.py every few seconds:

    screen   the screen that has the wall while "hold" is on (SCREENS below)
    hold     True: stay on that screen. False: the page takes its own turns through the screens worth seeing now
    until    a hold that ends by itself (a look at one stock, an answer); None for one that stays
    symbol   the stock, fund or coin the ticker screen is about
    answer   what Jarvis put up: a headline, cards and perhaps a picture (kept in data/wall/)
    film     what is playing: a video file on this PC or a YouTube video (inside the page), or a web page such as
             Netflix (in a window of its own over the wall); paused or not
    doc      a document put up to read: its pages, and which one is showing
    morning  the day as the morning briefing has it: calendar and reminder lines
    dark     the wall is switched off: a black page, until it is switched on again

The page opens on the projector by itself (PROJECTOR), or on a monitor when one is asked for by name. Jarvis
follows the projector (follow_projector): switched on, the wall opens on it; switched off, the wall closes, so it
never lands full screen on a monitor when Windows takes the projector's screen away.
"""
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PATH = ROOT / "data" / "wall.json"
FILES = ROOT / "data" / "wall"                 # pictures Jarvis put on the wall
PROFILE = ROOT / "data" / "wall-browser"       # the window's own browser profile, so it never mixes with Chrome or Edge
TITLE = "Jarvis Wall"                          # the page's title, and so the window's
SCREENS = {
    "market": "the six watchlists as a heat map",
    "ticker": "one stock, fund or coin: chart, numbers, headlines",
    "brief": "before the bell: futures, movers on the lists, earnings coming",
    "lab": "the trading lab's scoreboard",
    "jarvis": "what Jarvis and his agents are doing",
    "room": "the bedroom, live: lights, fan, who is in",
    "sky": "the sky over the house right now: stars, planes, the space station",
    "launch": "the next rocket launch",
    "sunrise": "the wake-up light",
    "art": "slow drawings for an idle wall",
    "answer": "what Jarvis last put up",
    "morning": "the morning briefing to look at: the weather, the day ahead, the markets",
    "music": "what Spotify is playing: the cover, the song, a visualiser",
    "film": "the film or video that is playing",
    "page": "a document put up to read, a page at a time",
    "fire": "a fireplace",
    "earth": "the Earth, live from the space station",
    "timelapse": "the last timelapse of the room",
}
WORDS = {"stocks": "market", "markets": "market", "heat map": "market", "heatmap": "market", "watchlists": "market",
         "watchlist": "market", "stock": "ticker", "chart": "ticker", "briefing": "brief",
         "premarket": "brief", "pre-market": "brief", "futures": "brief", "trading": "lab", "trading lab": "lab",
         "scoreboard": "lab", "agents": "jarvis", "agent board": "jarvis", "board": "jarvis", "bedroom": "room",
         "home": "room", "stars": "sky", "skylight": "sky", "planes": "sky", "rocket": "launch", "launches": "launch",
         "wake": "sunrise", "wake up": "sunrise", "drawings": "art", "idle": "art", "card": "answer", "cards": "answer",
         "good morning": "morning", "song": "music", "now playing": "music", "spotify": "music", "visualiser": "music",
         "visualizer": "music", "movie": "film", "video": "film", "document": "page", "prep sheet": "page",
         "fireplace": "fire", "space station": "earth", "iss": "earth", "room timelapse": "timelapse"}
COINS = {"BTC", "ETH", "SOL", "DOGE", "XRP", "PEPE", "ADA", "AVAX", "LINK", "LTC", "SHIB", "BNB"}
EDGE = (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe")
PROJECTOR = "MST0030"     # the Dangbei Mars Pro, as Windows lists its monitor (plugged in 2026-12-04, DISPLAY3)
TICKER_MINUTES, ANSWER_MINUTES, MORNING_MINUTES = 10, 5, 40
MAX_PICTURE = 12_000_000
VIDEO = (".mp4", ".m4v", ".webm", ".mov", ".mkv")       # what the page's own player is given; the codec decides
SITES = {"netflix": "https://www.netflix.com/", "youtube": "https://www.youtube.com/", "hulu": "https://www.hulu.com/",
         "youtube tv": "https://tv.youtube.com/", "youtubetv": "https://tv.youtube.com/", "yt tv": "https://tv.youtube.com/",
         "disney": "https://www.disneyplus.com/", "disney plus": "https://www.disneyplus.com/",
         "prime": "https://www.amazon.com/gp/video/storefront", "prime video": "https://www.amazon.com/gp/video/storefront",
         "max": "https://play.max.com/", "hbo": "https://play.max.com/", "apple tv": "https://tv.apple.com/",
         "peacock": "https://www.peacocktv.com/", "paramount": "https://www.paramountplus.com/",
         "plex": "https://app.plex.tv/", "twitch": "https://www.twitch.tv/", "crunchyroll": "https://www.crunchyroll.com/"}
FIND = {"netflix": "https://www.netflix.com/search?q={}", "youtube": "https://www.youtube.com/results?search_query={}",
        "youtube tv": "https://tv.youtube.com/search?q={}", "youtubetv": "https://tv.youtube.com/search?q={}",
        "yt tv": "https://tv.youtube.com/search?q={}",
        "hulu": "https://www.hulu.com/search?q={}", "max": "https://play.max.com/search/result?q={}",
        "hbo": "https://play.max.com/search/result?q={}", "prime": "https://www.amazon.com/s?i=instant-video&k={}",
        "prime video": "https://www.amazon.com/s?i=instant-video&k={}", "twitch": "https://www.twitch.tv/search?term={}",
        "disney": "https://www.disneyplus.com/search?q={}", "disney plus": "https://www.disneyplus.com/search?q={}"}
# How a service is written when its name isn't just its key with a capital, and the pages of a service that are
# asked for by a word, not searched for. YouTube TV is live television: until 2026-12-06 it was unknown here, so
# "youtube tv" was read as "youtube" plus the word "tv" and opened a YouTube search.
WRITTEN = {"youtube tv": "YouTube TV", "youtubetv": "YouTube TV", "yt tv": "YouTube TV", "youtube": "YouTube",
           "hbo": "HBO", "apple tv": "Apple TV"}
PLACES = {"https://tv.youtube.com/": {"live": "live", "live tv": "live", "live guide": "live", "guide": "live",
                                     "the live guide": "live", "library": "library", "my library": "library",
                                     "recordings": "library", "home": ""}}
PAGE_CHARS, PAGE_LINES = 2100, 22               # how much of a document one page of the wall holds (each line counts 60 more)
ASLEEP_IDLE = 20 * 60                           # nothing touched or asked for this long, at night with the lights off
NIGHT = (22, 7)                                 # the hours that rule applies in


def _blank():
    return {"screen": "market", "hold": False, "until": None, "symbol": "", "answer": None, "dark": False, "at": 0.0,
            "film": None, "doc": None, "morning": None}


def _read():
    try:
        saved = json.loads(PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    return {**_blank(), **(saved if isinstance(saved, dict) else {})}


def _write(data):
    PATH.parent.mkdir(parents=True, exist_ok=True)
    temp = PATH.with_suffix(".tmp")
    temp.write_text(json.dumps(data), encoding="utf-8")
    if temp.exists():
        os.replace(temp, PATH)


def state(now=None):
    """What the wall should be showing. A hold that has run out is over: the wall takes its own turns again."""
    now = now or time.time()
    data = _read()
    if data["hold"] and data["until"] and now >= data["until"]:
        data.update(hold=False, until=None)
    if data["screen"] not in SCREENS:
        data["screen"] = "market"
    return data


def screen_named(text):
    """'the stock market' -> 'market'. None when the words name no screen."""
    words = " ".join(str(text or "").lower().replace("_", " ").split())
    for lead in ("the ", "my ", "a "):
        words = words.removeprefix(lead)
    words = words.removesuffix(" screen").removesuffix(" wall").removesuffix(" dashboard").strip()
    if words in SCREENS:
        return words
    if words in WORDS:
        return WORDS[words]
    for key in (*SCREENS, *WORDS):
        if re.search(rf"\b{re.escape(key)}\b", words):
            return key if key in SCREENS else WORDS[key]
    return None


def symbol_for(text):
    """'nvda' -> 'NVDA', '$btc' -> 'BTC', 'brk.b' -> 'BRK-B'. ValueError when it can't be a ticker symbol."""
    symbol = str(text or "").strip().upper().lstrip("$").replace(".", "-").replace("/", "-")
    symbol = symbol.removesuffix("-USD") if symbol.removesuffix("-USD") in COINS else symbol
    if not re.fullmatch(r"\^?[A-Z0-9]{1,6}(?:[-=][A-Z0-9]{1,5})?", symbol):
        raise ValueError(f"'{text}' isn't a ticker symbol. Give the symbol itself, e.g. NVDA, SPY or BTC.")
    return symbol


def show(screen, symbol="", minutes=0, now=None):
    """Hold the wall on one screen: for `minutes`, or until told otherwise when 0."""
    now = now or time.time()
    if screen not in SCREENS:
        raise ValueError("Unknown screen. The wall has: " + ", ".join(SCREENS) + ".")
    data = state(now)
    if screen == "ticker":
        data["symbol"] = symbol_for(symbol or data["symbol"] or "SPY")
        minutes = minutes or TICKER_MINUTES
    if screen == "answer" and not data["answer"]:
        raise ValueError("Nothing has been put on the wall yet.")
    if screen == "film" and not data["film"]:
        raise ValueError("Nothing is playing. Use play with a video file, a link or a service's name.")
    if screen == "page" and not data["doc"]:
        raise ValueError("No document is up. Put one up with show_on_wall(document=...).")
    data.update(screen=screen, hold=True, until=now + minutes * 60 if minutes else None, dark=False, at=now)
    _write(data)
    return data


def lock(screen, now=None):
    """Lock the wall on the screen it is showing, from the page's lock button (asked for 2026-12-08: "a way for me
    to lock it on there"). Unlike show, a lock never runs out, not even on the ticker; rotate (the button again)
    unlocks it. Jarvis's own tools read it as an ordinary hold."""
    now = now or time.time()
    data = show(screen, now=now)
    if data["until"] is not None:
        data["until"] = None
        _write(data)
    return data


def rotate(now=None):
    """Back to taking turns."""
    data = state(now)
    data.update(hold=False, until=None, dark=False, at=now or time.time())
    _write(data)
    return data


def dark(on, now=None):
    data = state(now)
    data.update(dark=bool(on), at=now or time.time())
    _write(data)
    return data


def _keep_picture(path):
    """Copy a picture into data/wall/ and return the name the page asks for. Only real pictures are taken."""
    source = Path(os.path.expandvars(os.path.expanduser(str(path)))).resolve()
    kind = source.suffix.lower()
    if kind not in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
        raise ValueError("The picture must be a .png, .jpg, .webp or .gif file.")
    if not source.is_file() or source.stat().st_size > MAX_PICTURE:
        raise ValueError(f"No picture at {source} (or it is over 12 MB).")
    head = source.read_bytes()[:12]
    real = head.startswith((b"\x89PNG", b"\xff\xd8\xff", b"GIF8")) or (head[:4] == b"RIFF" and head[8:] == b"WEBP")
    if not real:
        raise ValueError("That file isn't a picture.")
    FILES.mkdir(parents=True, exist_ok=True)
    for old in sorted(FILES.glob("answer-*"), key=lambda p: p.stat().st_mtime)[:-5]:
        old.unlink(missing_ok=True)
    name = f"answer-{int(time.time() * 1000)}{'.jpg' if kind == '.jpeg' else kind}"
    shutil.copyfile(source, FILES / name)
    return name


def answer(title, cards=None, picture="", minutes=ANSWER_MINUTES, now=None):
    """Put an answer on the wall: a headline, up to four cards (explain_cards' kinds) and perhaps a picture."""
    import explain_cards
    now = now or time.time()
    tidy = []
    if cards:
        title, tidy = explain_cards.normalize(cards, title)
    name = _keep_picture(picture) if picture else ""
    title = " ".join(str(title or "").split())[:90]
    if not tidy and not name:
        raise ValueError("Give cards, a picture, or both.")
    minutes = max(1, min(int(minutes or ANSWER_MINUTES), 120))
    data = state(now)
    data.update(screen="answer", hold=True, until=now + minutes * 60, dark=False, at=now,
                answer={"title": title, "cards": tidy, "picture": name, "at": now})
    _write(data)
    return data


# ---------- films ----------

def film_for(what):
    """What to play, from the words: a video file on this PC or a YouTube link (both play inside the wall's page), a
    web address, or a service by name with perhaps what to look for on it ("netflix", "interstellar on netflix"),
    which open in a window of their own over the wall. Anything else is looked up on YouTube."""
    words = " ".join(str(what or "").split()).strip("\"'")
    if not words:
        raise ValueError("Say what to play: a video file's full path, a link, or a service such as Netflix.")
    path = Path(os.path.expandvars(os.path.expanduser(words)))
    if path.suffix.lower() in VIDEO and path.is_file():
        return {"kind": "file", "path": str(path.resolve()), "title": path.stem}
    tube = re.search(r"(?:youtube\.com/(?:watch\?(?:.*&)?v=|live/|embed/|shorts/)|youtu\.be/)([\w-]{11})", words)
    if tube:
        return {"kind": "youtube", "id": tube[1], "title": ""}
    if re.match(r"https?://\S+$", words):
        return {"kind": "web", "url": words, "title": re.sub(r"^www\.", "", words.split("/")[2])}
    if re.match(r"[\w-]+(\.[\w-]+)+(/\S*)?$", words) and Path(words).suffix.lower() not in VIDEO:
        return {"kind": "web", "url": "https://" + words, "title": words.split("/")[0]}
    low = words.lower()
    for name in sorted(SITES, key=len, reverse=True):      # "interstellar on netflix", "netflix interstellar", "netflix"
        found = re.fullmatch(rf"(?:(.+?)\s+(?:on|from|in)\s+)?{re.escape(name)}(?:\s+(.+))?", low)
        if found:
            wanted = (found[1] or found[2] or "").strip()
            written = WRITTEN.get(name, name.title())
            if wanted in PLACES.get(SITES[name], {}):
                return {"kind": "web", "url": SITES[name] + PLACES[SITES[name]][wanted], "title": written}
            url = FIND[name].format(requests_quote(wanted)) if wanted and name in FIND else SITES[name]
            return {"kind": "web", "url": url, "title": written + (f": {wanted}" if wanted else "")}
    if path.suffix.lower() in VIDEO:
        raise ValueError(f"No video file at {path}.")
    return {"kind": "web", "url": FIND["youtube"].format(requests_quote(words)), "title": f"YouTube: {words}"}


def requests_quote(text):
    from urllib.parse import quote_plus
    return quote_plus(text)


def play(what, now=None):
    """Put a film on the wall and hold it there until it is stopped."""
    now = now or time.time()
    film = {**film_for(what), "at": now, "paused": False, "again": 0}
    data = state(now)
    data.update(screen="film", hold=True, until=None, dark=False, at=now, film=film)
    _write(data)
    return film


def film(action, now=None):
    """pause, resume, restart or stop what is playing. Returns the film (None once stopped)."""
    now = now or time.time()
    data = state(now)
    playing = data["film"]
    if not playing:
        raise ValueError("Nothing is playing on the wall.")
    if action == "stop":
        data.update(film=None, hold=False, until=None, at=now)
    elif action in ("pause", "resume"):
        playing["paused"] = action == "pause"
        data["at"] = now
    elif action == "restart":
        playing.update(again=playing.get("again", 0) + 1, paused=False)
        data["at"] = now
    else:
        raise ValueError("A film takes pause, resume, restart or stop.")
    _write(data)
    return data["film"]


def film_file():
    """The video file that is playing, for the page's player. None when it isn't a file."""
    playing = state()["film"]
    return Path(playing["path"]) if playing and playing.get("kind") == "file" and Path(playing["path"]).is_file() else None


# ---------- a document to read ----------

def read_document(path):
    """(title, lines) of a .docx, .txt or .md file. A heading comes back as a line starting "# "."""
    source = Path(os.path.expandvars(os.path.expanduser(str(path)))).resolve()
    if not source.is_file():
        raise ValueError(f"No document at {source}.")
    kind = source.suffix.lower()
    if kind == ".docx":
        import zipfile
        from xml.etree import ElementTree
        w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        with zipfile.ZipFile(source) as book:
            body = ElementTree.fromstring(book.read("word/document.xml"))
        lines = []
        for para in body.iter(w + "p"):
            text = "".join(node.text or "" if node.tag == w + "t" else ": " if node.tag in (w + "br", w + "cr") else ""
                           for node in para.iter()).strip(": ")      # a line break inside a paragraph sets a label apart
            if not text:
                continue
            style = para.find(f"{w}pPr/{w}pStyle")
            name = style.get(w + "val", "") if style is not None else ""
            listed = para.find(f"{w}pPr/{w}numPr") is not None or name.lower().startswith("list")
            lines.append(("# " if name.lower().startswith(("heading", "title")) else "- " if listed else "") + text)
    elif kind in (".txt", ".md", ".markdown"):
        lines = []
        for raw in source.read_text(encoding="utf-8", errors="replace").splitlines():
            text = raw.strip()
            if not text or set(text) <= set("-=_*#"):
                continue
            mark = re.match(r"#{1,6}\s+(.*)", text)
            caps = len(text) < 70 and text == text.upper() and any(c.isalpha() for c in text)
            lines.append("# " + (mark[1] if mark else text.title()) if mark or caps
                         else re.sub(r"^[*•]\s+", "- ", re.sub(r"\*\*|__|`", "", text)))
    else:
        raise ValueError("The wall reads .docx, .txt and .md documents.")
    if not lines:
        raise ValueError("That document has no words in it.")
    return source.stem.replace("_", " "), lines


def pages_of(lines):
    """A document's lines as the wall's pages: [{"head", "lines"}]. A heading starts a new page; a long section
    carries on over as many pages as it needs, under the same heading."""
    pages, head, held, size = [], "", [], 0

    def close():
        nonlocal held, size
        if held:
            pages.append({"head": head, "lines": held})
        held, size = [], 0
    for line in lines:
        if line.startswith("# "):
            close()
            head = line[2:].strip()[:90]
            continue
        cost = len(line) + 60
        if held and (size + cost > PAGE_CHARS or len(held) >= PAGE_LINES):
            label = held.pop() if len(held) > 1 and len(held[-1]) < 46 and held[-1][-1] not in ".!?,;" else None
            close()         # a short line that heads what follows goes over the page with it
            if label:
                held, size = [label], len(label) + 60
        held.append(line[:700])
        size += cost
    close()
    return pages or [{"head": head, "lines": []}]


def document(path="", title="", text="", now=None):
    """Put a document up to read: a file, or words given as they are. It stays until something else is shown."""
    now = now or time.time()
    if path:
        name, lines = read_document(path)
        title = title or name
    else:
        lines = [line.strip() for line in str(text or "").splitlines() if line.strip()]
        if not lines:
            raise ValueError("Give a document's path, or the words to put up.")
    data = state(now)
    data["doc"] = {"title": " ".join(str(title or "").split())[:90], "pages": pages_of(lines), "page": 0, "at": now}
    data.update(screen="page", hold=True, until=None, dark=False, at=now)
    _write(data)
    return data["doc"], "\n".join(lines)


def turn_page(to, now=None):
    """Another page of the document: "next", "back", "first", "last" or a page number."""
    data = state(now)
    doc = data["doc"]
    if not doc:
        raise ValueError("No document is up on the wall.")
    last, at = len(doc["pages"]) - 1, doc["page"]
    word = str(to).strip().lower()
    at = {"next": at + 1, "forward": at + 1, "back": at - 1, "previous": at - 1, "first": 0, "last": last}.get(
        word, int(word) - 1 if word.isdigit() else at)
    doc["page"] = max(0, min(last, at))
    data.update(screen="page", hold=True, until=None, dark=False, at=now or time.time())
    _write(data)
    return doc


# ---------- the morning ----------

def morning(calendar=(), reminders=(), minutes=MORNING_MINUTES, now=None):
    """The alarm has rung: hold the wall on the morning screen with the day as the spoken briefing has it."""
    now = now or time.time()

    def tidy(lines):
        out = [" ".join(str(line).split()).lstrip("-• ").strip()[:140] for line in lines or ()]
        return [line for line in out if line and line.lower() not in ("none.", "nothing scheduled.")
                and not line.lower().startswith(("unavailable", "calendar not connected"))][:8]
    data = state(now)
    data["morning"] = {"calendar": tidy(calendar), "reminders": tidy(reminders), "at": now}
    data.update(screen="morning", hold=True, until=now + minutes * 60, dark=False, at=now)
    _write(data)
    return data


# ---------- from the phone ----------

PICTURES = {b"\x89PNG": ".png", b"\xff\xd8\xff": ".jpg", b"GIF8": ".gif"}


def from_phone(picture=b"", link=""):
    """The Jarvis app's "Send to the wall": a photo off the phone, or a link (a picture's address is shown as a
    picture, anything else is played or opened as a film would be). Words for what happened."""
    link = " ".join(str(link or "").split())
    if link and not picture:
        if not re.match(r"https?://", link):
            link = "https://" + link
        if not re.search(r"\.(?:png|jpe?g|webp|gif)(?:\?\S*)?$", link, re.I):
            return control("play", link)
        import requests
        found = requests.get(link, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
        found.raise_for_status()
        picture = found.content
    kind = next((ext for magic, ext in PICTURES.items() if picture.startswith(magic)),
                ".webp" if picture[:4] == b"RIFF" and picture[8:12] == b"WEBP" else "")
    if not kind or len(picture) > MAX_PICTURE:
        raise ValueError("That isn't a picture the wall can show (a .jpg, .png, .webp or .gif under 12 MB).")
    FILES.mkdir(parents=True, exist_ok=True)
    held = FILES / f"phone-{int(time.time() * 1000)}{kind}"
    held.write_bytes(picture)
    try:
        answer("", picture=str(held), minutes=15)
    finally:
        held.unlink(missing_ok=True)
    return "On the wall for 15 minutes. " + ensure_window()


# ---------- nobody watching ----------

def looks_asleep(when, lights_on, idle_seconds, playing=False):
    """Late at night, the room lights off, nothing touched or asked for in twenty minutes and no film on: whoever
    is in the room is asleep, and the wall has nobody to light the room for. `when` is a local datetime."""
    night = when.hour >= NIGHT[0] or when.hour < NIGHT[1]
    return bool(night and lights_on is False and idle_seconds >= ASLEEP_IDLE and not playing)


def picture_file(name):
    """A picture the page asks for by name: (bytes, content type). Names are checked, never joined blindly."""
    if not re.fullmatch(r"answer-\d{10,16}\.(?:png|jpg|webp|gif)", str(name)):
        raise ValueError("Unknown picture.")
    path = FILES / name
    if not path.is_file():
        raise ValueError("Unknown picture.")
    kinds = {".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif"}
    return path.read_bytes(), kinds[path.suffix]


# ---------- the window ----------

def _window():
    import win32gui
    found = []

    def visit(hwnd, _):
        if win32gui.IsWindowVisible(hwnd) and win32gui.GetWindowText(hwnd).startswith(TITLE):
            found.append(hwnd)
    win32gui.EnumWindows(visit, None)
    return found[0] if found else None


def _screens():
    """The PC's screens, each with its monitor's id ("Id") so the projector can be told from the monitors."""
    import win32api
    found = []
    for handle, _, _ in win32api.EnumDisplayMonitors():
        screen = win32api.GetMonitorInfo(handle)
        try:
            screen["Id"] = win32api.EnumDisplayDevices(screen["Device"], 0).DeviceID
        except Exception:      # no monitor details: it can still be picked by number
            screen["Id"] = ""
        found.append(screen)
    return found


def projector_on(screens=None):
    """Windows has the projector as a screen: it is plugged in. In standby it still is one (measured 2026-12-05 over
    the optical HDMI cable), so this is where a window can go, not whether anyone can see it: projector_lit."""
    return any(PROJECTOR in s.get("Id", "") for s in (_screens() if screens is None else screens))


LIT_GRACE = 30      # seconds without an answer before the projector counts as switched off (Wi-Fi has its moments)


def projector_lit():
    """The projector is a screen of this PC and is not known to be in standby (projector.off has what "known"
    means: one that has never answered here is taken at Windows' word)."""
    if not projector_on():
        return False
    try:
        import projector
        return not projector.off(LIT_GRACE)
    except Exception:
        return True


def _on_the_projector():
    """What was just put on the wall has to be what the projector shows: bring it off its home screen, an app or
    its screensaver to the PC's picture. Words to add to the answer: none when that is so, or when the wall is
    not on the projector or the projector has never been reachable."""
    try:
        import projector
        if not projector_on() or not (projector.answers() or projector.known()):
            return ""
        if not projector.answers():
            return " NOT CONFIRMED: the projector itself is in standby or off, so nobody sees it until its remote switches it on."
        return "" if projector.show_pc() else " NOT CONFIRMED: the projector has not switched to the PC's picture yet."
    except Exception as error:
        return f" NOT CONFIRMED: the projector could not be switched to the PC's picture ({error})."


def pick_screen(screens, target=""):
    """Which screen the wall opens on. A number or 'primary' picks that one. Otherwise the projector, and when
    Windows doesn't have it (switched off), nowhere: a full-screen wall on a monitor would be in the way."""
    target = str(target or "").strip().lower()
    number = re.fullmatch(r"(?:display\s*|monitor\s*|screen\s*)?(\d+)", target)
    if number:
        named = [s for s in screens if s["Device"].upper().endswith("DISPLAY" + number[1])]
        if not named:
            raise ValueError("No such screen. There are: " + ", ".join(s["Device"].rpartition("\\")[2] for s in screens))
        return named[0]
    if target in ("primary", "main", "first"):
        return next(s for s in screens if s["Flags"] & 1)
    projector = [s for s in screens if PROJECTOR in s.get("Id", "")]
    if not projector:
        raise ValueError("The projector is off (Windows doesn't see it). Name a monitor to put the wall on one.")
    return projector[0]


def window_open():
    return _window() is not None


def open_window(target=""):
    """Open the wall full screen on a screen of this PC (see pick_screen). Returns words for what happened."""
    from instance_config import BRAIN_PORT
    if window_open():
        return "The wall's window is already open."
    browser = next((path for path in EDGE if os.path.exists(path)), None)
    if not browser:
        raise RuntimeError("Neither Edge nor Chrome is installed where expected, so the wall can't open a window.")
    screen = pick_screen(_screens(), target)
    left, top, right, bottom = screen["Monitor"]
    _no_translate()
    subprocess.Popen([browser, f"--app=http://127.0.0.1:{BRAIN_PORT}/wall", f"--user-data-dir={PROFILE}",
                      f"--window-position={left},{top}", f"--window-size={right - left},{bottom - top}",
                      "--start-fullscreen", "--no-first-run", "--no-default-browser-check", "--disable-features=Translate",
                      "--disable-extensions",      # an extension installed for every profile opened its sign-in page over the wall
                      "--autoplay-policy=no-user-gesture-required", "--disable-session-crashed-bubble"],
                     creationflags=subprocess.CREATE_NO_WINDOW)
    name = screen["Device"].rpartition("\\")[2]
    for _ in range(40):
        if window_open():
            _to_front()
            return f"The wall is open on {name}."
        time.sleep(.25)
    return "NOT CONFIRMED: the wall's window was started but hasn't appeared yet."


def ensure_window():
    """Open the window if it is not open, so that showing something shows it. Words for what happened."""
    if window_open():
        return "Its window is open." + _on_the_projector()
    try:
        return open_window() + _on_the_projector()
    except Exception as error:      # what was asked for is set either way; say that it can't be seen yet
        return f"NOT CONFIRMED: its window could not be opened ({error})."


def _to_front():
    """Above whatever else is on that screen, without taking the keyboard from what the owner is typing in."""
    import win32con
    import win32gui
    try:
        win32gui.SetWindowPos(_window(), win32con.HWND_TOP, 0, 0, 0, 0,
                              win32con.SWP_NOMOVE | win32con.SWP_NOSIZE | win32con.SWP_NOACTIVATE)
    except Exception:      # Windows may refuse; the window is still open
        pass


def _browser_processes():
    """The browser processes on the wall's own profile. Nothing else uses that profile, so these are all the wall's."""
    import psutil
    mark, found = str(PROFILE).lower(), []
    for process in psutil.process_iter(["cmdline"]):
        try:
            line = " ".join(process.info["cmdline"] or []).lower()
        except (psutil.Error, OSError):
            continue
        if f"--user-data-dir={mark}" in line:
            found.append(process)
    return found


def close_window():
    """Close the wall's window, and anything else its browser opened: nothing of it is left running."""
    import psutil
    import win32con
    import win32gui
    hwnd, left = _window(), _browser_processes()
    if not hwnd and not left:
        return "The wall's window isn't open."
    if hwnd:
        win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
        for _ in range(20):
            if not window_open():
                break
            time.sleep(.1)
    time.sleep(.5)
    for process in _browser_processes():
        try:
            process.kill()
        except (psutil.Error, OSError):
            pass
    if window_open():
        return "NOT CONFIRMED: asked the wall's window to close, and it is still there."
    return "The wall's window is closed."


def _no_translate():
    """Edge offers to translate a page in a bubble over the picture (it did over a film's page, 2026-12-04). That
    is switched off in the wall's own profile, which can only be done while its browser is closed."""
    prefs = PROFILE / "Default" / "Preferences"
    try:
        if _browser_processes():
            return
        saved = json.loads(prefs.read_text(encoding="utf-8"))
        if (saved.get("translate") or {}).get("enabled") is not False:
            saved.setdefault("translate", {})["enabled"] = False
            prefs.write_text(json.dumps(saved), encoding="utf-8")
    except (OSError, ValueError, AttributeError):      # no profile yet: the next opening does it
        pass


# ---------- other windows on the projector ----------

def _own_windows():
    """Every window the wall's own browser has on screen: the wall, and a film's page when one is open."""
    import win32gui
    import win32process
    pids, found = {process.pid for process in _browser_processes()}, []

    def visit(hwnd, _):
        if (win32gui.IsWindowVisible(hwnd) and win32gui.GetClassName(hwnd) == "Chrome_WidgetWin_1"
                and win32process.GetWindowThreadProcessId(hwnd)[1] in pids):
            found.append(hwnd)
    win32gui.EnumWindows(visit, None)
    return found


def _page_windows():
    import win32gui
    return [hwnd for hwnd in _own_windows() if not win32gui.GetWindowText(hwnd).startswith(TITLE)]


def close_page():
    """Close a film's page, if one is open over the wall. True when there was one."""
    import win32con
    import win32gui
    pages = _page_windows()
    for hwnd in pages:
        win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
    return bool(pages)


def open_page(url):
    """A web page full screen on the projector, over the wall, in a window of the wall's own browser: a film from a
    service that only plays on its own site. That browser keeps its own sign-ins, so each service is signed in to
    once, in this window. Words for what happened."""
    browser = next((path for path in EDGE if os.path.exists(path)), None)
    if not browser:
        raise RuntimeError("Neither Edge nor Chrome is installed where expected, so the page can't be opened.")
    left, top, right, bottom = pick_screen(_screens())["Monitor"]
    close_page()
    _no_translate()
    subprocess.Popen([browser, f"--app={url}", f"--user-data-dir={PROFILE}", f"--window-position={left},{top}",
                      f"--window-size={right - left},{bottom - top}", "--start-fullscreen", "--no-first-run",
                      "--no-default-browser-check", "--disable-features=Translate", "--disable-extensions",
                      "--autoplay-policy=no-user-gesture-required", "--disable-session-crashed-bubble"],
                     creationflags=subprocess.CREATE_NO_WINDOW)
    for _ in range(40):
        time.sleep(.25)
        if _page_windows():
            return "Its page is open on the projector."
    return "NOT CONFIRMED: its page was started but hasn't appeared yet."


SENT = ROOT / "data" / "wall-windows.json"      # where each window sent to the projector was, to put it back


def _sent():
    try:
        return json.loads(SENT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def send_window(title):
    """Move an open window (Fusion, a game, a browser) onto the projector and fill it. `title` is words from the
    window's title. Where it was is kept, so return_windows() puts it back."""
    import win32con
    import win32gui
    wanted = [word for word in str(title or "").lower().split() if word not in ("the", "my", "window", "app")]
    if not wanted:
        raise ValueError("Say which window: a few words from its title, such as Fusion.")
    left, top, right, bottom = pick_screen(_screens())["Monitor"]
    own, found = set(_own_windows()), []

    def visit(hwnd, _):
        name = win32gui.GetWindowText(hwnd)
        if hwnd not in own and win32gui.IsWindowVisible(hwnd) and name and all(word in name.lower() for word in wanted):
            found.append((hwnd, name))
    win32gui.EnumWindows(visit, None)       # front-most first
    if not found:
        raise ValueError(f"No open window has '{title}' in its title.")
    hwnd, name = found[0]
    saved = _sent()
    if str(hwnd) not in saved:
        saved[str(hwnd)] = {"placement": win32gui.GetWindowPlacement(hwnd), "title": name}
        SENT.parent.mkdir(parents=True, exist_ok=True)
        SENT.write_text(json.dumps(saved), encoding="utf-8")
    win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    win32gui.SetWindowPos(hwnd, win32con.HWND_TOP, left + 80, top + 80, min(1600, right - left - 160),
                          min(900, bottom - top - 160), win32con.SWP_SHOWWINDOW)
    win32gui.ShowWindow(hwnd, win32con.SW_MAXIMIZE)
    try:
        win32gui.SetForegroundWindow(hwnd)
    except Exception:      # Windows may refuse to hand over the keyboard; the window is there all the same
        pass
    time.sleep(.4)
    now = win32gui.GetWindowRect(hwnd)
    on = left - 40 <= now[0] and now[2] <= right + 40
    return (f"\"{name[:60]}\" is on the projector." if on else
            f"NOT CONFIRMED: asked \"{name[:60]}\" to move to the projector, and it is at {now}.")


def return_windows():
    """Put every window sent to the projector back where it was."""
    import win32gui
    saved, back = _sent(), []
    for hwnd, was in saved.items():
        try:
            if win32gui.IsWindow(int(hwnd)):
                flags, show, low, high, rect = was["placement"]
                placement = (flags, show, tuple(low), tuple(high), tuple(rect))
                win32gui.SetWindowPlacement(int(hwnd), placement)
                time.sleep(.3)      # coming off the projector's 300% scaling the window resizes itself to a third:
                win32gui.SetWindowPlacement(int(hwnd), placement)      # asked again once it is there, it keeps its size
                back.append(was["title"][:40])
        except Exception:
            continue
    SENT.unlink(missing_ok=True)
    return ("Back where " + ("they were: " if len(back) > 1 else "it was: ") + ", ".join(back) + ".") if back else \
        "No window of yours is on the projector."


def _media_key():
    """The keyboard's play/pause key: what pauses a film that is playing in a page of its own."""
    import win32api
    import win32con
    win32api.keybd_event(0xB3, 0, 0, 0)
    win32api.keybd_event(0xB3, 0, win32con.KEYEVENTF_KEYUP, 0)


def _page_media(ask=""):
    """What the film in a service's page is really doing, from Windows' own media controls: "playing", "paused",
    or None when the page has nothing to play yet. `ask` "play" or "pause" asks for that first (never a toggle),
    then answers with what it is doing after.

    2026-12-04: the user paused a film by hand, later asked Jarvis to resume it, and Jarvis said "Playing again"
    without doing anything, because the wall only knew about pauses it had made itself."""
    import asyncio
    from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as Manager
    mark = re.sub(r"\W", "", PROFILE.name).lower()      # the wall browser's sessions carry its profile's name

    async def look():
        manager = await Manager.request_async()
        session = next((s for s in manager.get_sessions() if mark in s.source_app_user_model_id.lower()), None)
        if session is None:
            return None
        status = lambda: {4: "playing", 5: "paused"}.get(int(session.get_playback_info().playback_status))
        wanted = {"play": "playing", "pause": "paused"}.get(ask)
        if wanted and status() != wanted:
            await (session.try_play_async() if ask == "play" else session.try_pause_async())
            for _ in range(20):
                if status() == wanted:
                    break
                await asyncio.sleep(.15)
        return status()
    return asyncio.run(look())


PAUSE_HOLD = 2 * 3600      # how long a paused film keeps the projector's picture up


def display_wanted(memory, now=None):
    """While a film is up the PC's displays must stay on: Windows switches them off after ten idle minutes, a paused
    film doesn't count as activity, and with its signal gone the projector goes to its own screensaver and does not
    come back by itself (2026-12-04: the user paused a film, left, and returned to a photo montage). A film left
    paused for two hours stops holding them. `memory` is a dict the caller keeps between looks."""
    now = now or time.time()
    playing = state(now)["film"]
    if not playing:
        memory.clear()
        return False
    doing = None
    if playing["kind"] == "web":
        try:
            doing = _page_media()
        except Exception:
            pass
    if doing is None:
        doing = "paused" if playing.get("paused") else "playing"
    if doing == "playing":
        memory["since"] = now
        return True
    return now - memory.setdefault("since", now) < PAUSE_HOLD


def hold_display(on):
    """Tell Windows this thread needs the displays on (or no longer does). It holds for the calling thread only."""
    import ctypes
    ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | (0x00000002 | 0x00000001 if on else 0))


def _capture(on):
    """Screen sync's capture off while a service's page plays, and back after (screen_sync.hold_capture has why).
    Never stops a film from starting or ending: a failure here is only said."""
    try:
        import screen_sync
        return screen_sync.release_capture() if on else screen_sync.hold_capture()
    except Exception as error:
        print(f"(Screen sync could not be {'resumed' if on else 'paused'} for the film: {error})", flush=True)
        return False


def end_closed_film(now=None):
    """A service's page closed by hand ends the film: the wall takes its turns again and screen sync comes back.
    True when that happened."""
    playing = state(now)["film"]
    if not playing or playing["kind"] != "web" or (now or time.time()) - playing["at"] < 60 or _page_windows():
        return False
    control("stop")
    return True


def follow_projector(on_switched_on=None, every=5, sleep=time.sleep, log=print, on_switched_off=None):
    """Runs for good: the projector switched on, the wall opens on it; switched off or to standby, the wall closes.
    Only the change acts, so a wall closed or opened by hand stays that way while the projector stays as it is."""
    was = projector_lit()
    film_memory, holding = {}, False
    while True:
        sleep(every)
        try:
            now = projector_lit()
            wanted = now and display_wanted(film_memory)
            if wanted != holding:
                hold_display(wanted)
                holding = wanted
                log(f"(The displays are {'kept on for the film' if wanted else 'free to switch off again'})")
            if now and not was:
                log(f"(Projector on: {open_window()})")
                if on_switched_on:
                    on_switched_on()
            elif was and not now:
                log(f"(Projector off: {close_window()})")
                if on_switched_off:
                    on_switched_off()
            was = now
            if end_closed_film():
                log("(The film's page was closed: the wall is taking turns again)")
        except Exception as error:      # tried again at the next look
            log(f"(The wall couldn't follow the projector: {error})")


# ---------- what Jarvis says ----------

def describe(data=None):
    data = data or state()
    if data["dark"]:
        what = "switched off (a black page)"
    elif data["hold"] and data["screen"] == "film" and data["film"]:
        playing = data["film"]
        paused = playing.get("paused")
        if playing["kind"] == "web":
            try:      # paused or started by hand in its page: say what it is really doing
                paused = {"paused": True, "playing": False}.get(_page_media(), paused)
            except Exception:
                pass
        what = (f"playing {playing.get('title') or 'a video'}" + (" (paused)" if paused else "")
                + (" in a page of its own" if playing["kind"] == "web" else ""))
    elif data["hold"] and data["screen"] == "page" and data["doc"]:
        doc = data["doc"]
        what = f"showing \"{doc['title']}\", page {doc['page'] + 1} of {len(doc['pages'])}"
    elif data["hold"]:
        what = f"holding on {data['screen']}" + (f" ({data['symbol']})" if data["screen"] == "ticker" else "")
        if data["until"]:
            what += f" for another {max(1, round((data['until'] - time.time()) / 60))} minutes"
    else:
        what = "taking turns through its screens"
    return f"The wall is {what}."


def control(action, target="", minutes=0):
    """The wall tool's actions, answered in words."""
    action = str(action or "").strip().lower().replace(" ", "_")
    if action in ("status", ""):
        return describe() + f" Its window is {'open' if window_open() else 'not open'}. Screens: " + "; ".join(f"{name} ({what})" for name, what in SCREENS.items()) + "."
    if action in ("open", "close"):
        return open_window(target) if action == "open" else close_window()
    if action == "play":
        playing = play(target)
        if playing["kind"] == "web":
            held = _capture(False)
            return (f"{playing['title']} is opening in a page of its own on the projector. {ensure_window()} "
                    f"{open_page(playing['url'])} If it asks to sign in, that is done once, there, by the owner."
                    + (" Screen sync is paused until it stops (with a protected film it makes the screens flicker)." if held else ""))
        close_page()
        _capture(True)
        return f"Playing {playing['title'] or 'the video'} on the wall. " + ensure_window()
    if action in ("pause", "resume", "restart", "stop"):
        was = state()["film"]
        film(action)
        if was and was["kind"] == "web":
            if action == "stop":
                close_page()
                _capture(True)
            elif action != "restart":
                try:
                    doing = _page_media("pause" if action == "pause" else "play")
                except Exception as error:      # Windows' media controls can't be reached: the keyboard's key, as a guess
                    if was.get("paused") != (action == "pause"):
                        _media_key()
                    return f"NOT CONFIRMED: sent the play/pause key, and could not check what the film is doing ({error})."
                if doing is None:
                    film("pause" if was.get("paused") else "resume")
                    return ("NOT DONE: its page has nothing playing or paused yet. Pick the film there first; "
                            "after that it can be paused and resumed from here.")
                film("pause" if doing == "paused" else "resume")      # what is kept follows what it is really doing
                if doing != ("paused" if action == "pause" else "playing"):
                    return f"NOT DONE: asked the film to {'pause' if action == 'pause' else 'play'}, and it is still {doing}."
                return "Confirmed: the film is paused." if action == "pause" else "Confirmed: the film is playing again."
        return {"pause": "Paused.", "resume": "Playing again.", "restart": "From the start.",
                "stop": "Stopped. The wall is taking turns through its screens again."}[action]
    if action in ("next", "back", "previous", "page", "first", "last"):
        doc = turn_page(target if action == "page" else action)
        page = doc["pages"][doc["page"]]
        return f"Page {doc['page'] + 1} of {len(doc['pages'])}" + (f": {page['head']}." if page["head"] else ".")
    if action in ("send", "window"):
        return send_window(target)
    if action in ("return", "back_window"):
        return return_windows()
    if (action in ("rotate", "auto", "turns", "off", "dark") or (action == "show" and screen_named(target) != "film")) and state()["film"]:
        try:      # something else was asked for: the film is over
            film("stop")
        except ValueError:
            pass
        close_page()
        _capture(True)
    if action in ("off", "dark"):
        dark(True)
        return "The wall is switched off: a black page until it is switched on again. Its window was left open."
    if action == "on":
        dark(False)
        return describe() + " " + ensure_window()
    if action in ("rotate", "auto", "turns"):
        rotate()
        return "The wall is taking turns through its screens again."
    if action == "show":
        screen = screen_named(target)
        if screen is None:      # not a screen's name: a ticker symbol
            data = show("ticker", symbol_for(target), minutes)
        else:
            data = show(screen, "", minutes)
        return describe(data) + " " + ensure_window()
    raise ValueError("Unknown action. Use show, rotate, off, on, open, close, play, pause, resume, restart, stop, "
                     "next, back, page, send, return or status.")
