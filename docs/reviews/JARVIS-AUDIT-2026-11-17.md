# Jarvis audit, November 17, 2026

This audit assumes one Windows owner running the assistant, Brain companion, desktop app, and optional phone and laptop bridges. Those are separate processes even on one PC. The review traced startup, model selection, restarts, settings writes, task completion, reminder delivery, and the verification command. The existing suites provided broader coverage of the tools, vault, integrations, and job runners.

## Findings and repairs

| Workflow | What could go wrong | Repair |
| --- | --- | --- |
| First launch | A missing model preference caused the assistant to exit before the owner could use the model picker. An obsolete provider also prevented recovery through the picker. | Fresh installs reach the existing default. An invalid saved selection reaches the existing model-selection error and can be replaced in the app. |
| Restart | A Python program receiving `jarvis.py` as a document argument, or running a different folder's relative `jarvis.py`, could be counted and stopped as Jarvis. | The restarter and health check identify the primary script and resolve relative paths in the target process's working directory. |
| Reminders and timers | The scheduler removed a whole batch before handing it to the notification queue. One callback exception discarded later reminders. A model outage could also prevent an enqueued reminder from being announced. | Successful handoffs are acknowledged in storage. A failed handoff stays pending and other due items proceed. The local chime and speech queue deliver the original message directly. Invalid due times are rejected before saving, and read failures cannot overwrite the reminder file. |
| Saved settings | Two processes updating different settings could each read an old copy and overwrite the other's edit. | A file lock covers the full read, merge, and replace operation. A two-process regression test exercises the race. |
| Model switching | An exception during provider handover could leave every later turn reporting that a conversation was already running. | The busy flag is released across the entire turn, including setup and cleanup. |
| Quiet startup | Quiet startup still waited for network availability and fetched the unused briefing before proceeding. | Quiet startup skips the briefing job. The ordinary startup briefing remains available. |
| Task completion | Asking to complete item 7 on a two-item list could tick a task containing the digit 7. A shared phrase could tick the wrong task. | Numeric input refers to the displayed list position. Shared text matches return the matching task numbers. |
| Configured ports | Changing the Brain port moved its server while the desktop app, launcher and restart check still looked on the old port. | The servers, clients and service diagnostics use common port settings. |
| Verification | A failed command containing a skip message could appear successful. The regular check omitted Clip Studio units, the classic HUD, Workshop, and both graph motion regressions. | Failure exit codes take precedence. The verifier runs nine checks, including the unit runner's saved-data guard. The classic HUD test now waits for actual browser controls, and the graph fixtures include the current display mode. |
| Setup guidance | The README promised a spoken approval for every external call and automatic Teams/Outlook masking. The example environment used an obsolete masking setting. | The README and example configuration describe the implemented approval, masking and model defaults. |

Removed ten lint findings in Blueprint, Workshop and their tests, including a duplicate blueprint status calculation.

## Evidence and limits

- All nine verifier stages passed. The main suite ran 1,357 tests with one skip. All 21 Clip Studio unit tests passed. The state-file guard found all 41 monitored files unchanged. All 272 first-party Python files parsed successfully.
- Run `.venv\Scripts\python.exe scripts\verify_project.py` for the per-check output in `data/reports/project-verification.json`. The Windows account cannot create the file symlink required by one optional WSL report test.
- The Brain, classic HUD, Workshop and HOLO browser checks exercise synthetic inputs. A separate Clip Studio browser run used real local Whisper and FFmpeg on a synthetic video, played the result, and checked approvals, rejection and reload persistence.
- The running assistant and Brain answered HTTP requests. An isolated instance of the updated Brain served the desktop page, agent board, JavaScript and Workshop frame. No live agent job was started to perform the audit.
- A reminder acknowledgement means the notification entered Jarvis's in-memory queue. It does not confirm audible playback. An abrupt process or power loss during handoff can still repeat or interrupt a notification.
- `pip check` reports two Resemblyzer metadata requirements, `typing` and `webrtcvad`. Python supplies `typing`, and the installed `webrtcvad-wheels` distribution supplies the VAD module. Both modules and the speaker encoder imported, and the VAD instantiated. The shared voice environment was left intact.
- Live microphone recognition, speaker output, webcam tracking, account sign-ins, remote messaging and physical device actions require separate acceptance checks. Third-party vendored libraries and model weights were outside the source review.
