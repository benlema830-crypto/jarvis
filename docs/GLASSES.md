# Jarvis on the Rokid glasses

Bought 2026-12-02 (Rokid AI/AR Glasses with Display, used, from B&H). Built the same day, before the glasses
arrived: everything on the PC is tested; nothing has run on real glasses yet. The last section lists what is
proven and what is not.

## What it does

- Say "Hi Rokid, open Jarvis", then talk. The answer shows on the display and is read aloud.
- Tap the temple to talk again. Tap while listening to send at once; swipe while listening to cancel.
- Long answers come as pages: swipe forward and back.
- "Look at this", "what does this say", "what am I looking at": the glasses take a photo and Jarvis answers
  about it.
- An answer that takes longer than about 50 seconds: the glasses say it is still working, and the answer shows
  by itself when it is done (while the app is open). It also reaches the phone app as usual.
- When Jarvis needs a yes or no, the question shows on the glasses. Tap and say "yes" or "no".
- Everything said through the glasses also shows in the phone app's conversation.

## How it connects

    glasses --Bluetooth--> Hi Rokid app on the iPhone --Tailscale--> this PC (phone bridge, port 7782)

The glasses' own Wi-Fi must be OFF. On Wi-Fi they go straight to the internet and cannot reach the PC.
The iPhone needs Tailscale on and the Hi Rokid app open.

## Setting it up (about 15 minutes, once)

1. Pair the glasses with the Hi Rokid app on the iPhone and let them update.
2. On the PC (already done on 2026-12-02; run it again only for a new key):

       .venv\Scripts\python.exe scripts\setup_glasses.py

   It writes `glasses\jarvis-aiui\config.js` with the PC's Tailscale address and the glasses key.
3. In Chrome on the PC open https://aiui-global.rokid.com/ and sign in with the Rokid account.
   New Agent, then "Import from local folder", and pick `C:\Users\Lemab\Jarvis\glasses\jarvis-aiui`.
4. In Studio: Build & Review, AIX Packaging, Package AIX. Wait until it says it is synced.
5. On the iPhone, in Hi Rokid: Settings, Developer Options, AIUI, "Update glasses resource". It should say the
   agent package downloaded.
6. Turn the glasses' Wi-Fi off. Say "Hi Rokid, open Jarvis".

After any change to the files in `glasses\jarvis-aiui`, repeat steps 3 to 5 (import again; never choose
"Overwrite local files" in Studio). Most changes don't need that: see the next section.

One community write-up says an installed app cannot be removed from the glasses, only updated.

## Changing how it behaves without building the app again

The PC decides how answers look. These live in Jarvis's preferences (`data\preferences.json`) and take effect on
the next request:

| Preference | Default | What it does |
| --- | --- | --- |
| `glasses_cols` | 38 | Letters per line. Lower it if lines run off the edge. |
| `glasses_rows` | 7 | Lines per page (8 at most). |
| `glasses_wait_seconds` | 50 | How long the glasses wait before "still working". |
| `glasses_voice` | `jarvis` | `jarvis`: the phone persona's own voice. `glasses`: the built-in voice. |
| `glasses_builtin_voice` | `English_radiant_girl` | Which built-in voice. `English_Trustworthy_Man` is a male one. |
| `glasses_photo_mode` | `telephoto` | `telephoto` for reading and one object; `wide` or `default` for a scene. |
| `glasses_photo_quality` | `normal` | `high` is sharper and slower to send. |

Which words ask for a photo is the list `_PHOTO` in `glasses.py`.

## If something is wrong

| What you see | Likely cause |
| --- | --- |
| "Can't reach Jarvis" | Glasses Wi-Fi is on, Hi Rokid is closed, Tailscale is off on the phone, or the PC is asleep. |
| "Jarvis refused the key" | Run `setup_glasses.py` and build the app again (steps 3 to 5). |
| "Not set up yet" | `config.js` was missing when the app was built. Run step 2, then 3 to 5. |
| It answers in silence | Set `glasses_voice` to `glasses`. If that speaks, the PC-made voice file isn't playing. |
| Text runs off the edge or is too small | Change `glasses_cols`; the font size is in `pages\index\index.ink`. |
| It sends before you finish talking | Raise `PAUSE_MS` in `lib\listen.js` and build again. |
| Every request fails though the phone app works | The phone's link may want plain http. See the note below. |

If secure requests fail through the phone, another person's setup used plain http inside the tailnet:
`tailscale serve --bg --http=7784 http://127.0.0.1:7782`, then put `http://<pc name>:7784` as `origin` in
`config.js` and build again. Try this only if the normal address fails.

## The key

The app carries its own key, separate from the phone key. It opens only the `/glasses` routes. The app package
is built on Rokid's servers, so Rokid can read that key; it is still useless to anyone who is not signed in to
the tailnet as the owner, because the bridge checks the Tailscale login too. `setup_glasses.py --new` replaces
it at once (then build the app again).

## Privacy

- Speech is turned into words on the glasses by Rokid's speech service, then only the words come to the PC.
- A photo is taken only when you ask about what is in front of you. It goes to the PC and nowhere else. Only
  the last one is kept (`data\glasses\photo.jpg`), replaced by the next.
- With `glasses_voice` set to `glasses`, the answer's words go to Rokid's speech service to be read aloud.

## The parts

| Part | Where |
| --- | --- |
| Routes: `POST /glasses`, `POST /glasses/photo`, `GET /glasses/feed`, `GET /glasses/voice/ID` | `phone_bridge.py` |
| Pages, what is read aloud, when a photo is needed, the kept photo | `glasses.py` |
| The `look_through_glasses` tool | `tools.py` |
| The "on the glasses]" and "glasses photo]" markers and what Jarvis is told about them | `jarvis.py` |
| The app on the glasses | `glasses\jarvis-aiui` |
| Key and config | `scripts\setup_glasses.py` |
| Tests | `tests\test_glasses.py`, `tests\check_glasses_app.mjs` (the app run against stand-ins) |

## Proven and not proven (2026-12-02)

Proven on the PC: the routes, the key rules, pages, the photo being kept and shown to the brain, the late-answer
feed, the voice file being made (Opus in Ogg), and the app's own logic run in Node against stand-ins for the
recogniser, camera, player and network.

Not proven until the glasses are here:

- That the app builds in AIUI Studio and installs with an iPhone. The app follows Rokid's published AIUI
  documents and three working community apps, but it has never been packaged.
- That requests through Hi Rokid reach a `ts.net` address (one community setup does this over plain http).
- Speech recognition quality and how quickly it decides you have finished.
- That the camera returns a photo to the app, and how long a photo takes to send over Bluetooth.
- That the PC-made voice plays (the documents cover Ogg/Opus bytes; untried). The built-in voice is the fallback.
- That text fits the display at 38 letters and 18 px.
- Whether "Hi Rokid, open Jarvis" opens it, or the name needs changing in Studio.

Not built: alerts on the display while the app is closed (Rokid's way to do that goes through their cloud and a
published agent), and a home-screen widget.
