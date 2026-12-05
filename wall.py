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
}
WORDS = {"stocks": "market", "markets": "market", "heat map": "market", "heatmap": "market", "watchlists": "market",
         "watchlist": "market", "stock": "ticker", "chart": "ticker", "morning": "brief", "briefing": "brief",
         "premarket": "brief", "pre-market": "brief", "futures": "brief", "trading": "lab", "trading lab": "lab",
         "scoreboard": "lab", "agents": "jarvis", "agent board": "jarvis", "board": "jarvis", "bedroom": "room",
         "home": "room", "stars": "sky", "skylight": "sky", "planes": "sky", "rocket": "launch", "launches": "launch",
         "wake": "sunrise", "wake up": "sunrise", "drawings": "art", "idle": "art", "card": "answer", "cards": "answer"}
COINS = {"BTC", "ETH", "SOL", "DOGE", "XRP", "PEPE", "ADA", "AVAX", "LINK", "LTC", "SHIB", "BNB"}
EDGE = (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe")
PROJECTOR = "MST0030"     # the Dangbei Mars Pro, as Windows lists its monitor (plugged in 2026-12-04, DISPLAY3)
TICKER_MINUTES, ANSWER_MINUTES = 10, 5
MAX_PICTURE = 12_000_000


def _blank():
    return {"screen": "market", "hold": False, "until": None, "symbol": "", "answer": None, "dark": False, "at": 0.0}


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
    data.update(screen=screen, hold=True, until=now + minutes * 60 if minutes else None, dark=False, at=now)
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
    """Windows has the projector as a screen: it is plugged in and switched on."""
    return any(PROJECTOR in s.get("Id", "") for s in (_screens() if screens is None else screens))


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
        return "Its window is open."
    try:
        return open_window()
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


def follow_projector(on_switched_on=None, every=5, sleep=time.sleep, log=print):
    """Runs for good: the projector switched on, the wall opens on it; switched off, the wall closes. Only the
    change acts, so a wall closed or opened by hand stays that way while the projector stays as it is."""
    was = projector_on()
    while True:
        sleep(every)
        try:
            now = projector_on()
            if now and not was:
                log(f"(Projector on: {open_window()})")
                if on_switched_on:
                    on_switched_on()
            elif was and not now:
                log(f"(Projector off: {close_window()})")
            was = now
        except Exception as error:      # tried again at the next look
            log(f"(The wall couldn't follow the projector: {error})")


# ---------- what Jarvis says ----------

def describe(data=None):
    data = data or state()
    if data["dark"]:
        what = "switched off (a black page)"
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
    raise ValueError("Unknown action. Use show, rotate, off, on, open, close or status.")
