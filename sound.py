"""Every speaker this PC can play through, and the volume of each one by name.

Why this exists: until 2026-12-07 Jarvis's volume tools changed one device, the one his own voice uses, and could
not be told which speaker was meant. That evening "turn the computer volume up (speaker)" took him nine tool calls
and 21 seconds: five steps up on the headset his voice uses (to 100%, by mistake), a look through his own source
for a function, and a line of Python through PowerShell to reach the Bluetooth speaker. The day before, "turn
volume up 15" went to the projector's own volume while the sound was coming from the Bluetooth speaker.

So: one place that lists the outputs Windows has, says which one the PC's sound plays through (the Windows
default) and which one Jarvis speaks through, and sets any of them by name or by what a person calls it
("the speaker", "the headset", "the projector"). Every answer names the speaker it changed and lists the
others, so a wrong guess shows at once and is one call from right.

"The volume" with no speaker named means the Windows default: where music, a film and a game are heard.
"""
import re
from concurrent.futures import ThreadPoolExecutor

STEP = 10       # percent, for "up" and "down" with no amount
# What a person says, and the parts of a device's name that mean it.
CALLED = {
    "speaker": ("bose", "soundlink", "speaker"), "speakers": ("bose", "soundlink", "speaker"),
    "bluetooth": ("bose", "soundlink", "bluetooth"), "bose": ("bose", "soundlink"),
    "headset": ("headset", "headphone", "inzone", "earbud", "buds"),
    "headphones": ("headset", "headphone", "inzone", "earbud", "buds"),
    "echo": ("echo",), "dot": ("echo dot",),"alexa": ("echo", "alexa"), "amazon": ("echo", "alexa"),
    "projector": ("dangbei", "projector"), "wall": ("dangbei", "projector"), "tv": ("dangbei", "projector", "tv"),
    "monitor": ("monitor", "display", "oled", "asus", "nvidia"), "monitors": ("monitor", "display", "oled", "asus", "nvidia"),
}
DEFAULT_WORDS = ("", "default", "computer", "pc", "main", "windows", "system", "sound", "volume", "media")
VOICE_WORDS = ("voice", "you", "your voice", "jarvis", "yourself")
# Windows' sound controls belong to the thread that opened them (bluetooth_audio._com has what happens when that
# thread ends), so all of this runs on one thread of its own, kept for good.
_thread = ThreadPoolExecutor(1, "sound")


def _devices():
    """(every live output, the id of the Windows default) from Windows itself."""
    import comtypes
    from pycaw.constants import DEVICE_STATE, EDataFlow
    from pycaw.pycaw import AudioUtilities
    comtypes.CoInitialize()
    live = [d for d in AudioUtilities.GetAllDevices(data_flow=EDataFlow.eRender.value,
                                                    device_state=DEVICE_STATE.ACTIVE.value) if d.FriendlyName]
    try:
        default = AudioUtilities.GetSpeakers().id
    except Exception:      # no output at all
        default = None
    return live, default


def _read(device, default, voice):
    control = device.EndpointVolume
    name = device.FriendlyName
    return {"name": name, "volume": round(control.GetMasterVolumeLevelScalar() * 100), "muted": bool(control.GetMute()),
            "default": device.id == default,
            "voice": bool(voice) and name.casefold().startswith(voice.casefold())}      # voice names are cut to 31 characters


def pick(found, device="", voice=""):
    """The one output meant by `device`, from outputs(): empty or "computer" is the Windows default, "voice" is
    the one Jarvis speaks through, otherwise what a person calls it or part of its name. ValueError when nothing
    fits or more than one does, naming what there is."""
    wanted = " ".join(str(device or "").casefold().replace("the ", " ").split())
    names = ", ".join(item["name"] for item in found) or "none"
    if not found:
        raise ValueError("Windows has no live sound output right now.")
    if wanted in DEFAULT_WORDS:
        chosen = [item for item in found if item["default"]]
        if not chosen:
            raise ValueError(f"Windows has no default output set. Name one of: {names}.")
        return chosen[0]
    if wanted in VOICE_WORDS:
        chosen = [item for item in found if item["voice"]] or [item for item in found if item["default"]]
        if not chosen:
            raise ValueError(f"Can't tell which output your voice uses. Name one of: {names}.")
        return chosen[0]
    parts = next((parts for word, parts in CALLED.items() if re.search(rf"\b{re.escape(word)}\b", wanted)), None)
    chosen = [item for item in found if wanted in item["name"].casefold()]
    if not chosen and parts:
        for part in parts:      # in order: "speaker" means the Bose before anything merely named "Speakers"
            chosen = [item for item in found if part in item["name"].casefold()]
            if chosen:
                break
    if not chosen:
        raise ValueError(f"No live output is called \"{device}\". There are: {names}.")
    if len(chosen) > 1:
        raise ValueError(f"\"{device}\" fits more than one output: {', '.join(item['name'] for item in chosen)}. Say which.")
    return chosen[0]


def _work(device, level, change, mute, voice):
    live, default = _devices()
    found = [_read(d, default, voice) for d in live]
    if level is None and change is None and mute is None:
        return found, None, None
    target = pick(found, device, voice)
    real = next(d for d in live if d.FriendlyName == target["name"])
    control = real.EndpointVolume
    before = target["volume"]
    if change is not None:
        level = before + change
    if level is not None:
        control.SetMasterVolumeLevelScalar(max(0, min(100, level)) / 100, None)
        if level > 0 and mute is None:
            control.SetMute(0, None)
    if mute is not None:
        control.SetMute(1 if mute else 0, None)
    after = [_read(d, default, voice) for d in live]
    return after, next(item for item in after if item["name"] == target["name"]), before


def _sessions(program):
    """(output's name, loudest moment 0 to 1) for every stream the program has open on a live output."""
    import psutil
    from comtypes import CLSCTX_ALL
    from pycaw.pycaw import IAudioMeterInformation, IAudioSessionControl2, IAudioSessionManager2
    wanted = program.casefold()
    pids = {p.pid for p in psutil.process_iter(["name"]) if (p.info["name"] or "").casefold() == wanted}
    found = []
    for device in _devices()[0]:
        manager = device._dev.Activate(IAudioSessionManager2._iid_, CLSCTX_ALL, None).QueryInterface(IAudioSessionManager2)
        sessions = manager.GetSessionEnumerator()
        for index in range(sessions.GetCount()):
            session = sessions.GetSession(index)
            if session.QueryInterface(IAudioSessionControl2).GetProcessId() in pids:
                found.append((device.FriendlyName, session.QueryInterface(IAudioMeterInformation).GetPeakValue()))
    return found


def _from_program(program, readings, gap):
    import time
    loudest = {}
    for n in range(readings):
        if n:
            time.sleep(gap)
        for name, peak in _sessions(program):
            loudest[name] = max(loudest.get(name, 0.0), peak)
    live, default = _devices()
    levels = {item["name"]: item for item in (_read(d, default, "") for d in live)}
    return [dict(levels[name], peak=round(peak, 2)) for name, peak in loudest.items() if name in levels]


def from_program(program, readings=4, gap=0.7):
    """Where one program's sound is going right now ("Spotify.exe"): for each output it has a stream on, the
    output's name, volume, muted and default as in outputs(), and `peak`, the loudest moment over a few readings
    (0 is silence, 1 is full). An empty list: the program is making no sound on any output.

    Asked for 2026-12-08: the morning's music was "started" and nobody could say afterwards whether any of it had
    left the PC. This is Windows' own meter, read before the speaker's volume: a peak with the volume at 3% or the
    speaker switched off still shows here, so it says the PC is sending sound, not that the room hears it."""
    return _thread.submit(_from_program, program, readings, gap).result(readings * gap + 8)


def outputs(voice=""):
    """Every live output: name, volume 0 to 100, muted, default (the PC's sound plays through it) and voice
    (Jarvis speaks through it; `voice` is the name of his output, empty when he uses the default)."""
    return _thread.submit(_work, "", None, None, None, voice).result(8)[0]


def _tags(item):
    tags = [what for what, on in (("the PC's sound plays here", item["default"]), ("your voice plays here", item["voice"]),
                                  ("muted", item["muted"])) if on]
    return f"{item['name']} {item['volume']}%" + (f" ({', '.join(tags)})" if tags else "")


def describe(voice="", found=None):
    """All the outputs in one line, for Jarvis to read."""
    found = outputs(voice) if found is None else found
    if not found:
        return "Windows has no live sound output right now."
    return "Outputs: " + "; ".join(_tags(item) for item in sorted(found, key=lambda i: (not i["default"], i["name"]))) + "."


def set(device="", level=None, change=None, mute=None, voice=""):
    """Set one output's volume to `level` (0 to 100), move it by `change`, or mute or unmute it. Words that say
    which speaker changed, from what to what as read back, and what the other outputs are at."""
    after, now, before = _thread.submit(_work, device, level, change, mute, voice).result(8)
    others = [item for item in after if item["name"] != now["name"]]
    said = f"Confirmed: {now['name']} is at {now['volume']}%" + (f" (was {before}%)" if before != now["volume"] else "")
    if mute is not None or now["muted"]:
        said += ", muted" if now["muted"] else ", not muted"
    said += "."
    marks = [what for what, on in (("the PC's sound plays through it", now["default"]), ("your voice plays through it", now["voice"])) if on]
    said += f" {marks[0][0].upper() + marks[0][1:]}{' and ' + marks[1] if len(marks) > 1 else ''}." if marks else \
        " NOTE: the PC's sound does not play through this one."
    if others:
        said += " Other outputs: " + "; ".join(_tags(item) for item in others) + "."
    return said
