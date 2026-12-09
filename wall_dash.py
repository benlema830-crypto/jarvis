"""The wall's data: everything the page on the bedroom projector reads (hud/wall.html), in one answer.

brain.py serves snapshot() at /wall-data. Like the night display's data (night_dash.py, whose weather, launch,
station, room and alarm this reuses) it answers at once from what it holds; anything that needs the network is
fetched in the background and kept, so a slow or dead source only leaves its part of the wall out.

    want      which screen Jarvis asked for, the stock it is about, the answer he put up (wall.py)
    market    the six watchlists, the index strip and the futures: price, move, a small line for the day
    session   where the stock market's day is: before the bell, open, after hours, closed, and when that changes
    ticker    one symbol in depth (only while the ticker screen is asked for): four charts, the numbers, headlines
    earnings  which symbols on the lists report in the next two weeks
    lab       the trading lab's results so far, read from its own files (never changed from here)
    agents    what Jarvis's agents are doing (the agent board's data)
    planes    aircraft within forty miles (only while the sky screen is asked for)
    home      the bedroom's lights, fan and presence sensors (only while the room screen is asked for)
    launch    night_dash's next launch, with its YouTube webcast added in the hour around liftoff

While a money screen is up, every trade is laid over those once-a-minute quotes as it happens (live_prices.py,
2026-12-08: the owner wanted prices that move); live() is the small answer the page asks for every second.

Prices are public quotes from Yahoo Finance: nothing here signs in anywhere, and the Robinhood account is never
touched (its connection is kept away from Jarvis on purpose). What leaves the PC: ticker symbols to Yahoo, dates
to Nasdaq's earnings calendar, and the same rounded latitude and longitude the forecast already gets to the
aircraft service. Nothing names the owner.
"""
import datetime
import json
import os
import re
import threading
import time
from pathlib import Path

import requests

import lab_paper
import live_prices
import night_dash
import wall
from night_dash import Kept

ROOT = Path(__file__).resolve().parent
BROWSER = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                         "Chrome/131.0 Safari/537.36", "Accept": "application/json"}
LISTS_FILE = ROOT / "data" / "wall-lists.json"     # optional: {"List name": "SYM SYM ..."} replaces LISTS
# The watchlists as they are in Robinhood (organised 2026-12-03). Only the symbols: no account is read.
LISTS = {
    "Tech & AI": "NVDA AAPL MSFT GOOGL AMD AMZN META NFLX AVGO TSM PLTR ORCL",
    "Autos & EV": "TSLA F RIVN LCID STLA GM TM",
    "Consumer & Media": "DIS KO WMT TTWO COST PEP RBLX",
    "Space & Defense": "RKLB ASTS LUNR LMT NOC RTX BA PL SPCX",
    "Index Funds": "SPY QQQ DIA IWM VOO VTI VUG VIX",
    "Crypto": "BTC ETH SOL DOGE XRP PEPE",
}
YAHOO = {"VIX": "^VIX", "PEPE": "PEPE24478-USD"}     # the symbols Yahoo spells its own way (coins get -USD below)
STRIP = (("S&P 500", "^GSPC"), ("Nasdaq", "^IXIC"), ("Dow", "^DJI"), ("Russell 2000", "^RUT"), ("VIX", "^VIX"),
         ("10-year yield", "^TNX"), ("Bitcoin", "BTC-USD"))
FUTURES = (("S&P 500 futures", "ES=F"), ("Nasdaq futures", "NQ=F"), ("Dow futures", "YM=F"),
           ("Russell futures", "RTY=F"), ("Crude oil", "CL=F"), ("Gold", "GC=F"), ("Dollar index", "DX-Y.NYB"))
SPARK_POINTS, CHART_POINTS, PER_CALL = 32, 220, 20
RANGES = (("1d", "5m", "Today"), ("1mo", "1h", "1 month"), ("1y", "1d", "1 year"), ("5y", "1wk", "5 years"))
LAB = Path(os.getenv("JARVIS_TRADELAB") or Path.home() / "Documents" / "Trading Agent")
LAB_START, LAB_TRIAL_CAP, LAB_FAMILY = 5000, 6, "multiday_v1"
LAB_NAMES = {"MR1": "Mean reversion", "TF1": "Monthly trend", "RS1": "Sector rotation", "CT1": "Crypto trend",
             "NB1": "Intraday trend"}
HOME = {"ceiling": "light.ceiling_light", "lamp": "light.bedroom_lamp", "strip_left": "light.monitor_1_oled",
        "strip_right": "light.monitor_2", "fan": "switch.bedroom_fan", "occupied": "binary_sensor.bedroom_occupied",
        "sensor_bed": "binary_sensor.bedroom_presence_occupancy",
        "sensor_door": "binary_sensor.bedroom_presence_fp300_occupancy", "camera": "binary_sensor.e1_pro_person",
        "night_mode": "input_boolean.night_mode"}
PLANE_MILES = 40


def _get(url, params=None, timeout=12, headers=BROWSER):
    session = requests.Session()
    session.trust_env = False
    try:
        response = session.get(url, params=params, timeout=timeout, headers=headers)
        response.raise_for_status()
        return response.json()
    finally:
        session.close()


def _number(value):
    return float(value) if isinstance(value, (int, float)) and value == value else None


# ---------- the watchlists ----------

def lists():
    """{"name": [symbols]}: the owner's file when there is one, else the lists above."""
    try:
        saved = json.loads(LISTS_FILE.read_text(encoding="utf-8"))
        found = {str(name)[:40]: str(symbols) for name, symbols in saved.items()} if isinstance(saved, dict) else {}
    except (OSError, ValueError):
        found = {}
    out = {}
    for name, symbols in (found or LISTS).items():
        tidy = []
        for symbol in symbols.split():
            try:
                tidy.append(wall.symbol_for(symbol))
            except ValueError:
                continue
        if tidy:
            out[name] = list(dict.fromkeys(tidy))[:16]
    return dict(list(out.items())[:6])


def yahoo(symbol):
    """The owner's symbol as Yahoo spells it: BTC -> BTC-USD, VIX -> ^VIX."""
    return YAHOO.get(symbol) or (f"{symbol}-USD" if symbol in wall.COINS else symbol)


def thin(values, most):
    """A long run of numbers cut down to `most`, keeping the first and the last. Gaps (None) are dropped."""
    values = [v for v in values if v is not None]
    if len(values) <= most:
        return values
    step = (len(values) - 1) / (most - 1)
    return [values[round(i * step)] for i in range(most)]


NIGHT = 7 * 3600     # the exchanges' night session: the seven hours before pre-market, 8 pm to 3 am here
NIGHT_KINDS = ("EQUITY", "ETF")      # what trades in it (indexes are not traded; futures keep their own hours)


def night(meta, now):
    """Is it the night session for this symbol? Nasdaq and NYSE Arca began trading stocks 23 hours a weekday on
    2026-12-06: a night session from 9 pm to 4 am New York time, then pre-market. Yahoo's trading periods don't
    list it (seen 2026-12-08), so it is found as the seven hours before Yahoo's next pre-market start. That start
    already skips weekends and holidays, so Friday and Saturday nights, and the night before a holiday, are not
    night sessions."""
    if meta.get("instrumentType") not in NIGHT_KINDS:
        return False
    start = _number(((meta.get("currentTradingPeriod") or {}).get("pre") or {}).get("start"))
    if start is None:
        return False
    while start <= now:          # Yahoo is still showing the day that has just ended: the next one is a day on
        start += 86400
    return start - NIGHT <= now and datetime.datetime.fromtimestamp(start).weekday() < 5


def phase(meta, now):
    """Where this symbol's trading day is: pre, open, post, night (the night session), closed, or always for a
    coin that never stops."""
    if meta.get("instrumentType") == "CRYPTOCURRENCY":
        return "always"
    periods = meta.get("currentTradingPeriod") or {}
    for name, word in (("regular", "open"), ("pre", "pre"), ("post", "post")):
        span = periods.get(name) or {}
        if _number(span.get("start")) is not None and span["start"] <= now < (span.get("end") or 0):
            return word
    return "night" if night(meta, now) else "closed"


LATE_WORDS = {"pre": "pre-market", "night": "overnight"}


def shape_quote(symbol, meta, closes, now):
    """One symbol for the wall, from Yahoo's chart answer. `price` is always the latest trade, in any session
    (asked for 2026-12-08: live prices around the clock). `pct` is the move to read at a glance: in the session
    and after it, the move since the day before's close; in the night session and before the bell, the move since
    the last close (basis "pre"), when the symbol trades then at all. `close` and `day` stay the regular
    session's. None when Yahoo has no price for it."""
    price, prev = _number(meta.get("regularMarketPrice")), _number(meta.get("previousClose") or meta.get("chartPreviousClose"))
    if not price or not prev:
        return None
    where = phase(meta, now)
    day = (price / prev - 1) * 100
    late = _number(meta.get("fulldayPrice"))
    ext = None
    if where != "open" and where != "always" and meta.get("hasPrePostMarketData") and late and abs(late - price) > price * 1e-6:
        ext = {"price": late, "pct": round((late / price - 1) * 100, 2), "label": LATE_WORDS.get(where, "after hours")}
    early = where in ("pre", "night") and bool(meta.get("hasPrePostMarketData"))
    latest = ext["price"] if ext else price
    return {"s": symbol, "name": str(meta.get("shortName") or meta.get("longName") or symbol)[:40],
            "kind": str(meta.get("instrumentType") or "").lower(), "phase": where,
            "price": latest, "close": price, "prev": prev,
            "pct": (ext["pct"] if ext else 0.0) if early else round((latest / prev - 1) * 100, 2), "basis": "pre" if early else "day",
            "day": round(day, 2), "ext": ext, "high": _number(meta.get("regularMarketDayHigh")),
            "low": _number(meta.get("regularMarketDayLow")), "spark": thin(closes, SPARK_POINTS)}


def _sparks(symbols, now):
    """({yahoo symbol: quote}, {yahoo symbol: Yahoo's own facts}) for many symbols, twenty to a request."""
    out, facts = {}, {}
    for at in range(0, len(symbols), PER_CALL):
        data = _get("https://query1.finance.yahoo.com/v7/finance/spark",
                    {"symbols": ",".join(symbols[at:at + PER_CALL]), "range": "1d", "interval": "5m", "includePrePost": "true"})
        for row in (data.get("spark") or {}).get("result") or []:
            answer = (row.get("response") or [{}])[0]
            closes = (((answer.get("indicators") or {}).get("quote") or [{}])[0].get("close")) or []
            quote = shape_quote(row.get("symbol"), answer.get("meta") or {}, closes, now)
            if quote:
                out[row["symbol"]] = quote
                facts[row["symbol"]] = answer.get("meta") or {}
    return out, facts


def session(quote, meta_periods, now):
    """The stock market's day in a form the page can put into words: the phase, and when the next change comes."""
    periods = meta_periods or {}
    regular, pre, post = (periods.get(k) or {} for k in ("regular", "pre", "post"))
    where = quote["phase"] if quote else "closed"
    change = {"pre": regular.get("start"), "open": regular.get("end"), "post": post.get("end")}.get(where)
    if where in ("closed", "night") and (pre.get("start") or 0) > now:
        change = pre["start"]
    return {"phase": where, "change": change, "opens": regular.get("start"), "closes": regular.get("end")}


def _market():
    now = time.time()
    mine = lists()
    wanted = list(dict.fromkeys([yahoo(s) for symbols in mine.values() for s in symbols]
                                + [y for _, y in STRIP] + [y for _, y in FUTURES] + ["SPY"]))
    quotes, facts = _sparks(wanted, now)
    if not quotes:
        return None

    def named(symbol, label=None):
        quote = quotes.get(yahoo(symbol))
        return {**quote, "s": symbol, **({"label": label} if label else {})} if quote else None
    result = {"at": now, "session": session(quotes.get("SPY"), (facts.get("SPY") or {}).get("currentTradingPeriod"), now),
              "lists": [{"name": name, "items": [q for q in (named(s) for s in symbols) if q]} for name, symbols in mine.items()],
              "strip": [q for q in (({**quotes[y], "s": y, "label": label} if y in quotes else None) for label, y in STRIP) if q],
              "futures": [q for q in (({**quotes[y], "s": y, "label": label} if y in quotes else None) for label, y in FUTURES) if q]}
    MARKET.seconds = 60 if result["session"]["phase"] in ("pre", "open", "post", "night") else 300
    return result


# ---------- one symbol in depth ----------

def shape_chart(result, most=CHART_POINTS):
    """Yahoo's chart answer -> [[seconds, close], ...] with the gaps dropped, cut down to `most` points."""
    stamps = result.get("timestamp") or []
    closes = (((result.get("indicators") or {}).get("quote") or [{}])[0].get("close")) or []
    points = [[int(t), round(float(c), 6)] for t, c in zip(stamps, closes) if c is not None]
    if len(points) > most:
        step = (len(points) - 1) / (most - 1)
        points = [points[round(i * step)] for i in range(most)]
    return points


def _ticker(symbol):
    now, spelled = time.time(), yahoo(symbol)
    charts, quote, meta = [], None, {}
    for span, every, label in RANGES:
        data = _get(f"https://query1.finance.yahoo.com/v8/finance/chart/{requests.utils.quote(spelled, safe='')}",
                    {"range": span, "interval": every, "includePrePost": "true" if span == "1d" else "false"})
        result = ((data.get("chart") or {}).get("result") or [None])[0]
        if not result:
            continue
        points = shape_chart(result)
        if span == "1d":
            meta = result.get("meta") or {}
            closes = [p[1] for p in points]
            quote = shape_quote(symbol, meta, closes, now)
            regular = (meta.get("currentTradingPeriod") or {}).get("regular") or {}
            charts.append({"label": label, "points": points, "base": _number(meta.get("previousClose") or meta.get("chartPreviousClose")),
                           "open": regular.get("start"), "close": regular.get("end")})
        elif len(points) >= 2:
            charts.append({"label": label, "points": points, "base": points[0][1]})
    if not quote:
        return {"s": symbol, "missing": True}
    news = []
    try:
        found = _get("https://query1.finance.yahoo.com/v1/finance/search",
                     {"q": spelled, "newsCount": 6, "quotesCount": 1, "enableFuzzyQuery": "false"})
        for item in found.get("news") or []:
            title = " ".join(str(item.get("title") or "").split())
            if title:
                news.append({"title": title[:160], "by": str(item.get("publisher") or "")[:40],
                             "at": _number(item.get("providerPublishTime"))})
        first = (found.get("quotes") or [{}])[0]
        if first.get("symbol") == spelled:
            quote["sector"] = str(first.get("sectorDisp") or first.get("sector") or "")[:40]
            quote["industry"] = str(first.get("industryDisp") or first.get("industry") or "")[:50]
    except Exception:
        pass
    quote.update(name=str(meta.get("longName") or meta.get("shortName") or symbol)[:60],
                 exchange=str(meta.get("fullExchangeName") or meta.get("exchangeName") or "")[:30],
                 currency=str(meta.get("currency") or "USD")[:6], volume=_number(meta.get("regularMarketVolume")),
                 year_high=_number(meta.get("fiftyTwoWeekHigh")), year_low=_number(meta.get("fiftyTwoWeekLow")))
    return {**quote, "charts": charts, "news": news[:5], "at": now}


def ticker(symbol, now=None):
    """What is held about one symbol; starts fetching it when it isn't held yet. Only the last few are kept."""
    with _tickers_lock:
        kept = TICKERS.get(symbol)
        if kept is None:
            kept = TICKERS[symbol] = Kept(lambda: _ticker(symbol), 60, retry=30, keep=1800)
            for old in list(TICKERS)[:-6]:
                del TICKERS[old]
    return kept.get(now)


# ---------- earnings on the lists ----------

def shape_earnings(rows, date, wanted):
    """Nasdaq's calendar rows for one day, cut down to the symbols on the lists."""
    when = {"time-pre-market": "before the open", "time-after-hours": "after the close"}
    return [{"s": row["symbol"], "date": date, "when": when.get(row.get("time"), ""),
             "name": str(row.get("name") or "")[:50]} for row in rows or [] if row.get("symbol") in wanted]


def _earnings():
    wanted = {s for symbols in lists().values() for s in symbols}
    found, day = [], datetime.date.today()
    for ahead in range(15):
        date = day + datetime.timedelta(days=ahead)
        if date.weekday() >= 5:
            continue
        if found or ahead:
            time.sleep(.4)
        data = _get("https://api.nasdaq.com/api/calendar/earnings", {"date": date.isoformat()}, timeout=15)
        found += shape_earnings(((data.get("data") or {}).get("rows")) or [], date.isoformat(), wanted)
    return {"at": time.time(), "items": found}


# ---------- the trading lab ----------

def _condition(key):
    return key.split("_", 1)[1].replace("_", " ").replace("b1", "its baseline") if "_" in key else key


def _find(value, key, depth=4):
    """The first value under `key` anywhere in a nested answer."""
    if not isinstance(value, dict) or depth < 0:
        return None
    if key in value:
        return value[key]
    return next((found for found in (_find(inner, key, depth - 1) for inner in value.values()) if found is not None), None)


def _intraday(result, row):
    """NB1's result as a row of the scoreboard (added 2026-12-08, when it became the first to pass). Its test was
    whether the rule has an edge after costs in two periods, so it passes when both held. The bars are the later
    period in dollars, kept to what the account can buy without borrowing, beside holding QQQ over the same years:
    passing its test is not the same as beating that, and the row shows both."""
    windows = result.get("windows") or {}
    later = windows.get("published_years") or {}
    account = later.get("account") or {}
    final = _number((account.get("no_borrowing") or {}).get("final"))
    if not windows or final is None:
        return None
    years = " to ".join(str(day)[:4] for day in later.get("range") or [])
    passed = all(window.get("holds") for window in windows.values())
    return {"id": "NB1", "name": LAB_NAMES["NB1"], "verdict": "pass" if passed else "fail",
            "what": "QQQ day trades on a breakout past the day's usual range, out by the close" + (f" · bars are {years}" if years else ""),
            "verdict_words": "Passed: an edge after costs" if passed else "No edge after costs",
            "final": final, "baseline": _number((account.get("qqq_held") or {}).get("final")),
            "mine_label": "Without borrowing", "baseline_label": "Just holding QQQ", "conditions": [], "outside": True,
            "date": str(row.get("time") or "")[:10]}


def read_lab(folder):
    """The lab's results from its own files. None when the folder isn't there."""
    registry = folder / "experiments" / "discovery_registry.jsonl"
    if not registry.is_file():
        return None
    rows = []
    for line in registry.read_text(encoding="utf-8").splitlines():
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    described, strategies, early, intraday = {}, [], {}, None
    for row in rows:
        ident, payload = str(row.get("hypothesis_id") or ""), row.get("payload") or {}
        if row.get("kind") == "search":
            variant = _find(payload, "variant") or {}
            if isinstance(variant, dict) and variant.get("description"):
                described[ident] = str(variant["description"])
        if row.get("kind") != "result":
            continue
        result = payload.get("result") or {}
        if result.get("family") == LAB_FAMILY:
            conditions = result.get("conditions") or {}
            strategies.append({"id": ident, "name": LAB_NAMES.get(ident, ident), "what": "", "verdict": str(result.get("verdict") or ""),
                               "final": _number(result.get("final_equity_1x")), "p": _number(result.get("p_value")),
                               "conditions": [{"label": _condition(k), "ok": bool(v)} for k, v in sorted(conditions.items())],
                               "date": str(row.get("time") or "")[:10]})
        elif re.fullmatch(r"[HWB]\d", ident):
            early[ident] = str(result.get("verdict") or "")
        elif ident == "NB1":
            intraday = _intraday(result, row) or intraday
    for strategy in strategies:
        strategy["what"] = described.get(strategy["id"], "")[:200]
        reports = sorted((folder / "reports" / LAB_FAMILY).glob(f"*/{strategy['id']}.json"), key=lambda p: p.stat().st_mtime)
        if not reports:
            continue
        try:
            compare = json.loads(reports[-1].read_text(encoding="utf-8")).get("comparisons") or {}
        except (OSError, ValueError):
            continue

        def final(key):
            return _number((compare.get(key) or {}).get("final"))
        strategy.update(baseline=final("B1_1x"), spy=final("B3_spy_100"), cash=final("all_cash"),
                        growth=_number((compare.get("strategy_1x") or {}).get("cagr")),
                        fall=_number((compare.get("strategy_1x") or {}).get("max_drawdown")),
                        spy_fall=_number((compare.get("B3_spy_100") or {}).get("max_drawdown")))
    crypto = None
    try:
        text = (folder / "reports" / "ct1" / "ct1_real_run.txt").read_text(encoding="utf-8")
        mine, held = re.search(r"^CT1@1x\s+([\d,.]+)", text, re.M), re.search(r"^B1@1x\s+([\d,.]+)", text, re.M)
        if mine and held:
            crypto = {"id": "CT1", "name": LAB_NAMES["CT1"], "what": "BTC and ETH, a weekly trend rule", "verdict": "fail",
                      "final": float(mine[1].replace(",", "")), "baseline": float(held[1].replace(",", "")),
                      "conditions": [], "outside": True}
    except OSError:
        pass
    used = len(strategies)                    # the six lifetime trials are the multi-day family's alone
    everything = ([intraday] if intraday else []) + strategies + ([crypto] if crypto else [])
    return {"start": LAB_START, "trials": {"used": used, "cap": LAB_TRIAL_CAP}, "strategies": everything,
            "early": {"tested": len(early), "passed": sum(v == "pass" for v in early.values())},
            "passed": sum(s["verdict"] == "pass" for s in everything), "paper": lab_paper.summary(folder),
            "updated": registry.stat().st_mtime}


def _lab():
    return read_lab(LAB)


# ---------- Jarvis's agents ----------

def _agents():
    from instance_config import HUD_PORT
    return _get(f"http://127.0.0.1:{HUD_PORT}/agents", timeout=4, headers={})


# ---------- aircraft overhead ----------

def shape_planes(rows, most=40):
    out = []
    for row in rows or []:
        lat, lon, alt = _number(row.get("lat")), _number(row.get("lon")), _number(row.get("alt_geom") or row.get("alt_baro"))
        if lat is None or lon is None or alt is None or alt < 300:      # on the ground, or no position
            continue
        out.append({"id": str(row.get("hex") or "")[:8], "flight": str(row.get("flight") or row.get("r") or "").strip()[:9],
                    "type": str(row.get("t") or "")[:5], "lat": round(lat, 4), "lon": round(lon, 4), "feet": round(alt),
                    "knots": round(_number(row.get("gs")) or 0), "track": round(_number(row.get("track")) or 0),
                    "climb": round(_number(row.get("baro_rate") or row.get("geom_rate")) or 0)})
    return sorted(out, key=lambda p: -p["feet"])[:most]


def _planes():
    place = night_dash.PLACE.get() or night_dash._place()
    data = _get(f"https://api.adsb.lol/v2/lat/{place['lat']}/lon/{place['lon']}/dist/{round(PLANE_MILES / 1.15)}",
                headers={"User-Agent": "wall-display/1.0"})
    return {"at": time.time(), "items": shape_planes(data.get("ac"))}


# ---------- the launch's webcast ----------

def _webcast():
    """Where the next launch can be watched, when it has a YouTube webcast: {"id", "url"}."""
    launch = night_dash.LAUNCH.value or {}
    if not re.fullmatch(r"[0-9a-f-]{36}", str(launch.get("id") or "")):
        return None
    data = _get(f"https://ll.thespacedevs.com/2.3.0/launches/{launch['id']}/", timeout=15, headers=night_dash.AGENT)
    urls = [str(video.get("url") or "") for video in data.get("vid_urls") or [] if isinstance(video, dict)]
    return {"id": launch["id"], "url": next((url for url in urls if "youtu" in url), "")}


# ---------- the bedroom ----------

def _home():
    out = {}
    for key, entity in HOME.items():
        try:
            found = night_dash._home_state(entity)
        except Exception:
            out[key] = None
            continue
        attributes = found.get("attributes") or {}
        out[key] = {"on": {"on": True, "off": False}.get(str(found.get("state"))),
                    "level": round(attributes["brightness"] / 2.55) if isinstance(attributes.get("brightness"), (int, float)) else None,
                    "rgb": attributes.get("rgb_color") if isinstance(attributes.get("rgb_color"), (list, tuple)) else None}
    return out


# ---------- what Spotify is playing ----------

_palettes = {}


def palette(picture, most=3):
    """The few colours a cover is made of, strongest first, as [r, g, b]: what the music screen paints with and
    what the desk lights are set to. `picture` is the image's bytes."""
    import io
    from PIL import Image
    small = Image.open(io.BytesIO(picture)).convert("RGB").resize((48, 48))
    counted = small.quantize(8, method=Image.Quantize.MEDIANCUT)
    swatch = counted.getpalette()[:24]
    scored = []
    for count, index in counted.getcolors():
        r, g, b = swatch[index * 3:index * 3 + 3]
        high, low = max(r, g, b), min(r, g, b)
        vivid = (high - low) / high if high else 0
        scored.append((count ** .5 * (.05 + vivid * vivid) * (.3 + high / 255), (r, g, b)))

    def rich(colour):      # a cover's colours are greyer in a small copy than they look: give them back some strength
        import colorsys
        h, l, sat = colorsys.rgb_to_hls(*(v / 255 for v in colour))
        return [round(v * 255) for v in colorsys.hls_to_rgb(h, min(.62, max(.34, l)), min(1.0, sat * 1.5 + .12))]
    return [rich(colour) for _, colour in sorted(scored, reverse=True)[:most]]


def shape_music(data, now):
    """Spotify's player answer cut down to what the music screen shows. Nothing playing: {"playing": False}."""
    item = data.get("item") or {}
    if not item.get("name"):
        return {"at": now, "playing": False}
    album = item.get("album") or item.get("show") or {}
    images = album.get("images") or item.get("images") or []
    return {"at": now, "playing": bool(data.get("is_playing")), "id": str(item.get("id") or item["name"]),
            "title": str(item["name"])[:120], "album": str(album.get("name") or "")[:120],
            "artist": ", ".join(str(a.get("name") or "") for a in item.get("artists") or [])[:120] or str(album.get("publisher") or "")[:120],
            "art": str(images[0].get("url") or "") if images else "",
            "thumb": str(images[-1].get("url") or "") if images else "",
            "ms": int(data.get("progress_ms") or 0), "length": int(item.get("duration_ms") or 0)}


def _music():
    import spotify_mcp
    found = shape_music(spotify_mcp.api("GET", "/me/player", params={"additional_types": "episode"}), time.time())
    thumb = found.pop("thumb", "")
    if thumb.startswith("https://") and ".scdn.co/" in thumb:
        if thumb not in _palettes:
            try:
                picture = requests.get(thumb, timeout=10)
                picture.raise_for_status()
                _palettes.clear()
                _palettes[thumb] = palette(picture.content)
            except Exception:
                pass
        found["colours"] = _palettes.get(thumb) or []
    return found


_matched = {"id": None}


def match_lights(music):
    """While the wall is held on the music screen, the strips behind the monitors take the cover's main colour,
    once a song. Screen sync, when it is on, keeps the strips for itself: this changes nothing then."""
    if not music or not music.get("playing") or not music.get("colours") or _matched["id"] == music["id"]:
        return
    _matched["id"] = music["id"]
    colour = max(music["colours"], key=lambda c: max(c) - min(c))

    def run():
        try:
            night_dash._home_state("light.desk_lights")      # also loads Home Assistant's address for this process
            import home_assistant
            home_assistant._api("POST", "/api/services/light/turn_on",
                                {"entity_id": "light.desk_lights", "rgb_color": colour, "transition": 2})
        except Exception:
            pass
    threading.Thread(target=run, daemon=True, name="wall-lights").start()


class Levels:
    """The sound this PC is playing right now, as bars for the music screen's visualiser. It listens to the
    default output (whatever plays on it, from any app) only while the page keeps asking, and stops by itself."""
    BARS, IDLE = 40, 8

    def __init__(self):
        self.bars, self.at, self.asked, self.thread, self.lock = [0.0] * self.BARS, 0.0, 0.0, None, threading.Lock()

    def get(self):
        with self.lock:
            self.asked = time.time()
            if not (self.thread and self.thread.is_alive()):
                self.thread = threading.Thread(target=self._listen, daemon=True, name="wall-levels")
                self.thread.start()
            live = time.time() - self.at < 1
            return {"bars": [round(v, 3) for v in self.bars] if live else [], "live": live}

    def _listen(self):
        try:
            import numpy as np
            import pyaudiowpatch as audio
            host = audio.PyAudio()
        except Exception:
            return
        stream = None
        try:
            device = host.get_default_wasapi_loopback()
            rate, channels, size = int(device["defaultSampleRate"]), int(device["maxInputChannels"]), 2048
            stream = host.open(format=audio.paFloat32, channels=channels, rate=rate, input=True,
                               input_device_index=device["index"], frames_per_buffer=size)
            window = np.hanning(size)
            edges = np.geomspace(40, 14000, self.BARS + 1) * size / rate
            peak = 1e-4
            while time.time() - self.asked < self.IDLE:
                block = np.frombuffer(stream.read(size, exception_on_overflow=False), dtype=np.float32)
                mono = block.reshape(-1, channels).mean(axis=1)
                found = np.abs(np.fft.rfft(mono * window))
                bars = [float(found[int(a):max(int(a) + 1, int(b))].mean()) * (1 + i / 8) for i, (a, b) in enumerate(zip(edges, edges[1:]))]
                peak = max(peak * .995, max(bars), 1e-4)     # the loudest lately is full height, so a quiet song still moves
                self.bars, self.at = [min(1.0, (v / peak) ** .6) for v in bars], time.time()
        except Exception:
            pass
        finally:
            try:
                if stream:
                    stream.close()
                host.terminate()
            except Exception:
                pass


LEVELS = Levels()


# ---------- windows onto somewhere else ----------

EARTH_FROM = ("https://www.youtube.com/@Sen/streams", "https://www.youtube.com/@NASA/streams")   # NASA's own goes to a "signal lost" card for minutes every orbit


def pick_earth(entries):
    """The live stream to show for 'the Earth from the space station', from a channel's list of streams."""
    live = [e for e in entries or [] if e.get("live_status") == "is_live" and e.get("id")]
    for words in ("high-definition views", "earth", "space station"):
        for entry in live:
            if words in str(entry.get("title") or "").lower():
                return {"id": entry["id"], "title": str(entry["title"])[:120]}
    return None


def _earth():
    import yt_dlp
    for url in EARTH_FROM:
        try:
            with yt_dlp.YoutubeDL({"extract_flat": True, "playlistend": 12, "quiet": True, "no_warnings": True}) as tube:
                found = pick_earth((tube.extract_info(url, download=False) or {}).get("entries"))
        except Exception:
            continue
        if found:
            return {**found, "at": time.time()}
    return None


def timelapse_file():
    """The newest timelapse of the room (room_timelapse.py saves them in Videos), or None."""
    found = sorted((Path.home() / "Videos").glob("Room timelapse *.mp4"), key=lambda p: p.stat().st_mtime)
    return found[-1] if found else None


def idle_seconds():
    """Seconds since the keyboard or mouse was last touched."""
    try:
        import win32api
        return (win32api.GetTickCount() - win32api.GetLastInputInfo()) / 1000.0
    except Exception:
        return 0.0


MUSIC = Kept(_music, 5, retry=30, keep=90)
MUSIC_IDLE = 30                    # seconds between looks at Spotify while the music screen isn't up
EARTH = Kept(_earth, 3 * 3600, retry=600, keep=12 * 3600)
MARKET = Kept(_market, 60, retry=45, keep=24 * 3600)
EARNINGS = Kept(_earnings, 12 * 3600, retry=1800, keep=72 * 3600)
LAB_STATE = Kept(_lab, 300, retry=300, keep=24 * 3600)
AGENTS = Kept(_agents, 6, retry=10, keep=60)
PLANES = Kept(_planes, 20, retry=60, keep=120)
HOME_STATE = Kept(_home, 6, retry=10, keep=90)
WEBCAST = Kept(_webcast, 600, retry=600, keep=3600)
WEBCAST_WINDOW = (-1800, 3600)     # seconds from liftoff: asked for from an hour before to half an hour after
TICKERS, _tickers_lock = {}, threading.Lock()
MARKET_SCREENS = ("market", "ticker", "brief")
LIVE = live_prices.Stream()


def with_live(market, stream=None):
    """The watchlists, strip and futures with the last trade of each laid over them (live_prices.overlay)."""
    stream = stream or LIVE
    if not market:
        return market
    fetched = market.get("at")

    def fix(quote, spelled):
        return live_prices.overlay(quote, stream.tick(spelled), fetched)
    return {**market, "strip": [fix(q, q["s"]) for q in market["strip"]],
            "futures": [fix(q, q["s"]) for q in market["futures"]],
            "lists": [{**one, "items": [fix(q, yahoo(q["s"])) for q in one["items"]]} for one in market["lists"]]}


def ticker_with_live(held, stream=None):
    """One symbol's page with its last trade laid over the numbers and today's chart."""
    stream = stream or LIVE
    if not held or held.get("missing"):
        return held
    tick = stream.tick(yahoo(held["s"]))
    out = live_prices.overlay(held, tick, held.get("at"))
    if out is not held:
        out["charts"] = [{**c, "points": live_prices.overlay_chart(c["points"], tick)} if c["label"] == "Today" else c
                         for c in held["charts"]]
    return out


def follow(market, symbol=""):
    """Ask the live feed for every symbol a money screen shows."""
    if not market:
        return
    wanted = [q["s"] for q in market["strip"] + market["futures"]]
    wanted += [yahoo(q["s"]) for one in market["lists"] for q in one["items"]]
    if symbol:
        wanted.append(yahoo(symbol))
    LIVE.want(dict.fromkeys(wanted))


def live(screen, symbol="", now=None):
    """What the page asks for every second while a money screen is up: the prices with the latest trades in them,
    and whether trades are coming in. Answers at once from what is held."""
    now = now or time.time()
    if screen not in MARKET_SCREENS:
        return {"market": None, "ticker": None, "live": LIVE.status(now)}
    try:
        symbol = wall.symbol_for(symbol) if symbol else ""
    except ValueError:
        symbol = ""
    market = MARKET.get(now)
    follow(market, symbol)
    held = ticker(symbol, now) if screen == "ticker" and symbol else None
    return {"market": with_live(market), "ticker": ticker_with_live(held), "live": LIVE.status(now)}


def snapshot(screen="", now=None, symbol=""):
    """Everything the wall reads, in one answer. `screen` is the one the page is showing, so only what it needs
    is kept fresh: prices while a market screen is up, aircraft while the sky is, the room while the room is."""
    now = now or time.time()
    want = wall.state(now)
    night = night_dash.snapshot(now)
    out = {key: night[key] for key in ("now", "utc_offset", "place", "weather", "launch", "iss", "room", "wake")}
    launch = out["launch"]
    if launch and WEBCAST_WINDOW[0] < launch["net"] - now < WEBCAST_WINDOW[1]:
        cast = WEBCAST.get(now)
        if cast and cast["id"] == launch.get("id"):
            out["launch"] = {**launch, "webcast": cast["url"]}
    out["want"] = {key: want[key] for key in ("screen", "hold", "until", "symbol", "answer", "dark", "at", "morning")}
    playing = want["film"]
    out["want"]["film"] = playing and {key: playing.get(key) for key in ("kind", "id", "title", "at", "paused", "again")}
    doc = want["doc"]
    out["want"]["doc"] = doc and {"title": doc["title"], "page": doc["page"], "pages": len(doc["pages"]), "at": doc["at"],
                                  **doc["pages"][min(doc["page"], len(doc["pages"]) - 1)]}
    lights = (out["room"] or {}).get("lights")
    out["room"] = {**(out["room"] or {}), "asleep": wall.looks_asleep(
        datetime.datetime.fromtimestamp(now), lights, min(idle_seconds(), now - (want["at"] or 0)),
        bool(playing or want["hold"]))}      # a film, or a screen asked to stay (a fire to fall asleep to), stays lit
    if screen == "music" or now - MUSIC.at >= MUSIC_IDLE:
        MUSIC.get(now)
    out["music"] = MUSIC.value if MUSIC.value and now - MUSIC.at <= MUSIC.keep else None
    if screen == "music" and want["hold"] and want["screen"] == "music":
        match_lights(out["music"])
    out["earth"] = EARTH.get(now) if screen == "earth" else EARTH.value
    clip = timelapse_file()
    out["timelapse"] = clip and {"name": clip.stem, "at": clip.stat().st_mtime}
    # Prices are worth a look on every screen's first poll (the page decides its turns from them), then only
    # while a screen that shows them is up.
    out["market"] = MARKET.get(now) if screen in MARKET_SCREENS or MARKET.value is None else MARKET.value
    out["market"] = with_live(out["market"])
    out["live"] = LIVE.status(now)
    out["earnings"] = EARNINGS.get(now)
    out["lab"] = LAB_STATE.get(now)
    out["agents"] = AGENTS.get(now)
    if symbol:      # the page was opened on one symbol by hand (?symbol=NVDA), for a look
        try:
            out["want"]["symbol"] = wall.symbol_for(symbol)
        except ValueError:
            pass
    out["ticker"] = ticker_with_live(ticker(out["want"]["symbol"], now)) if screen == "ticker" and out["want"]["symbol"] else None
    if screen in MARKET_SCREENS:      # the live feed follows what is on the wall, and closes when nothing is
        follow(out["market"], out["want"]["symbol"] if screen == "ticker" else "")
    out["planes"] = PLANES.get(now) if screen == "sky" else None
    out["home"] = HOME_STATE.get(now) if screen == "room" else None
    return out
