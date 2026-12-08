"""Who has the room's shared things when more than one feature wants them.

The projector, the lights, the strips, the PC's sleep and the speaker are each wanted by several features (night
mode, the empty-room rule, movie night, the alarm, the wall). Until 2026-12-07 each feature kept its own note of
what it had changed and asked a few of the others, by name, whether to hold back, so every new feature had to
know every older one. Here a feature takes a hold on a thing and lets go of it later, and this module alone
decides who has it:

    got = room.claim("projector", "night", "night display")     # refused while someone who outranks night has it
    ...
    room.release("projector", "night")                           # the next holder gets it, or it goes back to usual

ORDER names, per thing, who outranks whom. DEVICES says how each thing is looked at and changed. Holds are kept
in data/room.json, so they outlast a restart of Jarvis and a sleep of the PC.

Three rules every thing here follows:
  - a hold is only taken when the thing could be given: one that doesn't answer, or that someone who outranks the
    asker has, is refused and nothing is remembered, so nothing is "put back" later that was never taken;
  - a thing found switched off that no feature switched off is the owner's doing (its remote, the phone) and is
    left alone;
  - a hold on "dark" stops counting the moment the thing is found lit: someone lit it on purpose.

The projector's picture is the first thing moved here. The rest still act on their own: docs/ROOM.md lists who
touches what, and what is still to move.

2026-12-07, for night work mode ("DONT sleep the computer to allow the agents to finish running"): the PC is a
thing too, for one question only. A feature that needs it running holds it "awake", and a rule that would put it
to sleep by itself (the empty room) reads holders("pc") first. What the owner asks for (sleep_computer, night
mode) is not a rule and does not read it.
"""
import json
import threading
import time
from pathlib import Path

PATH = Path(__file__).resolve().parent / "data" / "room.json"

# Per thing, who may hold it, highest first: while two hold it, the one further left has it.
# Night work mode comes last for the projector: it only wants it dark, and night mode asked for after it (the
# work is done, now sleep) has to be able to put the night display up.
ORDER = {"projector": ("empty", "night", "work"), "pc": ("work",)}
WHY = {"empty": "the room is empty", "night": "night mode is on", "work": "night work mode is on"}

_lock = threading.RLock()


class Outcome:
    """What a claim or a release came to. True when the thing now shows `got`."""

    def __init__(self, got="", tried=False, why=""):
        self.got = got          # what the thing shows now: "" when nothing was confirmed
        self.tried = tried      # the thing itself was asked to change
        self.why = why          # in words: who has it instead, or what went wrong

    def __bool__(self):
        return bool(self.got)

    def __repr__(self):
        return f"Outcome(got={self.got!r}, tried={self.tried}, why={self.why!r})"


class Projector:
    """The projector's picture: "pc" (the PC's picture, lit: the usual), "night display" or "dark"."""
    name = "The projector"
    usual = "pc"

    def look(self):
        """None when it can't be reached (standby, or off the Wi-Fi for a moment), otherwise "lit" or "dark"."""
        import projector
        if not projector.answers():
            return None
        return "lit" if projector.status().get("picture") else "dark"

    def put(self, want):
        """Show `want`. (what it shows now or "" when nothing was confirmed, what went wrong in words)."""
        import projector
        if want == "dark":
            return ("dark" if projector.picture(False) else ""), ""
        if want == "night display":
            try:
                if projector.night():
                    return "night display", ""
                wrong = "the night display NOT confirmed on the projector"
            except Exception as error:
                wrong = f"the night display could not be put on the projector ({error})"
            # With the PC asleep a lit projector shows "no signal" until morning, so dark is the next best thing.
            return ("dark" if projector.picture(False) else ""), wrong
        return ("pc" if projector.show_pc() else ""), ""


class PC:
    """Whether a rule may put the PC to sleep: "awake" while a feature needs it running, otherwise "may sleep".
    Nothing is switched here. A hold is a promise that rules read; Windows itself is told by the holder, on a
    thread of its own (SetThreadExecutionState only counts for the thread that calls it)."""
    name = "The PC"
    usual = "may sleep"

    def look(self):
        return "lit"            # whoever asks is running on it

    def put(self, want):
        return want, ""


DEVICES = {"projector": Projector(), "pc": PC()}


# ---------- what is remembered ----------

def _read():
    try:
        saved = json.loads(PATH.read_text(encoding="utf-8"))
        return saved if isinstance(saved, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(data):
    PATH.parent.mkdir(parents=True, exist_ok=True)
    PATH.write_text(json.dumps(data), encoding="utf-8")


def _held(thing):
    """{who: hold} for the thing, highest first."""
    saved = _read().get(thing) or {}
    return {who: saved[who] for who in ORDER[thing] if who in saved}


def _save(thing, held):
    data = _read()
    if held:
        data[thing] = held
    else:
        data.pop(thing, None)
    _write(data)


def _believed(thing, held, now):
    """The holds that still count, given what the thing was just seen doing. One that says "dark" over a thing
    that is lit was ended by someone lighting it."""
    if now != "lit":
        return held
    kept = {who: hold for who, hold in held.items() if hold.get("got") != "dark"}
    if kept != held:
        _save(thing, kept)
    return kept


# ---------- taking and letting go ----------

def claim(thing, who, want):
    """`who` wants `thing` to show `want` until it lets go. Refused, with nothing changed or remembered, when
    someone who outranks it has the thing, when the thing doesn't answer, or when it was switched off by hand."""
    order, device = ORDER[thing], DEVICES[thing]
    if who not in order:
        raise ValueError(f"{who} is not someone who can hold the {thing}: {', '.join(order)}.")
    with _lock:
        held = _held(thing)
        now = device.look() if held else None
        if held:
            if now is None:
                return Outcome(why="it doesn't answer")
            held = _believed(thing, held, now)
        above = next((other for other in order[:order.index(who)] if other in held), None)
        if above:
            return Outcome(why=WHY[above])
        if now is None:
            now = device.look()
        if now is None:
            return Outcome(why="it doesn't answer")
        if now == "dark" and not held:
            return Outcome(why="it was already switched off")
        got, wrong = device.put(want)
        if not got:
            return Outcome(tried=True, why=wrong or "it didn't confirm the change")
        held[who] = {"want": want, "got": got, "at": time.time()}
        _save(thing, {other: held[other] for other in order if other in held})
        return Outcome(got, True, wrong)


def release(thing, who):
    """`who` lets go of `thing`. The next holder gets it; with none left it goes back to its usual state. Also
    safe to ask again when the thing didn't answer the first time: letting go twice changes nothing more."""
    device = DEVICES[thing]
    with _lock:
        held = _held(thing)
        if held.pop(who, None) is not None:
            _save(thing, held)
        now = device.look()
        if now is None:
            return Outcome(why="it doesn't answer")
        held = _believed(thing, held, now)
        next_up = next(iter(held), None)
        got, wrong = device.put(held[next_up]["want"] if next_up else device.usual)
        if next_up and got and got != held[next_up].get("got"):
            held[next_up]["got"] = got
            _save(thing, held)
        return Outcome(got, True, WHY[next_up] if next_up and got else wrong)


def holds(thing, who):
    """`who` took the thing and hasn't let go. From memory alone: the thing itself isn't asked."""
    return who in _held(thing)


def holders(thing):
    """Why the thing is held, one phrase per holder, highest first ("night work mode is on"). From memory alone."""
    return [WHY[who] for who in _held(thing)]


def free(thing):
    """Nobody has the thing, so whoever asks may set it. A hold on "dark" over a thing found lit doesn't count."""
    with _lock:
        held = _held(thing)
        if not held:
            return True
        now = DEVICES[thing].look()
        return not (held if now is None else _believed(thing, held, now))


def describe(thing):
    """Who has the thing and why, for Jarvis to say."""
    held, name = _held(thing), DEVICES[thing].name
    if not held:
        return f"{name} is nobody's right now: it shows whatever was last asked for."
    first, *rest = held
    since = time.strftime("%I:%M %p", time.localtime(held[first]["at"])).lstrip("0")
    said = f"{name} is held on \"{held[first]['got']}\" since {since} because {WHY[first]}."
    if rest:
        said += f" Behind that, {' and '.join(WHY[other] for other in rest)}."
    return said
