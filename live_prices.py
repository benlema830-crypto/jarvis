"""Live prices for the wall's money screens: every trade as Yahoo Finance's own pages get it.

Asked for 2026-12-08: the stock screens on the projector only moved once a minute (wall_dash.py fetches Yahoo's
quotes every 60 seconds while the market is open), and the owner wanted prices that move the way Robinhood's do,
without putting Robinhood itself on the wall. Yahoo's pages are pushed every trade over one websocket
(streamer.finance.yahoo.com); this keeps one such connection open while a money screen is up and remembers the
last trade of every symbol. Tried from this PC that night: Bitcoin, Ether and NVDA's overnight trades came through
several times a second, and so did TSLA's and AAPL's. Futures did not: in 40 seconds that night the S&P,
Nasdaq, Dow, oil and gold futures sent nothing, and the dollar index's trades were ten minutes old (Yahoo delays
those), so they stay on the once-a-minute numbers. Whether the indexes (^GSPC and the rest) stream in the day is
not yet seen. Same night the owner asked for live prices around the clock: a stock's price is now its latest
trade in every session, the exchanges' new night session included (wall_dash.night).

The feed is not a published service, so nothing depends on it: when it is down, or changes its messages, the
screens go on with the once-a-minute numbers. The connection is opened only while a screen asks (want()) and
closed after IDLE seconds without asking. What leaves the PC: the ticker symbols, to Yahoo. Nothing signs in.

Each message is a base64 protobuf ("PricingData"). Only the fields used here are read, by field number, so no
schema or protobuf library is needed:
    1 id (symbol)   2 price (float)   3 time (zigzag ms)   7 market hours (0 pre, 1 regular, 2 post,
    3 extended, 4 overnight: 4 was seen on NVDA's overnight trades)   10 day high   11 day low
"""
import asyncio
import base64
import contextlib
import json
import struct
import threading
import time

URL = "wss://streamer.finance.yahoo.com/?version=2"
HEADERS = {"Origin": "https://finance.yahoo.com",
           "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                         "Chrome/131.0 Safari/537.36"}
IDLE = 300            # seconds without a screen asking before the connection is closed
FRESH = 90            # a trade older than this before the quote it would change was fetched is left out
LATE_FRESH = 6 * 3600     # the same for a trade outside the regular session (never reaches back over a weekend)
PRE, REGULAR, POST, EXTENDED, OVERNIGHT = 0, 1, 2, 3, 4
HOURS_WORDS = {PRE: "pre-market", POST: "after hours", EXTENDED: "after hours", OVERNIGHT: "overnight"}


# ---------- one message ----------

def _varint(data, at):
    out = shift = 0
    while True:
        byte = data[at]
        at += 1
        out |= (byte & 0x7F) << shift
        shift += 7
        if not byte & 0x80:
            return out, at


def decode(message):
    """One message from the feed -> {"s", "price", "at" (seconds), "hours", "high", "low"}, or None when it is
    not a price. `message` is the JSON text the feed sends, or its base64 part alone."""
    try:
        if message.lstrip().startswith("{"):
            wrapped = json.loads(message)
            if wrapped.get("type") not in (None, "pricing"):
                return None
            message = wrapped.get("message") or ""
        data, at, fields = base64.b64decode(message), 0, {}
        while at < len(data):
            key, at = _varint(data, at)
            number, kind = key >> 3, key & 7
            if kind == 0:
                fields[number], at = _varint(data, at)
            elif kind == 1:
                fields[number], at = struct.unpack("<d", data[at:at + 8])[0], at + 8
            elif kind == 2:
                size, at = _varint(data, at)
                fields[number], at = data[at:at + size], at + size
            elif kind == 5:
                fields[number], at = struct.unpack("<f", data[at:at + 4])[0], at + 4
            else:
                return None
    except (ValueError, IndexError, struct.error, TypeError, AttributeError):
        return None
    symbol, price = fields.get(1), fields.get(2)
    if not isinstance(symbol, bytes) or not isinstance(price, float) or not price > 0:
        return None
    stamp = fields.get(3, 0)
    stamp = (stamp >> 1) ^ -(stamp & 1)       # zigzag
    high, low = fields.get(10), fields.get(11)
    return {"s": symbol.decode("ascii", "replace"), "price": _neat(price), "at": stamp / 1000,
            "hours": fields.get(7, PRE), "high": _neat(high) if isinstance(high, float) and high > 0 else None,
            "low": _neat(low) if isinstance(low, float) and low > 0 else None}


def _neat(value):
    """The feed sends 32-bit floats: 128.64999389648438 is 128.65. Seven significant figures is all they hold."""
    return float(f"{value:.7g}")


# ---------- laying a trade over a quote ----------

def overlay(quote, tick, fetched):
    """The quote (wall_dash.shape_quote's shape) with the last trade laid over it, or the quote unchanged when the
    trade does not belong: from another session than the one the quote is in, or older than the quote itself
    (a trade outside the regular session may be up to LATE_FRESH older: a quiet stock trades rarely at night,
    and the minute's quote has its last trade too). `fetched` is when the quote was fetched, in seconds.
    The price is always the trade; the move follows shape_quote's rules."""
    if not quote or not tick:
        return quote
    price, where = tick["price"], quote.get("phase")
    regular = tick["hours"] == REGULAR
    if tick["at"] < (fetched or 0) - (FRESH if regular else LATE_FRESH):
        return quote
    out = dict(quote)
    if where in ("open", "always") and regular:
        prev = quote.get("prev")
        if not prev:
            return quote
        day = round((price / prev - 1) * 100, 2)
        out.update(price=price, close=price, day=day, live=tick["at"])
        if quote.get("basis") == "day":
            out["pct"] = day
        out["high"] = max(v for v in (quote.get("high"), tick["high"], price) if v)
        out["low"] = min(v for v in (quote.get("low"), tick["low"], price) if v)
    elif where in ("pre", "night", "post", "closed") and not regular:
        close, prev = quote.get("close"), quote.get("prev")
        if not close or not prev:
            return quote
        label = {"pre": "pre-market", "night": "overnight"}.get(where) or HOURS_WORDS.get(tick["hours"], "after hours")
        ext = {"price": price, "pct": round((price / close - 1) * 100, 2), "label": label}
        out.update(ext=ext, live=tick["at"], price=price)
        out["pct"] = ext["pct"] if quote.get("basis") == "pre" else round((price / prev - 1) * 100, 2)
    else:
        return quote
    if quote.get("spark"):
        out["spark"] = [*quote["spark"][:-1], price]
    return out


def overlay_chart(points, tick, step=300):
    """A day's chart ([[seconds, price], ...], 5-minute bars) with the last trade as its newest point: the last bar
    moves while the trade is inside it, a new point starts after it."""
    if not points or not tick or tick["at"] <= points[-1][0]:
        return points
    if tick["at"] - points[-1][0] < step:
        return [*points[:-1], [points[-1][0], tick["price"]]]
    return [*points, [int(tick["at"]), tick["price"]]]


# ---------- the connection ----------

@contextlib.asynccontextmanager
async def _yahoo():
    import aiohttp
    async with aiohttp.ClientSession(trust_env=False) as session:
        async with session.ws_connect(URL, headers=HEADERS, heartbeat=30, timeout=15) as socket:
            yield socket


class Stream:
    """One connection to the feed, kept open while something asks for symbols. want() never waits; tick() hands
    back the last trade held. `connect` opens the feed (an async context manager giving something with
    send_str() and receive(timeout)): Yahoo's by default, a stand-in in the tests."""

    def __init__(self, connect=_yahoo, idle=IDLE):
        self.connect, self.idle = connect, idle
        self.lock = threading.Lock()
        self.ticks, self.wanted, self.asked = {}, set(), 0.0
        self.connected, self.heard, self.failures = False, 0.0, 0
        self.thread, self.stopping = None, threading.Event()

    def want(self, symbols, now=None):
        """These symbols are on a screen now: keep (or open) the connection and follow them."""
        with self.lock:
            self.wanted, self.asked = set(symbols), now or time.time()
            if self.thread and self.thread.is_alive():
                return
            self.stopping.clear()
            self.thread = threading.Thread(target=lambda: asyncio.run(self._run()), daemon=True, name="live-prices")
            self.thread.start()

    def tick(self, symbol):
        with self.lock:
            return self.ticks.get(symbol)

    def status(self, now=None):
        """{"on": trades are coming in, "at": the last one heard}: "on" only with a trade in the last two minutes."""
        now = now or time.time()
        with self.lock:
            return {"on": self.connected and now - self.heard < 120, "at": self.heard or None}

    def stop(self, wait=5):
        self.stopping.set()
        thread = self.thread
        if thread:
            thread.join(wait)

    def _idle(self):
        with self.lock:
            return self.stopping.is_set() or time.time() - self.asked > self.idle

    def take(self, message):
        tick = decode(message)
        if tick:
            with self.lock:
                self.ticks[tick["s"]] = tick
                self.heard = time.time()
        return tick

    async def _run(self):
        pause = 5
        while not self._idle():
            try:
                async with self.connect() as socket:
                    with self.lock:
                        self.connected, self.failures = True, 0
                    pause, following = 5, set()
                    while not self._idle():
                        with self.lock:
                            wanted = set(self.wanted)
                        if wanted != following:
                            if following - wanted:
                                await socket.send_str(json.dumps({"unsubscribe": sorted(following - wanted)}))
                            if wanted - following:
                                await socket.send_str(json.dumps({"subscribe": sorted(wanted - following)}))
                            following = wanted
                        try:
                            message = await socket.receive(timeout=1)
                        except asyncio.TimeoutError:
                            continue
                        if isinstance(message.data, str):
                            self.take(message.data)
                        elif message.data is None or getattr(message.type, "name", "") in ("CLOSE", "CLOSED", "CLOSING", "ERROR"):
                            break
            except Exception:
                with self.lock:
                    self.failures += 1
            finally:
                with self.lock:
                    self.connected = False
            for _ in range(pause * 4):       # wait before trying again, still ending at once when asked to stop
                if self._idle():
                    return
                await asyncio.sleep(0.25)
            pause = min(pause * 2, 60)
