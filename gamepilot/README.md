# Game pilot

Jarvis plays a console game (first: GTA VI on the Xbox Series S) through Xbox Remote Play.
Started 2026-11-30. A separate process with its own environment, so nothing here can break the assistant.

## How it is wired

| Part | File | What it does |
| --- | --- | --- |
| Picture | `capture.py` | Finds the Remote Play window (the Xbox app's window is titled `XBOX`) and grabs it from the screen. 75 grabs a second at 1080p. |
| Controller | `pad.py` | A virtual Xbox 360 controller through the ViGEmBus driver. Windows and the Xbox app treat it as a real one. |
| Real controllers | `xinput.py` | Reads the XInput slots: proves the virtual one is live, and notices the owner picking theirs up. |
| Director | `vlm.py`, `games/gta6.py` | The local vision model (Jarvis's Ollama on 11435, `huihui_ai/qwen3.5-abliterated:9b`) reads a frame and answers with what the controller should do next. |
| Loop | `pilot.py` | Eyes, director and hands on three threads; hotkeys; control on `127.0.0.1:7790`. |
| Tools | `check.py`, `shot.py`, `click.py`, `latency.py` | Self-check, a picture of a window, a click in a window, press-to-picture delay. |

Run from the repository folder with `gamepilot\.venv\Scripts\python.exe -m gamepilot.<name>`.

## Rules the loop keeps

- The controller is only driven while the stream window is in front (the Xbox app ignores it otherwise).
- A decision is held for at most 1.5 s; with no newer one the controller goes neutral.
- F10 pauses, F12 ends. Any input on a real controller pauses the pilot for three seconds.
- Decisions go to `data/gamepilot/session-*.jsonl`, with a frame every 20 decisions.
- Story mode only. Automated play in GTA Online breaks Rockstar's rules and can get the account banned.

## Setup notes

- ViGEmBus 1.22.0 was installed with `winget install ViGEm.ViGEmBus`.
- `vgamepad` is copied into `_vendor/` and must not be installed with pip: its installer opens an older
  ViGEmBus setup wizard and waits on it. `.venv` holds the other packages: dxcam, opencv-python-headless, numpy,
  pillow, mss, pywin32, httpx.
- The local vision model takes about 5 GB of the 16 GB graphics memory.

## Measured on 2026-11-30

- Virtual controller: read back exactly through XInput.
- Director: about 0.9 s a decision at frame width 640 (0.3 s for a one-sentence answer).
- Print-only run against the Xbox app's home page: the loop works, and the 9B model's choices were poor
  (it wrote "d-pad" while setting the sticks, and repeated itself). It is the baseline, not the goal.
- Not measured yet: press-to-picture delay, and anything in the game. Remote Play's own test failed in the
  Xbox app ("Try again in a bit") and wants the owner at the console.

## The brain, rebuilt later on 2026-11-30

- `director.py` replaced the first director. The small model no longer invents stick positions: it writes what it
  sees, then picks a steer, a speed and at most one button from lists, and code turns that into the controller.
  Getting in or out of a vehicle only happens when the goal or the coach asked for it.
- `strategist.py` is the coach: Claude (`claude -p --model sonnet`, on the Claude plan, the API key removed from
  its environment) looks about every 20 s, sooner when he is stuck, and its one or two sentences go into the
  director's prompt. One call took 6.7 s.
- The loop counts "stuck": he chose to move and the picture did not change. Two in a row and the director is told.
- `evalframes.py` scores the director on 16 real GTA VI frames in `data/gamepilot/footage` (from a YouTube
  free-roam video, labelled by eye). First director: the same output on every frame (a slight right, and on foot
  it held aim and fire and tapped Y), 1.0 s a decision. New director: situation right on 14 of 15, no bad steers
  on the 5 checked, 0.58 s a decision.
- Whole loop, print-only, on the footage playing in a window: 60 decisions in 34 s, and the director changed
  course when the coach spoke. None of this has held a controller in the live game yet.
- Remote Play: Rockstar says GTA VI supports it; guides say it has to be the web page (xbox.com/remoteplay) and
  not the Xbox PC app. That page reported "Remote features must be enabled" on the console.
- The game's HUD, from the footage: minimap is a rounded rectangle at the bottom left, wanted stars top right,
  button prompts bottom right.

## First live session (2026-11-30, evening)

- The stream that works is the web page in Edge: `https://play.xbox.com/remoteplay/<console id>`, window title
  `Play XBOX ... Microsoft Edge`. Reloading it lands on a Microsoft "Choose an account" page first.
- The page only takes a controller after a button press, and says "Connect a controller" until then. Run
  `python -m gamepilot.padserver` first and leave it running: it holds one virtual controller, and the pilot uses
  it (`padserver.RemotePad`) when it is up.
- Proven: the virtual controller reaches the console (the Xbox button opened the guide, B closed it).
- Not working yet: GTA VI ignored it (Start and the camera stick did nothing). The game was started with the
  owner's own controller and is bound to that one. To try next: turn the owner's controller off so the game asks
  for a controller, then press A on the virtual one; or start the game from the stream with the virtual one.
- Never press `guide` from the PC: Windows opens the Game Bar and takes the focus off the stream.
- The first `latency.py` reading (833 ms, 3 of 12 flicks) was noise: the game was not taking the controller.

## What makes him good (the plan)

1. Live stream, then `latency.py`, then check `games/gta6.py` against the game's own controls screen.
2. Fast reflexes that need no language model: follow the minimap route line when driving, lock-on aiming.
3. A stronger director for the slow decisions (what to do next, reading mission text), the local model for the quick ones.
4. Record the owner's own play (frames plus their controller through `xinput.py`) to train or tune an action model.
   Candidates read on 2026-11-30: NVIDIA NitroGen (gamepad actions from frames, research licence) and
   miHoYo's GameScaling (Apache 2.0, keyboard and mouse).
5. A `play_game` tool in `tools.py` so it starts and stops by voice. Not added yet.

## The driving model (rebuilt 2026-11-30, late evening)

The fast part of the plan: a model that looks at the picture and steers, 30 times a second, while the director
only says how fast he may go.

| Step | Command | What it does |
| --- | --- | --- |
| Record | `python -m gamepilot.recorder` | The owner drives through the stream with their own controller on this PC. Frames (384 x 216) and the controller, 20 times a second, into `data/gamepilot/recordings/<time>/`. |
| Train | `python -m gamepilot.trainer` | All recordings into `data/gamepilot/models/drive.pt` and `drive.json`. About a minute for half an hour of recording, half that once the pictures are cached. |
| Play | `python -m gamepilot.pilot --model` | Lets the model steer, if it passed (`policy.py`). Without `--model` the director steers: the model failed its first live run. |
| Check | `python -m unittest gamepilot.test_trainer` | The trainer's own logic. Run with `gamepilot\.venv`. |

How it is built (`drivenet.py` holds everything the trainer and the pilot must share):

- **Eyes that are never trained.** The picture is read by DINOv2 small (Meta, Apache 2.0, 90 MB, downloaded once
  into `data/gamepilot/models/hub`), cut off after its 9th layer, at 392 x 224. It gives a 5 x 8 grid of features.
  Only a small head on top is trained on the recordings.
- **The target is the average stick over the next 0.4 s**, not the stick at one instant: the owner steers in taps
  (half of them 0.2 s or shorter). Four more 0.2 s steps out to one second are learned alongside as practice.
- **Every picture is also used mirrored** with the steering reversed.
- **Only driving counts**: on the gas or brake, or coasting between two presses at most four seconds apart, and
  still so a quarter second before and a fifth after. Steering is not learned from moments with the brake down.
  A pause in the recording (F10) is never bridged.
- **The game picture is found, not assumed.** The browser's toolbar and the black bars never change and the game
  does, so the picture is the part of the frame that varies (`find_picture`). The pilot starts from where it was
  in the latest recording and moves it when the window is resized (noticed after about 50 s in a simulation).
- **The pilot's frame is made to look recorded** first (same size, same JPEG compression). Same pictures through
  the pilot's path and the trainer's path: steering agrees to 0.999, and one frame takes 7 ms.
- **The honest score** comes from five rounds: each holds back a fifth of the one-minute blocks, trains on the rest
  and is scored on what it never saw. The saved model is then trained on everything.
- **The gate**: it may drive when it explains at least 20% of the owner's steering on held-back driving. This is
  the first trainer's rule ("beat always doing the average by a fifth") on squared error. Plain error was the
  wrong ruler for tap steering: never steering at all scored close to best on it.

Measured on the one recording there is (28 minutes, 18.9 of them driving), all on held-back driving:

| | Turn direction right on firm turns | Steering explained |
| --- | --- | --- |
| First trainer (small network from the pixels up, stick 0.2 s later) | 54% to 62% over the five parts | below zero: worse than always doing the average |
| ResNet-18 trained end to end, pretrained | 66% (one part) | 0% |
| Frozen DINOv2, last layer, 224 x 126 | 72% | 12% |
| Frozen DINOv2, 9th layer, 392 x 224 (what is used) | 78% (71% to 82%) | 22% (13% to 30%) |

What else was tried and did not help: two frames instead of one, a branch that reads the minimap, the larger
DINOv2 base model, a finer feature grid, an even larger picture, picking a steering bin instead of a number,
a larger or smaller head, more epochs.

What the numbers do not say:

- **It has not driven in the game.** Everything above is agreement with the owner's stick on recorded frames.
- It passes the gate narrowly (22% against 20%), and one of the five held-back parts scored 13%.
- It mostly reads what the car is already doing: a frame tells it the owner's steering of the last 0.4 s better
  (correlation 0.43) than the next 0.4 s (0.37), and steering one second ahead hardly at all (0.16). Expect it to
  hold a turn better than it starts one. (Measured with the last-layer features.)
- On firm turns it turns 39% as hard as the owner did. That is what an unsure model does; if he runs wide in
  corners in the game, that is the first thing to look at.
- The score still rises with more recording: 12% explained on a quarter of it, 16% on half, 20% on three
  quarters, 22% on all. More driving is what helps most. A waypoint set and the route followed on roads should
  help more than free roaming, because then the picture says where the car is going.

Disk: the cache of read pictures in `data/gamepilot/cache` takes about 1.4 GB per half hour of recording and can
be deleted at any time (the next training reads the pictures again). The first small network is kept as
`data/gamepilot/models/drive-v1-20261130.pt`; nothing loads it.

## Second recording (2026-11-30, 19:44, 23 minutes of careful driving)

- The first rule for "driving" (on the gas or brake) kept only 7.9 of its 23 minutes. This PC sees the owner's
  triggers as fully on or off, never in between, and careful driving means lifting off: 790 lift-offs, three
  quarters of them under a second. Coasting between two presses up to four seconds apart now counts
  (`trainer.COAST`). Gaps over eight seconds were the petrol station and a crash; in the first recording gaps of
  four to eight seconds were mostly the map and getting out of the car.
- Driving that counts: 23.1 minutes of the first recording and 20.5 of the second, 43.6 in all.
- New model, held-back driving from both recordings: turn direction right 79% (75% to 83% over the five parts),
  21% of the steering explained, turning 42% as hard as the owner on firm turns. Still a narrow pass (20% needed).
- The headline looks like the old one (78%, 22%) because the test changed: it now includes coasting and the careful
  recording. On the same held-back frames from both recordings:

| Trained on | Turn direction right | Steering explained |
| --- | --- | --- |
| First recording, on the gas only (the model before this one) | 75% | 11% |
| Both recordings, on the gas only | 77% | 18% |
| Both recordings, with coasting (what is saved) | 79% | 21% |

- The model before this one did not carry over to careful driving at all: on the second recording's frames it was
  worse than always doing the average (minus 5%). The new one explains 21% to 23% there.
- Trained on one whole recording and tested on the other: first to second 76% direction and 3% explained, second
  to first 76% and 15%. The two drives differ (firm turns on 45% of frames in the first, 33% in the second; gas
  held 81% of the time against 50%), so a third recording should be like the second.
- Telling a braking moment apart dropped from 81% to 72% once coasting was included. The pilot does not use the
  brake output.
- In the second recording a small dark panel sat over the right middle of the game picture the whole time (in the
  first it was at the bottom right, over the black bar). The model has seen it both ways.

## First live run of the driving model (2026-11-30, 20:24)

Story mode, the owner's supercar on a country road, no coach, `--start-paused` then F10. It held the controller for
42 seconds, 35 of them with the model steering, and ended in a river. Log: `data/gamepilot/session-20261130-202437.jsonl`.

- **The game takes Jarvis's controller now.** With the owner's controller on this PC and the game played through
  the stream, the virtual one (slot 0) drives the same player. This was the open problem of the first session.
- **First 14 seconds: the picture did not change**, the director kept describing the same scene, and the "stuck"
  reflex (full brake and a 0.6 swerve for 1.5 s) ran five times. Why the car did not pull away is not known: the
  gas was at 0.65. On the recordings that "stuck" check fires on 0.6% of full-gas moments, so the check itself is
  not what is wrong. To find out: hold the gas from a standstill and time the picture (`latency.py`).
- **Then it drove off the road within about seven seconds and never steered back.** The model's steering never went
  past 0.33 and averaged 0.06. On the saved frame with the car half on the verge it said 0.07 left. Twelve seconds
  on the grass, then the river bank.
- What this says about the score: 21% of the steering explained and 79% of turn directions right, on recorded
  frames, is not a driver. The recordings hold almost no moments of being off the road and getting back, and a
  model that is unsure steers gently. The gate (20%) was too low to mean "can drive"; the model is now off unless
  the pilot is started with `--model`.
- Fixed on the way: the pilot took every controller for its own when the pad server was up, so the owner touching
  theirs would not have paused it. The pad server now reports its slot. New pilot switches: `--start-paused`,
  `--play-seconds`.

## Minimap follower (built 2026-11-30, late; not driven live yet)

Steering from geometry instead of imitation, for when a waypoint is set. `minimap.py`, `picture.py`, used by the
pilot unless `--no-minimap`.

What the minimap is (measured on the recordings, as shares of the game picture):

- It sits at x 1.7% to 17.4%, y 81.4% to 97.1%. The car's arrow never moves: 9.6% across, 93.8% down (the
  middle of the minimap, four fifths of the way down). The map turns with the car, so ahead is up.
- A set route is a cyan line that starts at the arrow: hue 83 to 88 (OpenCV), saturation about 150, value about
  200, dimmer where it is thin. Night-time land has the same hue but is dark; the "keep left" banner is hue 81
  to 82; daytime water is hue 88 to 92 and paler.
- The Jarvis chat panel floats over the right middle of the game picture on that monitor. It does not cover the minimap.

How it steers:

- The minimap is cut out and brought to 110 pixels wide. Route pixels are the certain ones plus fainter ones
  that hang together with them; things under 12 pixels long (icons) or over 11 thick (water, panels) are dropped,
  and so is the strip under the car (the street-name bar).
- From the route's nearest point to the car it walks along the line and aims at the first place 22 pixels from
  the car (pure pursuit), 2 pixels right of the line because the line runs down the middle of the road.
  Walking along the line matters: a route that doubles back beside itself would otherwise pull the car across.
- Steering is 1.2 times the angle to that point (a first guess, not tuned in the game), eased over 0.12 s. The
  gas is the director's, cut to as little as 45% when the route turns now or within 55 pixels.
- A line more than 30 pixels from the car is not followed, and the last reading is kept for 0.4 s when the line
  drops out. With no route the steering falls back to the trained model (`--model`) or the director.

Checked without the game:

- 21 tests on drawn minimaps (`python -m unittest gamepilot.test_minimap`).
- First recording: a route is read on 25% of its driving frames (it had a waypoint for part of the night); the
  second on 0.4%, all of them shoreline taken for a line, which is why far-off lines are not followed.
- By eye on 18 real frames: the line is outlined right through bends and the aim follows it; one frame with two
  parallel stretches is ambiguous even to a person.
- Against the owner's stick it agrees poorly (same direction 63% of the time when it wants to turn, 71% for the
  turning further ahead). The owner was not tracking the line in that recording, so this neither proves nor
  disproves it.
- The pilot's real control loop on recorded frames at the live window's size: route steering on 98% of a
  45-second stretch, 0.2 ms a reading.

Not known until it drives: whether the gain and look-ahead suit the car, whether the route line has the same
colour in daylight (no recording has a daytime route), and how it behaves at junctions and in traffic. It does
not see other cars at all; only the director does, about twice a second.

Also new in the pilot:

- **Flight recorder** (`data/gamepilot/runs/<time>/`, off with `--no-record`): the picture, the owner's
  controller, and what the pilot sent and why, 20 times a second, in the recorder's layout. After a run there is
  no guessing what happened.
- **The stuck reflex** needs 6 unchanged choices (was 3) and waits 3 seconds after taking the controller or
  backing out. The 14-second stall of the first live run fits the old rule: a car pulling away looks stuck for
  the first second and a half, got thrown into reverse, and looked stuck again coming out of it.
- `--max-gas` caps the gas.

## Second live try and what it changed (2026-11-30, 20:46)

The pilot never took the wheel, and the flight recorder (`data/gamepilot/runs/20261130-204633`) showed why:

- **Clicking both sticks is a move in the game** (focus). It was the hand-over switch for one commit and is gone.
  Hand-over is now **F8**, end is **F9**, in the pilot and the recorder. F10 and F12 still work outside a browser.
- **The owner had gone full screen.** The game picture then fills the whole frame, the minimap sits somewhere else,
  and the slow picture watch took 50 seconds to notice. `picture.quick_picture` now reads the layout off single
  frames (equal black bars and a 16:9 picture on the bottom edge, or no bars at all) and is believed after three
  agreeing looks, about a second and a half. Until the watch is sure, nothing is steered by the minimap. Checked
  frame by frame: 608 of 632 windowed frames right and the rest within 6 pixels or no answer; 61 of 76 full-screen
  frames exactly right and the rest within 6 pixels.
- **The route line has the same cyan in daylight** and is read there (first daytime route on record).
- **The map turns with the camera, not the car.** A live frame with the camera beside the car had the route
  running along the car's nose and off to the right of the map: the follower said full right. The car's own
  direction is the white triangle in the disc at the arrow's place, and `minimap.heading` reads it by matching
  the whole triangle (it is only a little longer than wide: 12.5 by 12.4 pixels at a 402-pixel minimap). On that
  frame: 91 degrees, and the steering came out at -0.02. On 2,160 drawn arrows at three sizes, day and night:
  worst error about 2 degrees, never the wrong corner. A recorded frame is too small to show the triangle (under
  two pixels), so there the car is taken to point up the map.
- The flight recorder also keeps the minimap at full size ten times a second (`maps/`), and the arrow reading.

## Traffic (built 2026-11-30, late; not driven live yet)

The route follower steers but is blind to everything on the road. `traffic.py` sees vehicles and people and takes
the gas away or brakes for whatever is in the car's way. On unless `--no-traffic`.

- **Seeing**: a YOLO11 medium detector (Ultralytics, AGPL-3.0, trained on everyday photographs, 40 MB, fetched once
  into `data/gamepilot/models`). GTA VI looks enough like photographs that it finds the game's cars, trucks, buses,
  motorbikes, bicycles and people. 8 ms a frame; the pilot looks 15 times a second.
- **Setup**: `gamepilot\.venv` gained `torchvision 0.26.0+cu128` (from the PyTorch cu128 index, to match the
  installed torch) and `ultralytics 8.4.224`, both installed with `--no-deps` so nothing replaced torch or OpenCV,
  plus `pyyaml tqdm requests psutil py-cpuinfo`. Its usage reports are switched off and it is told never to
  install packages by itself.
- **Which is the player's car**: with the camera behind it, it sits at x 38.5% to 61.5%, y 52.5% to 82% of the
  picture (median over 26,000 recorded driving frames; found in 93% and 97% of them). The detector often boxes it
  twice; every box on that spot is the player's.
- **How near**: against the player's own car. 1 = level with it, 2 = twice as far from the camera. From where a
  thing stands on the road (the horizon is at 42.5% down) and from how tall it looks, whichever says nearer. A
  vehicle whose wheels are hidden behind the player's car is judged by its width instead.
- **In the way**: a strip 1.25 car widths wide running up the picture from the car, narrowing with distance and
  bending with the steering. Oncoming and parked vehicles fall outside it.
- **What it does**: nearer than 2.3 full brake; up to 3.4 no gas and some brake; up to 5.5 little gas. A call
  stays in force for half a second after the thing was last seen, because the detector misses a frame now and then.
- When the minimap arrow says the camera is not behind the car, nothing can be judged to be ahead: half gas, no braking.
- Standing behind traffic is not "stuck": the backing-out reflex is held off while traffic has the gas at zero.

Checked without the game:

- 15 tests on boxes (`python -m unittest gamepilot.test_traffic`).
- By eye on 24 recorded frames where it would brake or ease off: cars ahead in the lane, a pickup crossing, a
  pedestrian in the road, lorries ahead at junctions; parked and oncoming vehicles left alone.
- Against the owner: in the first recording he slowed within a second on 48% of the frames where it would brake
  fully, against 19% when nothing was in the way; in the second 67% against 50%. He drives closer to things than
  the rule allows, which is the intention.
- Through the pilot's control loop on recorded driving: brake sent on 23% and 17% of two stretches in traffic.

What it does not do: steer around anything (behind a stopped vehicle it waits), know the car's speed (the
distances are fixed, tuned for the low gas of the first tries), or read traffic lights and stop signs.

## First drive on the route line, and the rebuild it led to (2026-11-30, 21:30)

Run `20261130-213043`: 127 s at the wheel, 99 of them steered by the route line, at night in town and on a highway
ramp. The owner: "much better", but it hit lamp posts, left the road hard a couple of times, and did not stay on
the cyan line. From the flight recorder:

- **It aimed 2 pixels right of the line on purpose** (`KEEP_RIGHT`, a guess that the line runs down the middle of
  the road). The line is a lane wide and marks the lane. The car sat a median 2 pixels right of it: the kerb side.
- **It went into corners at whatever speed it had.** At the left turn at 203 s it was doing about 18 m/s with the
  gas merely eased; it turned in late and swung wide. Same on the ramp at 328 s, which ended in a truck.
- **The minimap is drawn in perspective**, which the first follower took for a flat map. Corners of the map slide
  past the car at 94 pixels a second (402-pixel minimap) where the game's own distance read-out gives 20.5 m/s,
  and at half, a quarter and a tenth of that 60, 105 and 155 pixels further up: the square of the distance below
  a horizon 200 pixels above the car, as a ground plane does.
- **At the waypoint the line vanished and the vision model took over the steering**, which is what drove it off
  the road for the next minute.

`route.py` replaces the pixel follower in the pilot (`minimap.py` still finds the line and the arrow):

- The line is turned into a path in metres in front of the car. It is walked from its whole near end; from the
  single nearest pixel the first stretch came out a metre to one side.
- **Steering**: aim at the point the car reaches in 0.9 s (6 to 40 m), turn on the circle through it, no offset.
- **Speed**: corners of the map near the car are followed from look to look and turned into metres a second; the
  middle of the last seven looks is believed. On the run: 18 m/s where the game says 20.5, 0.0 standing still.
- **How fast it may go**: for every point of the route ahead, the circle from the car through it; the tightest one
  sets the speed (2.6 m/s2 sideways). It falls as a corner nears: 20, 13, 12, 8, 7 m/s over the five seconds before
  that left turn. Near the end of the route it comes down to a stop.
- **Pedals** hold the lower of that and the cruising speed (`--cruise`, 12 m/s = 43 km/h), with the brake.
- **When the line goes** after it was being followed, it stops and hands the wheel back.
- 17 tests (`python -m unittest gamepilot.test_route`), and the pilot's loop on the run's own minimaps: it followed,
  braked for the end of the route, stopped and paused.

Guesses still in it: the car's tightest turning circle (7 m), a metre across the road being 7.5 pixels at the car
(from the line being a lane wide), and the sideways pull it allows. None has been driven yet.

## The second route drive swung from lock to lock (2026-11-30, 21:51), and how it was retuned

Run `20261130-215132`, 40 s at the wheel. The owner: "terrible, jerking back and forth and swerving everywhere".
The flight recorder agrees: the wheel was at full lock 52% of the time and changed side every three seconds, the
line swung 6 to 10 m to either side of the car, and the car's direction on the map swung a radian each way.

- **Cause.** `route.py` as first written aimed where the car would be in 0.9 s, 6 m at least. What the pilot sees
  is about half a second old by the time the wheel has answered (the stream, the pilot's own smoothing, the
  game's slow steering), so it corrected for where the car had been, overshot, and corrected back. The first
  follower had aimed about 30 m ahead, which is why it was calm. On top of that it pulled away at half gas with
  the wheel at full lock, which spins a strong car on the spot.
- **A simulator instead of another guess.** A car with a late, sluggish wheel follows test roads through the
  pilot's own steering, speed limit and pedals (`test_route.simulate`, and a wider version used for the search:
  five different cars by turning circle and delay, six roads). The settings of the bad drive: wheel changing side
  up to 0.54 times a second, 4 of 30 roads not finished. Chosen after the search: aim 1.8 s ahead and 8 m at least,
  steer for where the car will be half a second on (`AHEAD_OF_ITSELF`), never beyond 0.85 of full lock, corners
  taken at 1.2 m/s2 sideways with braking from 45 m out. All 30 roads finished, wheel changing side at most 0.22
  times a second, typically within 0.8 m of the line.
- **What the simulator says it still does**: cuts or overshoots a tight street corner by about 1.5 m with the
  usual delay and 3 m with a long one. Aiming far enough ahead to be calm means cutting corners; it takes them
  slowly instead. The next step for corners is to steer by the line's own curve as well as by the aim point.
- **Pedals**: at most 0.35 gas below 2 m/s, less gas the more the wheel is turned, brake from 1 m/s over the target.
- On the first drive's own minimaps the new steering is the same size as the first follower's (0.24 against 0.23
  on average); the speed it allows there is 7.6 m/s in the middle (27 km/h), so it will drive slowly.
- 21 tests in `test_route` now, four of them closed-loop drives with the delay, one of which checks that the bad
  drive's settings do swing.

The simulator's car is a guess too (turning circle 5 to 9 m, delay 0.25 to 0.45 s, a wheel that eases over 0.25 to
0.45 s). It was tuned so the answer does not depend on which of those is true.
