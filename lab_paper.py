"""The trading lab's paper run, for Jarvis to report and the wall to show.

Asked for on 2026-12-08. The lab's first strategy to pass its test (NB1: day trades on QQQ, taken from a video
the owner watched) was put on paper trading at his word, and he chose to have Jarvis show it. The lab is its own
project (Documents\\Trading Agent). A Windows scheduled task there, "NB1 paper run", works out each day's trades
after the close with simulated fills: no broker, no order, no real money. This module only reads the two small
files that run writes (runs/nb1_paper/status.json and health.json). It never runs the lab, never changes a file
there and never touches a brokerage account.

    read      the status as the lab wrote it, with the health of its last run; None when there is no paper run
    report    the words for the paper_trading tool: the lab's own summary, the last session's trades, how fresh
    summary   the few numbers the wall's lab screen shows
"""
import datetime
import json
import os
from pathlib import Path

LAB = Path(os.getenv("JARVIS_TRADELAB") or Path.home() / "Documents" / "Trading Agent")
RUN = Path("runs") / "nb1_paper"
STALE_DAYS = 4      # a weekend with a holiday passes without a run; longer than this is worth saying
EXITS = {"stop": "its first stop", "trail": "its trailing stop", "time": "the 15:55 close"}


def read(folder=None):
    run = Path(folder or LAB) / RUN
    try:
        status = json.loads((run / "status.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(status, dict):
        return None
    try:
        health = json.loads((run / "health.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        health = {}
    status["health"] = health if isinstance(health, dict) else {}
    return status


def _moment(text):
    """A time the lab wrote (UTC, ISO) as a local datetime; None when it cannot be read."""
    try:
        return datetime.datetime.fromisoformat(str(text)).astimezone()
    except ValueError:
        return None


def _day(text):
    try:
        day = datetime.date.fromisoformat(str(text)[:10])
    except ValueError:
        return str(text)
    return f"{day:%a} {day.day} {day:%b}"


def _trade(row):
    side = "long" if row.get("side", 0) > 0 else "short"
    return (f"{side} at {str(row.get('entry_t'))[11:]} New York, out at {str(row.get('exit_t'))[11:]} by "
            f"{EXITS.get(row.get('reason'), row.get('reason'))}, {row.get('r', 0):+.2f}R")


def report(folder=None, now=None):
    status = read(folder)
    if status is None:
        return f"NOT DONE: there is no paper run to read (no status file under {Path(folder or LAB) / RUN})."
    now = now or datetime.datetime.now().astimezone()
    lines = [str(status.get("text") or "").strip() or "The lab's status file has no summary in it."]
    today = status.get("today") or {}
    if today.get("day"):
        trades = today.get("trades") or []
        lines.append(f"{_day(today['day'])}, the last session counted: " + ("no trades." if not trades else
                     "; ".join(_trade(t) for t in trades) + "."))
    written, health = _moment(status.get("updated")), status.get("health") or {}
    if written:
        lines.append(f"Read from the lab's status file, written {written:%a} {written.day} {written:%b} at "
                     f"{written.hour % 12 or 12}:{written:%M} {written:%p}.")
        idle = (now - written).days
        if idle >= STALE_DAYS:
            lines.append(f"That is {idle} days old: the daily run has not happened since. It catches up on every "
                         "missed session the next time it runs.")
    if health.get("ok") is False:
        tried = _moment(health.get("last_attempt"))
        lines.append("NOT CONFIRMED as current: the lab's last run failed"
                     + (f" on {tried:%a} {tried.day} {tried:%b}" if tried else "")
                     + f" ({str(health.get('error'))[:160]}), so these are the numbers from the run before it.")
    return "\n".join(lines)


def summary(folder=None):
    status = read(folder)
    if status is None:
        return None
    account, written = status.get("account") or {}, _moment(status.get("updated"))
    return {"id": "NB1", "state": status.get("state") or "", "stopped": status.get("stop_reason") or "",
            "first": status.get("first_session") or "", "through": status.get("through") or "",
            "sessions": int(status.get("sessions") or 0), "trades": int(status.get("trades") or 0),
            "wins": int(status.get("wins") or 0), "r": status.get("net_r_1x"),
            "account": account.get("no_borrowing"), "held": account.get("qqq_held"),
            "reading": (status.get("reading") or {}).get("words") or "",
            "ok": (status.get("health") or {}).get("ok") is not False,
            "updated": written.timestamp() if written else None}
