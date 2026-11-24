"""Jarvis chooses the model for each agent job: Claude Opus 5.5 by default, others when the job calls for it."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import agent_models
import agent_sessions as sessions
import terminal


class ResolveTest(unittest.TestCase):
    def setUp(self):
        self.settings = {}
        patcher = mock.patch.object(agent_models.preferences, "read", lambda: dict(self.settings))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_blank_means_claude_opus_on_the_plan(self):
        plan = agent_models.resolve()
        self.assertEqual((plan["choice"], plan["provider"], plan["model"], plan["effort"], plan["env"]),
                         ("opus", "claude", "claude-opus-5-5", "", {}))
        self.assertEqual(agent_models.spoken(plan), "Claude Opus 5.5")

    def test_each_choice_and_effort(self):
        self.assertEqual(agent_models.resolve("sonnet", "low")["model"], "claude-sonnet-5-5")
        self.assertEqual(agent_models.resolve("haiku")["model"], "claude-haiku-5-5")
        codex = agent_models.resolve("codex", "high")
        self.assertEqual((codex["provider"], codex["model"], codex["effort"]), ("codex", "", "high"))
        self.assertEqual(agent_models.spoken(codex), "Codex, high effort")

    def test_what_people_say_is_understood(self):
        for said, choice in (("Claude", "opus"), ("Opus 5.5", "opus"), ("claude-sonnet-5-5", "sonnet"),
                             ("ChatGPT", "codex"), ("GPT", "codex"), ("auto", "opus"), ("default", "opus")):
            self.assertEqual(agent_models.resolve(said)["choice"], choice, said)
        self.assertEqual(agent_models.resolve("opus", "normal")["effort"], "")

    def test_unknown_models_and_efforts_are_refused_with_the_choices(self):
        with self.assertRaisesRegex(ValueError, "opus, fable, sonnet, haiku, codex, local"):
            agent_models.resolve("gemini")
        with self.assertRaisesRegex(ValueError, "low, medium or high"):
            agent_models.resolve("opus", "maximum")

    def test_the_owner_can_change_the_default(self):
        self.settings = {"agent_model": "codex"}
        self.assertEqual(agent_models.resolve()["choice"], "codex")
        self.settings = {"agent_model": "something else"}
        self.assertEqual(agent_models.resolve()["choice"], "opus")

    def test_local_runs_claude_code_against_this_pc_only(self):
        with mock.patch.object(agent_models, "local_ready", return_value=""):
            plan = agent_models.resolve("local", "high")
        self.assertEqual((plan["provider"], plan["model"], plan["effort"]), ("claude", agent_models.LOCAL_AGENT, ""))
        self.assertEqual(plan["env"]["ANTHROPIC_BASE_URL"], "http://127.0.0.1:11435")
        self.assertEqual(plan["env"]["ANTHROPIC_API_KEY"], "")   # never a real key, never the internet

    def test_local_that_is_not_ready_says_why_instead_of_falling_back(self):
        with mock.patch.object(agent_models, "_local", side_effect=OSError()):
            with self.assertRaisesRegex(ValueError, "isn't running"):
                agent_models.resolve("local")
        with mock.patch.object(agent_models, "_local", return_value={"models": [{"name": "other:latest"}]}):
            with self.assertRaisesRegex(ValueError, "isn't installed"):
                agent_models.resolve("local")

    def test_uncensored_runs_claude_code_against_abliteration_and_the_plan_never_holds_the_key(self):
        with mock.patch.object(agent_models, "uncensored_key", return_value="ak_secret"):
            for said in ("uncensored", "Abliteration", "abliteration.ai", "uncensored cloud", "GLM"):
                plan = agent_models.resolve(said, "high")
                self.assertEqual((plan["choice"], plan["provider"], plan["model"], plan["effort"]),
                                 ("uncensored", "claude", "abliterated-model-large-v2", ""), said)
        self.assertEqual(plan["env"]["ANTHROPIC_BASE_URL"], "https://api.abliteration.ai")
        self.assertEqual(plan["env"]["ANTHROPIC_DEFAULT_HAIKU_MODEL"], "abliterated-model-large-v2")
        self.assertNotIn("ak_secret", json.dumps(plan))   # the plan is saved with the session: no key in it
        self.assertEqual(agent_models.spoken(plan), "the uncensored cloud model")
        # Claude Code assumes a million-token window for a model it doesn't know: it is told where to tidy up.
        self.assertEqual(plan["env"]["CLAUDE_CODE_AUTO_COMPACT_WINDOW"], "200000")

    def test_uncensored_status_says_what_is_true_now_without_naming_the_key(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Path(folder) / "key.dpapi"
            with mock.patch.object(agent_models, "UNCENSORED_STORE", store):
                self.assertIn("not set up", agent_models.uncensored_status())
                store.write_bytes(b"x")
                self.assertIn("can't be read", agent_models.uncensored_status())   # under test the key is never read
                with mock.patch.object(agent_models, "uncensored_key", return_value="ak_secret"):
                    with mock.patch.object(agent_models, "_credit_left", return_value=0.946):
                        ready = agent_models.uncensored_status()
                    with mock.patch.object(agent_models, "_credit_left", return_value=None):
                        unknown = agent_models.uncensored_status()
                    with mock.patch.object(agent_models, "_credit_left", return_value=0.0):
                        empty = agent_models.uncensored_status()
        self.assertIn("ready to use now", ready)
        self.assertIn("$0.95 of prepaid credit is left", ready)
        self.assertIn("no restart", ready)
        self.assertIn("ready to use now", unknown)
        self.assertNotIn("$", unknown)   # an unread balance is left out, not guessed
        self.assertIn("credit is used up", empty)
        self.assertNotIn("ak_secret", ready + unknown + empty)

    def test_the_credit_balance_never_holds_up_a_turn(self):
        with mock.patch.dict(agent_models._credit, {"at": 0.0, "left": 0.5, "busy": False}), \
                mock.patch.object(agent_models.threading, "Thread") as thread:
            self.assertEqual(agent_models._credit_left("ak_secret"), 0.5)   # the last read, straight away
            thread.assert_called_once()                                    # and a fresh read started behind it
            agent_models._credit_left("ak_secret")
            thread.assert_called_once()                                    # not a second one while that runs

    def test_uncensored_without_a_saved_key_says_so_instead_of_falling_back(self):
        with self.assertRaisesRegex(ValueError, "no abliteration.ai key is saved"):
            agent_models.resolve("uncensored")   # under test the real key is never read

    def test_only_local_and_uncensored_have_their_own_address(self):
        self.assertEqual([agent_models.backend(c) for c in ("opus", "fable", "codex", "local", "uncensored", "")],
                         ["", "", "", "local", "uncensored", ""])

    def test_local_copy_with_room_for_instructions_is_made_once_from_the_weights_on_disk(self):
        calls = []

        def api(path, payload=None, timeout=5):
            calls.append((path, payload))
            return {"models": [{"name": agent_models.LOCAL_BASE}]} if path == "/api/tags" else {"status": "success"}
        with mock.patch.object(agent_models, "_local", api):
            self.assertEqual(agent_models.local_ready(), "")
        self.assertEqual(calls[1][0], "/api/create")
        self.assertEqual(calls[1][1]["from"], agent_models.LOCAL_BASE)
        self.assertEqual(calls[1][1]["parameters"], {"num_ctx": 32768})
        with mock.patch.object(agent_models, "_local", return_value={"models": [{"name": agent_models.LOCAL_AGENT + ":latest"}]}) as api:
            self.assertEqual(agent_models.local_ready(), "")
            api.assert_called_once()   # already there: nothing is created again


class DispatchTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.settings = {}
        self.ran = []
        test = self

        def run(worker, task, session):  # stands in for a real Claude Code run
            test.ran.append({"model": worker.model, "effort": worker.fixed_effort, "env": dict(worker.env_extra),
                             "resume": session, "research": worker.research})
            worker.session_id = session or "claude-session"
            worker.on_done({"ok": True, "report": "Done."})
        for patch in (mock.patch("preferences.PATH", self.root / "preferences.json"),
                      mock.patch.object(agent_models.preferences, "read", lambda: dict(self.settings)),
                      mock.patch.object(sessions, "STORE", self.root / "sessions.json"),
                      mock.patch.object(sessions.working_memory, "SESSIONS", self.root / "sessions.json"),
                      mock.patch.object(sessions.working_memory, "PROJECT_LOG", self.root / "project_log.jsonl"),
                      mock.patch.object(sessions.working_memory, "HANDOFFS", self.root / "handoffs"),
                      mock.patch.object(sessions.working_memory, "journal", return_value=([], [])),
                      mock.patch.object(sessions.working_memory.knowledge, "VAULT", self.root / "vault"),
                      mock.patch.object(sessions, "PROJECT", self.root),
                      mock.patch.object(sessions, "executable", return_value="codex.exe"),
                      mock.patch.object(terminal, "_claude_exe", return_value="claude.exe"),
                      mock.patch.object(terminal.TerminalWorker, "_run", run),
                      mock.patch.object(sessions.hud, "emit")):
            patch.start()
            self.addCleanup(patch.stop)
        self.manager = sessions.SessionManager()

    def go(self, task="Find our next move", **options):
        reply = self.manager.start(task, **options)
        if self.manager.thread:
            self.manager.thread.join(3)
        return reply

    def test_an_agent_job_runs_on_opus_unless_told_otherwise(self):
        self.manager.open()
        reply = self.go()
        self.assertIn("Frontier started on Claude Opus 5.5.", reply)
        self.assertEqual(self.ran, [{"model": "claude-opus-5-5", "effort": "", "env": {}, "resume": None, "research": True}])
        entry = self.manager.entries["frontier"]
        self.assertEqual((entry["provider"], entry["model_choice"], entry["thread_id"], entry["report"]),
                         ("claude", "opus", "claude-session", "Done."))

    def test_jarvis_can_pick_a_lighter_model_and_an_effort(self):
        self.manager.open()
        reply = self.go("Rename one variable", mode="work", model="sonnet", effort="low")
        self.assertIn("Claude Sonnet 5.5, low effort", reply)
        self.assertEqual((self.ran[0]["model"], self.ran[0]["effort"], self.ran[0]["research"]), ("claude-sonnet-5-5", "low", False))

    def test_claude_models_share_one_conversation(self):
        self.manager.open()
        self.go()
        self.go("And the one after that", model="haiku")
        self.assertEqual(self.ran[1]["resume"], "claude-session")
        self.assertEqual(self.ran[1]["model"], "claude-haiku-5-5")

    def test_local_gets_its_own_conversation_and_address(self):
        self.manager.open()
        self.go()
        with mock.patch.object(agent_models, "local_ready", return_value=""):
            reply = self.go("Tidy a note", model="local")
        self.assertIn("the local model", reply)
        self.assertIn("new conversation", reply)
        self.assertIsNone(self.ran[1]["resume"])
        self.assertEqual(self.ran[1]["env"]["ANTHROPIC_BASE_URL"], "http://127.0.0.1:11435")

    def test_the_local_model_is_unloaded_when_its_job_ends_and_only_then(self):
        self.manager.open()
        with mock.patch.object(agent_models, "release_local") as release:
            self.go()
            release.assert_not_called()          # a Claude job never touches the local service
            with mock.patch.object(agent_models, "local_ready", return_value=""):
                self.go("Tidy a note", model="local")
            release.assert_called_once()

    def test_uncensored_gets_its_own_conversation_and_the_key_stays_out_of_the_saved_session(self):
        self.manager.open()
        self.go()
        with mock.patch.object(agent_models, "uncensored_key", return_value="ak_secret"):
            reply = self.go("Draft the page", model="uncensored")
            self.assertIn("the uncensored cloud model", reply)
            self.assertIn("new conversation", reply)   # the Claude conversation isn't sent to another company
            self.assertIsNone(self.ran[1]["resume"])
            self.assertEqual(self.ran[1]["env"]["ANTHROPIC_BASE_URL"], "https://api.abliteration.ai")
            self.assertNotIn("ak_secret", (self.root / "sessions.json").read_text(encoding="utf-8"))
            self.go("And the next one")              # back on Claude: a new conversation again
        self.assertIsNone(self.ran[2]["resume"])

    def test_a_bad_choice_starts_nothing(self):
        self.manager.open()
        self.assertIn("Unknown agent model", self.go(model="gemini"))
        with mock.patch.object(agent_models, "local_ready", return_value="the local model service isn't running"):
            self.assertIn("can't be used right now", self.go(model="local"))
        self.assertEqual(self.ran, [])
        self.assertFalse(self.manager.running)

    def test_away_work_stays_in_codex_whatever_is_asked(self):
        folder = self.root / "copy"
        folder.mkdir()
        self.assertEqual(self.manager.prepare_unattended("Away Builder", "Widget", folder), "")
        started = []
        with mock.patch.object(sessions.Worker, "_run", lambda worker, task, mode: started.append(worker.entries[worker.active]["provider"])):
            self.go("Build it", name="Away Builder", mode="work", fresh=True, folder=str(folder), model="opus")
        self.assertEqual(started, ["codex"])
        self.assertEqual(self.ran, [])

    def test_the_tools_let_jarvis_choose(self):
        import tools
        for name in ("send_agent_task", "terminal_task"):
            schema = tools.TOOLS_BY_NAME[name].to_dict()["input_schema"]["properties"]
            self.assertIn("model", schema, name)
            self.assertIn("effort", schema, name)
            self.assertIn("Opus 5.5", schema["model"]["description"])
            self.assertIn("local", schema["model"]["description"])
            self.assertIn('"uncensored" only when the user asks', schema["model"]["description"])
            self.assertIn("prepaid credit", schema["model"]["description"])


class RunnerTest(unittest.TestCase):
    def test_the_model_effort_and_address_reach_claude_code(self):
        worker = terminal.TerminalWorker(cwd=tempfile.gettempdir())
        worker.model, worker.effort, worker.env_extra = "qwen3.5-agent", "", {"ANTHROPIC_BASE_URL": "http://127.0.0.1:11435"}
        proc = mock.Mock()
        proc.stdout = iter([json.dumps({"type": "result", "result": "Done", "session_id": "sid"})])
        with mock.patch.object(terminal, "_claude_exe", return_value="claude.exe"), \
                mock.patch.object(terminal.subprocess, "Popen", return_value=proc) as popen:
            worker._claude("task", None)
        args, env = popen.call_args.args[0], popen.call_args.kwargs["env"]
        self.assertEqual(args[args.index("--model") + 1], "qwen3.5-agent")
        self.assertNotIn("--effort", args)
        self.assertEqual(env["ANTHROPIC_BASE_URL"], "http://127.0.0.1:11435")

    def run_with(self, worker):
        proc = mock.Mock()
        proc.stdout = iter([json.dumps({"type": "result", "result": "Done", "session_id": "sid"})])
        with mock.patch.object(terminal, "_claude_exe", return_value="claude.exe"), \
                mock.patch.object(agent_models, "uncensored_key", return_value="ak_secret"), \
                mock.patch.object(terminal.subprocess, "Popen", return_value=proc) as popen:
            worker._claude("task", None)
        return popen.call_args.kwargs["env"]

    def test_the_abliteration_key_is_added_only_as_its_own_run_starts(self):
        worker = terminal.TerminalWorker(cwd=tempfile.gettempdir())
        worker.model, worker.env_extra = "abliterated-model-large-v2", {"ANTHROPIC_BASE_URL": agent_models.UNCENSORED_URL}
        self.assertEqual(self.run_with(worker)["ANTHROPIC_AUTH_TOKEN"], "ak_secret")
        for other in ({}, {"ANTHROPIC_BASE_URL": "http://127.0.0.1:11435", "ANTHROPIC_AUTH_TOKEN": "ollama"}):
            worker = terminal.TerminalWorker(cwd=tempfile.gettempdir())
            worker.env_extra = other
            self.assertNotEqual(self.run_with(worker).get("ANTHROPIC_AUTH_TOKEN"), "ak_secret")

    def test_a_test_can_never_start_the_real_claude_code(self):
        self.assertIsNone(terminal._claude_exe())
        self.assertEqual(terminal.TerminalWorker().start("made-up task"), "Claude Code isn't installed on this PC.")


if __name__ == "__main__":
    unittest.main()
