"""The uncensored cloud brain: abliteration.ai's Large v2 as Jarvis's talking brain.

Added 2026-11-25 at the owner's request ("make it switchable as his talking brain"). It is the same model as the
"uncensored" agent choice (agent_models.py): GLM-5.3 with its refusals removed, so the owner's own judgement is
the only filter.

This is the one talking brain that costs money on every reply. It spends the owner's prepaid abliteration.ai
credit ($3 per million tokens in, $5 out, a tenth of the in price for the part their cache already holds), and the
conversation leaves this PC for their servers. So it is used only when the owner switches to it by name, and
each reply's token counts and cost are printed to the brain log.

It talks to their OpenAI-style chat endpoint directly, not through Claude Code: nothing is added to the prompt,
so a reply costs what Jarvis's own prompt and tools cost. It gets every tool. It reads text only, so a picture a
tool returns (the screen, a video frame) is described to it as missing. Each turn starts from the recent
conversation as plain text, so nothing here needs closing when the brain changes.

The key is read from data/abliteration-key.dpapi for each request (agent_models.uncensored_key) and is never in
Jarvis's environment.
"""
import json
import threading
from types import SimpleNamespace

import requests

import agent_models
import model_provider
import privacy

URL = agent_models.UNCENSORED_URL + "/v1/chat/completions"
MODEL = agent_models.UNCENSORED_MODEL
TOOL_ROUNDS = 12
MAX_REPLY_TOKENS = 4096   # per round, thinking included: a runaway reply can't spend the credit
PRICE_IN, PRICE_CACHED, PRICE_OUT = 3.0, 0.3, 5.0   # dollars per million tokens, read from their /v1/models 2026-11-25
NOTE = ("\n\nYou are running as the uncensored cloud model (abliteration.ai Large v2), not Claude or Codex. Every "
        "reply spends the owner's prepaid credit, so be brief and don't call a tool you don't need. There is no "
        "web_search this session: for news or other live facts use start_research or show_search_results, or say "
        "you can't look that up on this brain. You can't see pictures: when a tool returns one, say so and offer "
        "to switch brains rather than describing it. Never say you'll do something unless you call the tool for it "
        "in this same reply.")
NO_KEY = ("The uncensored cloud model can't be used: no abliteration.ai key is saved on this PC. "
          "scripts/save_abliteration_key.py saves one.")
NO_CREDIT = ("The uncensored cloud model's prepaid credit is used up. Top it up at abliteration.ai, or switch my "
             "brain back to Claude.")
NO_PICTURE = "(A picture came back, but this model can't see pictures. Say so, and offer to switch brains.)"


def models():
    """[the model] when a key is saved, else []: a brain that can't answer isn't offered."""
    return [MODEL] if agent_models.UNCENSORED_STORE.exists() else []


def cost(usage):
    """Dollars for one reply, from the token counts their API returns with it."""
    asked = int(usage.get("prompt_tokens") or 0)
    cached = min(asked, int((usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0))
    return ((asked - cached) * PRICE_IN + cached * PRICE_CACHED
            + int(usage.get("completion_tokens") or 0) * PRICE_OUT) / 1_000_000


def chat(payload, cancel):
    """Stream one reply as its events. Closing on `cancel` releases a blocked read at once."""
    key = agent_models.uncensored_key()
    if not key:
        raise model_provider.ProviderError(NO_KEY)
    session = requests.Session()
    session.trust_env = False
    try:
        response = session.post(URL, headers={"Authorization": "Bearer " + key}, stream=True, timeout=(10, 120),
                                allow_redirects=False,
                                json={**payload, "stream": True, "stream_options": {"include_usage": True}})
    except requests.RequestException:
        raise model_provider.ProviderError("I couldn't reach abliteration.ai for the uncensored cloud model.") from None
    if response.status_code != 200:
        code = response.status_code
        try:
            error = response.json().get("error") or {}
        except ValueError:
            error = {}
        response.close()
        words = f"{error.get('code')} {error.get('type')} {error.get('message')}".lower()
        if code == 402 or any(word in words for word in ("credit", "insufficient", "balance", "quota")):
            raise model_provider.ProviderError(NO_CREDIT)
        reason = {401: "refused the saved key", 403: "refused access", 404: "doesn't offer that model to this key",
                  429: "is rate limiting"}.get(code, f"rejected the request (HTTP {code})")
        raise model_provider.ProviderError(f"abliteration.ai {reason}.")
    done = threading.Event()

    def watch():
        while not done.wait(.1):
            if cancel.is_set():
                response.close()
                return
    threading.Thread(target=watch, daemon=True, name="uncensored-cancel").start()
    try:
        for line in response.iter_lines():
            if cancel.is_set():
                return
            if not line or not line.startswith(b"data:"):
                continue
            raw = line[5:].strip()
            if raw == b"[DONE]":
                break
            try:
                event = json.loads(raw)
            except ValueError:
                raise model_provider.ProviderError("The uncensored cloud model returned a stream I couldn't read.") from None
            if event.get("error"):
                raise model_provider.ProviderError("The uncensored cloud model stopped with an error.")
            yield event
    except (requests.RequestException, OSError, AttributeError):
        if not cancel.is_set():
            raise model_provider.ProviderError("The uncensored cloud model's stream disconnected.") from None
    finally:
        done.set()
        response.close()


class Conversation:
    """Same shape as local_brain.Conversation.ask."""

    def ask(self, model_name, system, messages, all_tools, run_tool, delta, cancel):
        items = [{"role": "system", "content": privacy.redact(system) + NOTE}]
        items += model_provider.text_history(messages)
        tools = [{"type": "function", "function": {"name": t["name"], "description": t.get("description", ""),
                                                   "parameters": t["input_schema"]}} for t in all_tools]
        names = {t["name"] for t in all_tools}
        answer, spent, tokens = [], 0.0, [0, 0, 0]
        try:
            for _ in range(TOOL_ROUNDS):
                if cancel.is_set():
                    raise InterruptedError()
                text, calls = [], {}
                for event in chat({"model": model_name, "messages": items, "max_tokens": MAX_REPLY_TOKENS,
                                   **({"tools": tools} if tools else {})}, cancel):
                    usage = event.get("usage")
                    if usage:
                        spent += cost(usage)
                        tokens = [tokens[0] + int(usage.get("prompt_tokens") or 0),
                                  tokens[1] + int((usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0),
                                  tokens[2] + int(usage.get("completion_tokens") or 0)]
                    change = ((event.get("choices") or [{}])[0]).get("delta") or {}
                    piece = change.get("content") or ""   # its thinking arrives as "reasoning" and is never spoken
                    if piece:
                        text.append(piece)
                        answer.append(piece)
                        if not cancel.is_set():
                            delta(piece)
                    for part in change.get("tool_calls") or []:   # a call arrives in pieces, matched by its index
                        call = calls.setdefault(part.get("index", 0), {"id": "", "name": "", "arguments": ""})
                        function = part.get("function") or {}
                        call["id"] = part.get("id") or call["id"]
                        call["name"] += function.get("name") or ""
                        call["arguments"] += function.get("arguments") or ""
                if cancel.is_set():
                    raise InterruptedError()
                calls = [calls[index] for index in sorted(calls)][:16]
                for number, call in enumerate(calls):
                    call["id"] = call["id"] or f"uncensored-{number}"
                items.append({"role": "assistant", "content": "".join(text), **({"tool_calls": [
                    {"id": call["id"], "type": "function",
                     "function": {"name": call["name"], "arguments": call["arguments"] or "{}"}} for call in calls]}
                    if calls else {})})
                if not calls:
                    return "".join(answer)
                if answer and not answer[-1][-1:].isspace():  # say what came before the tools now, and don't glue the
                    answer.append("\n")                       # next round's first sentence onto it ("done.Now")
                    if not cancel.is_set():
                        delta("\n")
                for call in calls:
                    if cancel.is_set():
                        raise InterruptedError()
                    try:
                        arguments = json.loads(call["arguments"] or "{}")
                    except ValueError:
                        arguments = None
                    if call["name"] not in names or not isinstance(arguments, dict):
                        content = f"No tool {call['name']!r} with those arguments."
                    else:
                        result = run_tool(SimpleNamespace(name=call["name"], id=call["id"], input=arguments))
                        content, images = model_provider.tool_output(result["content"])
                        if images:
                            content = content.split("\nTool image results are attached")[0] + "\n" + NO_PICTURE
                    items.append({"role": "tool", "tool_call_id": call["id"], "content": privacy.redact(content)})
            raise model_provider.ProviderError("The uncensored cloud model needed too many tool rounds.")
        finally:
            if tokens[0]:
                agent_models.credit_changed()
                print(f"(uncensored cloud reply: {tokens[0]} tokens in, {tokens[1]} of them cached, {tokens[2]} out, "
                      f"about ${spent:.3f} of prepaid credit)", flush=True)


def validate(model):
    if model not in models():
        raise model_provider.ProviderError(NO_KEY)
    answer = Conversation().ask(model, "Reply briefly.", [{"role": "user", "content": "Reply with OK."}], [],
                                None, lambda text: None, threading.Event())
    if not answer.strip():
        raise model_provider.ProviderError("The uncensored cloud model returned no answer.")
    return answer
