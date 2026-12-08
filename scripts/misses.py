"""Where Jarvis didn't get it right the first time, from his own transcripts.

    .venv\\Scripts\\python.exe scripts\\misses.py            # the last 7 days
    .venv\\Scripts\\python.exe scripts\\misses.py 21         # the last 21

Asked for 2026-12-07 ("I am surprised by how much he fails when i ask him to do things, it ends up taking a couple
times to get it right"). Reading three weeks of data/transcripts that day showed the misses were mostly not the
model reasoning badly: they were requests he had no direct tool for, so he improvised (a line of Python through
PowerShell to reach a speaker, a screenshot-and-click agent to press pause), or a tool that read the words wrong
("youtube tv" opened YouTube). Each of those is fixable in the tool, once it is seen. This lists them.

A request is listed when one of these holds:
  improvised   he ran a command, read his own source or sent the screen agent, in a request that wasn't a coding job
  admitted     his answer says it failed or could not be confirmed
A listed request is also marked "asked again" when the owner wrote again within three minutes. That alone lists
nothing: most of a conversation is one message soon after another (125 of 202 requests in those three weeks).
It only reads. Nothing is sent anywhere.
"""
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TRANSCRIPTS = ROOT / "data" / "transcripts"
AGAIN_SECONDS = 180
IMPROVISED = ("run_command", "do_on_computer")
OWN_SOURCE = ("read_file", "search_text", "find_files")
CODING = ("terminal_task", "parallel_agents", "queue_away_job", "send_agent_task", "open_agent_session", "start_research")
ADMITTED = re.compile(r"NOT CONFIRMED|NOT DONE|\b(couldn'?t|could not|wasn'?t able|unable to|can'?t confirm|can'?t tell|"
                      r"didn'?t (work|take|go through)|failed|my mistake|by mistake|isn'?t responding|doesn'?t answer)\b", re.I)


def requests(events):
    """The owner's requests in order, each with the tools used and what was said before the next one. A greeting
    or a briefing Jarvis started himself is not a request, and what he says in one is not counted as an answer."""
    found, current = [], None
    for event in events:
        kind = event.get("type")
        if kind == "you":
            current = {"t": event.get("t", 0), "you": event.get("text", ""), "tools": [], "said": []}
            if not current["you"].startswith("["):
                found.append(current)
            else:
                current = None
        elif kind == "event":
            if event.get("text") in ("Welcome back", "Presence greeting", "Morning wake-up", "Wake-up check", "Creator watch"):
                current = None
        elif current is not None and kind == "tool":
            current["tools"].append((event.get("name", ""), event.get("input")))
        elif current is not None and kind == "jarvis":
            current["said"].append(event.get("text", ""))
    return found


def why(request, following=None):
    """The reasons this request counts as a miss, [] when it went through."""
    names = [name for name, _ in request["tools"]]
    reasons = []
    if not any(name in CODING or name.startswith("terminal ") for name in names):
        own = [name for name, given in request["tools"]
               if name in OWN_SOURCE and "jarvis" in json.dumps(given or {}).lower()]
        used = [name for name in IMPROVISED if name in names] + (["his own source"] if own else [])
        if used:
            reasons.append("improvised (" + ", ".join(used) + ")")
    if ADMITTED.search(" ".join(request["said"])):
        reasons.append("admitted")
    if following is not None and following["t"] - request["t"] < AGAIN_SECONDS:
        reasons.append("asked again")
    return reasons


def misses(events):
    """[(request, reasons)] for every request with at least one reason."""
    found = requests(events)
    out = []
    for index, request in enumerate(found):
        reasons = why(request, found[index + 1] if index + 1 < len(found) else None)
        if reasons and reasons != ["asked again"]:
            out.append((request, reasons))
    return out


def read(days):
    since = time.time() - days * 86400
    events = []
    for path in sorted(TRANSCRIPTS.glob("*.jsonl")):
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if event.get("t", 0) >= since:
                events.append(event)
    return events


def main():
    days = int(sys.argv[1]) if len(sys.argv) > 1 else 7
    events = read(days)
    total, found = len(requests(events)), misses(events)
    counts = {}
    for _, reasons in found:
        for reason in reasons:
            counts[reason.split(" (")[0]] = counts.get(reason.split(" (")[0], 0) + 1
    print(f"Last {days} days: {total} requests, {len(found)} with a sign of a miss "
          f"({', '.join(f'{count} {reason}' for reason, count in sorted(counts.items()))}).\n")
    for request, reasons in found:
        tools = []
        for name, _ in request["tools"]:
            if not tools or tools[-1] != name:
                tools.append(name)
        print(time.strftime("%m-%d %H:%M", time.localtime(request["t"])), "|", "; ".join(reasons))
        print("   asked:", " ".join(request["you"].split())[:200])
        print("   tools:", ", ".join(tools)[:200] or "none")
        print("   said: ", " ".join(" ".join(request["said"]).split())[:260])
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
