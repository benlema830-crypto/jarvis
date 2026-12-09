"""Open the wall in headless Chrome against stand-in data and check every screen draws.

Nothing here talks to the running assistant, Home Assistant or the internet: a small server hands the page its own
files and a made-up /wall-data (a pre-market morning in December: chip stocks down hard, three agents working, a
launch tomorrow, planes over the house). Run:

    .venv\\Scripts\\python.exe tests\\check_wall_browser.py                 prints PASS or what failed
    .venv\\Scripts\\python.exe tests\\check_wall_browser.py --shots DIR     also saves a picture of each screen
    ... --only market --phase open --size 3840x2160                         one screen, another hour, the projector's size
"""
import argparse
import datetime
import json
import math
import random
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from check_night_browser import night_data  # noqa: E402 - the same made-up night: weather, launch, station, alarm

FILES = {"/wall": ("wall.html", "text/html"), "/wall.css": ("wall.css", "text/css"), "/wall.js": ("wall.js", "text/javascript"),
         "/wall-market.js": ("wall-market.js", "text/javascript"), "/wall-jarvis.js": ("wall-jarvis.js", "text/javascript"),
         "/wall-sky.js": ("wall-sky.js", "text/javascript"), "/wall-stars.js": ("wall-stars.js", "text/javascript"),
         "/night-kit.js": ("night-kit.js", "text/javascript")}
SCREENS = ("market", "ticker", "brief", "lab", "jarvis", "answer", "room", "sky", "launch", "sunrise", "art")
LISTS = {"Tech & AI": "NVDA AAPL MSFT GOOGL AMD AMZN META NFLX AVGO TSM PLTR ORCL", "Autos & EV": "TSLA F RIVN LCID STLA GM TM",
         "Consumer & Media": "DIS KO WMT TTWO COST PEP RBLX", "Space & Defense": "RKLB ASTS LUNR LMT NOC RTX BA PL SPCX",
         "Index Funds": "SPY QQQ DIA IWM VOO VTI VUG VIX", "Crypto": "BTC ETH SOL DOGE XRP PEPE"}
MOVES = {"NVDA": -7.02, "AMD": -5.48, "ORCL": -6.58, "AVGO": -4.5, "TSM": -4.04, "MSFT": -1.9, "PLTR": -1.74, "F": 2.03,
         "TM": 1.8, "LMT": 1.25, "NOC": .92, "RTX": 1.11, "ASTS": -2.9, "LUNR": -2.58, "BTC": -2.16, "XRP": -6.11,
         "PEPE": -3.83, "QQQ": -1.69, "VUG": -1.27, "VIX": 5.58, "TTWO": -.03, "KO": .73, "PEP": 1.34, "DIS": 1.11}
PRICES = {"BTC": 51620.39, "ETH": 1580.61, "PEPE": 0.00000326, "DOGE": 0.05615, "XRP": 0.8247, "COST": 1095.26, "SPY": 739.18,
          "LMT": 618.28, "NVDA": 150.57, "NOC": 585.63, "META": 627.51, "QQQ": 672.16, "LCID": 2.82, "STLA": 3.5, "VIX": 19.49}


def walk(rand, count, end, swing=.012):
    """A run of prices that ends at `end`: a made-up day."""
    values, value = [], 1.0
    for _ in range(count):
        value *= 1 + rand.gauss(0, swing / math.sqrt(count) * 3)
        values.append(value)
    return [round(v / values[-1] * end, 8) for v in values]


def quote(symbol, phase, rand, label=None):
    move = MOVES.get(symbol, round(rand.uniform(-1.6, 1.6), 2))
    close = PRICES.get(symbol, round(rand.uniform(12, 480), 2))
    coin = symbol in ("BTC", "ETH", "SOL", "DOGE", "XRP", "PEPE")
    early = phase == "pre" and not coin and not symbol.startswith("^")
    price = close * (1 + move / 100) if early else close
    prev = close / (1 + rand.uniform(-1, 1) / 100) if early else close / (1 + move / 100)
    day = round((close / prev - 1) * 100, 2)
    out = {"s": symbol, "name": symbol + " Corporation", "kind": "cryptocurrency" if coin else "equity",
           "phase": "always" if coin else phase, "price": price, "close": close, "prev": prev, "pct": move if early or not early else day,
           "basis": "pre" if early else "day", "day": day, "high": close * 1.012, "low": close * .97,
           "ext": {"price": price, "pct": move, "label": "pre-market"} if early else None,
           "spark": walk(rand, 32, price)}
    if not early:
        out["pct"] = day
    if label:
        out["label"] = label
    return out


def market(now, phase):
    rand = random.Random(7)
    today = datetime.datetime.fromtimestamp(now).replace(hour=8, minute=30, second=0, microsecond=0)
    opens, closes = today.timestamp(), today.timestamp() + 6.5 * 3600
    change = {"pre": opens, "open": closes, "post": closes + 4 * 3600}.get(phase)
    strip = (("S&P 500", "^GSPC"), ("Nasdaq", "^IXIC"), ("Dow", "^DJI"), ("Russell 2000", "^RUT"), ("VIX", "VIX"),
             ("10-year yield", "^TNX"), ("Bitcoin", "BTC"))
    futures = (("S&P 500 futures", "ES=F", -.47), ("Nasdaq futures", "NQ=F", -1.67), ("Dow futures", "YM=F", .37),
               ("Russell futures", "RTY=F", .26), ("Crude oil", "CL=F", -2.44), ("Gold", "GC=F", -.55), ("Dollar index", "DX-Y.NYB", -.17))
    PRICES.update({"^GSPC": 7405.98, "^IXIC": 24773.02, "^DJI": 51156.87, "^RUT": 2778.7, "^TNX": 5.046, "ES=F": 7381.0,
                   "NQ=F": 27196.0, "YM=F": 51429.0, "RTY=F": 2789.7, "CL=F": 82.3, "GC=F": 3750.1, "DX-Y.NYB": 104.856})
    MOVES.update({symbol: move for _, symbol, move in futures})
    MOVES.update({"^GSPC": .06, "^IXIC": .34, "^DJI": -.2, "^RUT": -.09, "^TNX": -.59})
    return {"at": now, "session": {"phase": phase, "change": change, "opens": opens if phase in ("pre", "closed") else opens + 86400, "closes": closes},
            "lists": [{"name": name, "items": [quote(s, phase, rand) for s in symbols.split()]} for name, symbols in LISTS.items()],
            "strip": [quote(s, phase, rand, label) for label, s in strip],
            "futures": [{**quote(s, "open", rand, label)} for label, s, _ in futures]}


def ticker(now, phase):
    rand = random.Random(3)
    base = quote("NVDA", phase, rand)
    start = datetime.datetime.fromtimestamp(now).replace(hour=3, minute=0, second=0, microsecond=0).timestamp()
    count = max(8, int((now - start) / 300))
    today = [[int(start + i * 300), v] for i, v in enumerate(walk(rand, count, base["price"], .05))]
    opens = start + 5.5 * 3600

    def long(days, step, first):
        values = walk(rand, 200, base["price"], .5)
        scale = first / values[0]
        values = [v * (scale + (1 - scale) * i / 199) for i, v in enumerate(values)]
        return [[int(now - days * 86400 + i * step), round(v, 4)] for i, v in enumerate(values)]
    return {**base, "name": "NVIDIA Corporation", "exchange": "NasdaqGS", "currency": "USD", "volume": 262985282, "year_high": 243.37,
            "year_low": 124.5, "sector": "Technology", "industry": "Semiconductors", "at": now,
            "charts": [{"label": "Today", "points": today, "base": base["close"] if phase == "pre" else base["prev"], "open": opens, "close": opens + 6.5 * 3600},
                       {"label": "1 month", "points": long(30, 30 * 432, 204.77), "base": 204.77},
                       {"label": "1 year", "points": long(365, 365 * 432, 183.38), "base": 183.38},
                       {"label": "5 years", "points": long(1826, 1826 * 432, 30.69), "base": 30.69}],
            "news": [{"title": "OpenAI revenue worries rattle AI trade, chip and neocloud stocks tumble", "by": "Yahoo Finance", "at": now - 700},
                     {"title": "Stock market today: Dow, S&P 500, Nasdaq mixed as OpenAI report revives AI fears, soft jobs report surprises", "by": "Yahoo Finance", "at": now - 2400},
                     {"title": "Nvidia supplier says orders for next quarter are unchanged", "by": "Reuters", "at": now - 9000},
                     {"title": "Why chip stocks are selling off today", "by": "Barrons.com", "at": now - 15000}]}


def lab():
    conditions = [{"label": label, "ok": ok} for label, ok in (("final equity above cash", True), ("mean excess above 0", False))]
    rows = (("MR1", "Mean reversion", "RSI(2) below 10 above the 200-day average on SPY, QQQ, IWM, DIA", 6627.19, 6709.08),
            ("TF1", "Monthly trend", "Faber 10-month average filter on SPY, EFA, AGG, VNQ, GSG at 20% each, monthly, cash otherwise", 8065.28, 8480.10),
            ("RS1", "Sector rotation", "each month the three of nine Select Sector SPDR funds with the highest 6-month total return", 12558.01, 14891.0))
    strategies = [{"id": i, "name": n, "what": w, "verdict": "fail", "final": f, "baseline": b, "spy": 16908.84, "cash": 6047.78,
                   "p": .57, "conditions": conditions, "date": "2026-11-23"} for i, n, w, f, b in rows]
    strategies.append({"id": "CT1", "name": "Crypto trend", "what": "BTC and ETH, a weekly trend rule", "verdict": "fail",
                       "final": 7426.3, "baseline": 10302.35, "conditions": [], "outside": True})
    strategies.insert(0, {"id": "NB1", "name": "Intraday trend", "verdict": "pass", "verdict_words": "Passed: an edge after costs",
                          "what": "QQQ day trades on a breakout past the day's usual range, out by the close - bars are 2020 to 2025",
                          "final": 6451.77, "baseline": 14419.88, "mine_label": "Without borrowing", "baseline_label": "Just holding QQQ",
                          "conditions": [], "outside": True})
    paper = {"id": "NB1", "state": "running", "stopped": "", "first": "2026-12-09", "through": "2026-12-15", "sessions": 5, "trades": 4,
             "wins": 2, "r": -1.42, "account": 4988.4, "held": 5040.2, "reading": "in line with the test", "ok": True, "updated": 0}
    return {"start": 5000, "trials": {"used": 3, "cap": 6}, "strategies": strategies, "early": {"tested": 17, "passed": 0}, "passed": 1,
            "paper": paper}


def agents(now):
    def card(name, role, status, task, doing, seconds, model="Claude Fable 5.2, high effort", report=""):
        live = status in ("running", "waiting")
        return {"name": name, "role": role, "status": status, "live": live, "model": model, "mode": "work", "project": "Jarvis",
                "folder": "Jarvis", "task": task, "doing": doing, "seconds": seconds, "quiet": 12 if live else 0,
                "updated_at": now - (0 if live else 4000), "files": 3, "evidence": "", "report": report,
                "steps": [{"text": "Reading wall_dash.py", "state": "done", "at": now - 90}, {"text": "Running the tests", "state": "running", "at": now - 20}]}
    cards = [card("Parallel Lead", "lead", "running", "Build the projector wall", "Waiting for round 2's agents. It checks their reports next.", 1260),
             card("Sky screen", "part", "running", "Draw the real sky over Rosemount with stars, planes and the station", "Placing the constellation lines", 540),
             card("Movie night", "part", "running", "One phrase dims the lights and starts the projector", "Reading the Home Assistant scenes", 480, "GPT-5.5 Codex"),
             card("Jarvis Tasks", "solo", "completed", "Tidy the alarm settings", "", 300, report="The weekday alarm is 6:00. One-day changes are kept apart."),
             card("Research", "solo", "failed", "Find a ceiling mount for the Mars Pro", "", 120, report="The search service did not answer.")]
    return {"now": now, "agents": cards, "counts": {"working": 3, "done": 1, "failed": 1},
            "job": {"goal": "Build the projector wall: stock screens, Jarvis screens and the sky", "mode": "work", "round": 2, "max_rounds": 5,
                    "seconds": 1260, "lead": {"model": "Claude Fable 5.2", "phase": "working"}, "wait": 0, "note": "",
                    "stages": [{"label": "Plan", "state": "done"}, {"label": "Round 1", "state": "done"}, {"label": "Check", "state": "done"},
                               {"label": "Round 2", "state": "now"}, {"label": "Check", "state": "next"}, {"label": "Answer", "state": "next"}],
                    "rounds": []}}


def planes():
    rows = (("DAL1009", "A21N", 45.1151, -93.1773, 34200, 489, 278, 0), ("CAL5142", "B77L", 44.6923, -93.8296, 31100, 443, 135, 0),
            ("N499MD", "C68A", 45.1298, -93.0091, 23175, 381, 58, 1472), ("SWA2203", "B38M", 44.78, -93.02, 6400, 240, 300, -900),
            ("DAL2872", "B739", 44.83, -93.26, 3100, 170, 122, 1800), ("EJA454", "C56X", 44.52, -92.84, 12800, 310, 15, -600))
    return {"at": 0, "items": [{"id": f"a{i}", "flight": f, "type": t, "lat": la, "lon": lo, "feet": ft, "knots": kt, "track": tr, "climb": cl}
                               for i, (f, t, la, lo, ft, kt, tr, cl) in enumerate(rows)]}


ANSWER = {"title": "How a rocket engine's turbopump works", "picture": "", "at": 1.0, "cards": [
    {"kind": "facts", "title": "Key facts", "items": ["Job: feed the chamber at 300 bar", "Speed: 30,000 rpm and up", "Power: tens of megawatts", "Driven by: a small gas turbine"]},
    {"kind": "flow", "title": "How it fits", "items": ["Tank at low pressure", "Inducer lifts it a little", "Impeller raises it to chamber pressure", "Injector", "Combustion chamber"]},
    {"kind": "steps", "title": "Start-up", "items": ["Chill the pump with propellant", "Spin it up with helium", "Light the preburner", "Open the main valves"]},
    {"kind": "summary", "title": "In short", "items": ["A turbopump is a jet engine whose only job is to pump. It burns a little propellant to push the rest into the chamber far harder than tank pressure could."]}]}


def wall_data(state):
    now = state["now"]
    night = night_data(now, "snow", state["occupied"])
    out = {key: night[key] for key in ("now", "utc_offset", "place", "weather", "launch", "iss", "room", "wake")}
    out["launch"]["id"] = "check"
    live = wall_live(state, trade=False)
    out.update(want={**state["held"], "symbol": "NVDA", "answer": ANSWER, "dark": state["dark"], "at": 0},
               market=live["market"], ticker=live["ticker"], live=live["live"], lab=lab(), agents=agents(now), planes=planes(),
               earnings={"at": now, "items": [{"s": "AVGO", "date": "2026-12-09", "when": "after the close", "name": "Broadcom Inc."},
                                              {"s": "COST", "date": "2026-12-10", "when": "after the close", "name": "Costco Wholesale Corporation"},
                                              {"s": "PL", "date": "2026-12-10", "when": "after the close", "name": "Planet Labs PBC"},
                                              {"s": "ORCL", "date": "2026-12-14", "when": "after the close", "name": "Oracle Corporation"}]},
               home={"ceiling": {"on": True, "level": 70, "rgb": [255, 214, 170]}, "lamp": {"on": False, "level": None, "rgb": None},
                     "strip_left": {"on": True, "level": 40, "rgb": [94, 234, 212]}, "strip_right": {"on": True, "level": 40, "rgb": [94, 234, 212]},
                     "fan": {"on": True, "level": None, "rgb": None}, "occupied": {"on": True, "level": None, "rgb": None},
                     "sensor_bed": {"on": False, "level": None, "rgb": None}, "sensor_door": {"on": True, "level": None, "rgb": None},
                     "camera": {"on": True, "level": None, "rgb": None}, "night_mode": {"on": False, "level": None, "rgb": None}})
    return out


def wall_live(state, trade=True):
    """The every-second answer (wall_dash.live): the same made-up morning, with NVDA a little higher at each trade.
    /wall-data carries the last trade too (trade=False), as the real one does."""
    state["ticks"] = state.get("ticks", 0) + trade
    now, phase, step = state["now"], state["phase"], 1 + state["ticks"] / 10000
    moved = market(now, phase)
    for one in moved["lists"]:
        for q in one["items"]:
            if q["s"] == "NVDA":
                q["price"] *= step
    held = ticker(now, phase)
    held["price"] *= step
    return {"market": moved, "ticker": held, "live": {"on": True, "at": now}}


def serve(state):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            route = self.path.split("?")[0]
            if route in FILES:
                name, kind = FILES[route]
                body = (ROOT / "hud" / name).read_bytes()
            elif route == "/wall-data":
                body, kind = json.dumps(wall_data(state)).encode(), "application/json"
            elif route == "/wall-live":
                body, kind = json.dumps(wall_live(state)).encode(), "application/json"
            elif route == "/ui-version":
                body, kind = b'{"version": "check"}', "application/json"
            else:
                return self.send_error(404)
            self.send_response(200)
            self.send_header("Content-Type", kind + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):      # the lock button (wall.lock / wall.rotate): kept in state, as data/wall.json keeps it
            if self.path != "/wall-hold":
                return self.send_error(404)
            screen = json.loads(self.rfile.read(int(self.headers["Content-Length"]))).get("screen")
            state["held"] = {"screen": screen or state["held"]["screen"], "hold": bool(screen), "until": None}
            body = json.dumps(state["held"]).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


# What must be on each screen once it has drawn: a selector, and the fewest of it there may be.
EXPECT = {"market": (".tile", 49), "ticker": (".chart-line", 4), "brief": (".mv", 15), "lab": (".lab-bar", 13),
          "jarvis": (".agent", 3), "answer": (".card", 4), "room": (".room-part", 6), "launch": (".launch-count", 1)}
PAINTED = ("sky", "sunrise", "art")
LIVE_PRICE = {"market": ".tile[data-key=NVDA]", "ticker": ".tk-price"}
LIT = """() => { const c = document.getElementById('paint'), d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
  let lit = 0; for (let i = 0; i < d.length; i += 4 * 211) if (d[i] + d[i + 1] + d[i + 2] > 90) lit++; return lit; }"""
SPILL = """() => [...document.querySelectorAll('.screen.on *')].filter(n => n.children.length === 0 && n.textContent.trim()
  && !n.closest('svg') && (n.scrollWidth > n.clientWidth + 2) && getComputedStyle(n).textOverflow !== 'ellipsis'
  && getComputedStyle(n).display !== 'inline').map(n => n.className + ': ' + n.textContent.slice(0, 40)).slice(0, 5)"""
OUTSIDE = """() => { const s = document.querySelector('.screen.on').getBoundingClientRect();
  return [...document.querySelectorAll('.screen.on *')].filter(n => { const r = n.getBoundingClientRect();
    return r.width && r.height && !n.closest('svg') && (r.bottom > s.bottom + 2 || r.right > s.right + 2); })
    .map(n => n.className + ': ' + n.textContent.slice(0, 30)).slice(0, 5); }"""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--shots")
    parser.add_argument("--at", default="2026-12-04T08:15")
    parser.add_argument("--phase", default="pre", choices=("pre", "open", "post", "night", "closed"))
    parser.add_argument("--size", default="1920x1080")
    parser.add_argument("--wait", type=float, default=2.5)
    parser.add_argument("--only")
    args = parser.parse_args()
    from playwright.sync_api import sync_playwright
    width, height = map(int, args.size.split("x"))
    state = {"now": datetime.datetime.fromisoformat(args.at).timestamp(), "phase": args.phase, "occupied": True, "dark": False,
             "held": {"screen": "market", "hold": False, "until": None}}
    server = serve(state)
    base = f"http://127.0.0.1:{server.server_address[1]}"
    problems = []
    with sync_playwright() as play:
        browser = play.chromium.launch(channel="chrome", args=["--enable-unsafe-swiftshader"])
        page = browser.new_page(viewport={"width": width, "height": height})
        page.on("pageerror", lambda error: problems.append(f"script error: {error}"))
        page.on("console", lambda message: problems.append(f"console {message.type}: {message.text}")
                if message.type == "error" and "404" not in message.text else None)
        for screen in ([args.only] if args.only else SCREENS):
            at = "2026-12-04T05:52" if screen == "sunrise" and not args.only else args.at
            page.goto(f"{base}/wall?screen={screen}&at={at}")
            page.wait_for_function("window.Wall && Wall.data && Wall.held.id")
            page.wait_for_timeout(int(args.wait * 1000) + (2500 if screen in PAINTED else 0))
            if page.evaluate("Wall.held.id") != screen:
                problems.append(f"{screen}: the page is showing {page.evaluate('Wall.held.id')}")
                continue
            if screen in EXPECT:
                selector, fewest = EXPECT[screen]
                found = page.locator(f".screen.on {selector}").count()
                if found < fewest:
                    problems.append(f"{screen}: {found} of '{selector}', expected at least {fewest}")
                problems += [f"{screen}: text spills out of its box: {what}" for what in page.evaluate(SPILL)]
                problems += [f"{screen}: falls off the screen: {what}" for what in page.evaluate(OUTSIDE)]
            if screen in LIVE_PRICE:      # the money screens follow /wall-live every second, and say they are live
                held = page.evaluate(f"document.querySelector('{LIVE_PRICE[screen]}').dataset.was")
                page.wait_for_timeout(2200)
                if page.evaluate(f"document.querySelector('{LIVE_PRICE[screen]}').dataset.was") == held:
                    problems.append(f"{screen}: the live price did not move")
                if "Live" not in page.evaluate("document.getElementById('chip').textContent"):
                    problems.append(f"{screen}: the chip does not say Live")
            if screen in PAINTED and page.evaluate(LIT) < 200:
                problems.append(f"{screen}: almost nothing is painted")
            if args.shots:
                Path(args.shots).mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(Path(args.shots) / f"{screen}.png"))
        if not args.only:
            # Left to itself the wall takes turns; switched off, it is black; an empty room goes dark too.
            page.goto(f"{base}/wall?at={args.at}")
            page.wait_for_function("window.Wall && Wall.data && Wall.held.id && Wall.held.id !== 'wait'")
            first = page.evaluate("Wall.held.id")
            if first not in ("brief", "market"):
                problems.append(f"before the bell the wall opened on {first}")
            # A click moves it on; the lock holds it there through clicks and polls; unlocked, clicks move it again.
            page.mouse.move(width / 2, height / 2)
            page.mouse.click(width / 2, height / 2)
            page.wait_for_timeout(1200)
            second = page.evaluate("Wall.held.id")
            if second == first:
                problems.append(f"a click left the wall on {first}")
            page.mouse.move(width / 2 + 5, height / 2)
            page.locator("#lock").click()
            page.wait_for_timeout(600)
            if state["held"] != {"screen": second, "hold": True, "until": None}:
                problems.append(f"the lock button did not lock {second}: {state['held']}")
            if args.shots:
                page.screenshot(path=str(Path(args.shots) / "locked.png"))
            page.mouse.click(width / 2, height / 2)
            page.wait_for_timeout(6500)       # past a poll of /wall-data
            if page.evaluate("Wall.held.id") != second:
                problems.append(f"locked on {second}, a click moved the wall to {page.evaluate('Wall.held.id')}")
            if "Locked" not in page.locator("#lock").text_content():
                problems.append("the lock button does not say it is locked")
            page.mouse.move(width / 2 + 9, height / 2)
            page.locator("#lock").click()
            page.wait_for_timeout(600)
            if state["held"]["hold"]:
                problems.append("the lock button did not unlock")
            page.mouse.click(width / 2, height / 2)
            page.wait_for_timeout(1200)
            if page.evaluate("Wall.held.id") == second:
                problems.append(f"unlocked, a click left the wall on {second}")
            state["dark"] = True
            page.wait_for_timeout(8000)
            if page.evaluate("Wall.held.id") != "dark":
                problems.append("switched off, the wall is still showing " + page.evaluate("Wall.held.id"))
            state["dark"], state["occupied"] = False, False
            page.wait_for_timeout(8000)
            if not page.evaluate("document.body.classList.contains('away')"):
                problems.append("the room is empty and the wall is still lit")
        browser.close()
    server.shutdown()
    print("PASS" if not problems else "FAIL\n" + "\n".join(dict.fromkeys(problems)))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
