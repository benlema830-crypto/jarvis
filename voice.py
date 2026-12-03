"""Text-to-speech.

Engines:
  voicestudio - The owner's VoiceStudio clone, generated on the GPU by the local
               VoiceStudio app. Falls back to Kokoro if the app is closed.
  qwen       - The owner's local Qwen clone.
  elevenlabs - ElevenLabs over the network (most human). Audio streams in, so
               playback starts before the whole sentence is generated.
  kokoro     - Kokoro on the CPU. Instant, offline, and the automatic fallback
               if ElevenLabs is unavailable or out of credits.

Sentences are synthesized on one thread and played on another, so the next
chunk is ready the moment the current one finishes. Sentences that arrive
together are synthesized together so the intonation flows naturally, and all
audio goes through one continuously open stream so there are no gaps or clicks.
"""

import collections
import contextlib
import json
import os
import queue
import re
import threading
import time

import numpy as np
import requests
import sounddevice as sd
from kokoro_onnx import Kokoro

import hud
import reply_language
import voice_health
import runtime_metrics

HERE = os.path.dirname(os.path.abspath(__file__))
MODELS_DIR = os.path.join(HERE, "models")
PROFILE_PATH = os.path.join(HERE, "voice-profile.json")
if os.path.isfile(PROFILE_PATH):
    with open(PROFILE_PATH, encoding="utf-8") as _profile_file:
        VOICE_PROFILE = json.load(_profile_file)
else:
    VOICE_PROFILE = {}
KOKORO_ONLY = VOICE_PROFILE.get("kokoro_only", False)


def custom_voice_style():
    """Read a complete snapshot; release the archive so fitting can keep saving."""
    path = VOICE_PROFILE.get("voice_file")
    if not path:
        return None
    with np.load(path, allow_pickle=False) as archive:
        style = archive[VOICE_PROFILE.get("voice_name", "assistant_custom")].copy()
    if style.shape != (510, 1, 256) or not np.isfinite(style).all():
        raise ValueError(f"Invalid custom Kokoro voice: {path}")
    return style.astype(np.float32)


RATE = 24000  # Kokoro's rate, and the PCM format we ask ElevenLabs for
# Sound cues Jarvis may write. Expressive ElevenLabs models perform them; other engines would read them out.
SOUND_TAGS = re.compile(r"\s*\[(chuckle|laugh|sigh|clear throat|cough|gasp|groan|sniff)\]\s*", re.I)
ELEVEN_TAGS = {"chuckle": "[soft chuckle]", "laugh": "[laughing]", "sigh": "[sigh]", "clear throat": "[clears throat]"}
BRITISH_VOICES = ["bm_george", "bm_fable", "bm_lewis", "bm_daniel"]
ENGINES = ("voicestudio", "qwen", "kokoro", "elevenlabs")
ENGINE_LABELS = {"voicestudio": "Jarvis (VoiceStudio)", "qwen": "Qwen clone",
                 "kokoro": "Kokoro", "elevenlabs": "ElevenLabs"}


def available_engines() -> list[str]:
    """Engines this copy can offer in the voice picker."""
    eleven = not KOKORO_ONLY and bool(os.getenv("ELEVENLABS_API_KEY", "").strip())
    return [e for e in ENGINES if e != "elevenlabs" or eleven]


def voice_choices(current: str = "") -> tuple[list[dict], str]:
    """Picker entries [{"id", "label"}] and the current entry's id. Every voice saved in VoiceStudio
    appears as its own choice ("voicestudio:<profile id>"), so a new voice needs no code or restart."""
    import voicestudio_voice
    found = voicestudio_voice.profiles()
    choices = [{"id": f"voicestudio:{p['id']}", "label": f"{p['name']} (VoiceStudio)"} for p in found]
    if current.startswith("voicestudio:"):  # the voice may be remembered by name rather than id
        wanted = current.partition(":")[2].casefold()
        current = next((f"voicestudio:{p['id']}" for p in found
                        if wanted in (p["id"].casefold(), p["name"].casefold())), current)
    if not choices:  # app closed: keep the current choice listed so the picker still makes sense
        choices = [{"id": current if current.startswith("voicestudio") else "voicestudio",
                    "label": "VoiceStudio voice (app closed)"}]
    elif current.startswith("voicestudio") and current not in {c["id"] for c in choices}:
        choices.insert(0, {"id": current, "label": "Current VoiceStudio voice (not found in the app)"})
    for e in available_engines():
        if e != "voicestudio":
            choices.append({"id": e, "label": ENGINE_LABELS[e]})
    return choices, current


def is_choice(choice: str, current: str = "") -> bool:
    return choice in {c["id"] for c in voice_choices(current)[0]}
MAX_CHUNK_CHARS = 250  # merge queued sentences up to about this length
PAUSE_SECONDS = 0.18   # breath between chunks
FADE_SECONDS = 0.008   # tiny fade in/out so chunk edges never click

def _file_name(match) -> str:
    """A path is spoken as its last part ("README.md", "clip-farm"), without a trailing hash ID."""
    name = [part for part in re.split(r"[\\/]", match.group(0)) if part][-1]
    return re.sub(r"[-_][0-9a-f]{8,}(?=\.\w+$|$)", "", name)


_PART = r"[^\s\\/:*?\"<>|()\[\],;`]+"  # one path component
_REPLACEMENTS = [
    # Code and commands are read on screen, not aloud.
    (re.compile(r"```[^\n]*\n?[\s\S]*?(?:```|$)"), " It's on screen. "),
    (re.compile(r"`[^`\n]{40,}`"), "the command on screen"),
    # Links belong in the interface, never in speech: keep a markdown link's label only.
    (re.compile(r"\[([^\]\n]+)\]\((?:https?://|www\.)[^)\s]*\)"), r"\1"),
    (re.compile(r"\[([^\]\n]+)\]\([^)\n]*\)"), r"\1"),  # links to local files and folders
    (re.compile(r"\(\s*(?:https?://|www\.)[^)\s]*\s*\)"), ""),
    (re.compile(r"(?:https?://|www\.)\S+"), ""),
    # Full paths are spoken as just the file or folder name. Folders inside a path may contain spaces
    # ("JARVIS Documents"); the last part may not, since nothing marks where it ends.
    (re.compile(r"(?<![\w/\\.])/?(?:[A-Za-z]:|~|%\w+%)?(?:[\\/]" + _PART + r"(?: " + _PART + r")*(?=[\\/]))+[\\/](?:(?=\w)" + _PART + r")?"),
     _file_name),
    (re.compile(r"\\"), " "),
    (re.compile(r"[*#`_]+"), ""),
    (re.compile(r"°\s*F\b"), " degrees Fahrenheit"),
    (re.compile(r"°\s*C\b"), " degrees Celsius"),
    (re.compile(r"°"), " degrees"),
    (re.compile(r"%"), " percent"),
    (re.compile(r"\s+"), " "),
]


_ENGLISH_WORDS = ("degrees", "percent")   # replacements that write an English word into the sentence


def clean_for_speech(text: str, english: bool = True) -> str:
    """`english` False (Jarvis is answering in another language) leaves signs like % and ° for the voice to read."""
    for pattern, repl in _REPLACEMENTS:
        if not english and isinstance(repl, str) and any(word in repl for word in _ENGLISH_WORDS):
            continue
        text = pattern.sub(repl, text)
    return text.strip()


def sentences(text: str) -> list[str]:
    """Split text into the sentence-sized pieces the voice engines render best."""
    buf = SentenceBuffer()
    pieces = buf.feed(text + " ")
    return [p for p in pieces + [buf.flush()] if p]


def spoken_report(text: str, limit: int = 380) -> str:
    """The first few sentences of a long report, for speaking; the full report stays on screen."""
    said, total = [], 0
    for piece in sentences(clean_for_speech(text)):
        if said and (total + len(piece) > limit or len(said) == 3):
            ending = " The rest is on screen too." if any("on screen" in p for p in said) else " The full report is on screen."
            return " ".join(said) + ending
        said.append(piece); total += len(piece)
    return " ".join(said)


class SentenceBuffer:
    """Collects streamed text and releases it in sentence-sized pieces.

    Release short complete sentences promptly, including quick confirmations.
    """

    _END = re.compile(r"[.!?…।]+[\"')\]]*\s|[。！？]+|\n+")   # also the Hindi full stop and CJK ones, which take no space
    # A full stop after one of these is not the end of a sentence: "a few new acquaintances from Mr." was said
    # as its own clip, with "Zubair Trabzada." after a pause (2026-11-13). Also a lone initial ("J. R. R. Tolkien"),
    # except "I" and "A", which do end sentences ("So do I.").
    _NOT_END = re.compile(r"(?:\b(?:Mr|Mrs|Ms|Mx|Dr|Prof|Sr|Jr|St|Mt|Sgt|Capt|Lt|Col|Gen|Gov|Sen|Rep|Rev|vs|e\.g|i\.e)"
                          r"|(?:^|[\s(\"'])[B-HJ-Z])\.\s$")
    MIN_CHARS = 1

    def __init__(self):
        self.buf = ""
        import conversation_settings
        self.first_clause_chars = conversation_settings.read()['first_clause_chars']
        self.released = False

    def feed(self, text: str) -> list[str]:
        self.buf += text
        out = []
        while True:
            m = next((m for m in self._END.finditer(self.buf)
                      if m.end() >= self.MIN_CHARS and not self._NOT_END.search(self.buf[: m.end()])), None)
            if m:
                out.append(self.buf[: m.end()].strip())
                self.buf = self.buf[m.end():]
                self.released = True
            elif len(self.buf) > (220 if self.released else self.first_clause_chars) and (cut := max(self.buf.rfind(", "), self.buf.rfind("; "))) > 40:
                out.append(self.buf[: cut + 1].strip())
                self.buf = self.buf[cut + 2:]
                self.released = True
            else:
                return [s for s in out if s]

    def flush(self) -> str:
        rest, self.buf = self.buf.strip(), ""
        return rest


def output_devices() -> list[tuple[int, str]]:
    """Playback devices as (sounddevice index, name). MME names, since MME converts sample rates for us."""
    mme = next(i for i, h in enumerate(sd.query_hostapis()) if h["name"] == "MME")
    return [(i, d["name"]) for i, d in enumerate(sd.query_devices())
            if d["hostapi"] == mme and d["max_output_channels"] > 0 and "Mapper" not in d["name"]]


def find_output(name: str) -> int | None:
    """Device index for a name (or part of one, e.g. "Bose"). None means the Windows default."""
    name = name.strip().lower()
    if not name:
        return None
    return next((i for i, n in output_devices() if name in n.lower() or n.lower() in name), None)


class _Player:
    """One always-open output stream that plays queued chunks back to back."""

    def __init__(self, rate: int, device: int | None = None):
        self._chunks = collections.deque()
        self._cur = None
        self._pos = 0
        self._on_done = None
        self.level = 0.0  # loudness of what's playing right now, for the HUD
        self.last_callback = time.monotonic()
        self._lock = threading.Lock()
        self._stream = sd.OutputStream(samplerate=rate, channels=1, dtype="float32", callback=self._fill,
                                       device=device)
        self.device_name = sd.query_devices(self._stream.device, kind="output")["name"]
        self._stream.start()

    def play(self, samples: np.ndarray, on_done=None):
        with self._lock:
            self._chunks.append((samples, on_done))

    def clear(self):
        with self._lock:
            self._chunks.clear()
            self._cur = None

    def close(self) -> list:
        """Stop playing; returns what hadn't been played yet, so another player can finish it."""
        with self._lock:
            left = list(self._chunks)
            if self._cur is not None:
                left.insert(0, (self._cur[self._pos:], self._on_done))
            self._chunks.clear()
            self._cur = None
        self._stream.close()
        return left

    def _fill(self, outdata, frames, time_info, status):
        self.last_callback = time.monotonic()
        out = outdata[:, 0]
        filled = 0
        callbacks = []
        with self._lock:
            while filled < frames:
                if self._cur is None:
                    if not self._chunks:
                        break
                    self._cur, self._on_done = self._chunks.popleft()
                    self._pos = 0
                n = min(frames - filled, len(self._cur) - self._pos)
                out[filled:filled + n] = self._cur[self._pos:self._pos + n]
                filled += n
                self._pos += n
                if self._pos >= len(self._cur):
                    if self._on_done:
                        callbacks.append(self._on_done)
                    self._cur = None
        out[filled:] = 0
        self.level = float(np.sqrt(np.mean(out * out))) if filled else 0.0
        if self.level > .0001:
            runtime_metrics.mark('first_audio')
        # Never call into Voice while holding the player lock: stop() takes
        # these locks in the opposite order and could otherwise deadlock.
        for callback in callbacks:
            callback()


class ElevenLabsError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(f"ElevenLabs error {status}: {detail}")
        self.status = status


class ElevenLabsEngine:
    URL = "https://api.elevenlabs.io/v1/text-to-speech/{voice_id}/stream"

    def __init__(self, api_key: str, voice_id: str, model: str, speed: float):
        self.session = requests.Session()
        self.session.headers["xi-api-key"] = api_key
        self.voice_id = voice_id
        self.model = model
        self.expressive = model.startswith(("eleven_v3", "eleven_v4"))  # these perform [sigh] etc.
        self.settings = {
            "stability": float(os.getenv("ELEVENLABS_STABILITY", "0.5")),
            "similarity_boost": float(os.getenv("ELEVENLABS_SIMILARITY", "0.75")),
            "style": float(os.getenv("ELEVENLABS_STYLE", "0")),
            "use_speaker_boost": True,
        }
        if not model.startswith("eleven_v4"):  # v4 has no speed setting
            self.settings["speed"] = speed
        self.previous_text = ""

    def prepare(self, text: str) -> str:
        if self.expressive:
            return SOUND_TAGS.sub(lambda m: f" {ELEVEN_TAGS.get(m.group(1).lower(), '')} ", text).strip()
        return SOUND_TAGS.sub(" ", text).strip()

    def stream(self, text: str):
        """Yield float32 audio pieces (~100 ms each) as they arrive."""
        body = {"text": self.prepare(text), "model_id": self.model, "voice_settings": self.settings}
        if self.previous_text and not self.expressive:
            body["previous_text"] = self.previous_text[-500:]  # keeps intonation flowing between chunks
        resp = self.session.post(self.URL.format(voice_id=self.voice_id), params={"output_format": "pcm_24000"},
                                 json=body, stream=True, timeout=(5, 20))
        if resp.status_code != 200:
            raise ElevenLabsError(resp.status_code, resp.text[:300])
        leftover = b""
        for chunk in resp.iter_content(chunk_size=4800):
            data = leftover + chunk
            usable = len(data) // 2 * 2
            leftover = data[usable:]
            if usable:
                yield np.frombuffer(data[:usable], dtype="<i2").astype(np.float32) / 32768.0
        self.previous_text = text


def _chime() -> np.ndarray:
    """Two soft rising notes: "I'm listening"."""
    def note(freq, secs):
        t = np.arange(int(RATE * secs)) / RATE
        return np.sin(2 * np.pi * freq * t) * np.exp(-t * 18)
    return (np.concatenate([note(880, 0.09), note(1320, 0.16)]) * 0.18).astype(np.float32)


def _alarm(rounds: int = 4) -> np.ndarray:
    """The wake-up tone: a bell-like rising arpeggio, repeated and getting louder each round."""
    def note(freq, secs):
        t = np.arange(int(RATE * secs)) / RATE
        return (np.sin(2 * np.pi * freq * t) + 0.3 * np.sin(4 * np.pi * freq * t)) * np.exp(-t * 4)
    phrase = np.concatenate([note(f, 0.28) for f in (523, 659, 784, 1047)] + [np.zeros(int(RATE * 0.6))])
    loud = np.linspace(0.12, 0.45, rounds)
    return np.concatenate([phrase * v for v in loud] + [np.zeros(int(RATE * 0.5))]).astype(np.float32)


class Voice:
    language = ""   # the reply language's code; "" is English (set in __init__ and by the reply_language tool)
    wanted_output = ""  # the owner's chosen speaker while it is not connected (reclaim_output)

    def __init__(self, voice: str = "bm_george", speed: float = 1.0, engine: str = "kokoro"):
        engine, _, profile = engine.partition(":")  # "voicestudio:<profile id>" picks a VoiceStudio voice
        self.language = reply_language.code()  # "" is English; the reply_language tool changes it
        self.kokoro = Kokoro(
            os.path.join(MODELS_DIR, "kokoro-v1.0.onnx"),
            os.path.join(MODELS_DIR, "voices-v1.0.bin"),
        )
        custom_style = custom_voice_style()
        self.voice = custom_style if custom_style is not None else voice
        self.speed = speed
        self.eleven = None
        self.local = None
        self.studio = None
        self._studio_failures = 0
        if engine == "voicestudio":
            self._start_voicestudio(profile)
        if engine == 'qwen':
            import qwen_voice
            self.local = qwen_voice.create()
        self._eleven_failures = 0
        if engine == "elevenlabs":
            self._start_elevenlabs()
        self._text_q: queue.Queue[tuple[int, str]] = queue.Queue()
        self._gen = 0  # bumped by stop(); work from an older generation is thrown away
        self._pending = 0
        self._lock = threading.Lock()
        self._idle = threading.Event()
        self._idle.set()
        self.kokoro.create("Ready.", voice=self.voice, speed=speed, lang="en-gb")  # warm-up
        self._fade = np.linspace(0, 1, int(RATE * FADE_SECONDS), dtype=np.float32)
        self._pause = np.zeros(int(RATE * PAUSE_SECONDS), dtype=np.float32)
        self._chime = _chime()
        self.output = os.getenv("JARVIS_OUTPUT_DEVICE", "").strip()
        device = find_output(self.output)
        self.wanted_output = ""  # the owner's chosen speaker while it is away; see reclaim_output
        if self.output and device is None:
            print(f"(Speaker '{self.output}' not found - using the Windows default output until it connects)",
                  flush=True)
            self.wanted_output, self.output = self.output, ""
        self._player = _Player(RATE, device)
        self._player_lock = threading.Lock()  # held while swapping devices, so no chunk lands on a closed player
        threading.Thread(target=self._synth_worker, daemon=True).start()
        if self.local is not None:
            threading.Thread(target=self._warm_local, daemon=True).start()
        self._studio_reopening, self._studio_retry_at = False, 0.0
        if self.studio is not None:
            self._studio_reopening = True  # Kokoro speaks until it's ready; the keep-alive won't start a second copy
            threading.Thread(target=self._reopen_studio, daemon=True).start()
        threading.Thread(target=self._keep_studio_open, daemon=True).start()

    def _keep_studio_open(self, every=20):
        """While VoiceStudio is the chosen voice, reopen it in the background if it was closed or crashed,
        so his voice is back before the next reply. After a failed reopen, wait five minutes before retrying."""
        while True:
            time.sleep(every)
            self._check_studio()

    def _check_studio(self):
        studio = self.studio
        if studio is None or self._studio_reopening or time.monotonic() < self._studio_retry_at:
            return
        try:
            if studio.running():
                return
        except Exception:
            return
        print("(VoiceStudio isn't running - reopening it in the background)", flush=True)
        self._studio_reopening = True
        threading.Thread(target=self._reopen_studio, daemon=True).start()

    def _warm_studio(self):
        """Load VoiceStudio's model before the first reply (and start the app if it's closed)."""
        studio = self.studio
        hud.info['voice_warming'] = True
        try:
            if studio.launch():
                print("(Starting VoiceStudio...)", flush=True)
            for _ in range(90):  # the app can take a minute to start
                if self.studio is not studio:
                    return
                if studio.running():
                    started = time.monotonic()
                    studio.render("Ready.")
                    print(f"(VoiceStudio warmed in {time.monotonic() - started:.1f}s)", flush=True)
                    return
                time.sleep(1)
            hud.emit("error", text="VoiceStudio isn't running - using Kokoro until it is.")
        except Exception as e:
            print(f"(VoiceStudio warm-up failed: {e})", flush=True)
        finally:
            hud.info['voice_warming'] = False

    def _reopen_studio(self):
        studio = self.studio
        try:
            self._warm_studio()
            if studio is not None and not studio.running():
                self._studio_retry_at = time.monotonic() + 300
        finally:
            self._studio_reopening = False

    def _warm_local(self):
        local = self.local
        hud.info['voice_warming'] = True
        started = time.monotonic()
        try:
            local.render('Ready.')  # Load the clone before the first spoken request; do not play it.
            print(f'(Qwen warmed in {time.monotonic() - started:.1f}s)', flush=True)
        except Exception:
            hud.emit('error', text='Qwen warm-up failed; the next reply will retry loading it.')
        finally:
            hud.info['voice_warming'] = False

    also_play = None  # samples -> None: gets a copy of everything played (the laptop's "Speak on laptop"; jarvis.py)

    def _play(self, samples: np.ndarray, on_done=None):
        if self.also_play:
            try:
                self.also_play(samples)
            except Exception:
                pass  # the laptop's copy must never stop the PC speaking
        with self._player_lock:
            self._player.play(samples, on_done)

    def _play_current(self, samples, gen, on_done=None):
        with self._lock:
            if gen == self._gen:
                self._play(samples, on_done)

    def set_output(self, name: str) -> str:
        """Play through another device ("" = Windows default). Returns its name."""
        device = find_output(name)
        if name.strip() and device is None:
            self.refresh_outputs()  # it may have connected after startup (Bluetooth)
            device = find_output(name)
        if name.strip() and device is None:
            raise ValueError(f"No audio output matches '{name}'.")
        new = _Player(RATE, device)
        with self._player_lock:
            old, self._player = self._player, new
            for samples, on_done in old.close():  # finish the current sentence on the new device
                new.play(samples, on_done)
        self.output = dict(output_devices()).get(device, "") if device is not None else ""
        return self.output or "the Windows default output"

    def reclaim_output(self, connected) -> bool:
        """Go back to the owner's chosen speaker once it has connected. It used to be forgotten for the whole
        run when it was off at startup (Bluetooth drops in sleep), and on 2026-11-26 the owner had to ask to be
        put back on it. `connected(name)` is a cheap check; re-reading the device list is not, so that happens
        only once the speaker is known to be there, and never in the middle of a sentence."""
        name = self.wanted_output
        if not name or not self._idle.is_set() or not connected(name):
            return False
        try:
            now = self.set_output(name)
        except ValueError:
            return False  # Windows has it, the audio library doesn't yet: try again next time
        self.wanted_output = ""
        print(f"(Speaker connected: speaking through {now} again)", flush=True)
        return True

    def refresh_outputs(self):
        """Re-read the device list, so a Bluetooth speaker that connected after startup can be found.
        PortAudio only sees devices present when it started, and restarting it closes every stream,
        the microphone's included - so on_refresh (the ears' recover_input) reopens it right after."""
        with self._player_lock:
            for _ in self._player.close():
                pass
            sd._terminate()
            sd._initialize()
            self._player = _Player(RATE, find_output(self.output))
        if getattr(self, 'on_refresh', None):
            try:
                self.on_refresh()
            except Exception as exc:  # the speaker must still switch while the pinned microphone is unplugged
                print(f"(Microphone not reopened: {exc})", flush=True)

    @contextlib.contextmanager
    def through(self, name: str):
        """Speak through another output for one turn (greetings on the Bose), then switch back.
        Yields False and stays put when that device isn't connected."""
        previous = self.output
        if find_output(name) is None:
            self.refresh_outputs()
        if find_output(name) is None:
            print(f"(Speaker '{name}' not connected - staying on {previous or 'the default output'})", flush=True)
            yield False
            return
        print(f"(Speaking through {self.set_output(name)})", flush=True)
        self._player.play(np.zeros(int(RATE * 0.4), dtype=np.float32))  # Bluetooth clips the first moment
        try:
            yield True
        finally:
            self.wait()
            self.set_output(previous)

    def test_outputs(self) -> list[tuple[int, str]]:
        """Say "This is speaker number N" through each output in turn."""
        devices = output_devices()
        for n, (index, _) in enumerate(devices, 1):
            samples, _ = self.kokoro.create(f"This is speaker number {n}.", voice=self.voice, speed=self.speed, lang="en-gb")
            sd.play(samples.astype(np.float32), RATE, device=index, blocking=True)
        return devices

    @property
    def engine(self) -> str:
        if getattr(self, "studio", None) is not None:
            return "voicestudio"
        if getattr(self, "local", None) is not None:
            return 'qwen'
        return "elevenlabs" if self.eleven else "kokoro"

    def _start_elevenlabs(self) -> bool:
        if KOKORO_ONLY:
            return False
        key = os.getenv("ELEVENLABS_API_KEY", "").strip()
        if not key:
            return False
        self.eleven = ElevenLabsEngine(
            key,
            os.getenv("ELEVENLABS_VOICE_ID", "JBFqnCBsd6RMkjVDRZzb").strip(),  # "George", a premade British voice
            os.getenv("ELEVENLABS_MODEL", "eleven_flash_v2_5").strip(),
            self.speed,
        )
        self._eleven_failures = 0
        return True

    def _start_voicestudio(self, profile: str = ""):
        from voicestudio_voice import VoiceStudioEngine
        self.studio = VoiceStudioEngine(self.speed, profile)
        self._studio_failures = 0

    @property
    def choice(self) -> str:
        """The picker id of the current voice, e.g. "voicestudio:27c8e8a9" or "kokoro"."""
        studio = getattr(self, "studio", None)
        if studio is not None:
            return f"voicestudio:{studio.profile}"
        return self.engine

    def switch_engine(self, engine: str) -> str:
        """Switch voice engine while running (see ENGINES, or "voicestudio:<profile id>").
        Returns the engine now in use."""
        engine, _, profile = engine.partition(":")
        if engine not in ENGINES:
            raise ValueError('Unknown voice engine.')
        studio = getattr(self, "studio", None)
        if engine == "voicestudio" and studio is not None and profile and profile != studio.profile:
            studio.profile = profile  # another VoiceStudio voice: same engine, takes effect next sentence
            self._studio_failures = 0
            threading.Thread(target=self._warm_studio, daemon=True).start()
            return engine
        if engine == self.engine:
            return engine
        local = getattr(self, 'local', None)
        if engine != 'qwen' and local is not None:
            local.cancel()
            self.local = None
        if engine != 'voicestudio':
            self.studio = None
        if engine != 'elevenlabs':
            self.eleven = None
        if engine == 'qwen':
            import qwen_voice
            self.local = qwen_voice.create()
        elif engine == 'voicestudio':
            self._start_voicestudio(profile)
            threading.Thread(target=self._warm_studio, daemon=True).start()
        elif engine == 'elevenlabs':
            self._start_elevenlabs()
        return self.engine

    def _drop_elevenlabs(self, reason: str):
        print(f"(ElevenLabs voice unavailable: {reason} - switching to Kokoro)", flush=True)
        hud.emit("error", text=f"ElevenLabs voice unavailable: {reason}")
        self.eleven = None

    def _eleven_failed(self, reason: str):
        """A one-off failure: use Kokoro for this sentence; give up after three in a row."""
        self._eleven_failures += 1
        if self._eleven_failures >= 3:
            self._drop_elevenlabs(reason)
        else:
            print(f"(ElevenLabs: {reason} - using Kokoro for this sentence)", flush=True)

    def _render(self, text: str):
        """Yield audio pieces for `text` from the chosen engine, falling back to Kokoro."""
        studio = getattr(self, "studio", None)
        if studio is not None and not getattr(self, "_studio_reopening", False):
            from voicestudio_voice import VoiceStudioError
            try:
                started = time.monotonic()
                samples = studio.render(SOUND_TAGS.sub(' ', text).strip(), reply_language.voice_code(self.language))
                print(f'(VoiceStudio generated {len(samples) / RATE:.1f}s audio in {time.monotonic() - started:.1f}s)', flush=True)
                self._studio_failures = 0
                if len(samples):
                    yield samples
                return
            except VoiceStudioError as e:
                self._studio_failures += 1
                print(f"(VoiceStudio: {e} - using Kokoro for this sentence)", flush=True)
                if self._studio_failures == 1:
                    hud.emit("error", text=f"VoiceStudio voice unavailable: {e}. Using Kokoro.")
                    # It may have been closed since startup: reopen it, and speak with Kokoro until it is ready
                    # instead of waiting on the dead connection every sentence.
                    self._studio_reopening = True
                    threading.Thread(target=self._reopen_studio, daemon=True).start()
        if self.local is not None:
            started = time.monotonic()
            self.local.language = reply_language.QWEN.get(self.language, "")
            samples = self.local.render(SOUND_TAGS.sub(' ', text).strip())
            print(f'(Qwen generated {len(samples) / RATE:.1f}s audio in {time.monotonic() - started:.1f}s)', flush=True)
            if len(samples):
                yield samples
            return
        el = self.eleven
        if el:
            started = False
            try:
                for piece in el.stream(text):
                    started = True
                    yield piece
                self._eleven_failures = 0
                return
            except ElevenLabsError as e:
                if e.status in (401, 402, 403) or "quota" in str(e).lower():
                    self._drop_elevenlabs(str(e))  # bad key or out of credits: stop trying this session
                else:
                    self._eleven_failed(str(e))
            except requests.RequestException as e:
                self._eleven_failed(f"network error {type(e).__name__}")
            if started:
                return  # half a sentence already played; don't repeat it in another voice
        text = SOUND_TAGS.sub(" ", text).strip()
        samples, _ = self.kokoro.create(text, voice=self.voice, speed=self.speed, lang="en-gb")
        yield samples.astype(np.float32)

    def say(self, text: str, shown: str = ""):
        """Queue text to be spoken. Returns immediately. `shown` is the fuller text for the screen, if different.

        Long text is queued sentence by sentence: voice engines drift and sound rough on very long passages,
        and stop() can then cut in between sentences."""
        text = clean_for_speech(text, english=not self.language)
        if not text:
            return
        runtime_metrics.mark('first_text')
        print(f"JARVIS: {shown or text}", flush=True)
        hud.emit("jarvis", text=shown or text)
        pieces = sentences(text) if len(text) > MAX_CHUNK_CHARS else [text]
        with self._lock:
            if self._pending == 0:
                hud.emit("state", state="speaking")
            self._pending += len(pieces)
            self._idle.clear()
            for piece in pieces:
                self._text_q.put((self._gen, piece))

    def synthesize(self, text: str) -> np.ndarray:
        """Render text to one float32 array at RATE without playing it (e.g. a Telegram voice note)."""
        text = clean_for_speech(text)
        pieces = list(self._timed_render(text)) if text else []
        return np.concatenate(pieces).astype(np.float32) if pieces else np.zeros(0, np.float32)

    def synthesize_kokoro(self, text: str, voice: str) -> np.ndarray:
        """Render text in a named Kokoro voice (e.g. the phone's FRIDAY), whatever the main engine is."""
        text = SOUND_TAGS.sub(" ", clean_for_speech(text)).strip()
        if not text:
            return np.zeros(0, np.float32)
        samples, _ = self.kokoro.create(text, voice=voice, speed=self.speed, lang="en-gb")
        return samples.astype(np.float32)

    def chime(self):
        """Play the "listening" chime right away."""
        self._play(self._chime)

    def alarm(self, rounds: int = 4):
        """Play the wake-up tone; speech queued after it plays once it ends."""
        self._play(_alarm(rounds))

    def stop(self):
        """Stop talking immediately and drop everything queued."""
        with self._lock:
            self._gen += 1
            while True:
                try:
                    self._text_q.get_nowait()
                except queue.Empty:
                    break
            self._player.clear()
            self._pending = 0
            self._idle.set()
        # Playback is stopped immediately. Let in-flight local synthesis finish
        # and discard it via _gen, retaining the costly Qwen model for the next turn.
        # Explicit engine switches and process shutdown still unload the worker.

    def wait(self):
        """Block until everything queued has finished playing."""
        while not self._idle.wait(0.1):
            # A stopped/failed PortAudio stream can never deliver its completion
            # callback. This is a device-state check, not a speech time limit.
            with self._player_lock:
                active = voice_health.stream_active(self._player._stream)
            if not active:
                voice_health.output_failed()
                self.stop()
                return

    @property
    def level(self) -> float:
        return self._player.level

    def _done(self, count: int, gen: int):
        with self._lock:
            if gen != self._gen:
                return  # stop() already reset the count
            self._pending -= count
            if self._pending <= 0:
                self._pending = 0
                self._idle.set()

    def _synth_worker(self):
        while True:
            # Process one sentence at a time. Draining the queue here could
            # swallow a new turn arriving just after stop() changed generation.
            gen, text = self._text_q.get()
            count = 1
            if gen != self._gen:
                continue
            try:
                # Hold back one piece so the last one can get a fade-out
                held, first = None, True
                for piece in self._timed_render(text):
                    if gen != self._gen:
                        break
                    if held is not None:
                        self._play_current(self._shape(held, first, False), gen)
                        first = False
                    held = piece
                if gen != self._gen:
                    continue
                if held is not None:
                    self._play_current(self._shape(held, first, True), gen)
                self._play_current(self._pause, gen, lambda c=count, g=gen: self._done(c, g))
            except Exception as e:  # never let one bad chunk kill the voice
                voice_health.output_failed()
                print(f"(voice error: {e})", flush=True)
                self._done(count, gen)

    def _timed_render(self, text):
        with runtime_metrics.work('synthesis'):
            yield from self._render(text)

    def recover_output(self):
        """Drop stale speech and reopen the selected output (default if disconnected)."""
        self.stop()
        wanted = getattr(self, 'output', '')
        device = find_output(wanted)
        if wanted and device is None:  # the chosen speaker dropped: say where the voice really is, and come back
            self.wanted_output, self.output = wanted, ""
        new = _Player(RATE, device)
        with self._player_lock:
            old, self._player = self._player, new
            try:
                old.close()
            except Exception:
                pass
        voice_health.output_recovered()
        return 'Output reconnected: ' + new.device_name

    def _shape(self, samples: np.ndarray, fade_in: bool, fade_out: bool) -> np.ndarray:
        n = len(self._fade)
        if len(samples) > 2 * n:
            samples = samples.copy()
            if fade_in:
                samples[:n] *= self._fade
            if fade_out:
                samples[-n:] *= self._fade[::-1]
        return samples
