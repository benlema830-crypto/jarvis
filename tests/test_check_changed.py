import importlib.util
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "check_changed", Path(__file__).resolve().parent.parent / "scripts" / "check_changed.py")
check_changed = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_changed)

TESTS = {
    "test_room.py": "import unittest\nfrom unittest import mock\n\nimport room\n",
    "test_night_mode.py": "import night_dash\nimport night_mode\n\n    def setUp(self):\n        import room\n",
    "test_wall.py": "import json, wall\nfrom cinema import start\n",
    "test_roommate.py": "import roommate\n# room is mentioned here but not imported\n",
    "test_setup_phone.py": "import setup_phone\n",
}


class TestsForChangedFiles(unittest.TestCase):
    def found(self, *paths):
        return check_changed.tests_for(paths, TESTS)

    def test_a_module_brings_its_own_test_and_every_test_that_imports_it(self):
        self.assertEqual(self.found("room.py"), ["tests.test_night_mode", "tests.test_room"])

    def test_imports_in_a_list_and_from_imports_count(self):
        self.assertEqual(self.found("wall.py"), ["tests.test_wall"])
        self.assertEqual(self.found("cinema.py"), ["tests.test_wall"])

    def test_a_longer_name_or_a_mention_is_not_an_import(self):
        self.assertNotIn("tests.test_roommate", self.found("room.py"))

    def test_a_changed_test_runs_itself(self):
        self.assertEqual(self.found("tests/test_wall.py"), ["tests.test_wall"])

    def test_a_script_runs_only_the_test_named_after_it(self):
        self.assertEqual(self.found("scripts/setup_phone.py"), ["tests.test_setup_phone"])
        self.assertEqual(self.found("scripts/rgb_flow.py"), [])

    def test_files_that_are_not_python_run_nothing(self):
        self.assertEqual(self.found("docs/ROOM.md", "hud/night.js"), [])


if __name__ == "__main__":
    unittest.main()
