"""Run the unit tests and prove they left the owner's real data alone.

    .venv\\Scripts\\python.exe scripts\\run_tests.py [unittest arguments]

Hashes the state and credential files in data/ before and after. A changed file fails the run, even when
every test passed: a test that writes to data/ can overwrite saved sessions or sign-ins (it happened on
2026-11-04). Files the running Jarvis writes all day (logs, metrics, activity) are not counted.
"""
import hashlib
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
WATCHED = ("*.json", "*.enc", "*.dpapi", "*.epoch", "*.npz", "*.sqlite3")
# Written by the live assistant whether or not tests run.
LIVE = {"presence-greetings.json", "morning-wakeup.json", "vault-vectors.sqlite3", "cc_pending.json",
        "phone-push.json"}      # the phone re-registering for alerts (seen mid-run 2026-12-07); phone_push never
                                # reads or writes the real list under test, and test_phone_app checks that


def snapshot():
    found = {}
    for pattern in WATCHED:
        for path in DATA.glob(pattern):
            if path.name not in LIVE:
                try:
                    found[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
                except OSError:
                    found[path.name] = "unreadable"
    return found


def main():
    before = snapshot()
    arguments = sys.argv[1:] or ["discover", "-s", "tests"]
    # Tests named one by one ("tests.test_room") must find the helpers that sit beside them, as a whole run does.
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(ROOT / "tests"), env.get("PYTHONPATH")]))
    code = subprocess.call([sys.executable, "-m", "unittest", *arguments], cwd=ROOT, env=env)
    after = snapshot()
    changed = sorted(name for name in before.keys() | after.keys() if before.get(name) != after.get(name))
    if changed:
        print("\nDATA CHANGED DURING THE TEST RUN: " + ", ".join(changed), file=sys.stderr)
        print("If Jarvis was in use at that moment it may be his doing; otherwise a test wrote to real data.",
              file=sys.stderr)
        # The commit hook only warns: Jarvis in use during a commit is ordinary (it happened on the hook's first
        # day), and a refused commit over the owner's own "turn the speaker up" teaches people to skip the hook.
        return code or (0 if os.environ.get("JARVIS_DATA_CHANGE") == "warn" else 2)
    print(f"\ndata/ untouched ({len(before)} files checked).")
    return code


if __name__ == "__main__":
    sys.exit(main())
