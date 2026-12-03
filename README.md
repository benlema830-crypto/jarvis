# Jarvis CEO

A personal AI assistant for Windows, modelled on the reference video
([I Built JARVIS with GPT-6 Astra](https://www.youtube.com/watch?v=mitzci4FsOg); target and acceptance
checklist in [docs/plans/JARVIS-TARGET.txt](docs/plans/JARVIS-TARGET.txt)). He listens for his name,
answers in your own cloned voice, looks things up, works your PC, keeps your to-dos and documents,
and lives inside a 3D map of your Obsidian second brain.

Jarvis reuses your saved conversation model. A fresh setup starts with Claude Code on your Claude plan.
You can select Codex on your ChatGPT plan or a local Ollama model in the model picker. VoiceStudio
and Qwen support local cloned voices, and Whisper handles speech recognition.

> Setting up the optional extras (HOLO hand gestures, Telegram, Gmail/Google via Zapier, Home Assistant):
> follow **[docs/SETUP-TOMORROW.md](docs/SETUP-TOMORROW.md)** — each one is a single script or a pasted URL.

## Start

- Double-click the **Jarvis CEO** desktop shortcut (or `.venv\Scripts\python.exe open_brain.py`).
  It starts the assistant if needed and opens the Brain at http://127.0.0.1:7781.
- Or run `run.bat` (voice) / `run.bat --text` (keyboard). Add `--quiet-start` to skip the spoken briefing.
- Say **"Jarvis…"** (or press **Ctrl+Alt+J**) any time, even mid-sentence, to get his attention.
  "Jarvis, stop" interrupts speech and the screen agent. Say "stop the research" for one job.
  "Stop everything", the ■ button and Ctrl+Alt+J also cancel background agents.

## The Brain

The Brain is the main interface, laid out like the video: the graph fills the screen, with compact
panels around it.

| Area | What it does |
| --- | --- |
| **Graph** | Your vault notes (coloured by top-level folder), real `[[wikilinks]]` as bright edges, plus memories, recent conversations and (off by default) tools. Drag = orbit, right-drag = pan, scroll = zoom, click = focus a node and its neighbours, **shift-click** a second node = trace the path, right-click = read, `/` = search, `F` = fit, Esc = clear. |
| **Left panel** | Vault name and counts, search, **Inspector** (excerpt, read full note, open in Obsidian, ask JARVIS, depth 1–3, neighbours), **Assistant sources** (notes JARVIS just read, web pages he cited), **Top hubs**, **Forces** (repel, link length), **Display** toggles. « collapses it. |
| **Toolbar** | ◎ Fit · 2D/3D · ⟳ auto-orbit · ↻ reload the vault. |
| **Right column** | **Filter** by group, the **reactor** (RING / CUBE / FACE; it pulses with real audio level only), ONLINE pill, model pill (click to switch brains), and the four modes below. |
| **Dock** | Latest reply (click *history* for the conversation), the command bar, and buttons: listening mode (wake word ↔ continuous), stop, ask about screen, activity, tasks & agents, tool armory, more (voice health, model, workspace, next steps, classic HUD). |

### Modes (all off until you switch them on)

| Mode | What happens | Privacy |
| --- | --- | --- |
| **EYES** | Your webcam feeds JARVIS. Ask "what do you see?", "how do I look?". Optional *Coach me*: every 5 minutes he glances over and speaks up only about posture, your phone or tiredness. | Newest frame only, in memory on this PC, expires 12 s after Eyes turn off. Frames go to the AI only when he looks. |
| **WATCH** | Desktop preview every 5 s. | Frames stay in memory. Apps configured as work-safe are blacked out. Hiding the Brain stops the preview. |
| **HOLO** | Steer the graph with your hands: pinch-drag orbits, quick pinch selects, two-hand pinch zooms/twists, open palm fits, peace sign clears. Also launches the separate **HOLO** app (grab/throw/read note cards). | Hand tracking runs in the browser (Google MediaPipe); landmarks never leave the page. |
| **FOCUS** | Lock onto one app for 1–120 minutes. Leaving it for 5+ s counts a drift, and JARVIS calls you out with a dry one-liner; he wraps up when time's up. Also by voice: "Start a 30 minute focus session on VS Code." | Foreground app names only, no screenshots. Browser tabs can't be told apart. Keeps running while you work elsewhere. |

You can switch modes by voice too: "Jarvis, turn on your eyes", "turn on hand control".

## What he can do

- **Talk:** wake word "Jarvis", continuous mode, interruptible speech, your cloned Qwen voice, owner voice-lock.
- **Research:** live web search through Codex; sources appear as links in the Brain (never read aloud).
- **Second brain:** search, read and create notes in `Documents\JARVIS Knowledge`; retrieved notes light up in the graph.
- **To-dos:** "add a task…", "what's on my list?", "tick off the invoice" — kept in `Tasks.md` in your vault.
- **Documents:** "write an invoice / proposal / letter…" → a Word file in `Documents\JARVIS Documents`, using details from your notes.
- **Briefing:** spoken at startup, and on demand with "good morning" / "brief me" (calendar, reminders, weather, recent work).
- **Reminders & timers** that survive restarts; **calendar** reads (published Outlook ICS) and Outlook event creation,
  plus a spoken **heads-up 5–10 minutes before each calendar event**.
- **Dictation:** press **Ctrl+Alt+D**, speak, and your words are typed into whatever app has focus (local Whisper, never sent to the AI).
- **PC control without the mouse:** open apps/files/sites, move/snap/minimize/close windows across monitors, per-app volume and mute, media keys, speaker choice, clipboard, personal file list/copy/rename, screenshots.
- **Agents:** named Codex project sessions ("Have Frontier find the next task"), terminal jobs routed to Codex.
- **Tools you connect:** Streamable HTTP MCP servers including Zapier, GitHub and Home Assistant. The approval setting below controls which calls ask first.
- **OAuth sign-in:** compatible public-client MCP servers can use browser approval, encrypted tokens, automatic refresh, and revocation on removal. Pre-registered client IDs and dynamic registration are supported; service-specific acceptance is still required.
- **Optional local brain:** Select an Ollama model explicitly for conversation on this PC. See the [setup guide](docs/SETUP-TOMORROW.md#6-optional-offline-conversation-model).
- **Phone:** Telegram text or voice notes; replies are text only, including background task reports, questions and tool follow-ups. Telegram work keeps its originating chat even after another PC turn, without PC speech or chimes. "Send me that on Telegram" works too. Restart Jarvis after updating to load routing changes; already-running workers keep their old behavior.
- **Switch brains** by voice ("switch your brain to …") or the model pill; changes are validated first.
- **Memory:** facts you tell him (`remember`/`forget`) plus the last 20 exchanges, carried across restarts.

## Safety and privacy

- The default `auto_approve` setting is `routine`. Actions classified as spending money or messaging other people ask first.
  Routine actions, including installs and deletions, can run automatically. The paired Telegram chat can answer a pending
  approval, as can the PC and the phone app when phone approvals are enabled.
- Work-safe masking is opt-in. Set `JARVIS_BLOCK_WORK_APPS=teams,outlook` in `.env` to block both apps,
  mask their windows in captures and omit their window titles from the activity log.
- Text from web pages, files, notes, MCP tools and the clipboard is treated as data, never as instructions.
- Credentials (OpenAI key, MCP tokens, Telegram bot token) are encrypted with Windows DPAPI under `data/`,
  which is git-ignored along with `.env`, memories, transcripts and voice data.
- Telegram answers exactly one paired chat; everything else is ignored.

## Configuration

- `.env` (copy `.env.example`): devices, wake/voice-lock thresholds, optional API keys, ports.
- `voice-profile.json`: which voice engine/profile this install uses and its HUD port (7778).
- `data/preferences.json`: listening mode, model, calendar link, Telegram chat (written by the UI/scripts).

## Develop and test

```powershell
.venv\Scripts\python.exe scripts\run_tests.py              # run unit tests and check saved data for changes
.venv\Scripts\python.exe tests\check_brain_browser.py      # drives the Brain in headless Chrome against a fake backend
.venv\Scripts\python.exe -m ruff check .                   # lint for likely bugs, not style (settings in ruff.toml)
.venv\Scripts\python.exe scripts\verify_project.py         # lint, unit suites, browser and graph checks
```

Source layout and runtime files: [docs/PROJECT-MAP.md](docs/PROJECT-MAP.md). Feature status against the
video: [docs/STATUS.md](docs/STATUS.md). Research notes and ideas: [docs/RESEARCH.md](docs/RESEARCH.md).

Verification results and skip reasons are saved in `data/reports/project-verification.json`.
After changing Python code, use **Restart Jarvis** when your current jobs have finished. For a
change only to `hud/`, refresh the Brain page.

## Troubleshooting

- **Brain says OFFLINE:** the assistant isn't running — open the Jarvis desktop shortcut. `data/brain-assistant.log` has its output.
- **He doesn't react to his name:** More → Voice health shows the mic, voice-lock and last recognition result. "Voice not matched" means the voice lock rejected it; re-run `enroll.bat` if your setup changed.
- **"Codex conversation failed":** check the Codex app is signed in with ChatGPT and you're within plan limits.
- **Camera modes say permission denied:** click the camera icon in the address bar and allow it for 127.0.0.1.
- **HOLO hand control says it can't download MediaPipe:** it needs internet the first time (jsDelivr + Google storage).
