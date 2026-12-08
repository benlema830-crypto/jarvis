# Jarvis

One assistant in one repository. `jarvis.py` is the assistant (port 7778): ears, voice, brain, tools and every
background watcher. `brain.py` serves the app's pages (port 7781). Home Assistant on the Raspberry Pi runs the
room while the PC is off. `docs/PROJECT-MAP.md` has the full map of processes and files; `docs/ROOM.md` has who
touches the room's shared things.

## Working here

- Python is always `.venv\Scripts\python.exe`. The system Python has no pywin32.
- Tests: `.venv\Scripts\python.exe scripts\run_tests.py` runs everything (about four minutes); add module names
  to run some (`scripts\run_tests.py tests.test_room`). It fails when a test wrote to the real `data/`.
- A commit runs the tests that cover its files (`scripts/check_changed.py`, through `scripts/hooks/pre-commit`).
  A new copy of the repository needs `git config core.hooksPath scripts/hooks` once.
- After a change under `hud/`, also run `tests\check_brain_browser.py` and `tests\check_orb_heals.py`. They need
  Chrome, so they are not part of the test run.
- Lint only the files you changed: `ruff check <files>`. `--fix` on the whole repository edits other work.
- Code is live only after a restart. Use `scripts/restart_jarvis.py`, started without waiting on it
  (`Start-Process .venv\Scripts\pythonw.exe scripts\restart_jarvis.py`), then poll ports 7778 and 7781. Never
  run it from inside one of Jarvis's own agent sessions: it ends that session too.
- Commit finished work to main without asking. Ask before pushing.
- Commit subjects say what is now true, in plain words ("The PC follows the room, a text wakes it").

## Rules of the code

- **The room's shared things go through `room.py`.** A feature claims a thing and releases it; it does not
  change the thing directly, and it does not ask another feature by name whether to hold back. The projector's
  picture is there now. `docs/ROOM.md` lists what is still to move and must be updated in the same commit as
  any change to who touches what.
- **When Jarvis gets something wrong, fix the tool, not the prompt.** `scripts/misses.py` lists the requests where
  he improvised (ran a command, read his own source, sent the screen agent) or admitted a failure. Nearly every
  one is a missing or misleading tool: give him a direct one whose answer says what it changed.
- **A speaker's volume goes through `sound.py`**, which knows every output by name.
- **End a process with `process_tree`, never `taskkill`.** Every `taskkill` call takes about twenty seconds on
  this PC.
- **Tests never touch a real device or the real `data/`.** Hand the real thing in from outside (see
  `room_power.Follower`, `room.DEVICES`) and patch what is saved. A test that starts a thread must stop it.
- **A tool's answer says what was confirmed.** "Confirmed", "NOT CONFIRMED" and "NOT DONE" are read by the model
  and passed on; never report a change that was not read back.
- **A module's docstring says what was asked for and why**, with the date, in plain words. Numbers that came
  from a measurement say so.
- Spoken commands that begin with "stop" interrupt and never reach the model. Name voice features "end ...".
- A tool that runs inside a turn must not wait on `approvals.ask`: the main loop speaks the question, so it
  deadlocks. Use `tools._after_approval`.
- Write files with `os.replace` after writing a temporary file. `win32file.ReplaceFile` lost a file here.

## Editing traps on this PC

- Git Bash heredocs turn `\\` into `\` and break on non-ASCII text. Anything with backslashes goes through the
  Edit or Write tool.
- Commit with `git commit -F <file>`. PowerShell 5.1 mangles quotes in `-m`.
- `curl` to `127.0.0.1` from Git Bash needs `--noproxy '*'`.
- A quiet test of the live assistant: `POST 127.0.0.1:7778/ask {"text": ...}` answers as text, not out loud.

## Done means

1. The tests for the change pass, and the whole suite before anything that touches `jarvis.py` or `tools.py`.
2. Jarvis was restarted and came back on both ports, or the report says it was not restarted.
3. The report says what was tried for real in the room and what was only tested with stand-ins.
