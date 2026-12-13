# CLAUDE.md

This repo runs on a small desk device built around a Raspberry Pi. It is meant
to be a blank slate: a status display and notes tool out of the box, which its
owner extends with his own apps (games, tools, whatever he wants). When asked to
add a feature, build it as an app (see below) rather than changing the core.

## Hardware (what is physically installed)

The case is closed and will not be opened, so this is everything the device has.
Do not propose features that need hardware that is not listed here.

- **Computer:** Raspberry Pi 4 Model B, 2GB RAM, Raspberry Pi OS. Memory is
  limited, so keep apps light and avoid heavy dependencies.
- **Screen:** official Raspberry Pi 5" Touch Display 2, capacitive multi-touch.
  Native resolution is 720x1280 (portrait), used in landscape (1280x720), so
  the OS display rotation is set to match. The screen is small and dense: use
  large fonts and big touch targets.
- **Audio:** audio HAT (WM8960 codec) with two built-in microphones and a small
  speaker. The speaker is small and quiet: good for chimes and short sounds,
  not music.
- **Controls:** a 4-way joystick (UP, DOWN, LEFT, RIGHT), two action buttons
  (A, B), and a TALK button for push-to-talk and recording, plus the touchscreen.
- **Cooling:** heatsink and a small fan, powered directly from the header (no
  software control).
- **Not installed:** no keyboard, no IR, no LEDs, no sensors, no camera. Text
  entry means an on-screen keyboard or voice.

## Wiring

All inputs connect between a GPIO pin and ground, with the Pi's internal
pull-ups enabled. Pin numbers are BCM (GPIO) numbers.

| Control | GPIO | Physical pin |
|---------|------|--------------|
| UP      | 5    | 29 |
| DOWN    | 6    | 31 |
| LEFT    | 13   | 33 |
| RIGHT   | 26   | 37 |
| A       | 16   | 36 |
| B       | 22   | 15 |
| TALK    | 12   | 32 |

Other connections, none of which are available to apps:

- Display power: header pins 2, 4, and 6 (5V and ground).
- Fan: 3.3V on pin 1, ground on pin 9.
- Audio HAT: uses GPIO 2, 3 (I2C) and 18, 19, 20, 21 (I2S). **Never use these
  for anything else.** Free GPIO pins for any future wiring: 4, 7, 8, 9, 10, 11,
  14, 15, 17, 23, 24, 25, 27.

## Rules

1. **All hardware access goes through `hardware.py`.** Import `Controls`,
   `PINS`, `play_wav`, `start_recording`, and so on from it. Never hardcode a
   GPIO number or open a pin directly in an app. If a pin has to change, edit
   `hardware.py` and nothing else.
2. **Never use the reserved audio pins** (2, 3, 18, 19, 20, 21).
3. **Do not edit `/boot/firmware/config.txt`, audio config, or display
   rotation** without asking first, and tell the owner what you changed. A bad
   edit can make the device hard to recover.
4. **Apps must not crash the launcher.** Catch exceptions at the top of `run()`
   and return to the launcher with an error message on screen.
5. **Keep apps self-contained.** One folder per app under `apps/`, with its own
   assets. Do not modify another app to add a feature to yours.
6. **Test controls with `python3 hardware.py`** before debugging an app. If
   nothing prints when a button is pressed, the problem is wiring, not the app.

## Using the controls in an app

```python
from hardware import Controls, SCREEN_W, SCREEN_H, post_pygame_events

controls = Controls()

# Polling / event style:
for name in controls.get_events():   # e.g. "UP", "A", "TALK"
    ...
if controls.is_down("A"):            # held state
    ...

# pygame style: call once per frame before pygame.event.get().
# UP/DOWN/LEFT/RIGHT -> arrow keys, A -> SPACE, B -> LEFT CTRL, TALK -> T.
post_pygame_events(controls)
```

Voice input (push-to-talk):

```python
from hardware import start_recording, stop_recording
proc = start_recording("/tmp/note.wav")   # when TALK is pressed
...
stop_recording(proc)                      # when TALK is released
```

## App layout (planned)

The launcher is not written yet. The intended structure:

```
hardware.py        hardware layer (exists)
launcher.py        lists and starts apps (to be written)
apps/<name>/app.py each app exposes NAME and run(screen, controls)
```

Each app should take over the full screen while it runs and return to the
launcher when it exits. Planned default apps:

1. **Status:** idle screen showing Claude status. The plan is for Claude Code
   hooks on the owner's main computer to send a small HTTP request to this
   device when a session finishes or needs input, and for the device to show
   it with a color change and a chime. Check the current Claude Code hooks
   documentation before building this.
2. **Notes:** hold TALK to record a voice note, transcribe it, and save it to a
   file that syncs to the owner's main computer.
3. **Game:** an Asteroids-style example showing the screen, joystick, and
   buttons working together.

## Known unknowns (update this file when verified)

- [ ] The audio card name. Run `aplay -l` and `arecord -l`, then set
      `AUDIO_CARD` in `hardware.py`.
- [ ] Whether the microphones need 2-channel recording (`RECORD_CHANNELS` in
      `hardware.py`).
- [ ] Whether the audio HAT has an onboard button, and which GPIO it uses. If it
      collides with a pin in the table above, fix the table.
- [ ] Display rotation: confirm 1280x720 landscape matches the case.
- [ ] Which Python packages are installed (pygame, gpiozero).
