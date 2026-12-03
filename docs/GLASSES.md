# Jarvis on the Rokid glasses

Bought 2026-12-02 (Rokid AI/AR Glasses with Display, used, from B&H). Built the same day, before the glasses
arrived: everything on the PC is tested, and the app passes Rokid's own check, packaging and browser preview;
nothing has run on real glasses yet. The last section lists what is proven and what is not.

## What it does

- Say "Hi Rokid, open Jarvis", then talk. The answer shows on the display and is read aloud in Jarvis's own
  voice, the VoiceStudio one he has at the PC (made on the PC while the answer travels, so it is ready when the
  glasses ask). On the glasses he answers as himself, not as the phone persona FRIDAY.
- Tap the temple to talk again. Tap while listening to send at once; swipe while listening to cancel.
- Long answers come as pages: swipe forward and back.
- "Look at this", "what does this say", "what am I looking at": the glasses take a photo and Jarvis answers
  about it.
- An answer that takes longer than about 50 seconds: the glasses say it is still working, and the answer shows
  by itself when it is done (while the app is open). It also reaches the phone app as usual.
- When Jarvis needs a yes or no, the question shows on the glasses. Tap and say "yes" or "no".
- Everything said through the glasses also shows in the phone app's conversation.
- Keep listening (off unless you turn it on): say "keep listening" to Jarvis on the glasses. While the app is
  open, saying "Jarvis" then works like a tap: "Jarvis, turn the fan off". The
  hint reads 'Say "Jarvis", or tap'. It hears nothing while Jarvis is talking, so its own voice can't wake it.
  After 10 quiet minutes it closes to spare the battery (the hint goes back to "Tap to talk"); a tap opens it
  again. "Stop listening" turns it off. It cannot work with the app closed: then it is still
  "Hi Rokid, open Jarvis". Rokid offers no way to change the "Hi Rokid" wake word on this model (looked into
  2026-12-03), and changing it ourselves would mean rooting the glasses.

## What it looks like (2026-12-03)

Green on nothing: black is see-through on the glasses, so brightness is the only colour. What Jarvis says is at
full brightness; your own words, the labels and the lines are dimmer.

- Opening the app: a sweep of lines races across the whole display for about a second, a bright bar wipes over
  it, the ring and the name arrive, and it clears (1.8 seconds in all). The app is already listening underneath,
  so you can talk straight away. It plays when the app opens, not when the glasses are put on: an app can't start
  itself. To switch it off, set `boot: true` to `false` in the page's `data`.
- Top: a small ring, the name, what he is doing (Listening, Thinking, Looking) and the time at home.
- The small ring tells the state at a glance. A plain ring: idle. A dot in it: keep listening is waiting for
  "Jarvis". The dot beats: listening. An arc turning: working. The whole ring beats, with bars moving beside the
  name: he is reading the answer out. Broken into dashes: something went wrong.
- The lines above and below the words have bright ends that turn in, so the two make a frame.
- Listening with nothing heard yet: a large ring in the middle, rings inside rings each turning its own way, with
  waves going out. It gives way to your words.
- Working: the large ring sits under your words and spins fast (only when they are three lines or fewer), and a
  mark runs back and forth along the top line.
- An answer comes in line after line, and so does each page you turn to.
- Taking a photo: the corners of a viewfinder.
- Bottom: one mark per page of a long answer (the bright one is where you are), and what a tap or swipe does.

Nothing moves while the app only waits, to spare the battery. The time comes from the PC (it sends its time zone
with every answer and feed), because Rokid's runtime gave UTC for the local time; no time shows until the first
answer or feed.

The look is all in `pages\index\index.ink` (the `<style>` block and `face()`). What Rokid's runtime 0.21.1 draws,
tried in its preview:

- It draws: borders (dashed too, and with see-through sides, which makes arcs), round corners, see-through
  colours, glow on boxes (`box-shadow`), `rotate` and `scale`, `ink:if`, `{{...}}` inside `class` and `style`,
  and `@keyframes` on `left`, `top`, `width`, `height`, `opacity` and `transform`, with delays and `both`.
  Changing an element's class to one with a differently named animation starts it again.
- It ignores: glow on letters (`text-shadow`), gradients, `text-transform`, letter spacing, `translateX`,
  `scaleX`.
- The trap: a piece that begins off the display, or with no size, or inside a box with `overflow: hidden` that
  hides it, is never started at all. Anything that must come in from outside has to begin a few pixels inside
  the edge with `opacity: 0`. That is why each line of the opening sweep has its own keyframes.

To see a change move as the glasses' software draws it: `aix preview DIR --html-out page.html`, open the page in
Chrome, and watch (or take pictures in real time with Playwright; headless Chrome's `--virtual-time-budget` gets
the timing of this runtime's animations wrong).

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

Rokid's command-line tool has an `uninstall` command for apps installed in developer mode (over a USB cable,
with ADB). One community write-up says an installed app cannot be removed otherwise, only updated.

## Checking the app on the PC

Rokid's command-line tool (`@yodaos-pkg/aix-cli` on npm, needs Node 20 or later) checks, packages and previews
the app without glasses. From `C:\Users\Lemab\Jarvis`:

    npx @yodaos-pkg/aix-cli check glasses\jarvis-aiui
    npx @yodaos-pkg/aix-cli pack glasses\jarvis-aiui -o %TEMP%\jarvis.aix
    npx @yodaos-pkg/aix-cli preview glasses\jarvis-aiui --dev

`preview` prints a local address; open it in Chrome. It shows the page on a 480 by 352 display with Enter (tap)
and arrow (swipe) buttons, in the same runtime the glasses use. It has no microphone, camera or route to the PC,
so listening ends in "couldn't listen (network)"; that is the preview, not a fault.

The same tool can install straight from the PC over a USB cable (`aix device set-dev`, then
`aix install glasses\jarvis-aiui`). That needs ADB on the PC, which is not installed, and a cable that carries
data. Untried; the Studio steps above are the documented way with an iPhone.

## Changing how it behaves without building the app again

The PC decides how answers look. These live in Jarvis's preferences (`data\preferences.json`) and take effect on
the next request:

| Preference | Default | What it does |
| --- | --- | --- |
| `glasses_cols` | 38 | Letters per line. Lower it if lines run off the edge. |
| `glasses_rows` | 7 | Lines per page (8 at most). |
| `glasses_wait_seconds` | 50 | How long the glasses wait before "still working". |
| `glasses_voice` | `jarvis` | `jarvis`: Jarvis himself, in his VoiceStudio voice. `phone`: the phone persona (FRIDAY) and her voice; her name then also wakes keep listening. `glasses`: Jarvis, read by the built-in voice. |
| `glasses_builtin_voice` | `English_radiant_girl` | Which built-in voice. `English_Trustworthy_Man` is a male one. |
| `glasses_photo_mode` | `telephoto` | `telephoto` for reading and one object; `wide` or `default` for a scene. |
| `glasses_photo_quality` | `normal` | `high` is sharper and slower to send. |
| `glasses_wake` | `false` | Keep listening. Saying "keep listening" / "stop listening" on the glasses sets it. |
| `glasses_wake_minutes` | 10 | Quiet minutes before keep listening closes (1 to 120). |

Which words ask for a photo is the list `_PHOTO` in `glasses.py`.

## If something is wrong

| What you see | Likely cause |
| --- | --- |
| "Can't reach Jarvis" | Glasses Wi-Fi is on, Hi Rokid is closed, Tailscale is off on the phone, or the PC is asleep. |
| "Jarvis refused the key" | Run `setup_glasses.py` and build the app again (steps 3 to 5). |
| "Not set up yet" | `config.js` was missing when the app was built. Run step 2, then 3 to 5. |
| It answers in silence | Set `glasses_voice` to `glasses`. If that speaks, the PC-made voice file isn't playing. |
| It speaks in a woman's voice, not Jarvis's | VoiceStudio couldn't make the speech, so the glasses fell back to their built-in voice. Check VoiceStudio is running (Jarvis reopens it); the next answer tries again. |
| Text runs off the edge or is too small | Change `glasses_cols`; the font size is in `pages\index\index.ink`. |
| The clock is wrong or missing | It follows the PC's clock and time zone, and shows only after the first answer or feed. |
| It sends before you finish talking | Raise `PAUSE_MS` in `lib\listen.js` (and `lib\ear.js`) and build again. |
| Keep listening is on but the hint says "Tap to talk" | It closed: quiet minutes passed, or the glasses closed the microphone and wouldn't let it open again by itself. Tap. |
| Keep listening wakes up when nobody said Jarvis | The names are in `glasses.wake()`; misheard words show on the display while it listens. |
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
| The app on the glasses | `glasses\jarvis-aiui` (`lib\ear.js`: keep listening) |
| Keep listening: the setting and "keep listening" / "stop listening" | `glasses.py` (`wake`, `toggle`) |
| Key and config | `scripts\setup_glasses.py` |
| Tests | `tests\test_glasses.py`, `tests\check_glasses_app.mjs` (the app run against stand-ins) |

## Proven and not proven (2026-12-02)

Proven on the PC: the routes, the key rules, pages, the photo being kept and shown to the brain, the late-answer
feed, the voice file being made (Opus in Ogg), and the app's own logic run in Node against stand-ins for the
recogniser, camera, player and network.

Proven with Rokid's own tool (aix-cli 0.13.0, Ink runtime 0.21.1, 2026-12-02): the app passes `aix check` with
no findings, packages into an 8 KB `.aix`, and runs in the browser preview: it opens, a full page of eight
38-letter lines fits the 480-wide display at 18 px (ordinary sentences use about two thirds of the width; a line
of all capitals just fits), pages turn, a tap starts listening, and a failure shows as a sentence. The preview
found one real fault, since fixed: the runtime throws on `clearTimeout(null)`, which stopped the app on opening.

Keep listening (added 2026-12-03): tested against stand-ins (the name, words after it, its own voice ignored,
tap/swipe, reopening, giving up, the quiet-minutes close, switching off), passes `aix check` and `aix pack`, and
runs in the browser preview without errors (the preview has no microphone, so there it gives up and says
"Tap to try again", as it should).

The new look (added 2026-12-03): every screen (17, from the app's own logic run against stand-ins) was drawn in
Rokid's runtime and looked at, and the opening sweep was photographed there every 120 ms from start to finish;
the lines, the bar, the rings, the waves, the running mark, the bars, the viewfinder and the page marks all draw
and move there. Passes `aix check` and `aix pack` (16 KB).

Not proven until the glasses are here:

- Whether the real display draws the new look as the preview does: the glow, the dim greens (they may be too
  faint in daylight; the colours are at the top of the `<style>` block), and how smooth the moving parts are,
  the opening sweep above all (about 20 pieces move at once for a second).
- Whether the glasses keep one listening session open for minutes. Rokid's docs say listening must be started
  by a user action; keep listening is opened on opening the app or a tap and then kept open, never restarted
  by itself unless the glasses close it. If they close it often, it will keep asking for a tap. The same rule
  may also affect the ordinary listening, which starts by itself when the app opens.
- How much battery keep listening uses, and how often it wakes by mistake.
- Whether the glasses say when the voice has finished (if not, keep listening waits a time worked out from the
  answer's length before it listens again).

- That the app installs through AIUI Studio with an iPhone. It packages with Rokid's command-line tool, but
  Studio's own build and the install have not been tried.
- That requests through Hi Rokid reach a `ts.net` address (one community setup does this over plain http).
- Speech recognition quality and how quickly it decides you have finished.
- That the camera returns a photo to the app, and how long a photo takes to send over Bluetooth.
- That the PC-made voice plays (the documents cover Ogg/Opus bytes; untried). The built-in voice is the fallback.
- That text fits on the real display as it does in the preview (the glasses' font may be wider or narrower).
- Whether "Hi Rokid, open Jarvis" opens it, or the name needs changing in Studio.

Not built: alerts on the display while the app is closed (Rokid's way to do that goes through their cloud and a
published agent), and a home-screen widget.
