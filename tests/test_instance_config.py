import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from instance_config import mutex_name


class InstanceIdentityTest(unittest.TestCase):
    def test_launcher_reads_ports_from_dotenv_and_environment_wins(self):
        with tempfile.TemporaryDirectory() as folder:
            copy = Path(folder) / "instance_config.py"
            copy.write_bytes((Path(__file__).resolve().parents[1] / copy.name).read_bytes())
            (copy.parent / ".env").write_text("JARVIS_HUD_PORT=19778\nJARVIS_BRAIN_PORT=19781\n", encoding="utf-8")
            with patch.dict(os.environ, {"JARVIS_HUD_PORT": "20778"}):
                os.environ.pop("JARVIS_BRAIN_PORT", None)
                config = runpy.run_path(str(copy))
                self.assertEqual((config["HUD_PORT"], config["BRAIN_PORT"]), (20778, 19781))
                self.assertNotIn("JARVIS_BRAIN_PORT", os.environ)

    def test_custom_ports_reach_desktop_launcher_restart_and_health_checks(self):
        code = """
import runpy
from unittest.mock import patch
import brain, desk_bridge, jarvis_app, self_check
from scripts import restart_jarvis
assert brain.PORT == desk_bridge.BRAIN_PORT == restart_jarvis.BRAIN_PORT == 18781
assert jarvis_app.PAGE == 'http://127.0.0.1:18781/'
assert self_check.PORTS['Brain page'] == 18781 and self_check.PORTS['HUD'] == 18778
with patch('socket.socket') as socket, patch('subprocess.Popen') as start:
    probe = socket.return_value.__enter__.return_value
    probe.connect_ex.return_value = 0
    runpy.run_module('open_brain', run_name='__main__')
    assert [c.args[0][1] for c in probe.connect_ex.call_args_list] == [18778, 18781]
    start.assert_not_called()
"""
        result = subprocess.run([sys.executable, "-c", code, "--no-browser"], capture_output=True,
                                text=True, env=dict(os.environ, JARVIS_BRAIN_PORT="18781", JARVIS_HUD_PORT="18778"))
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_different_copies_have_different_locks(self):
        self.assertNotEqual(mutex_name(r"C:\Users\Lemab\jarvis"),
                            mutex_name(r"C:\Users\Lemab\Documents\Jarvis-CustomVoice"))

    def test_same_folder_alias_reuses_lock(self):
        if os.name != "nt":
            self.skipTest("Windows path identity")
        self.assertEqual(mutex_name(r"C:\Users\Lemab\jarvis"),
                         mutex_name(r"C:\Users\Lemab\JARVIS\."))
