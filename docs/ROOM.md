# The room: who touches what

Written 2026-12-07 from the code. The bedroom's shared things are each changed by several features. This is the
list, so that a change to one feature can be checked against the others, and so that the things can be moved one
by one under `room.py`, which decides who has a thing when more than one feature wants it.

Update this file in the same commit as any change to who touches what.

## How it is meant to work

A feature never changes a shared thing directly. It asks `room.py`:

```python
got = room.claim("projector", "night", "night display")   # refused while someone who outranks night has it
room.release("projector", "night")                         # the next holder gets it, or it goes back to usual
room.free("projector")                                     # nobody has it: whoever asks may set it
```

`room.ORDER` says who outranks whom. A new feature adds its name there and claims; it does not need to know the
other features. What the owner asks for out loud or on the phone is not a hold: it is done at once, and a "dark"
hold stops counting the moment the thing is found lit.

## Where each thing stands

| Thing | Under room.py | Who changes it today |
| --- | --- | --- |
| Projector picture (PC, night display, dark) | **Yes**: order is empty room, then night mode, then night work mode | See below |
| Room lights (ceiling, lamp) | No | Home Assistant automations, `cinema`, `lights_out`, `night_mode` and `night_work` (both through HA), `home_control` tool |
| Monitor strips and screen sync | No | `cinema`, `night_mode`, `night_work`, `lights_out`, `wall`, `jarvis.py` (strips_fit), HA night automation, `screen_sync` tool |
| PC lights (keyboard, case, card) | No | `night_mode`, `night_work`, `lights_out`, `pc_lights` tool, `scripts/rgb_flow.py` |
| Screens powered down | No | `night_work`, `lights_out`, `pc_lights` tool, `night_mode` (keep-dark hold); woken by `room_power` (not while the hold is on) and by any key |
| PC sleep and wake | **Partly**: a hold that keeps it awake (`room.claim("pc", who, "awake")`), read by the empty-room rule | `night_mode`, `room_power`, `sleep_computer` tool; kept awake by `room_power`, `night_work` and `wall`; woken by HA |
| Volume of any speaker | In one place: `sound.py` (not under room.py: it is only ever the owner's ask) | `set_volume` and `media_control` tools; `remote.sound` and `morning_wakeup` still set a level their own way |
| Which speaker the PC plays through | No | `jarvis.py` (speaker ready, sound off projector, alarm), `cinema`, `voice`, `presence_greeting` |
| Monitors black | No | `cinema` only |

### Projector picture

| Who | What it does | Through room.py |
| --- | --- | --- |
| `night_mode._projector` | Night display for the night (dark if it can't be put up), PC picture back when night mode ends | Yes, holder `night` |
| `room_power._dark` / `_light` | Dark after 90 empty minutes, lit when someone is back | Yes, holder `empty` |
| `night_work._projector` | Dark while night work mode is on, PC picture back when it ends | Yes, holder `work` (night mode asked for later takes it over) |
| `jarvis.py` projector_switched_on | PC picture when the projector appears (its remote, or the PC waking) | Asks `room.free`, and not at night |
| `tools.projector`, phone remote | The owner's own asks: on, off, pc, night, standby, volume, keys | No: the owner outranks every holder |
| `wall._on_the_projector` | PC picture when the wall is opened by request | No: an owner's ask |
| `jarvis.py` projector_speakers | PC picture and volume for the morning alarm | No: the alarm outranks every holder |
| `projector.start_dimmer` | Laser power follows what is shown and the hour | No: brightness, not picture |
| `cinema.start` | Refuses to start unless the projector is lit; does not change its picture | - |

### Room lights

- Home Assistant (runs with the PC off): presence on/off (`bedroom_lights_presence` on `binary_sensor.bedroom_occupied`),
  the switched-off-by-hand hold (`input_boolean.bedroom_lights_manual_off`), night mode (`bedroom_night_mode`),
  night work mode (`bedroom_night_work_mode`: off as its switch goes on, and presence leaves them off), nap
  mode (`input_boolean.nap_mode`), and the 6:00 to 7:10 alarm window (`scripts/bedroom_morning_window.py`).
- `cinema._room_lights`: off for a film, back on after unless night mode is on (it asks `night_mode.is_on` by name).
- `lights_out.lights_off`: off when the camera shows the owner asleep, 10 PM to 5 AM, at most twice a night.
- `home_control` tool: whatever the owner asks.

### Strips, screen sync, PC lights

- `cinema._strips`: follow the film, dim amber, or off; puts back what it found.
- `night_mode`: screen sync stopped as night mode goes on and kept stopped while it lasts (relights the candle
  through `pc_lights.desk_candle` if HyperHDR came back); PC lights red before sleep, flow back after a wake;
  screen sync back when night mode ends (a wake after night mode already ended switches it on whether or not it
  was on before, and whether or not a film is running).
- HA `bedroom_night_mode`: strips red at 5% on WLED's Candle effect (live override released) from the moment
  night mode goes on until it ends (since 2026-12-09); put back from a scene when it ends.
- `wall._capture`: pauses screen sync's capture while a protected film plays.
- `jarvis.py` strips_fit: re-aims the strips when the projector comes or goes.
- `lights_out`: backlights, RGB and both screens off.
- `night_work`: screen sync stopped (and kept stopped), strips on the red 5% Candle (`pc_lights.desk_candle`), RGB
  and both screens off while its switch is on; what it found (the colour flow, screen sync, or the strips' own
  colour and effect, or off) is put back when it ends, and the screens are woken. It
  does not know about a film: asked for during movie night, it darkens the strips the film was using.
- `pc_lights` keep-dark hold (2026-12-10): any "screens off" (the tool, `night_work`, `lights_out`) and
  `night_mode.sleep_pc` start it; every 45 seconds, after two minutes without a key or the mouse, the screens are
  switched off again. It ends on "screens on" (also `night_work` ending), night mode ending, or the morning alarm
  or 9:30 AM. While it is on, `room_power` does not wake the screens when someone is seen.

### PC sleep and wake

- `night_mode.sleep_pc`: 15 seconds after night mode goes on.
- `room_power`: after 90 empty minutes and a look with the camera; held off by running work, a film, or remote
  use (the owner's phone away from home, a Claude session in the last 90 minutes, a Chrome Remote Desktop
  connection). The owner switches it with the `empty_room_rule` tool (preferences `room_power`), no restart.
- `tools.sleep_computer`: the owner's ask. All three go through `tools._suspend`.
- Kept awake by `room_power._keep_awake` (while night mode is off), `wall.hold_display` (during a film) and
  `night_work` (while night work mode is on: its watcher tells Windows, and it holds `"pc"` in `room.py`).
- `room_power._busy` reads `room.holders("pc")`: the empty-room rule does not sleep a PC a feature holds awake.
  The owner's own asks (`sleep_computer`, night mode) do not read it. A PC that has slept ends night work mode.
- `night_work` hands over to night mode when the work is done (half an hour without any, counting Jarvis's own
  running work and any Claude Code or Codex session log on the PC): it switches Home Assistant's
  `input_boolean.night_mode` on and nothing else, so the sleep is still `night_mode.sleep_pc`.
- Woken by Home Assistant: a walk-in (`bedroom_pc_wake_on_entry`), a text (`jarvis_text_wakes_pc`), the alarm.

### Sound output and volume

- `sound.py` (2026-12-07): lists every output, which one the PC's sound plays through and which one Jarvis's voice
  uses, and sets any of them by name. The `set_volume` and `media_control` tools go through it.

- `jarvis.py` bedroom_speaker_ready: reconnects the Bose and makes it the Windows default.
- `jarvis.py` sound_off_projector: moves the default back to the Bose when the projector appears.
- `jarvis.py` projector_speakers: the alarm plays on the projector's speakers when it is lit, at volume 40 or more.
- `cinema._sound`: the projector's speakers for a film when asked, back after.
- `morning_wakeup`: raises the speaker's volume for the alarm, restores it after.
- `remote.sound`: the phone's volume buttons, on whatever the Windows default is.
- `voice.reclaim_output` (every 20 seconds): the voice back on the chosen speaker.

## To move next, in this order

1. **Which speaker the PC plays through.** Three features set the Windows default device and none knows what the
   others chose. Give `room.py` a "sound" thing, and move `remote.sound` and the alarm's volume onto `sound.py`.
2. **Strips and screen sync.** Night mode's wake path can switch screen sync on during a film.
3. **PC sleep.** One place that says who may ask for sleep and what holds it off. Started 2026-12-07: the hold
   is there (`"pc"`); running work and a film still hold it off their own way, in `room_power._busy`.
4. **Room lights.** Last, because half of it lives in Home Assistant and has to keep working with the PC off.
