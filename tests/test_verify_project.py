import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import verify_project


class VerificationTest(unittest.TestCase):
    def test_failure_with_skip_message_still_fails_verification(self):
        failed = subprocess.CompletedProcess([], 1, "SKIP: optional check\n", "required check failed")
        with tempfile.TemporaryDirectory() as folder, patch.object(verify_project, "ROOT", Path(folder)), \
                patch.object(verify_project.subprocess, "run", return_value=failed), patch("builtins.print"):
            self.assertEqual(verify_project.main(), 1)
