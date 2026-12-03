import unittest
from unittest import mock

import jarvis


class StartupTest(unittest.TestCase):
    def test_first_run_and_obsolete_provider_reach_startup(self):
        for settings in ({}, {"conversation_model": {"provider": "retired", "model": "old"}}):
            with self.subTest(settings=settings), mock.patch.object(jarvis.preferences, "read", return_value=settings), \
                    mock.patch.object(jarvis, "single_instance", side_effect=RuntimeError("startup reached")), \
                    mock.patch.object(jarvis.sys, "argv", ["jarvis.py"]), self.assertRaisesRegex(RuntimeError, "startup reached"):
                jarvis.main()

    def test_quiet_start_does_not_launch_briefing_work(self):
        with mock.patch.object(jarvis.sys, "argv", ["jarvis.py", "--quiet-start", "--text", "--no-window"]), \
                mock.patch.object(jarvis.preferences, "read", return_value={"conversation_model": jarvis.model_provider.DEFAULT}), \
                mock.patch.object(jarvis, "single_instance"), mock.patch.object(jarvis.self_state, "mark_started"), \
                mock.patch.object(jarvis.voice_health, "bind"), mock.patch.object(jarvis.voice_health, "phase"), \
                mock.patch.object(jarvis.hud, "start"), mock.patch.object(jarvis.apps, "refresh"), \
                mock.patch.object(jarvis, "ThreadPoolExecutor") as pool, \
                mock.patch.object(jarvis, "Voice", side_effect=RuntimeError("voice reached")), \
                self.assertRaisesRegex(RuntimeError, "voice reached"):
            jarvis.main()
        pool.return_value.__enter__.return_value.submit.assert_not_called()
