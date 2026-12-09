import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import live_prices
import wall
import wall_dash


class Kept(unittest.TestCase):
    """Every test here keeps the wall's saved state in a folder of its own, never in data/."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.capture = []      # screen sync is never really stopped or started from here
        self.doing, self.asked = "playing", []
        for name, value in (("PATH", self.folder / "wall.json"), ("FILES", self.folder / "wall"),
                            ("_capture", lambda on: self.capture.append(on) or True),
                            ("_page_media", lambda ask="": self.media(ask)),       # nor is a real film asked anything
                            ("_on_the_projector", lambda: "")):                    # nor the real projector switched
            patch = mock.patch.object(wall, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def media(self, ask):
        """Stands in for the film in a service's page: does what it is asked, unless it has nothing loaded."""
        if ask:
            self.asked.append(ask)
            if self.doing:
                self.doing = "playing" if ask == "play" else "paused"
        return self.doing


class WhatTheWallShows(Kept):
    def test_left_alone_it_takes_turns(self):
        self.assertFalse(wall.state()["hold"])
        self.assertFalse(wall.state()["dark"])

    def test_a_hold_lasts_its_minutes_and_no_longer(self):
        wall.show("sky", minutes=5, now=1000)
        self.assertEqual((wall.state(1000 + 299)["screen"], wall.state(1000 + 299)["hold"]), ("sky", True))
        self.assertFalse(wall.state(1000 + 301)["hold"])

    def test_a_hold_without_minutes_stays(self):
        wall.show("market", now=1000)
        self.assertTrue(wall.state(1000 + 9 * 3600)["hold"])

    def test_a_ticker_holds_ten_minutes_and_keeps_its_symbol(self):
        data = wall.show("ticker", "nvda", now=1000)
        self.assertEqual((data["symbol"], data["until"]), ("NVDA", 1000 + wall.TICKER_MINUTES * 60))
        self.assertEqual(wall.show("ticker", now=2000)["symbol"], "NVDA")     # "show the ticker again"

    def test_rotate_ends_a_hold(self):
        wall.show("lab", now=1000)
        wall.rotate(now=1001)
        self.assertFalse(wall.state(1002)["hold"])

    def test_the_lock_button_holds_any_screen_for_good(self):
        wall.show("ticker", "nvda", now=1000)                      # a look at one stock runs out by itself...
        data = wall.lock("ticker", now=1001)                        # ...locked, it never does
        self.assertEqual((data["screen"], data["hold"], data["until"], data["symbol"]), ("ticker", True, None, "NVDA"))
        self.assertTrue(wall.state(1001 + 9 * 3600)["hold"])
        self.assertEqual(wall.lock("fire", now=1002)["screen"], "fire")
        self.assertFalse(wall.rotate(now=1003)["hold"])             # the button again: turns again
        with self.assertRaises(ValueError):
            wall.lock("wait")                                       # the page's own placeholder is no screen

    def test_showing_something_switches_it_back_on(self):
        wall.dark(True, now=1000)
        self.assertTrue(wall.state(1001)["dark"])
        self.assertFalse(wall.show("art", now=1002)["dark"])

    def test_unknown_screens_are_refused(self):
        with self.assertRaises(ValueError):
            wall.show("cinema")
        with self.assertRaises(ValueError):
            wall.show("answer")       # nothing has been put up yet

    def test_a_damaged_file_reads_as_a_fresh_wall(self):
        wall.PATH.write_text("{not json", encoding="utf-8")
        self.assertEqual(wall.state()["screen"], "market")
        wall.PATH.write_text(json.dumps({"screen": "gone", "hold": True}), encoding="utf-8")
        self.assertEqual(wall.state()["screen"], "market")


class Words(unittest.TestCase):
    def test_screens_by_the_words_people_use(self):
        for said, screen in (("the stock market", "market"), ("heat map", "market"), ("Sky", "sky"), ("the sky screen", "sky"),
                             ("my agents", "jarvis"), ("room", "room"), ("the trading lab", "lab"), ("sunrise", "sunrise")):
            self.assertEqual(wall.screen_named(said), screen, said)

    def test_a_ticker_symbol_names_no_screen(self):
        for said in ("NVDA", "SPY", "bitcoin", ""):
            self.assertIsNone(wall.screen_named(said), said)

    def test_symbols_are_tidied(self):
        self.assertEqual(wall.symbol_for(" nvda "), "NVDA")
        self.assertEqual(wall.symbol_for("$btc"), "BTC")
        self.assertEqual(wall.symbol_for("BTC-USD"), "BTC")
        self.assertEqual(wall.symbol_for("brk.b"), "BRK-B")
        self.assertEqual(wall.symbol_for("^vix"), "^VIX")

    def test_what_cannot_be_a_symbol_is_refused(self):
        for said in ("the weather tomorrow", "", "../../etc", "NVDA; rm"):
            with self.assertRaises(ValueError, msg=said):
                wall.symbol_for(said)


class Answers(Kept):
    CARDS = [{"kind": "facts", "title": "Specs", "items": ["Light: 1800 lumens", "Picture: 4K"]}]

    def test_an_answer_goes_up_and_holds(self):
        data = wall.answer("The projector", self.CARDS, minutes=5, now=1000)
        self.assertEqual((data["screen"], data["hold"], data["until"]), ("answer", True, 1300))
        self.assertEqual(data["answer"]["title"], "The projector")
        self.assertEqual(len(data["answer"]["cards"]), 1)
        self.assertEqual(wall.state(1001)["answer"]["title"], "The projector")

    def test_minutes_are_kept_sensible(self):
        self.assertEqual(wall.answer("x", self.CARDS, minutes=9999, now=1000)["until"], 1000 + 120 * 60)

    def test_nothing_to_show_is_refused(self):
        with self.assertRaises(ValueError):
            wall.answer("Just a headline")

    def test_a_picture_is_copied_in_and_served_only_by_its_own_name(self):
        source = self.folder / "photo.png"
        source.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 64)
        name = wall.answer("Look", picture=str(source), now=1000)["answer"]["picture"]
        body, kind = wall.picture_file(name)
        self.assertEqual((body, kind), (source.read_bytes(), "image/png"))
        for bad in ("../wall.json", "answer-1.png/../../wall.json", "photo.png", ""):
            with self.assertRaises(ValueError, msg=bad):
                wall.picture_file(bad)

    def test_only_pictures_are_taken(self):
        secret = self.folder / "notes.txt"
        secret.write_text("private", encoding="utf-8")
        with self.assertRaises(ValueError):
            wall.answer("Look", picture=str(secret))


class WhichScreen(unittest.TestCase):
    ONE = [{"Device": r"\\.\DISPLAY1", "Flags": 1, "Monitor": (0, 0, 3840, 2160)}]
    TWO = ONE + [{"Device": r"\\.\DISPLAY2", "Flags": 0, "Monitor": (3840, 0, 6400, 1440)}]
    THREE = TWO + [{"Device": r"\\.\DISPLAY3", "Flags": 0, "Monitor": (6400, 0, 10240, 2160),
                    "Id": r"MONITOR\MST0030\{4d36e96e-e325-11ce-bfc1-08002be10318}\0003"}]

    def test_the_wall_goes_on_the_projector(self):
        self.assertEqual(wall.pick_screen(self.THREE)["Device"], r"\\.\DISPLAY3")
        self.assertEqual(wall.pick_screen(list(reversed(self.THREE)))["Device"], r"\\.\DISPLAY3")
        self.assertTrue(wall.projector_on(self.THREE))

    def test_with_the_projector_off_it_lands_on_no_monitor(self):
        self.assertFalse(wall.projector_on(self.TWO))
        with self.assertRaises(ValueError):
            wall.pick_screen(self.TWO)
        self.assertEqual(wall.pick_screen(self.TWO, "2")["Device"], r"\\.\DISPLAY2")

    def test_following_the_projector_holds_the_displays_only_while_a_film_is_up(self):
        held, looks = [], iter([True, False, False])

        class Done(Exception):
            pass

        def nap(_, naps=[0]):
            naps[0] += 1
            if naps[0] > 3:
                raise Done
        with mock.patch.object(wall, "projector_lit", lambda: True), mock.patch.object(wall, "end_closed_film", lambda: False),                 mock.patch.object(wall, "display_wanted", lambda memory: next(looks)), mock.patch.object(wall, "hold_display", held.append):
            with self.assertRaises(Done):
                wall.follow_projector(sleep=nap, log=lambda line: None)
        self.assertEqual(held, [True, False])

    def test_following_the_projector_acts_only_when_it_changes(self):
        states = iter([False, False, True, True, False, False])   # the first is how it was at startup
        done, switched_on = [], []

        def sleep(_):
            if not hasattr(sleep, "n"):
                sleep.n = 0
            sleep.n += 1
            if sleep.n > 5:
                raise StopIteration

        with mock.patch.object(wall, "projector_lit", lambda: next(states)), \
                mock.patch.object(wall, "open_window", lambda: done.append("open") or "opened"), \
                mock.patch.object(wall, "close_window", lambda: done.append("close") or "closed"),                 mock.patch.object(wall, "display_wanted", lambda memory: False), mock.patch.object(wall, "hold_display", lambda on: None),                 mock.patch.object(wall, "end_closed_film", lambda: False):      # the real film, if one is on, is left alone
            with self.assertRaises(StopIteration):
                wall.follow_projector(lambda: switched_on.append(1), sleep=sleep, log=lambda _: None)
        self.assertEqual(done, ["open", "close"])
        self.assertEqual(switched_on, [1])

    def test_a_screen_can_be_named(self):
        self.assertEqual(wall.pick_screen(self.THREE, "2")["Device"], r"\\.\DISPLAY2")
        self.assertEqual(wall.pick_screen(self.THREE, "monitor 1")["Device"], r"\\.\DISPLAY1")
        self.assertEqual(wall.pick_screen(self.THREE, "primary")["Device"], r"\\.\DISPLAY1")
        with self.assertRaises(ValueError):
            wall.pick_screen(self.TWO, "7")


class TheTool(Kept):
    def setUp(self):
        super().setUp()
        self.opened = []
        for name, value in (("window_open", lambda: bool(self.opened)),
                            ("open_window", lambda target="": self.opened.append(target) or "The wall is open on DISPLAY2.")):
            patch = mock.patch.object(wall, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_show_holds_a_screen_and_opens_the_window(self):
        said = wall.control("show", "the sky", 20)
        self.assertIn("holding on sky", said)
        self.assertIn("open on DISPLAY2", said)
        self.assertEqual(self.opened, [""])
        self.assertIn("Its window is open", wall.control("show", "market"))
        self.assertEqual(len(self.opened), 1)          # already open: not opened twice

    def test_show_with_a_symbol_is_the_ticker(self):
        self.assertIn("holding on ticker (AMD)", wall.control("show", "amd"))

    def test_a_window_that_will_not_open_is_said(self):
        with mock.patch.object(wall, "open_window", side_effect=RuntimeError("no browser")):
            said = wall.control("show", "market")
        self.assertIn("NOT CONFIRMED", said)
        self.assertEqual(wall.state()["screen"], "market")

    def test_off_on_rotate_and_status(self):
        self.assertIn("switched off", wall.control("off"))
        self.assertTrue(wall.state()["dark"])
        wall.control("on")
        self.assertFalse(wall.state()["dark"])
        wall.control("show", "lab")
        self.assertIn("taking turns", wall.control("rotate"))
        self.assertIn("Screens: market", wall.control("status"))
        with self.assertRaises(ValueError):
            wall.control("explode")

    def test_jarvis_has_both_tools(self):
        import tools
        import truth_guard
        self.assertIn(tools.wall, tools.TOOLS)
        self.assertIn(tools.show_on_wall, tools.TOOLS)
        self.assertLessEqual({"wall", "show_on_wall"}, truth_guard.MUST_REPORT_FAILURE)
        said = tools.TOOLS_BY_NAME["show_on_wall"].call({"title": "Why", "cards": Answers.CARDS})
        self.assertIn('"Why", 1 card', said)
        self.assertIn("open on DISPLAY2", said)


NOW = 1_800_000_000
DAY = {"pre": {"start": NOW - 7200, "end": NOW - 1800}, "regular": {"start": NOW - 1800, "end": NOW + 21600},
       "post": {"start": NOW + 21600, "end": NOW + 36000}}


class Quotes(unittest.TestCase):
    META = {"regularMarketPrice": 110.0, "previousClose": 100.0, "currentTradingPeriod": DAY, "shortName": "Example Corp",
            "instrumentType": "EQUITY", "hasPrePostMarketData": True, "regularMarketDayHigh": 112, "regularMarketDayLow": 99}

    def test_where_the_day_is(self):
        for when, word in ((NOW - 3600, "pre"), (NOW, "open"), (NOW + 30000, "post"), (NOW - 9000, "night"), (NOW - 7200 - 8 * 3600, "closed")):
            self.assertEqual(wall_dash.phase(self.META, when), word)
        self.assertEqual(wall_dash.phase({"instrumentType": "CRYPTOCURRENCY"}, NOW), "always")

    def test_the_night_session_is_the_seven_hours_before_pre_market_on_trading_days_only(self):
        # NOW's pre-market starts on a Friday: Thursday night is a night session, Friday night is not (no Saturday).
        self.assertTrue(wall_dash.night(self.META, NOW - 7200 - 7 * 3600))
        self.assertFalse(wall_dash.night(self.META, NOW - 7200 - 7 * 3600 - 60))
        self.assertEqual(wall_dash.phase(self.META, NOW + 40000), "closed")       # Friday after hours are over
        self.assertTrue(wall_dash.night(self.META, NOW + 86400 * 3 - 9000))         # Sunday night, Yahoo still on Friday
        self.assertFalse(wall_dash.night({**self.META, "instrumentType": "INDEX"}, NOW - 9000))
        self.assertFalse(wall_dash.night({"instrumentType": "EQUITY"}, NOW - 9000))

    def test_overnight_the_price_is_the_latest_trade_and_the_move_since_the_close(self):
        quote = wall_dash.shape_quote("EX", {**self.META, "fulldayPrice": 99.0}, [], NOW - 9000)
        self.assertEqual((quote["phase"], quote["price"], quote["pct"], quote["basis"], quote["close"]), ("night", 99.0, -10.0, "pre", 110.0))
        self.assertEqual(quote["ext"]["label"], "overnight")

    def test_in_the_session_the_move_is_the_days(self):
        quote = wall_dash.shape_quote("EX", self.META, [100, None, 105, 110], NOW)
        self.assertEqual((quote["pct"], quote["basis"], quote["price"], quote["ext"]), (10.0, "day", 110.0, None))
        self.assertEqual(quote["spark"], [100, 105, 110])

    def test_before_the_bell_the_move_is_since_yesterdays_close(self):
        early = {**self.META, "regularMarketPrice": 100.0, "previousClose": 98.0, "fulldayPrice": 103.0}
        quote = wall_dash.shape_quote("EX", early, [], NOW - 3600)
        self.assertEqual((quote["pct"], quote["basis"], quote["price"], quote["close"]), (3.0, "pre", 103.0, 100.0))
        self.assertEqual(quote["ext"]["label"], "pre-market")
        self.assertEqual(quote["day"], round((100 / 98 - 1) * 100, 2))        # yesterday's move, kept apart

    def test_before_the_bell_with_no_early_trades_it_is_flat(self):
        quote = wall_dash.shape_quote("EX", {**self.META, "fulldayPrice": 110.0}, [], NOW - 3600)
        self.assertEqual((quote["pct"], quote["basis"]), (0.0, "pre"))

    def test_after_hours_the_price_is_the_latest_trade_and_the_close_is_kept_apart(self):
        quote = wall_dash.shape_quote("EX", {**self.META, "fulldayPrice": 99.0}, [], NOW + 30000)
        self.assertEqual((quote["price"], quote["pct"], quote["day"], quote["close"]), (99.0, -1.0, 10.0, 110.0))
        self.assertEqual((quote["ext"]["pct"], quote["ext"]["label"]), (-10.0, "after hours"))

    def test_no_price_is_no_quote(self):
        self.assertIsNone(wall_dash.shape_quote("EX", {"previousClose": 5}, [], NOW))

    def test_yahoo_spellings(self):
        self.assertEqual([wall_dash.yahoo(s) for s in ("NVDA", "BTC", "VIX", "PEPE")], ["NVDA", "BTC-USD", "^VIX", "PEPE24478-USD"])

    def test_thinning_keeps_both_ends(self):
        thinned = wall_dash.thin(list(range(1000)), 40)
        self.assertEqual((len(thinned), thinned[0], thinned[-1]), (40, 0, 999))
        self.assertEqual(wall_dash.thin([1, None, 2], 40), [1, 2])

    def test_charts_drop_the_gaps(self):
        result = {"timestamp": [1, 2, 3, 4], "indicators": {"quote": [{"close": [10.0, None, 11.5, 12.0]}]}}
        self.assertEqual(wall_dash.shape_chart(result), [[1, 10.0], [3, 11.5], [4, 12.0]])
        self.assertEqual(wall_dash.shape_chart({}), [])
        long = {"timestamp": list(range(5000)), "indicators": {"quote": [{"close": [1.0] * 5000}]}}
        points = wall_dash.shape_chart(long, most=100)
        self.assertEqual((len(points), points[0][0], points[-1][0]), (100, 0, 4999))


# Two messages exactly as Yahoo's live feed sent them to this PC on 2026-12-08 at 11:28 pm.
NVDA_OVERNIGHT = '{"type":"pricing","message":"CgROVkRBFWamAEMYgOyulMtoKgNOTVMwCDgERf6Ibr9lgOGav9gBBPUCgBQOwP0CsyHZvw=="}'
BTC = ("CgdCVEMtVVNEFazUOUcYgO+tlMtoIgNVU0QqA0NDQzApOAFF/7jqPUiAgM2+xAFVHVs6R1289TZHZQDYWUJ9Yr44R7ABgIDNvsQB2AEE4AGAgM2+"
       "xAHoAYCAzb7EAfIBA0JUQ4ECAAAAQBcwc0GJAgAA4gAk3WtC9QIA2FlC/QL/uOo9")


class FakeStream:
    def __init__(self, ticks):
        self.ticks = ticks

    def tick(self, symbol):
        return self.ticks.get(symbol)


class LivePrices(unittest.TestCase):
    QUOTE = {"s": "EX", "phase": "open", "basis": "day", "price": 110.0, "close": 110.0, "prev": 100.0, "pct": 10.0,
             "day": 10.0, "ext": None, "high": 112.0, "low": 99.0, "spark": [100, 105, 110]}

    def trade(self, price, hours=1, at=NOW, high=None, low=None):
        return {"s": "EX", "price": price, "at": at, "hours": hours, "high": high, "low": low}

    def test_the_feeds_own_messages_are_read(self):
        nvda = live_prices.decode(NVDA_OVERNIGHT)
        self.assertEqual((nvda["s"], nvda["price"], nvda["hours"], nvda["at"]), ("NVDA", 128.65, 4, 1796794080.0))
        btc = live_prices.decode(BTC)          # the bare base64 part reads the same
        self.assertEqual((btc["s"], btc["price"], btc["hours"], btc["high"], btc["low"]), ("BTC-USD", 47572.67, 1, 47707.11, 46837.73))

    def test_anything_else_is_not_a_price(self):
        for message in ('{"type":"heartbeat"}', "not base64 at all!", "", "{broken json", '{"type":"pricing","message":"CgROVkRB"}'):
            self.assertIsNone(live_prices.decode(message))

    def test_a_trade_in_the_session_moves_the_price_the_day_and_the_line(self):
        out = live_prices.overlay(self.QUOTE, self.trade(115.0, high=115.5), NOW)
        self.assertEqual((out["price"], out["close"], out["pct"], out["day"], out["high"], out["low"]), (115.0, 115.0, 15.0, 15.0, 115.5, 99.0))
        self.assertEqual(out["spark"], [100, 105, 115.0])
        self.assertEqual(self.QUOTE["price"], 110.0)           # the held quote itself is left as it was

    def test_a_trade_from_another_session_or_older_than_the_quote_changes_nothing(self):
        self.assertIs(live_prices.overlay(self.QUOTE, self.trade(90.0, hours=4), NOW), self.QUOTE)
        self.assertIs(live_prices.overlay(self.QUOTE, self.trade(90.0, at=NOW - 600), NOW), self.QUOTE)
        late = {**self.QUOTE, "phase": "post"}
        self.assertIs(live_prices.overlay(late, self.trade(90.0), NOW), late)
        self.assertIs(live_prices.overlay(self.QUOTE, None, NOW), self.QUOTE)

    def test_before_the_bell_the_trade_is_the_price_and_the_move_since_the_close(self):
        early = {**self.QUOTE, "phase": "pre", "basis": "pre", "pct": 0.0}
        out = live_prices.overlay(early, self.trade(99.0, hours=0), NOW)
        self.assertEqual((out["price"], out["pct"], out["close"], out["ext"]["label"]), (99.0, -10.0, 110.0, "pre-market"))

    def test_after_hours_the_trade_is_the_price_and_the_close_is_kept_apart(self):
        late = {**self.QUOTE, "phase": "post"}
        out = live_prices.overlay(late, self.trade(121.0, hours=2), NOW)
        self.assertEqual((out["price"], out["pct"], out["day"], out["close"]), (121.0, 21.0, 10.0, 110.0))
        self.assertEqual(out["ext"], {"price": 121.0, "pct": 10.0, "label": "after hours"})

    def test_in_the_night_session_the_trade_is_the_price_and_the_move_since_the_close(self):
        night = {**self.QUOTE, "phase": "night", "basis": "pre", "pct": 0.0}
        out = live_prices.overlay(night, self.trade(99.0, hours=4, at=NOW - 3 * 3600), NOW)     # a quiet stock's last trade
        self.assertEqual((out["price"], out["pct"], out["ext"]["label"], out["spark"][-1]), (99.0, -10.0, "overnight", 99.0))
        self.assertIs(live_prices.overlay(night, self.trade(99.0, hours=4, at=NOW - 7 * 3600), NOW), night)  # too old
        self.assertIs(live_prices.overlay(night, self.trade(99.0, hours=1), NOW), night)                    # the day's

    def test_the_days_chart_moves_its_last_bar_then_grows(self):
        points = [[NOW - 600, 100.0], [NOW - 100, 101.0]]
        self.assertEqual(live_prices.overlay_chart(points, self.trade(102.0)), [[NOW - 600, 100.0], [NOW - 100, 102.0]])
        self.assertEqual(live_prices.overlay_chart(points, self.trade(103.0, at=NOW + 250)), [*points, [NOW + 250, 103.0]])
        self.assertIs(live_prices.overlay_chart(points, self.trade(103.0, at=NOW - 200)), points)

    def test_the_wall_looks_each_symbol_up_as_yahoo_spells_it(self):
        coin = {**self.QUOTE, "s": "BTC", "phase": "always"}
        market = {"at": NOW, "strip": [{**self.QUOTE, "s": "^GSPC", "label": "S&P 500"}], "futures": [],
                  "lists": [{"name": "Crypto", "items": [coin]}], "session": {"phase": "open"}}
        stream = FakeStream({"BTC-USD": self.trade(120.0), "^GSPC": self.trade(105.0)})
        out = wall_dash.with_live(market, stream)
        self.assertEqual((out["lists"][0]["items"][0]["price"], out["strip"][0]["price"]), (120.0, 105.0))
        self.assertEqual(out["lists"][0]["items"][0]["s"], "BTC")
        self.assertIsNone(wall_dash.with_live(None, stream))

    def test_one_symbols_page_moves_its_price_and_todays_chart_only(self):
        today = {"label": "Today", "points": [[NOW - 100, 110.0]], "base": 100.0}
        month = {"label": "1 month", "points": [[NOW - 86400, 90.0], [NOW - 3600, 110.0]], "base": 90.0}
        held = {**self.QUOTE, "s": "NVDA", "at": NOW, "charts": [today, month], "news": []}
        out = wall_dash.ticker_with_live(held, FakeStream({"NVDA": self.trade(111.0)}))
        self.assertEqual((out["price"], out["charts"][0]["points"], out["charts"][1]), (111.0, [[NOW - 100, 111.0]], month))
        self.assertIs(wall_dash.ticker_with_live(held, FakeStream({})), held)
        self.assertEqual(wall_dash.ticker_with_live({"s": "ZZZ", "missing": True}, FakeStream({})), {"s": "ZZZ", "missing": True})

    def test_the_page_asking_for_another_screen_opens_no_feed(self):
        with mock.patch.object(wall_dash.LIVE, "want") as want:
            self.assertEqual(wall_dash.live("sky")["market"], None)
        want.assert_not_called()


class Socket:
    """Stands in for the feed's websocket: hands over the messages queued in it, then is quiet."""

    def __init__(self, messages):
        self.messages, self.sent = list(messages), []

    async def send_str(self, text):
        self.sent.append(json.loads(text))

    async def receive(self, timeout=None):  # noqa: ASYNC109 - aiohttp's own signature
        import asyncio
        if self.messages:
            return SimpleNamespace(type="TEXT", data=self.messages.pop(0))
        await asyncio.sleep(0.02)
        raise asyncio.TimeoutError


class LiveFeed(unittest.TestCase):
    def test_it_follows_what_is_asked_and_closes_when_stopped(self):
        import contextlib
        import time
        socket = Socket([NVDA_OVERNIGHT, '{"type":"heartbeat"}'])

        @contextlib.asynccontextmanager
        async def connect():
            yield socket
        stream = live_prices.Stream(connect=connect)
        self.addCleanup(stream.stop)
        stream.want(["NVDA", "TSLA"])
        for _ in range(200):
            if stream.tick("NVDA"):
                break
            time.sleep(0.01)
        self.assertEqual(stream.tick("NVDA")["price"], 128.65)
        self.assertEqual(socket.sent[0], {"subscribe": ["NVDA", "TSLA"]})
        self.assertTrue(stream.status()["on"])
        stream.want(["NVDA"])
        for _ in range(200):
            if len(socket.sent) > 1:
                break
            time.sleep(0.01)
        self.assertEqual(socket.sent[1], {"unsubscribe": ["TSLA"]})
        stream.stop()
        self.assertFalse(stream.thread.is_alive())
        self.assertFalse(stream.status()["on"])

    def test_it_closes_by_itself_when_nothing_asks(self):
        import contextlib

        @contextlib.asynccontextmanager
        async def connect():
            yield Socket([])
        stream = live_prices.Stream(connect=connect, idle=0.1)
        self.addCleanup(stream.stop)
        stream.want(["NVDA"])
        stream.thread.join(3)
        self.assertFalse(stream.thread.is_alive())


class OtherFeeds(unittest.TestCase):
    def test_earnings_are_only_the_lists_own(self):
        rows = [{"symbol": "AVGO", "name": "Broadcom Inc.", "time": "time-after-hours"}, {"symbol": "ZZZZ", "name": "Other"},
                {"symbol": "COST", "name": "Costco", "time": "time-not-supplied"}]
        self.assertEqual(wall_dash.shape_earnings(rows, "2026-12-09", {"AVGO", "COST"}),
                         [{"s": "AVGO", "date": "2026-12-09", "when": "after the close", "name": "Broadcom Inc."},
                          {"s": "COST", "date": "2026-12-09", "when": "", "name": "Costco"}])
        self.assertEqual(wall_dash.shape_earnings(None, "2026-12-09", {"AVGO"}), [])

    def test_planes_on_the_ground_or_without_a_position_are_left_out(self):
        rows = [{"hex": "a1", "flight": "DAL1009 ", "t": "A21N", "lat": 44.9, "lon": -93.1, "alt_baro": 34200, "gs": 450.2, "track": 91.4, "baro_rate": -64},
                {"hex": "a2", "lat": 44.8, "lon": -93.2, "alt_baro": "ground"}, {"hex": "a3", "alt_baro": 9000},
                {"hex": "a4", "r": "N499MD", "lat": 44.7, "lon": -93.0, "alt_geom": 2500}]
        planes = wall_dash.shape_planes(rows)
        self.assertEqual([p["id"] for p in planes], ["a1", "a4"])          # highest first
        self.assertEqual((planes[0]["flight"], planes[0]["feet"], planes[0]["knots"], planes[0]["track"]), ("DAL1009", 34200, 450, 91))
        self.assertEqual(planes[1]["flight"], "N499MD")

    def test_the_lab_is_read_from_its_own_files(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            self.assertIsNone(wall_dash.read_lab(folder))
            (folder / "experiments").mkdir()
            report = folder / "reports" / wall_dash.LAB_FAMILY / "run1"
            report.mkdir(parents=True)
            rows = [{"kind": "search", "hypothesis_id": "MR1", "payload": {"plan": {"variant": {"description": "Buy the dip in an uptrend"}}}},
                    {"kind": "result", "hypothesis_id": "MR1", "time": "2026-11-23T10:00:00",
                     "payload": {"result": {"family": wall_dash.LAB_FAMILY, "verdict": "fail", "final_equity_1x": 10412.5, "p_value": 0.4,
                                            "conditions": {"c1_beats_b1": False, "c2_positive": True}}}},
                    {"kind": "result", "hypothesis_id": "H1", "payload": {"result": {"family": "early", "verdict": "pass"}}},
                    {"kind": "result", "hypothesis_id": "W2", "payload": {"result": {"family": "early", "verdict": "fail"}}}]
            (folder / "experiments" / "discovery_registry.jsonl").write_text("\n".join(map(json.dumps, rows)) + "\nnot json\n", encoding="utf-8")
            (report / "MR1.json").write_text(json.dumps({"comparisons": {"B1_1x": {"final": 10900}, "B3_spy_100": {"final": 14800, "max_drawdown": -0.25},
                                                                         "strategy_1x": {"cagr": 0.01, "max_drawdown": -0.08}}}), encoding="utf-8")
            lab = wall_dash.read_lab(folder)
        self.assertEqual(lab["trials"], {"used": 1, "cap": wall_dash.LAB_TRIAL_CAP})
        self.assertEqual(lab["early"], {"tested": 2, "passed": 1})
        self.assertEqual(lab["passed"], 0)
        mr1 = lab["strategies"][0]
        self.assertEqual((mr1["id"], mr1["what"], mr1["final"], mr1["baseline"], mr1["spy"], mr1["fall"]),
                         ("MR1", "Buy the dip in an uptrend", 10412.5, 10900, 14800, -0.08))
        self.assertEqual(mr1["conditions"], [{"label": "beats its baseline", "ok": False}, {"label": "positive", "ok": True}])


class Films(Kept):
    def setUp(self):
        super().setUp()
        self.video = self.folder / "Heat (1995).mp4"
        self.video.write_bytes(b"\x00\x00\x00\x18ftypmp42")

    def test_what_to_play_from_the_words(self):
        self.assertEqual(wall.film_for(str(self.video)), {"kind": "file", "path": str(self.video.resolve()), "title": "Heat (1995)"})
        for link in ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "https://youtu.be/dQw4w9WgXcQ?t=4", "youtube.com/live/dQw4w9WgXcQ"):
            self.assertEqual(wall.film_for(link)["id"], "dQw4w9WgXcQ")
        self.assertEqual(wall.film_for("netflix")["url"], "https://www.netflix.com/")
        self.assertEqual(wall.film_for("Interstellar on Netflix")["url"], "https://www.netflix.com/search?q=interstellar")
        self.assertEqual(wall.film_for("disney plus")["url"], "https://www.disneyplus.com/")
        self.assertEqual(wall.film_for("https://app.plex.tv/desktop")["kind"], "web")
        self.assertEqual(wall.film_for("the falcon heavy launch")["url"], "https://www.youtube.com/results?search_query=the+falcon+heavy+launch")

    def test_youtube_tv_is_its_own_service_not_a_youtube_search(self):
        # 2026-12-06: "NFL GameDay Live on youtube tv" opened a YouTube search for "nfl gameday live", and
        # "youtube tv" alone a YouTube search for "tv". The owner: "I said YouTubeTV, not YouTube".
        for said in ("youtube tv", "YouTube TV", "YouTubeTV", "yt tv"):
            self.assertEqual(wall.film_for(said), {"kind": "web", "url": "https://tv.youtube.com/", "title": "YouTube TV"}, said)
        for said in ("NFL GameDay Live on youtube tv", "nfl gameday live on YouTubeTV", "youtube tv nfl gameday live"):
            found = wall.film_for(said)
            self.assertEqual(found["url"], "https://tv.youtube.com/search?q=nfl+gameday+live", said)
            self.assertEqual(found["title"], "YouTube TV: nfl gameday live")
        for said in ("live on youtube tv", "youtube tv live", "the live guide on youtube tv"):
            self.assertEqual(wall.film_for(said)["url"], "https://tv.youtube.com/live", said)
        self.assertEqual(wall.film_for("highlights on youtube")["url"], "https://www.youtube.com/results?search_query=highlights")
        self.assertEqual(wall.film_for("youtube")["title"], "YouTube")
        for nothing in ("", "   ", str(self.folder / "missing.mkv")):
            with self.assertRaises(ValueError):
                wall.film_for(nothing)

    def test_a_film_holds_the_wall_until_it_is_stopped(self):
        wall.play(str(self.video), now=100)
        self.assertEqual((wall.state(10_000)["screen"], wall.state(10_000)["hold"]), ("film", True))
        self.assertEqual(wall.film_file(), self.video.resolve())
        self.assertTrue(wall.film("pause")["paused"])
        self.assertFalse(wall.film("resume")["paused"])
        self.assertEqual(wall.film("restart")["again"], 1)
        self.assertIsNone(wall.film("stop"))
        self.assertFalse(wall.state()["hold"])
        self.assertIsNone(wall.film_file())
        with self.assertRaises(ValueError):
            wall.film("pause")

    def test_only_the_film_that_is_playing_is_served(self):
        wall.play("https://youtu.be/dQw4w9WgXcQ")
        self.assertIsNone(wall.film_file())

    def test_a_services_film_pauses_screen_sync_until_it_stops(self):
        # 2026-12-04: Netflix on the projector with the capture running made every screen flicker black and red.
        with mock.patch.object(wall, "ensure_window", lambda: "Its window is open."), mock.patch.object(wall, "close_page", lambda: False),                 mock.patch.object(wall, "open_page", lambda url: "Its page is open on the projector."):
            self.assertIn("Screen sync is paused", wall.control("play", "netflix"))
            self.assertEqual(self.capture, [False])
            wall.control("pause")
            self.assertEqual(self.capture, [False])
            wall.control("stop")
            self.assertEqual(self.capture, [False, True])
            wall.control("play", "netflix")
            wall.control("show", "sky")
            self.assertEqual(self.capture, [False, True, False, True])

    def test_a_film_paused_by_hand_is_really_resumed(self):
        # 2026-12-04: paused with the keyboard, then "resume" to Jarvis: he said "Playing again" and nothing happened.
        with mock.patch.object(wall, "ensure_window", lambda: "Its window is open."), mock.patch.object(wall, "close_page", lambda: False),                 mock.patch.object(wall, "open_page", lambda url: "open."):
            wall.control("play", "netflix")
            self.doing = "paused"                                   # by hand, in its page
            self.assertIn("(paused)", wall.describe())
            self.assertEqual(wall.control("resume"), "Confirmed: the film is playing again.")
            self.assertEqual((self.asked, self.doing), (["play"], "playing"))
            self.assertEqual(wall.control("pause"), "Confirmed: the film is paused.")
            self.assertTrue(wall.state()["film"]["paused"])
            self.doing = None                                       # still on the service's menu
            self.assertIn("NOT DONE", wall.control("resume"))
            with mock.patch.object(wall, "_page_media", lambda ask="": "paused"):      # asked, and it didn't
                self.assertIn("NOT DONE: asked the film to play, and it is still paused", wall.control("resume"))

    def test_a_film_keeps_the_displays_on_and_a_long_pause_lets_them_go(self):
        # 2026-12-04: paused, the user left, Windows switched the displays off, the projector went to its screensaver.
        memory = {}
        self.assertFalse(wall.display_wanted(memory, 1000))        # no film: nothing to hold them for
        with mock.patch.object(wall, "ensure_window", lambda: "Its window is open."), mock.patch.object(wall, "close_page", lambda: False),                 mock.patch.object(wall, "open_page", lambda url: "open."):
            wall.control("play", "netflix")
            self.assertTrue(wall.display_wanted(memory, 1000))
            self.doing = "paused"
            self.assertTrue(wall.display_wanted(memory, 1000 + 30 * 60))
            self.assertFalse(wall.display_wanted(memory, 1000 + wall.PAUSE_HOLD + 1))
            self.doing = "playing"
            self.assertTrue(wall.display_wanted(memory, 1000 + wall.PAUSE_HOLD + 60))
            wall.control("stop")
            self.assertFalse(wall.display_wanted(memory, 1000 + wall.PAUSE_HOLD + 120))

    def test_a_services_page_closed_by_hand_ends_the_film(self):
        with mock.patch.object(wall, "ensure_window", lambda: "Its window is open."), mock.patch.object(wall, "close_page", lambda: False),                 mock.patch.object(wall, "open_page", lambda url: "open."), mock.patch.object(wall, "_page_windows", lambda: []):
            wall.control("play", "netflix")
            started = wall.state()["film"]["at"]
            self.assertFalse(wall.end_closed_film(started + 20))        # its page may still be on its way up
            self.assertTrue(wall.end_closed_film(started + 90))
            self.assertIsNone(wall.state()["film"])
            self.assertEqual(self.capture, [False, True])
            self.assertFalse(wall.end_closed_film(started + 200))

    def test_asking_for_another_screen_ends_the_film(self):
        with mock.patch.object(wall, "ensure_window", lambda: "Its window is open."), mock.patch.object(wall, "close_page", lambda: False):
            wall.control("play", str(self.video))
            self.assertIn("playing Heat", wall.control("show", "film"))
            wall.control("show", "sky")
        self.assertIsNone(wall.state()["film"])
        self.assertEqual(wall.state()["screen"], "sky")


class Documents(Kept):
    def test_a_text_file_becomes_pages_by_its_headings(self):
        notes = self.folder / "prep_notes.md"
        notes.write_text("# Why this job\nBecause.\n- one\n* two\n\n## Stories\n" + "\n".join(f"Story line {n} " + "x" * 300 for n in range(12)), encoding="utf-8")
        doc, words = wall.document(str(notes))
        self.assertEqual(doc["title"], "prep notes")
        self.assertEqual(doc["pages"][0], {"head": "Why this job", "lines": ["Because.", "- one", "- two"]})
        self.assertGreater(len(doc["pages"]), 2)
        self.assertTrue(all(page["head"] == "Stories" for page in doc["pages"][1:]))
        self.assertTrue(all(sum(len(line) + 60 for line in page["lines"]) <= wall.PAGE_CHARS for page in doc["pages"]))
        self.assertIn("Story line 11", words)
        self.assertEqual(wall.state()["screen"], "page")

    def test_a_short_line_that_heads_what_follows_goes_over_the_page_with_it(self):
        pages = wall.pages_of(["x" * 1900, "When can you start", "y" * 400])
        self.assertEqual([page["lines"][0][:4] for page in pages], ["xxxx", "When"])

    def test_a_word_document_is_read(self):
        import zipfile
        w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        body = (f'<w:document {w}><w:body><w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Day of the call</w:t></w:r></w:p>'
                '<w:p><w:r><w:t>Cryostat</w:t><w:br/><w:t>Your closest match</w:t></w:r></w:p>'
                '<w:p><w:pPr><w:numPr/></w:pPr><w:r><w:t>Charge the phone</w:t></w:r></w:p></w:body></w:document>')
        path = self.folder / "Prep.docx"
        with zipfile.ZipFile(path, "w") as book:
            book.writestr("word/document.xml", body)
        self.assertEqual(wall.read_document(path), ("Prep", ["# Day of the call", "Cryostat: Your closest match", "- Charge the phone"]))

    def test_pages_turn_and_stop_at_the_ends(self):
        wall.document(text="\n".join(["# One", "a", "# Two", "b", "# Three", "c"]), title="T")
        self.assertEqual(wall.turn_page("next")["page"], 1)
        self.assertEqual(wall.turn_page("3")["page"], 2)
        self.assertEqual(wall.turn_page("next")["page"], 2)
        self.assertEqual(wall.turn_page("first")["page"], 0)
        self.assertEqual(wall.turn_page("back")["page"], 0)
        self.assertEqual(wall.control("last"), "Page 3 of 3: Three.")

    def test_what_is_not_a_document_is_refused(self):
        for bad in (self.folder / "missing.docx", __file__):
            with self.assertRaises(ValueError):
                wall.document(str(bad))
        with self.assertRaises(ValueError):
            wall.turn_page("next")


class MorningAndSleep(Kept):
    def test_the_morning_holds_the_wall_with_the_day_and_lets_go(self):
        wall.morning(["  - Today 3:30 PM: SpaceX phone interview", "Nothing scheduled."], ["None."], now=1000)
        held = wall.state(1000 + 60)
        self.assertEqual((held["screen"], held["hold"]), ("morning", True))
        self.assertEqual(held["morning"]["calendar"], ["Today 3:30 PM: SpaceX phone interview"])
        self.assertEqual(held["morning"]["reminders"], [])
        self.assertFalse(wall.state(1000 + wall.MORNING_MINUTES * 60 + 1)["hold"])

    def test_asleep_is_night_lights_off_and_nothing_touched(self):
        import datetime
        night, day = datetime.datetime(2026, 12, 5, 23, 30), datetime.datetime(2026, 12, 5, 15, 0)
        self.assertTrue(wall.looks_asleep(night, False, wall.ASLEEP_IDLE))
        self.assertTrue(wall.looks_asleep(datetime.datetime(2026, 12, 5, 3, 0), False, 5000))
        self.assertFalse(wall.looks_asleep(night, False, 60))                 # just asked for something
        self.assertFalse(wall.looks_asleep(night, True, 5000))                # the lights are on
        self.assertFalse(wall.looks_asleep(night, None, 5000))                # Home Assistant can't say
        self.assertFalse(wall.looks_asleep(day, False, 5000))                 # an afternoon with the lights off
        self.assertFalse(wall.looks_asleep(night, False, 5000, playing=True))  # a film is on

    def test_the_new_screens_have_names_people_use(self):
        for said, screen in (("the fireplace", "fire"), ("good morning", "morning"), ("morning briefing", "morning"),
                             ("now playing", "music"), ("the space station", "earth"), ("room timelapse", "timelapse"),
                             ("the briefing", "brief"), ("my prep sheet", "page")):
            self.assertEqual(wall.screen_named(said), screen, said)


class FromThePhone(Kept):
    PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 40

    def test_a_photo_goes_up_as_a_picture(self):
        with mock.patch.object(wall, "ensure_window", lambda: "Its window is open."):
            said = wall.from_phone(self.PNG)
        self.assertIn("On the wall", said)
        shown = wall.state()
        self.assertEqual(shown["screen"], "answer")
        self.assertEqual(wall.picture_file(shown["answer"]["picture"])[0], self.PNG)
        self.assertEqual(list(wall.FILES.glob("phone-*")), [])

    def test_a_link_is_played_and_what_is_no_picture_is_refused(self):
        with mock.patch.object(wall, "control", lambda action, target: f"{action} {target}") as _:
            self.assertEqual(wall.from_phone(link="youtu.be/dQw4w9WgXcQ"), "play https://youtu.be/dQw4w9WgXcQ")
        with self.assertRaises(ValueError):
            wall.from_phone(b"<html>not a picture</html>")


class MusicAndWindows(unittest.TestCase):
    def test_spotify_answer_cut_down(self):
        answer = {"is_playing": True, "progress_ms": 23169, "item": {"id": "72Po", "name": "Nothing From Nothing", "duration_ms": 156200,
                  "artists": [{"name": "Billy Preston"}], "album": {"name": "The Kids & Me", "images": [{"url": "big"}, {"url": "small"}]}}}
        self.assertEqual(wall_dash.shape_music(answer, 5.0), {
            "at": 5.0, "playing": True, "id": "72Po", "title": "Nothing From Nothing", "album": "The Kids & Me",
            "artist": "Billy Preston", "art": "big", "thumb": "small", "ms": 23169, "length": 156200})
        self.assertEqual(wall_dash.shape_music({}, 5.0), {"at": 5.0, "playing": False})

    def test_a_covers_colours(self):
        import io
        from PIL import Image
        cover = Image.new("RGB", (64, 64), (20, 20, 24))
        cover.paste((230, 40, 30), (0, 0, 40, 64))
        held = io.BytesIO()
        cover.save(held, "PNG")
        first = wall_dash.palette(held.getvalue())[0]
        self.assertGreater(first[0], first[1] + 60)       # the red, not the near-black

    def test_the_stream_that_shows_the_earth(self):
        streams = [{"id": "a", "live_status": "was_live", "title": "Earth views"},
                   {"id": "b", "live_status": "is_live", "title": "NASA+ programming"},
                   {"id": "c", "live_status": "is_live", "title": "Live 4K video of Earth and space"}]
        self.assertEqual(wall_dash.pick_earth(streams)["id"], "c")
        self.assertIsNone(wall_dash.pick_earth(streams[:2]))


if __name__ == "__main__":
    unittest.main()
