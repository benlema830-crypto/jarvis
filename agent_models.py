"""Which model an agent runs on. Jarvis chooses per task; this is the menu and the plumbing.

  opus    Claude Opus 5.5 on the owner's Claude plan. The default: most work goes here.
  fable   Claude Fable 5.2, the most capable. For the biggest and hardest jobs: a large build, a deep
          investigation, something Opus got stuck on. Slower, and it uses more of the plan.
  sonnet  Claude Sonnet 5.5. Routine, well-defined jobs where a quicker answer is worth more than depth.
  haiku   Claude Haiku 5.5. One-step chores.
  codex   Codex on the owner's ChatGPT plan. Runs inside Codex's sandbox, and can take a message while it works.
          For when the owner asks for it, for code that shouldn't be trusted, or when the Claude plan limit is hit.
  local   A model on this PC (Ollama, 127.0.0.1:11435), driven by Claude Code. Free, private and offline, but far
          slower and weaker: small jobs only, and only when the owner asks for local.
  uncensored  abliteration.ai's Large v2 (GLM-5.3 with its refusals removed), driven by Claude Code. Added
          2026-11-23 at the owner's request. The one choice here that costs money: it spends the owner's prepaid
          abliteration.ai credit ($3 per million tokens in, $5 out), and the task leaves this PC for their
          servers. Only when the owner asks for it by name, and never for work queued while they are away.

Effort is separate: low for small jobs, medium for ordinary ones, high for big or stubborn ones. Left blank,
the effort learned from how similar tasks went is used (task_effort.py).

Fable has two more jobs besides running a single hard task. It can lead a parallel job (parallel.py): it plans
the work, checks the reports, sends agents out again if the job isn't finished, and combines the reports, while
cheaper models do the parts. And it can run a job queued for while the owner is away (away_jobs.py).

Away jobs (queued for while the owner is gone) always use Codex: nobody is there to answer a question, so they
need its sandbox. The owner's preference "agent_model" changes the default choice.
None of the others can spend API credits: the Claude choices use the Claude Code sign-in, and the local one never
leaves this PC.

The abliteration.ai key is kept the way the OpenAI key is (openai_api.py): encrypted for this Windows account in
data/abliteration-key.dpapi, saved by scripts/save_abliteration_key.py, never in Jarvis's environment and never
in a saved session. terminal.py adds it to the one Claude Code run that needs it.

uncensored_status() is the live sentence about it that Jarvis is given each turn (self_state.py): whether the key
is saved and the credit left. He can't look at the key file himself, and on 2026-11-23 he told the owner to set
it up, going by an old report, minutes after they had.
"""
import base64
import json
import threading
import time
import urllib.request
from pathlib import Path

import preferences

DEFAULT = "opus"
CLAUDE = {"opus": "claude-opus-5-5", "fable": "claude-fable-5-2", "sonnet": "claude-sonnet-5-5",
          "haiku": "claude-haiku-5-5"}
CHOICES = (*CLAUDE, "codex", "local", "uncensored")
EFFORTS = ("low", "medium", "high")
LOCAL_URL = "http://127.0.0.1:11435"
LOCAL_BASE = "qwen3.5:9b-q8_0"     # the model downloaded on 2026-11-04
LOCAL_AGENT = "qwen3.5-agent"      # the same weights with room for an agent's instructions and tools
LOCAL_CONTEXT = 32768              # at Ollama's default (4096) it lost the task and just said hello
UNCENSORED_URL = "https://api.abliteration.ai"
# Claude Code doesn't know this model, so it assumes a million-token window (seen in the first real run,
# 2026-11-23). UNCENSORED_WINDOW is where it is told to tidy up instead, so one long job can't re-send a
# million tokens a turn at $3 a million.
UNCENSORED_MODEL = "abliterated-model-large-v2"
UNCENSORED_WINDOW = "200000"
CREDIT_SECONDS = 120               # how long a read of the prepaid balance is trusted
_credit = {"at": 0.0, "left": None, "busy": False}
UNCENSORED_STORE = Path(__file__).resolve().parent / "data" / "abliteration-key.dpapi"
# What people say, mapped to a choice. Anything else is refused with the list, never guessed.
ALIASES = {"": "", "auto": "", "default": "", "claude": "opus", "opus 5.5": "opus", "claude opus": "opus",
           "claude-opus-5-5": "opus", "sonnet 5.5": "sonnet", "claude sonnet": "sonnet", "claude-sonnet-5-5": "sonnet",
           "fable 5.2": "fable", "claude fable": "fable", "claude-fable-5-2": "fable", "mythos": "fable",
           "haiku 5.5": "haiku", "claude haiku": "haiku", "claude-haiku-5-5": "haiku", "gpt": "codex", "chatgpt": "codex",
           "openai": "codex", "qwen": "local", "ollama": "local", "offline": "local", "local model": "local",
           "abliteration": "uncensored", "abliteration.ai": "uncensored", "abliterated": "uncensored",
           "uncensored cloud": "uncensored", "large v2": "uncensored", "glm": "uncensored"}
WORDS = {"opus": "Claude Opus 5.5", "fable": "Claude Fable 5.2", "sonnet": "Claude Sonnet 5.5", "haiku": "Claude Haiku 5.5", "codex": "Codex",
         "local": "the local model", "uncensored": "the uncensored cloud model"}


def default_choice() -> str:
    value = str(preferences.read().get("agent_model", DEFAULT)).strip().lower()
    return value if value in CHOICES else DEFAULT


def _local(path, payload=None, timeout=5):
    request = urllib.request.Request(LOCAL_URL + path, data=json.dumps(payload).encode() if payload is not None else None,
                                     headers={"Content-Type": "application/json"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # this PC only, never via a proxy
    with opener.open(request, timeout=timeout) as response:
        return json.loads(response.read() or b"{}")


def local_ready() -> str:
    """"" when the local agent model can be used; otherwise the reason, in plain words. Makes the large-context
    copy of the model the first time (no download: it reuses the weights already on disk)."""
    try:
        names = {m.get("name", "").removesuffix(":latest") for m in _local("/api/tags").get("models", [])}
    except (OSError, ValueError):
        return "the local model service isn't running (start-local-model.bat starts it)"
    if LOCAL_AGENT in names:
        return ""
    if LOCAL_BASE not in names:
        return f"the local model {LOCAL_BASE} isn't installed"
    try:
        _local("/api/create", {"model": LOCAL_AGENT, "from": LOCAL_BASE, "parameters": {"num_ctx": LOCAL_CONTEXT},
                               "stream": False}, timeout=120)
    except (OSError, ValueError):
        return "the local model couldn't be prepared"
    return ""


def release_local() -> bool:
    """Unload the local model from the graphics card once its job is done. It takes about 10 GB of the 16, which
    the voice and speech recognition share; left loaded (Ollama keeps it five minutes) it squeezes them."""
    try:
        _local("/api/generate", {"model": LOCAL_AGENT, "keep_alive": 0}, timeout=15)
        return True
    except (OSError, ValueError):
        return False


def uncensored_key() -> str:
    """The saved abliteration.ai key, or "" when there isn't one this Windows account can read."""
    import testing_guard
    if testing_guard.under_test():
        return ""  # a test supplies a fake: nothing in a test run may reach a paid service
    try:
        import win32crypt
        return win32crypt.CryptUnprotectData(base64.b64decode(UNCENSORED_STORE.read_bytes()), None, None, None, 0)[1].decode()
    except Exception:
        return ""


def save_uncensored_key(key: str) -> None:
    import win32crypt
    UNCENSORED_STORE.parent.mkdir(parents=True, exist_ok=True)
    UNCENSORED_STORE.write_bytes(base64.b64encode(
        win32crypt.CryptProtectData(key.encode(), "JARVIS abliteration.ai", None, None, None, 0)))


def _refresh_credit(key):
    try:
        request = urllib.request.Request(UNCENSORED_URL + "/v1/credits",
                                         headers={"Authorization": f"Bearer {key}", "User-Agent": "jarvis"})
        with urllib.request.urlopen(request, timeout=8) as response:
            data = json.loads(response.read())["data"]
        _credit["left"] = float(data["total_credits"]) - float(data["total_usage"])
    except Exception:
        _credit["left"] = None  # unknown is said as unknown, never as the last number
    _credit.update(at=time.time(), busy=False)


def _credit_left(key):
    """Dollars of prepaid credit left as last read, or None. Never waits: a stale number is refreshed in the
    background, so a turn is not held up by their server."""
    if time.time() - _credit["at"] > CREDIT_SECONDS and not _credit["busy"]:
        _credit["busy"] = True
        threading.Thread(target=_refresh_credit, args=(key,), daemon=True).start()
    return _credit["left"]


def credit_changed():
    """The credit was just spent from (uncensored_brain.py), so the next read asks their server again."""
    _credit["at"] = 0.0


def uncensored_status() -> str:
    """One live sentence for Jarvis about the uncensored cloud model: usable or not, and the credit left."""
    if not UNCENSORED_STORE.exists():
        return ("The uncensored cloud model is not set up: no abliteration.ai key is saved on this PC. The owner "
                "saves one by running scripts/save_abliteration_key.py; no restart is needed after that.")
    key = uncensored_key()
    if not key:
        return ("The uncensored cloud model can't be used: an abliteration.ai key file is saved but can't be "
                "read. The owner saves it again with scripts/save_abliteration_key.py.")
    left = _credit_left(key)
    if left is not None and left < 0.01:
        return ("The uncensored cloud model's key is saved, but its prepaid credit is used up. The owner tops it "
                "up at abliteration.ai; nothing else is needed.")
    money = f" and ${left:.2f} of prepaid credit is left" if left is not None else ""
    return (f"The uncensored cloud model (abliteration.ai Large v2) is ready to use now: its key is saved{money}. "
            "It needs no setup and no restart, so never send the owner to do either. If they ask whether it "
            "works, say it is ready; if they want it tried, run a small agent job on it yourself (about five "
            "cents) rather than asking them to word a request.")


def backend(choice) -> str:
    """"local" or "uncensored" for the choices that answer from their own address, "" for the owner's plans.
    A conversation never carries over between two of these: each would be handed the other's history."""
    return choice if choice in ("local", "uncensored") else ""


def resolve(model: str = "", effort: str = "") -> dict:
    """Turn what Jarvis asked for into what to run. Raises ValueError with the choices for anything unknown."""
    said = " ".join(str(model or "").lower().split())
    choice = ALIASES.get(said, said) or default_choice()
    if choice not in CHOICES:
        raise ValueError(f"Unknown agent model '{model}'. Choose one of: {', '.join(CHOICES)}.")
    effort = str(effort or "").strip().lower()
    if effort in ("", "auto", "default", "normal"):
        effort = ""
    elif effort not in EFFORTS:
        raise ValueError(f"Unknown effort '{effort}'. Choose low, medium or high, or leave it blank.")
    plan = {"choice": choice, "words": WORDS[choice], "effort": effort, "env": {},
            "provider": "codex" if choice == "codex" else "claude", "model": CLAUDE.get(choice, "")}
    if choice == "local":
        problem = local_ready()
        if problem:
            raise ValueError(f"The local model can't be used right now: {problem}. Choose another model.")
        plan.update(model=LOCAL_AGENT, effort="",  # effort levels mean nothing to it
                    env={"ANTHROPIC_BASE_URL": LOCAL_URL, "ANTHROPIC_AUTH_TOKEN": "ollama", "ANTHROPIC_API_KEY": "",
                         "NO_PROXY": "127.0.0.1,localhost", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"})
    if choice == "uncensored":
        if not uncensored_key():
            raise ValueError("The uncensored cloud model can't be used: no abliteration.ai key is saved on this PC "
                             "(scripts/save_abliteration_key.py saves one). Choose another model.")
        # No key here: this plan is saved with the session. terminal.py adds it as the run starts. Claude Code's
        # small background requests go to the same model, since abliteration.ai has no Claude models to answer them.
        plan.update(model=UNCENSORED_MODEL, effort="",  # effort levels mean nothing to it
                    env={"ANTHROPIC_BASE_URL": UNCENSORED_URL, "ANTHROPIC_API_KEY": "",
                         "ANTHROPIC_DEFAULT_OPUS_MODEL": UNCENSORED_MODEL, "ANTHROPIC_DEFAULT_SONNET_MODEL": UNCENSORED_MODEL,
                         "ANTHROPIC_DEFAULT_HAIKU_MODEL": UNCENSORED_MODEL, "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
                         "CLAUDE_CODE_AUTO_COMPACT_WINDOW": UNCENSORED_WINDOW})
    return plan


def spoken(plan) -> str:
    """"Claude Opus 5.5, high effort" for the start message and the report."""
    return plan["words"] + (f", {plan['effort']} effort" if plan.get("effort") else "")
