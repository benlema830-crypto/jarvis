"""The trading lab's paper run as Jarvis reads it (2026-12-08): the paper_trading tool and the wall's lab screen.

Stand-in folders only: the real lab in Documents is never read or written here.
"""
import datetime
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import lab_paper
import tools
import truth_guard
import wall_dash

NOW = datetime.datetime(2026, 12, 15, 16, 0).astimezone()
WRITTEN = datetime.datetime(2026, 12, 15, 15, 26).astimezone()
TRADE = {"day": "2026-12-15", "side": -1, "entry_t": "2026-12-15T09:45", "exit_t": "2026-12-15T11:02", "entry": 520.1,
         "exit": 518.3, "dist": 0.9, "r": 1.98, "reason": "trail"}
STATUS = {"id": "NB1P", "updated": WRITTEN.astimezone(datetime.timezone.utc).isoformat(timespec="seconds"),
          "state": "running", "stop_reason": None, "first_session": "2026-12-09", "through": "2026-12-15", "sessions": 5,
          "trades": 4, "wins": 2, "net_r_1x": 1.42, "net_r_2x": 1.31, "worst_fall_r": 1.0,
          "reading": {"words": "in line with the test", "low": -4.1, "high": 9.8},
          "account": {"no_borrowing": 5012.4, "one_pct_in_full": 5071.0, "qqq_held": 5040.2},
          "today": {"day": "2026-12-15", "trades": [TRADE]},
          "text": "NB1 paper run on QQQ: simulated fills, no broker, no real money.\nThrough Tue 15 Dec 2026: 5 sessions, 4 trades."}
NB1_RESULT = {"windows": {
    "new_years": {"holds": True, "range": ["2016-02-01", "2019-12-31"],
                  "account": {"no_borrowing": {"final": 6636.5}, "qqq_held": {"final": 10562.9}}},
    "published_years": {"holds": True, "range": ["2020-01-02", "2025-09-30"],
                        "account": {"no_borrowing": {"final": 6451.8}, "qqq_held": {"final": 14419.9}}}}}


class Lab(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)

    def write(self, status=STATUS, health=None):
        run = self.folder / lab_paper.RUN
        run.mkdir(parents=True, exist_ok=True)
        (run / "status.json").write_text(json.dumps(status), encoding="utf-8")
        if health is not None:
            (run / "health.json").write_text(json.dumps(health), encoding="utf-8")


class ReportTest(Lab):
    def test_no_paper_run_is_said_plainly(self):
        self.assertIsNone(lab_paper.read(self.folder))
        self.assertIsNone(lab_paper.summary(self.folder))
        self.assertTrue(lab_paper.report(self.folder, NOW).startswith("NOT DONE: there is no paper run"))
        (self.folder / lab_paper.RUN).mkdir(parents=True)
        (self.folder / lab_paper.RUN / "status.json").write_text("not json", encoding="utf-8")
        self.assertIsNone(lab_paper.read(self.folder))

    def test_the_report_is_the_labs_words_the_last_session_and_how_fresh(self):
        self.write(health={"ok": True, "error": None})
        said = lab_paper.report(self.folder, NOW)
        self.assertIn("simulated fills, no broker, no real money", said)
        self.assertIn("Tue 15 Dec, the last session counted: short at 09:45 New York, out at 11:02 by its trailing "
                      "stop, +1.98R.", said)
        self.assertIn("Read from the lab's status file, written Tue 15 Dec at 3:26 PM.", said)
        self.assertNotIn("NOT CONFIRMED", said)
        self.assertNotIn("days old", said)
        self.write({**STATUS, "today": {"day": "2026-12-15", "trades": []}})
        self.assertIn("the last session counted: no trades.", lab_paper.report(self.folder, NOW))

    def test_an_old_status_and_a_failed_run_are_not_passed_off_as_current(self):
        self.write(health={"ok": False, "last_attempt": "2026-12-21T21:25:00+00:00", "error": "AlpacaKeyError: keys not set"})
        said = lab_paper.report(self.folder, NOW + datetime.timedelta(days=6))
        self.assertIn("That is 6 days old", said)
        self.assertIn("NOT CONFIRMED as current: the lab's last run failed on Mon 21 Dec (AlpacaKeyError: keys not set)", said)

    def test_the_walls_numbers(self):
        self.write()
        self.assertEqual(lab_paper.summary(self.folder),
                         {"id": "NB1", "state": "running", "stopped": "", "first": "2026-12-09", "through": "2026-12-15",
                          "sessions": 5, "trades": 4, "wins": 2, "r": 1.42, "account": 5012.4, "held": 5040.2,
                          "reading": "in line with the test", "ok": True, "updated": WRITTEN.timestamp()})
        self.write({"id": "NB1P", "state": "stopped", "stop_reason": "the rule files changed.", "first_session": "2026-12-09",
                    "sessions": 0, "trades": 0}, health={"ok": False})
        stopped = lab_paper.summary(self.folder)
        self.assertEqual((stopped["state"], stopped["stopped"], stopped["trades"], stopped["r"], stopped["ok"]),
                         ("stopped", "the rule files changed.", 0, None, False))


class ToolTest(Lab):
    def test_the_tool_only_reads_and_says_what_the_lab_wrote(self):
        self.assertIn(tools.paper_trading, tools.TOOLS)
        self.assertTrue(tools.READ_ONLY.search("paper_trading"))
        self.assertIn("paper_trading", truth_guard.READ_TOOLS)
        self.write()
        with mock.patch.object(lab_paper, "LAB", self.folder):
            before = sorted(p.name for p in (self.folder / lab_paper.RUN).iterdir())
            said = tools.TOOLS_BY_NAME["paper_trading"].func()
            self.assertEqual(sorted(p.name for p in (self.folder / lab_paper.RUN).iterdir()), before)
        self.assertIn("Through Tue 15 Dec 2026: 5 sessions, 4 trades.", said)


class WallTest(Lab):
    def registry(self, rows):
        (self.folder / "experiments").mkdir(exist_ok=True)
        (self.folder / "experiments" / "discovery_registry.jsonl").write_text("\n".join(map(json.dumps, rows)) + "\n",
                                                                              encoding="utf-8")

    def test_the_first_pass_leads_the_scoreboard_beside_holding_and_outside_the_six_trials(self):
        self.registry([{"kind": "result", "hypothesis_id": "MR1", "time": "2026-11-23T10:00:00",
                        "payload": {"result": {"family": wall_dash.LAB_FAMILY, "verdict": "fail", "final_equity_1x": 6627.2}}},
                       {"kind": "exploratory", "hypothesis_id": "NB1", "payload": {"spec": {"id": "NB1"}}},
                       {"kind": "result", "hypothesis_id": "NB1", "time": "2026-12-08T20:00:00", "payload": {"result": NB1_RESULT}},
                       {"kind": "exploratory", "hypothesis_id": "NB1P", "payload": {"spec": {"id": "NB1P"}}}])
        lab = wall_dash.read_lab(self.folder)
        self.assertEqual([s["id"] for s in lab["strategies"]], ["NB1", "MR1"])
        nb1 = lab["strategies"][0]
        self.assertEqual((nb1["verdict"], nb1["final"], nb1["baseline"], nb1["mine_label"], nb1["baseline_label"]),
                         ("pass", 6451.8, 14419.9, "Without borrowing", "Just holding QQQ"))
        self.assertIn("bars are 2020 to 2025", nb1["what"])
        self.assertEqual((lab["passed"], lab["trials"]), (1, {"used": 1, "cap": wall_dash.LAB_TRIAL_CAP}))
        self.assertIsNone(lab["paper"])
        self.write()
        self.assertEqual(wall_dash.read_lab(self.folder)["paper"]["r"], 1.42)

    def test_a_period_that_did_not_hold_is_not_a_pass(self):
        result = json.loads(json.dumps(NB1_RESULT))
        result["windows"]["new_years"]["holds"] = False
        self.registry([{"kind": "result", "hypothesis_id": "NB1", "payload": {"result": result}}])
        lab = wall_dash.read_lab(self.folder)
        self.assertEqual((lab["strategies"][0]["verdict"], lab["passed"]), ("fail", 0))


if __name__ == "__main__":
    unittest.main()
