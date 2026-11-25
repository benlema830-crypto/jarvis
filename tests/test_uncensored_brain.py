import contextlib
import io
import threading
import unittest
from unittest import mock

import agent_models
import model_provider
import uncensored_brain


def tool(name):
    return {"name": name, "description": name, "input_schema": {"type": "object", "properties": {}}}


def said(text):
    return {"choices": [{"delta": {"content": text}}]}


def thought(text):
    return {"choices": [{"delta": {"reasoning": text}}]}


def calling(index, name="", arguments="", call_id=None):
    part = {"index": index, "function": {**({"name": name} if name else {}), "arguments": arguments}}
    return {"choices": [{"delta": {"tool_calls": [{**part, **({"id": call_id} if call_id else {})}]}}]}


def used(asked, cached, out):
    return {"choices": [], "usage": {"prompt_tokens": asked, "completion_tokens": out,
                                     "prompt_tokens_details": {"cached_tokens": cached}}}


class UncensoredBrainTests(unittest.TestCase):
    def ask(self, rounds, tools=(), run_tool=None, messages=None):
        rounds, self.sent, self.spoken = iter(rounds), [], []

        def chat(payload, cancel):
            self.sent.append({**payload, "messages": list(payload["messages"])})
            return next(rounds)
        with mock.patch.object(uncensored_brain, "chat", side_effect=chat), \
                mock.patch.object(agent_models, "credit_changed"), contextlib.redirect_stdout(io.StringIO()) as out:
            answer = uncensored_brain.Conversation().ask(
                "m", "sys", messages or [{"role": "user", "content": "hi"}], list(tools), run_tool,
                self.spoken.append, threading.Event())
        self.printed = out.getvalue()
        return answer

    def test_thinking_is_never_spoken(self):
        answer = self.ask([[thought("They said hi."), said("Hello, "), said("sir.")]])
        self.assertEqual(answer, "Hello, sir.")
        self.assertEqual(self.spoken, ["Hello, ", "sir."])

    def test_a_call_that_arrives_in_pieces_runs_once_with_its_whole_arguments(self):
        run_tool = mock.Mock(return_value={"content": "Opened x"})
        answer = self.ask([
            [said("One moment."), calling(0, "open_app", '{"na', "call_a"), calling(0, arguments='me": "x"}')],
            [said("Opened.")],
        ], [tool("open_app")], run_tool)
        self.assertEqual(answer, "One moment.\nOpened.")
        self.assertEqual(self.spoken, ["One moment.", "\n", "Opened."])
        block = run_tool.call_args[0][0]
        self.assertEqual((block.name, block.id, block.input), ("open_app", "call_a", {"name": "x"}))
        # The second round carries the call and its result back, the way their API expects.
        call, result = self.sent[1]["messages"][-2:]
        self.assertEqual(call["tool_calls"][0]["function"], {"name": "open_app", "arguments": '{"name": "x"}'})
        self.assertEqual(result, {"role": "tool", "tool_call_id": "call_a", "content": "Opened x"})

    def test_two_calls_in_one_reply_both_run_in_order(self):
        run_tool = mock.Mock(return_value={"content": "ok"})
        self.ask([[calling(0, "a", "{}", "c0"), calling(1, "b", "{}", "c1")], [said("Done.")]],
                 [tool("a"), tool("b")], run_tool)
        self.assertEqual([c[0][0].name for c in run_tool.call_args_list], ["a", "b"])

    def test_a_tool_it_was_not_given_or_bad_arguments_is_not_run(self):
        run_tool = mock.Mock()
        self.ask([[calling(0, "format_disk", "{}", "c0"), calling(1, "open_app", "not json", "c1")], [said("Can't.")]],
                 [tool("open_app")], run_tool)
        run_tool.assert_not_called()
        self.assertIn("No tool 'format_disk'", self.sent[1]["messages"][-2]["content"])

    def test_it_gets_every_tool_and_the_whole_recent_conversation(self):
        messages = [{"role": "user", "content": "build a lamp"}, {"role": "assistant", "content": "Building."},
                    {"role": "user", "content": "make it red"}]
        self.ask([[said("Red.")]], [tool("open_app"), tool("queue_away_job")], messages=messages)
        sent = self.sent[0]
        self.assertEqual([t["function"]["name"] for t in sent["tools"]], ["open_app", "queue_away_job"])
        self.assertEqual([m["role"] for m in sent["messages"]], ["system", "user", "assistant", "user"])
        self.assertTrue(sent["messages"][0]["content"].startswith("sys"))
        self.assertIn("prepaid credit", sent["messages"][0]["content"])
        self.assertEqual(sent["max_tokens"], uncensored_brain.MAX_REPLY_TOKENS)

    def test_a_picture_from_a_tool_is_said_to_be_missing_not_sent(self):
        picture = [{"type": "text", "text": "Screenshot taken"},
                   {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "PIXELS"}}]
        self.ask([[calling(0, "look_at_screen", "{}", "c0")], [said("I can't see it.")]], [tool("look_at_screen")],
                 mock.Mock(return_value={"content": picture}))
        result = self.sent[1]["messages"][-1]["content"]
        self.assertIn("Screenshot taken", result)
        self.assertIn("can't see pictures", result)
        self.assertNotIn("PIXELS", str(self.sent[1]))

    def test_too_many_tool_rounds_ends_the_turn(self):
        endless = [[calling(0, "a", "{}", "c")] for _ in range(uncensored_brain.TOOL_ROUNDS)]
        with self.assertRaises(model_provider.ProviderError):
            self.ask(endless, [tool("a")], mock.Mock(return_value={"content": "ok"}))

    def test_each_reply_prints_what_it_cost(self):
        self.ask([[said("Hi."), used(30000, 0, 100)]])
        self.assertIn("30000 tokens in, 0 of them cached, 100 out, about $0.090", self.printed)
        self.assertAlmostEqual(uncensored_brain.cost(used(30000, 29000, 100)["usage"]), 0.0122)

    def test_offered_only_when_a_key_is_saved(self):
        with mock.patch.object(agent_models, "UNCENSORED_STORE", mock.Mock(exists=lambda: False)):
            self.assertEqual(uncensored_brain.models(), [])
            with self.assertRaises(model_provider.ProviderError):
                uncensored_brain.validate(uncensored_brain.MODEL)
        with mock.patch.object(agent_models, "UNCENSORED_STORE", mock.Mock(exists=lambda: True)):
            self.assertEqual(uncensored_brain.models(), [agent_models.UNCENSORED_MODEL])


class RequestTests(unittest.TestCase):
    def reply(self, status, body=None, lines=()):
        response = mock.Mock(status_code=status, json=mock.Mock(return_value=body or {}))
        response.iter_lines.return_value = list(lines)
        return response

    def events(self, response, key="k"):
        with mock.patch.object(agent_models, "uncensored_key", return_value=key), \
                mock.patch.object(uncensored_brain.requests.Session, "post", return_value=response) as post:
            found = list(uncensored_brain.chat({"model": "m", "messages": []}, threading.Event()))
        return found, post

    def test_no_saved_key_never_reaches_the_network(self):
        with self.assertRaises(model_provider.ProviderError) as caught:
            self.events(self.reply(200), key="")
        self.assertEqual(str(caught.exception), uncensored_brain.NO_KEY)

    def test_the_stream_is_read_and_usage_is_asked_for(self):
        found, post = self.events(self.reply(200, lines=[b'data: {"choices": [{"delta": {"content": "Hi"}}]}', b"",
                                                         b": keep-alive", b"data: [DONE]", b'data: {"late": 1}']))
        self.assertEqual(found, [{"choices": [{"delta": {"content": "Hi"}}]}])
        sent = post.call_args.kwargs
        self.assertEqual(sent["headers"], {"Authorization": "Bearer k"})
        self.assertEqual((sent["json"]["stream"], sent["json"]["stream_options"]), (True, {"include_usage": True}))

    def test_spent_credit_and_a_refused_key_are_said_in_plain_words(self):
        for status, body, expected in (
                (402, {}, uncensored_brain.NO_CREDIT),
                (429, {"error": {"code": "insufficient_credits"}}, uncensored_brain.NO_CREDIT),
                (401, {"error": {"code": "invalid_api_key"}}, "abliteration.ai refused the saved key."),
                (500, {}, "abliteration.ai rejected the request (HTTP 500).")):
            with self.subTest(status=status), self.assertRaises(model_provider.ProviderError) as caught:
                self.events(self.reply(status, body))
            self.assertEqual(str(caught.exception), expected)


class ProviderTests(unittest.TestCase):
    def test_it_is_a_brain_that_is_validated_before_use(self):
        self.assertIn("uncensored", model_provider.PROVIDERS)
        with mock.patch.object(uncensored_brain, "validate") as validate:
            model_provider.Selection()._validate({"provider": "uncensored", "model": "m"})
        validate.assert_called_once_with("m")
        with mock.patch.object(uncensored_brain, "validate", side_effect=RuntimeError("secret detail")), \
                self.assertRaises(model_provider.ProviderError) as caught:
            model_provider.Selection()._validate({"provider": "uncensored", "model": "m"})
        self.assertNotIn("secret", str(caught.exception))

    def switch(self, words, cloud=("abliterated-model-large-v2",)):
        import tools
        models = {"claude_code": ["claude-opus-5-5"], "codex": ["gpt-test"], "local": ["qwen-local"],
                  "uncensored": list(cloud)}
        selection = mock.Mock()
        selection.snapshot.return_value = {"active": {"provider": "claude_code", "model": "claude-opus-5-5"},
                                           "models": models}
        with mock.patch.object(model_provider, "SELECTION", selection):
            reply = tools.switch_model(words)
        return selection.request.call_args[0][0], reply

    def test_asking_for_uncensored_switches_to_the_cloud_model_and_says_it_costs(self):
        for words in ("uncensored", "the uncensored model", "abliteration", "go unfiltered"):
            with self.subTest(words=words):
                asked, reply = self.switch(words)
                self.assertEqual(asked, {"provider": "uncensored", "model": "abliterated-model-large-v2"})
                self.assertIn("spends the prepaid", reply)

    def test_local_words_still_mean_the_free_model_on_this_pc(self):
        for words in ("local", "go offline", "the local uncensored model", "qwen"):
            with self.subTest(words=words):
                self.assertEqual(self.switch(words)[0], {"provider": "local", "model": "qwen-local"})

    def test_uncensored_means_the_local_model_when_no_key_is_saved(self):
        self.assertEqual(self.switch("uncensored", cloud=())[0], {"provider": "local", "model": "qwen-local"})

    def test_other_brains_are_matched_as_before(self):
        self.assertEqual(self.switch("opus")[0], {"provider": "claude_code", "model": "claude-opus-5-5"})

    def test_a_reply_makes_the_next_credit_read_fresh(self):
        with mock.patch.dict(agent_models._credit, {"at": 9e12, "left": 0.5, "busy": False}):
            agent_models.credit_changed()
            self.assertEqual(agent_models._credit["at"], 0.0)


if __name__ == "__main__":
    unittest.main()
