import multiprocessing
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import preferences


def _save_voice(path, ready, start, finished):
    preferences.PATH = path
    ready.set()
    if not start.wait(10):
        raise TimeoutError("The first writer never read its settings")
    preferences.update(voice_engine="qwen")
    finished.set()


class PreferenceWritersTest(unittest.TestCase):
    def test_a_file_saved_by_powershell_still_reads(self):
        # 2026-12-09: a PowerShell edit saved the file with a UTF-8 BOM and Jarvis
        # would not start.
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "preferences.json"
            path.write_bytes(b'\xef\xbb\xbf{"listening_mode": "wake"}')
            with patch.object(preferences, "PATH", path):
                self.assertEqual(preferences.read(), {"listening_mode": "wake"})
                preferences.update(room_power=False)
            self.assertFalse(path.read_bytes().startswith(b"\xef\xbb\xbf"))

    def test_two_processes_keep_each_others_changes(self):
        spawn = multiprocessing.get_context("spawn")
        ready, start, finished = (spawn.Event() for _ in range(3))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "preferences.json"
            path.write_text('{"existing": true}', encoding="utf-8")
            child = spawn.Process(target=_save_voice, args=(path, ready, start, finished))
            child.start()
            try:
                self.assertTrue(ready.wait(10))
                read = preferences.read

                def read_before_other_writer():
                    values = read()
                    start.set()
                    # If writers are serialized, the second one can only finish after we save.
                    finished.wait(1)
                    return values

                with patch.object(preferences, "PATH", path):
                    with patch.object(preferences, "read", read_before_other_writer):
                        preferences.update(listening_mode="continuous")
                    child.join(10)
                    self.assertEqual(child.exitcode, 0)
                    self.assertEqual(preferences.read(), {
                        "existing": True, "voice_engine": "qwen", "listening_mode": "continuous",
                    })
            finally:
                if child.is_alive():
                    child.terminate()
                    child.join(5)
                child.close()
