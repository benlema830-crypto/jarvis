import subprocess
import sys
import time
import unittest

import psutil

import process_tree

SLEEPER = "import time; time.sleep(60)"
PARENT = f"import subprocess, sys, time; subprocess.Popen([sys.executable, '-c', {SLEEPER!r}]); time.sleep(60)"


class KillTree(unittest.TestCase):
    def start(self, code):
        process = subprocess.Popen([sys.executable, "-c", code], creationflags=subprocess.CREATE_NO_WINDOW)
        self.addCleanup(process.kill)
        return process

    def test_a_process_and_what_it_started_end_within_seconds(self):
        process = self.start(PARENT)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and not psutil.Process(process.pid).children():
            time.sleep(.1)
        family = psutil.Process(process.pid).children(recursive=True)
        self.assertTrue(family)
        began = time.monotonic()
        process_tree.kill_tree(process.pid)
        self.assertLess(time.monotonic() - began, 5)
        self.assertIsNotNone(process.poll())
        self.assertFalse([child for child in family if child.is_running()])

    def test_a_process_this_program_did_not_start_is_left_alone(self):
        process = self.start(PARENT)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and not psutil.Process(process.pid).children():
            time.sleep(.1)
        grandchild = psutil.Process(process.pid).children()[0]
        self.addCleanup(lambda: grandchild.is_running() and grandchild.kill())
        process_tree.kill_tree(grandchild.pid)
        self.assertTrue(grandchild.is_running())

    def test_one_already_gone_is_not_an_error(self):
        process = self.start("pass")
        process.wait()
        process_tree.kill_tree(process.pid)


if __name__ == "__main__":
    unittest.main()
