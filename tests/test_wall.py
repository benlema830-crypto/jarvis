import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import wall
import wall_dash


class Kept(unittest.TestCase):
    """Every test here keeps the wall's saved state in a folder of its own, never in data/."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        for name, value in (("PATH", self.folder / "wall.json"), ("FILES", self.folder / "wall")):
            patch = mock.patch.object(wall, name, value)
            patch.start()
            self.addCleanup(patch.stop)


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

    def test_following_the_projector_acts_only_when_it_changes(self):
        states = iter([False, False, True, True, False, False])   # the first is how it was at startup
        done, switched_on = [], []

        def sleep(_):
            if not hasattr(sleep, "n"):
                sleep.n = 0
            sleep.n += 1
            if sleep.n > 5:
                raise StopIteration

        with mock.patch.object(wall, "projector_on", lambda: next(states)), \
                mock.patch.object(wall, "open_window", lambda: done.append("open") or "opened"), \
                mock.patch.object(wall, "close_window", lambda: done.append("close") or "closed"):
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
        for when, word in ((NOW - 3600, "pre"), (NOW, "open"), (NOW + 30000, "post"), (NOW + 40000, "closed"), (NOW - 9000, "closed")):
            self.assertEqual(wall_dash.phase(self.META, when), word)
        self.assertEqual(wall_dash.phase({"instrumentType": "CRYPTOCURRENCY"}, NOW), "always")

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

    def test_after_hours_keeps_the_days_move_and_adds_the_late_one(self):
        quote = wall_dash.shape_quote("EX", {**self.META, "fulldayPrice": 99.0}, [], NOW + 30000)
        self.assertEqual((quote["pct"], quote["ext"]["pct"], quote["ext"]["label"]), (10.0, -10.0, "after hours"))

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


if __name__ == "__main__":
    unittest.main()
