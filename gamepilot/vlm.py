"""The local vision model (Jarvis's own Ollama on 127.0.0.1:11435): a frame and a question in, text out.

    gamepilot\\.venv\\Scripts\\python.exe -m gamepilot.vlm      # times it on a grab of the screen
"""
from __future__ import annotations

import base64
import time

import cv2
import httpx
import numpy as np

OLLAMA = "http://127.0.0.1:11435"
MODEL = "huihui_ai/qwen3.5-abliterated:9b"
_client = httpx.Client(timeout=120)


def encode(frame_bgr: np.ndarray, width: int = 768, quality: int = 80) -> str:
    """Scale to `width` and return base64 JPEG."""
    h, w = frame_bgr.shape[:2]
    if w != width:
        frame_bgr = cv2.resize(frame_bgr, (width, round(h * width / w)), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", frame_bgr, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise RuntimeError("could not encode the frame")
    return base64.b64encode(buf.tobytes()).decode()


def ask(frame_bgr: np.ndarray, prompt: str, *, system: str = "", model: str = MODEL, width: int = 768,
        max_tokens: int = 60, json_mode: bool = False) -> tuple[str, dict]:
    """Returns (text, timing). Timing has total, load, prompt_eval and eval seconds, and token counts."""
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt, "images": [encode(frame_bgr, width)]})
    body = {
        "model": model, "messages": messages, "stream": False, "think": False, "keep_alive": "30m",
        "options": {"num_predict": max_tokens, "temperature": 0.2, "num_ctx": 4096},
    }
    if json_mode:
        body["format"] = "json"
    t0 = time.perf_counter()
    r = _client.post(f"{OLLAMA}/api/chat", json=body)
    r.raise_for_status()
    d = r.json()
    timing = {
        "total": time.perf_counter() - t0,
        "load": d.get("load_duration", 0) / 1e9,
        "prompt_eval": d.get("prompt_eval_duration", 0) / 1e9,
        "eval": d.get("eval_duration", 0) / 1e9,
        "prompt_tokens": d.get("prompt_eval_count", 0),
        "tokens": d.get("eval_count", 0),
    }
    return d["message"]["content"].strip(), timing


def main() -> None:
    from .capture import Grabber

    frame = np.ascontiguousarray(Grabber({"left": 0, "top": 0, "width": 2560, "height": 1440}).grab())
    question = "In one short sentence, what is on this screen?"
    for width in (768, 448):
        for run in range(3):
            text, t = ask(frame, question, width=width, max_tokens=40)
            print(f"width {width} run {run}: total {t['total']:.2f}s (load {t['load']:.2f}, image+prompt {t['prompt_eval']:.2f}, "
                  f"answer {t['eval']:.2f}) prompt tokens {t['prompt_tokens']} out {t['tokens']}")
        print("   says:", text[:140])


if __name__ == "__main__":
    main()
