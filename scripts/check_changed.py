"""Run the tests that cover the files about to be committed, and refuse the commit when one fails.

    .venv\\Scripts\\python.exe scripts\\check_changed.py            # the staged files (what the commit hook runs)
    .venv\\Scripts\\python.exe scripts\\check_changed.py --all      # everything changed since the last commit

Added 2026-12-07: 1,708 tests existed and nothing ran them unless someone remembered, so a change to one feature
could break another unnoticed (that day the test for stopping a running command was failing). For each changed
module this runs tests/test_<module>.py and every test file that imports the module, through
scripts/run_tests.py, which also says when a file in the real data/ changed during the run.

Switched on once per copy of the repository with:  git config core.hooksPath scripts/hooks
"""
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"


def changed(everything=False):
    """Paths, relative to the repository, that the commit (or the working tree) changes."""
    command = ["git", "diff", "--name-only", "--diff-filter=ACMR", "HEAD" if everything else "--cached"]
    listed = subprocess.run(command, cwd=ROOT, capture_output=True, text=True).stdout.split("\n")
    return [line.strip() for line in listed if line.strip()]


def tests_for(paths, tests=None):
    """The test modules, as unittest names, that cover these paths. `tests`: {file name: its text}."""
    if tests is None:
        tests = {path.name: path.read_text(encoding="utf-8", errors="replace") for path in TESTS.glob("test_*.py")}
    found = set()
    for path in map(Path, paths):
        if path.suffix != ".py":
            continue
        if path.parent.name == "tests":
            if path.name in tests:
                found.add(path.name)
            continue
        if len(path.parts) != 1:      # scripts/, gamepilot/, clip-farm/: only a test named after the file
            if f"test_{path.name}" in tests:
                found.add(f"test_{path.name}")
            continue
        imports = re.compile(rf"^\s*(?:import\s+(?:[\w.]+\s*,\s*)*{path.stem}\b|from\s+{path.stem}\s+import\b)", re.M)
        found.update(name for name, text in tests.items() if name == f"test_{path.name}" or imports.search(text))
    return sorted(f"tests.{name[:-3]}" for name in found)


def main():
    paths = changed("--all" in sys.argv[1:])
    modules = tests_for(paths)
    if any(Path(path).parts[0] == "hud" for path in paths):
        print("hud/ changed: also run tests\\check_brain_browser.py and tests\\check_orb_heals.py (they need Chrome, "
              "so they are not run here).")
    if not modules:
        return 0
    print(f"Running {len(modules)} test files for {len(paths)} changed files...", flush=True)
    # git hands a hook its own index file and the commit's author as GIT_ variables. Tests that make small
    # repositories of their own must not inherit them: one failed on the first commit this ran for.
    env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    env["JARVIS_DATA_CHANGE"] = "warn"      # a changed data/ file is said, not a refusal (run_tests.py has why)
    return subprocess.call([sys.executable, str(ROOT / "scripts" / "run_tests.py"), *modules], cwd=ROOT, env=env)


if __name__ == "__main__":
    sys.exit(main())
