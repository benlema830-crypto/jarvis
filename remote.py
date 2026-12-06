"""The phone's remote: pause, play and skip whatever is playing on this PC, and so on the projector, which shows the
PC's picture over HDMI. Asked for 2026-12-06 ("a remote on my phone so i can pause the youtube tv and whatever is
playing on my projector thru the hdmi"; "its streaming on my pc no stick").

What is playing comes from Windows' own media controls. They name each player (a browser, Spotify...) and say what
it is doing, so a press goes to one player by name and asks for play or for pause, never a blind toggle: the
keyboard's play/pause key goes to whichever player Windows picked last, which with Spotify open can be the wrong
one. A film the wall put up (wall.py) is paused through the wall, which keeps its own record of it.

Measured that day with YouTube TV live in the wall's browser: Windows names the channel ("NFL Network") and takes
pause and play, but gives a live channel no position and no length. So skipping back and forward is only offered
for what has a length (a recording, a YouTube video, a song).

The volume is the Windows default output's: the Bluetooth speaker today ("the wall screen is using the bluetooth
speaker and thats fine for now"), the projector's own speakers if sound ever goes down the cable.
"""
import asyncio
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

STATES = {4: "playing", 5: "paused"}        # Windows' numbers for what a player is doing; the rest are not shown
APPS = (("spotify", "Spotify"), ("msedge", "Edge"), ("chrome", "Chrome"), ("firefox", "Firefox"),
        ("308046b0af4a39cb", "Firefox"), ("vlc", "VLC"), ("zunevideo", "Films & TV"), ("zunemusic", "Media Player"))
MUSIC = ("spotify", "zunemusic")            # with a film and a song both playing, the film is the one listed first
WALL = "wall"                               # the id of the film the wall put up
STEP = 10                                   # one press of volume up or down, in percent
# Windows' sound controls belong to the thread that opened them, and a phone request's thread ends with the
# request: one thread of their own, kept for good (bluetooth_audio._com has what happens otherwise).
_sound_thread = ThreadPoolExecutor(1, "remote-sound")


def _mark():
    """What the wall's own browser is called in a player's name (its profile's folder)."""
    import wall
    return re.sub(r"\W", "", wall.PROFILE.name).lower()


def _app(name):
    """A player's name as a person says it, from the one Windows gives ("SpotifyAB.SpotifyMusic_zpd...!Spotify")."""
    low = name.lower()
    if _mark() in low:
        return "The wall"
    for part, said in APPS:
        if part in low:
            return said
    return re.sub(r"\.exe$", "", name.rsplit("!", 1)[-1], flags=re.I)[:40] or "A player"


def _seconds(span):
    return span.total_seconds() if span is not None else 0.0


async def _manager():
    from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as Manager
    return await Manager.request_async()


def _look():
    """Every player Windows knows that is playing or paused: its name there, title, artist, what it is doing, how
    far in and how long (None for a live channel), and whether it takes next and previous."""
    async def look():
        manager, found = await _manager(), []
        for session in manager.get_sessions():
            info = session.get_playback_info()
            state = STATES.get(int(info.playback_status))
            if not state:
                continue
            try:
                about = await session.try_get_media_properties_async()
                title, artist = about.title or "", about.artist or ""
            except Exception:      # a player that is closing
                title = artist = ""
            line = session.get_timeline_properties()
            length = _seconds(line.end_time) - _seconds(line.start_time)
            position = None
            if length > 1 and info.controls.is_playback_position_enabled:
                position = _seconds(line.position) - _seconds(line.start_time)
                if state == "playing":      # Windows is told the position now and then, not every second
                    position += max(0.0, (datetime.now(timezone.utc) - line.last_updated_time).total_seconds())
                position = max(0.0, min(length, position))
            found.append({"id": session.source_app_user_model_id, "title": title, "artist": artist, "state": state,
                          "position": position, "length": length if position is not None else None,
                          "next": bool(info.controls.is_next_enabled), "previous": bool(info.controls.is_previous_enabled)})
        return found
    return asyncio.run(look())


def _ask(name, verb, value=None):
    """One command to the player Windows calls `name`: play, pause, next, previous, or seek to `value` seconds.
    What it is doing afterwards ("playing", "paused"), or None when it is gone. play and pause wait until it says so."""
    async def ask():
        manager = await _manager()
        session = next((s for s in manager.get_sessions() if s.source_app_user_model_id == name), None)
        if session is None:
            return None
        doing = lambda: STATES.get(int(session.get_playback_info().playback_status))
        if verb in ("play", "pause"):
            wanted = "playing" if verb == "play" else "paused"
            if doing() != wanted:
                await (session.try_play_async() if verb == "play" else session.try_pause_async())
                for _ in range(20):
                    if doing() == wanted:
                        break
                    await asyncio.sleep(.15)
        elif verb == "next":
            await session.try_skip_next_async()
        elif verb == "previous":
            await session.try_skip_previous_async()
        elif verb == "seek":
            start = _seconds(session.get_timeline_properties().start_time)
            await session.try_change_playback_position_async(int((start + value) * 10_000_000))
        return doing()
    return asyncio.run(ask())


def playing():
    """What can be paused or played right now, the one a press most likely means first. Each: id, app, title,
    artist, state, position and length in seconds (None when it has none), next, previous."""
    import wall
    film, mark, found = wall.state()["film"], _mark(), []
    for item in _look():
        item["session"] = item["id"]
        item["app"] = _app(item["id"])
        if film and mark in item["id"].lower():      # the film the wall put up: paused through the wall
            item.update(id=WALL, app="On the wall", title=item["title"] or film.get("title") or "")
            if film["kind"] != "web":                # a file or a YouTube video in the wall's page follows the wall's record
                item["state"] = "paused" if film.get("paused") else "playing"
        found.append(item)
    if film and not any(item["id"] == WALL for item in found):      # nothing chosen in its page yet, or no sound yet
        found.append({"id": WALL, "session": "", "app": "On the wall", "title": film.get("title") or "A film",
                      "artist": "", "state": "paused" if film.get("paused") else "playing", "position": None,
                      "length": None, "next": False, "previous": False})
    found.sort(key=lambda item: (item["state"] != "playing", item["id"] != WALL,
                                 any(part in item["session"].lower() for part in MUSIC), item["app"]))
    return found


def _sound(level, mute):
    import comtypes
    from pycaw.pycaw import AudioUtilities
    comtypes.CoInitialize()      # once would do for this thread; a second time only counts up
    speakers = AudioUtilities.GetSpeakers()
    control = speakers.EndpointVolume
    if level is not None:
        control.SetMasterVolumeLevelScalar(max(0, min(100, level)) / 100, None)
        if level > 0:
            control.SetMute(0, None)
    if mute is not None:
        control.SetMute(1 if mute else 0, None)
    return {"name": speakers.FriendlyName or "The speaker", "muted": bool(control.GetMute()),
            "volume": round(control.GetMasterVolumeLevelScalar() * 100)}


def sound(level=None, mute=None):
    """The speaker Windows plays through: its name, volume (0 to 100) and whether it is muted, after setting the
    volume to `level` or the mute to `mute` when given."""
    return _sound_thread.submit(_sound, level, mute).result(8)


def state():
    """What the phone's remote shows. A part that can't be read comes back empty, so the rest still works."""
    out = {"playing": [], "sound": None}
    try:
        out["playing"] = [{key: value for key, value in item.items() if key != "session"} for item in playing()]
    except Exception as error:
        print(f"(Remote: could not read what is playing: {error!r})", flush=True)
    try:
        out["sound"] = sound()
    except Exception as error:
        print(f"(Remote: could not read the volume: {error!r})", flush=True)
    return out


def _clock(seconds):
    seconds = int(seconds)
    return f"{seconds // 3600}:{seconds // 60 % 60:02d}:{seconds % 60:02d}" if seconds >= 3600 else f"{seconds // 60}:{seconds % 60:02d}"


def press(action, target="", value=None):
    """One press on the phone's remote, answered in words. They start with NOT when it did not happen.
    play, pause, next, previous and skip (`value` seconds, back when negative) go to the player with id `target`,
    or to the first one the press fits; volume takes `value` 0 to 100, "up" or "down"; mute switches the mute."""
    action = str(action or "").strip().lower()
    if action == "volume":
        if value in ("up", "down"):
            value = sound()["volume"] + (STEP if value == "up" else -STEP)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return "NOT DONE: the volume takes a number from 0 to 100, up or down."
        now = sound(level=round(value))
        return f"{now['name']} is at {now['volume']}%."
    if action == "mute":
        now = sound(mute=not sound()["muted"])
        return f"{now['name']} is {'muted' if now['muted'] else 'no longer muted'}."
    if action not in ("play", "pause", "next", "previous", "skip"):
        return "NOT DONE: the remote takes play, pause, next, previous, skip, volume and mute."
    fits = {"play": lambda item: item["state"] == "paused", "pause": lambda item: item["state"] == "playing",
            "skip": lambda item: item["length"], "next": lambda item: item["next"],
            "previous": lambda item: item["previous"]}[action]
    items = playing()
    item = next((i for i in items if i["id"] == target), None) if target else next((i for i in items if fits(i)), None)
    if item is None:
        return ("NOT DONE: that player is gone." if target else
                "NOT DONE: nothing is paused." if action == "play" else "NOT DONE: nothing is playing.")
    name = item["title"] or item["app"]
    if action in ("play", "pause"):
        if item["id"] == WALL:
            import wall
            return wall.control("pause" if action == "pause" else "resume")
        doing = _ask(item["session"], action)
        wanted = "playing" if action == "play" else "paused"
        if doing != wanted:
            return f"NOT DONE: asked {name} to {action}, and it is {doing or 'gone'}."
        return f"{name} is {wanted}."
    if not item["session"] or not fits(item):
        return (f"NOT DONE: {name} has no length to skip through (a live channel doesn't)." if action == "skip"
                else f"NOT DONE: {name} has no {action}.")
    if action == "skip":
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not value:
            return "NOT DONE: skip takes a number of seconds, negative to go back."
        to = max(0.0, min(item["length"] - 1, item["position"] + value))
        _ask(item["session"], "seek", to)
        return f"{name} is at {_clock(to)} of {_clock(item['length'])}."
    _ask(item["session"], action)
    time.sleep(.4)      # the new title takes a moment to reach Windows
    return f"{'Next' if action == 'next' else 'Previous'} on {item['app']}."
