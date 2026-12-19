# CLAUDE.md

This repo runs on a small desk device built around a Raspberry Pi. It is meant
to be a blank slate: a status display and notes tool out of the box, which its
owner extends with his own apps (games, tools, whatever he wants). When asked to
add a feature, build it as an app (see "Apps" below) rather than changing the
core files.

## Hardware (what is physically installed)

The case is closed and will not be opened, so this is everything the device has.
Do not propose features that need hardware that is not listed here.

- **Computer:** Raspberry Pi 4 Model B, 4GB RAM (about 3.7 GiB usable),
  Raspberry Pi OS 64-bit. Keep apps light and avoid heavy dependencies.
- **Screen:** official Raspberry Pi 5" Touch Display 2, capacitive multi-touch.
  Native resolution is 720x1280 (portrait), used in landscape (1280x720), so
  the OS display rotation is set to match. The screen is small and dense: use
  large fonts and big touch targets.
- **Audio:** audio HAT (WM8960 codec) with two built-in microphones and a small
  speaker. The speaker is small and quiet: good for chimes and short sounds,
  not music.
- **Controls:** a 5-way switch (UP, DOWN, LEFT, RIGHT, and SELECT, the center
  press), two action buttons (A, B), and a TALK button for push-to-talk and
  recording, plus the touchscreen. The SET and RST buttons on the switch module
  are not wired.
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
| RIGHT   | 23   | 16 |
| SELECT  | 24   | 18 |
| A       | 16   | 36 |
| B       | 22   | 15 |
| TALK    | 12   | 32 |

Other connections, none of which are available to apps:

- Display power: header pins 2, 4, and 6 (5V and ground).
- Fan: 3.3V on pin 1, ground on pin 9.
- Audio HAT: uses GPIO 2, 3 (I2C) and 18, 19, 20, 21 (I2S). **Never use these
  for anything else.** Free GPIO pins for any future wiring: 4, 7, 8, 9, 10, 11,
  14, 15, 17, 25, 27.
- **GPIO26 (physical pin 37) is damaged. Never use it.**

## Rules

1. **All hardware access goes through `hardware.py`.** Import `Controls`,
   `PINS`, `open_screen`, `play_wav`, `start_recording`, and so on from it.
   Never hardcode a GPIO number or open a pin directly in an app. If a pin has
   to change, edit `hardware.py` and nothing else.
2. **Never use the reserved audio pins** (2, 3, 18, 19, 20, 21).
3. **Do not edit `/boot/firmware/config.txt`, audio config, or display
   rotation** without asking first, and tell the owner what you changed. A bad
   edit can make the device hard to recover.
4. **Create one `Controls()` per process.** Only one process can hold the
   buttons at a time. The launcher releases them while an app runs, so an app
   should create its own `Controls()` at startup and call `close()` on exit.
5. **Do not remove the exit combo.** Holding A and B together for 1.5 seconds
   ends the running app and returns to the launcher. It lives in `Controls`, so
   it works even if an app's loop has frozen. An app that needs A and B held
   together for longer than that should use something else.
6. **Let errors surface.** It is fine for an app to crash: the launcher shows the
   last line of the error and returns to the menu. Do not silently swallow
   exceptions.
7. **Keep apps self-contained.** One folder per app under `apps/`, with its own
   assets. Do not modify another app to add a feature to yours.
8. **Test controls with `python3 hardware.py`** (add `--once` to exit after the
   first press) before debugging an app. If nothing prints when a button is
   pressed, the problem is wiring, not the app.
9. **Never read buttons with gpiozero callbacks** (`Button`, `when_pressed`, and
   so on) anywhere. `Controls` polls the pins on purpose. gpiozero's callbacks
   run on one shared thread that dies for good if a late event arrives while
   pins are being released, and after that no button works in that process.
   Use `Controls.get_events()`, `is_down()`, or `on()` instead.

## Apps

```
hardware.py         hardware layer: pins, controls, screen, audio
launcher.py         the home screen the device boots into: a grid of app icons
theme.py            the shared light, Apple-style look (colors, fonts, cards, icons)
apps/<name>/app.py  one folder per app; run as its own process
apps/hello/         a minimal example to copy
apps/status/        the Claude status display
apps/settings/      device info, brightness, time and clock, restart and shut down
apps/clock/         stopwatch, timer, pomodoro, world clock
apps/picture_frame/ photo slideshow or a single full-screen photo
pictures/           the photos the Picture Frame shows (not in git)
status_server.py    background receiver for status messages (see below)
timekeeping.py      shared clock settings, time formats, timers, alarms
tools/              claude_status_hook.py runs on the owner's other computer;
                    the *_boot.sh and start_launcher.sh scripts run on this device
state/              runtime data (status, password); not in git
```

To add an app: make `apps/<name>/app.py` and put `NAME = "Label"` near the top
of it (this is the text in the menu). The launcher finds it on its next start,
and again each time an app exits. Apps are started with the project folder on
`PYTHONPATH`, so `import hardware` works from inside an app.

A typical app:

```python
NAME = "My App"

import pygame
import hardware

def main():
    screen = hardware.open_screen("My App")   # full screen on the device
    controls = hardware.Controls()            # hold A + B to quit, built in
    clock = pygame.time.Clock()
    while True:
        for name in controls.get_events():    # "UP", "A", "TALK", ...
            ...
        if controls.is_down("A"):             # held state
            ...
        for event in pygame.event.get():      # touch arrives as mouse clicks
            ...
        # draw, then:
        pygame.display.flip()
        clock.tick(30)

if __name__ == "__main__":
    main()
```

To use pygame key events instead, call `hardware.post_pygame_events(controls)`
once per frame before `pygame.event.get()`. UP/DOWN/LEFT/RIGHT map to the arrow
keys, SELECT to ENTER, A to SPACE, B to LEFT CTRL, and TALK to T.

Voice input (push-to-talk):

```python
from hardware import start_recording, stop_recording
proc = start_recording("/tmp/note.wav")   # when TALK is pressed
...
stop_recording(proc)                      # when TALK is released
```

## Look and feel

The device uses an Apple-style theme with a light and a dark mode, defined once
in `theme.py`. The launcher, Settings, Clock, Status, and Hello all use it. The
owner picks the mode in Settings > Display (saved as `dark_mode` in
`state/settings.json`). New utility apps should use the theme too:

```python
import theme
screen.blit(theme.background(screen.get_size()), (0, 0))   # soft light gradient
theme.card(screen, rect)                                    # white rounded card
font = theme.font(36, bold=True)                            # clean system font
# colors: theme.TEXT, theme.DIM, theme.ACCENT, theme.GREEN, theme.ORANGE, ...
```

Always write `theme.TEXT`, `theme.CARD`, and so on at the moment you draw. Never
copy theme colors into your own module-level constants: the neutral colors change
with the mode, and a copy would stay stuck in the old mode. An app reads the mode
when it starts. Only the launcher and Settings switch live, by calling
`theme.reload()`. The bright colors (`theme.ACCENT`, `GREEN`, `ORANGE`, ...) are
the same in both modes. To test a mode, run with `DESK_THEME=dark` or
`DESK_THEME=light`.

Games and full-screen visuals may use their own style (Asteroids is black with
white vector lines on purpose). Keep text large and touch targets big.

The launcher shows each app as a rounded icon with its name underneath. An app
chooses its icon with two optional lines near the top of its `app.py`:

```python
NAME = "My Game"
ICON = "game"              # status, settings, hello, asteroids, clock, notes, photos, game
ICON_COLOR = "#FF9500"     # optional
```

With no `ICON`, the app gets a colored tile with the first letter of its name,
and a color is chosen for it automatically. Icons are drawn in code by default.
To add a new built-in symbol, add it to `draw_glyph()` in `theme.py`.

An app can use its own picture instead: put a file named `icon.png` in the
app's folder (`apps/my_game/icon.png`). It replaces the drawn icon. Use a
square picture of at least 300 x 300 pixels. A wide or tall picture is cropped
to fill the rounded tile, a transparent picture shows the app's color behind
it, and the launcher rounds the corners itself. A file over 10 MB, or one that
is not a readable picture, is ignored and the drawn icon is used.

In the launcher the joystick moves between icons, pressing it (SELECT) or A
opens one, and tapping an icon opens it. The top right shows the current
Claude status.

## Developing on a laptop

`DESK_WINDOWED=1 python3 launcher.py` runs the launcher in a window, and the same
variable works for any single app. With no GPIO available, `Controls` stays
silent, so use the keyboard: arrow keys, SPACE or ENTER to open or act, ESC to
quit the launcher or an app.

## Claude status feature

Shows what Claude Code is doing on the owner's computer. Three parts:

```
tools/claude_status_hook.py   runs on the OWNER'S COMPUTER, called by Claude Code hooks
status_server.py              runs on this device, receives the messages
apps/status/app.py            the Status app: full-screen color + chime
```

- The hook script sends `{"session", "project", "state"}` to the receiver with
  an HTTP POST to `/event` on port 8765. State is `idle`, `working`,
  `needs_you`, `done`, or `ended`. The `X-Desk-Token` header must match the
  password in `state/token.txt`.
- The receiver keeps the latest state of each session in `state/status.json`.
  Apps read it with `status_server.read_sessions()`. Do not write that file
  from an app; go through the receiver.
- `tools/claude-hooks-example.json` maps Claude Code events to states
  (UserPromptSubmit and PostToolUse to working, PermissionRequest and
  StopFailure to needs_you, Stop to done, SessionEnd to ended). The Notification
  event is deliberately not used: Claude Code also sends it as an idle reminder,
  which made the screen turn orange when nothing needed attention. It goes into
  `~/.claude/settings.json` on the owner's computer, and the script reads its
  device address and password from `~/.desk_status.json` there.
- The hook script is built never to slow Claude Code down: it prints nothing,
  always exits 0, gives up after about a second, and backs off for a minute
  when the device is unreachable. Keep it that way.
- Sessions that go silent expire on their own (`EXPIRY_SECONDS` in
  `status_server.py`), so a closed or crashed Claude Code window cannot leave a
  stale status on the screen. Apps should read sessions with
  `read_active_sessions()`, not `read_sessions()`.
- Run the receiver with `python3 status_server.py`. It is not set up to start
  at boot yet.
- Preview the Status screen without any hooks:
  `DESK_STATUS_DEMO=1 python3 apps/status/app.py` (cycles through the states).
- Claude Code sessions that run in the cloud do not read the owner's local
  settings, so they will not report status.

## Settings app

`apps/settings/app.py` shows the Wi-Fi name and signal, IP address, the SSH
command to log in, the status receiver's host, port, and password, system
health (temperature, memory, disk, uptime, under-voltage check), and has
brightness and restart or shut down.

- Brightness is written to `/sys/class/backlight/*/brightness`, never below
  10%, and saved in `state/settings.json`. Nothing re-applies the saved value at
  boot yet, so do that when boot startup is set up.
- Writing the backlight needs permission. If the Display page says "No
  permission to change brightness", the fix is a udev rule that makes the file
  writable by the `video` group. Ask the owner before adding it.
- Restart and shut down run `systemctl reboot` and `systemctl poweroff`, with a
  confirmation step that defaults to Cancel.
- Test mode: `DESK_SETTINGS_DRY_RUN=1` simulates brightness and only prints what
  restart and shut down would do. Use it when developing on a laptop.
- The Time & clock page switches between a 12 and 24-hour clock and changes the
  device's time zone from a short list (`timekeeping.ZONES`). The time zone is
  changed with `sudo -n timedatectl set-timezone`, which only works when the
  user has passwordless sudo (the Raspberry Pi OS default). If it says it needs
  admin rights, run `sudo timedatectl set-timezone <Zone>` over SSH instead.
- Not built yet: changing Wi-Fi from the screen (needs an on-screen keyboard)
  and sound volume (waits for the audio board).

## Picture Frame

`apps/picture_frame/app.py` shows photos from the `pictures/` folder (the project
folder, including sub-folders; override with `DESK_PICTURES_DIR`). JPG, PNG, BMP,
GIF, and WebP work. iPhone HEIC does not (it counts them and tells the owner to
export JPEGs). The folder is rescanned every minute, so photos copied in appear on
their own. Copy photos over with, for example,
`scp *.jpg user@host.local:desk/pictures/`.

- Controls: LEFT / RIGHT previous and next, A pause or resume, B settings, SELECT
  show the on-screen controls. Touch: swipe for previous and next, tap for the
  controls. A paused frame is a lasting single full-screen photo: it reopens paused
  on the same picture.
- Settings (saved as `frame` in `state/settings.json`): how often to change, shuffle
  or in order, fit the whole photo or fill the screen, fade, and a clock on the photo.
- Photos are prepared on a background thread, one ahead, at screen size. With
  Pillow (`python3-pil`) JPEGs decode at reduced size, the camera's rotation is
  honored, and portrait photos get blurred sides instead of black bars. Without it
  everything still works but phone photos can appear sideways.
- An unreadable photo is skipped and remembered until the file changes.
- Not built: albums, a way to choose a photo from a grid, uploading from a phone
  browser, or starting the frame automatically after the screen sits idle.

## Clock app and timers

`apps/clock/app.py` has four tabs: Stopwatch, Timer, Pomodoro, and World Clock.
LEFT / RIGHT change tabs. A is the main action (start, stop, pause, dismiss), B
the secondary one (lap, reset, skip). Everything also has an on-screen button.
The pomodoro runs 25 minutes of focus, a 5 minute break, and a 15 minute break
after every fourth focus session (`POMO_LENGTHS` in `timekeeping.py`).

All of the clock logic is in `timekeeping.py`, shared by the launcher, the Clock
app, and Settings. Reuse it instead of writing new timer code:

```python
import timekeeping as tk
tk.format_time(tk.now_local())          # "9:41 PM" or "21:41", honoring the setting
tk.use_24h()                            # the 12 / 24-hour setting
tk.get_setting("x", default); tk.set_setting("x", value)   # state/settings.json
clock = tk.load_clock(); tk.save_clock(clock)              # state/clock.json
```

The stopwatch and the countdowns are saved as absolute wall-clock times in
`state/clock.json`, so they keep running while another app is open. The home
screen shows what is running as a small pill and rings when a timer finishes
(with `tk.play_alarm()`). Limit: an alarm that goes off while a different app
is open waits, and rings when the owner returns to the home screen. Tapping the
time at the top of the home screen opens the Clock app.

## Starting at boot

The device is meant to boot straight into the launcher, with no desktop visible.

- `tools/install_boot.sh` (run once on the Pi, as the normal user) edits the
  desktop session's autostart (`~/.config/labwc/autostart`) so it runs
  `tools/start_launcher.sh` instead of the panel and desktop background, adds a
  systemd service (`desk-status.service`) that keeps `status_server.py` running,
  and makes sure desktop auto-login is on and screen blanking is off.
- `tools/start_launcher.sh` restarts the launcher if it crashes. If the launcher
  exits normally (ESC on a keyboard) or keeps crashing right after starting, it
  brings the regular desktop back, so there is always a way in. The launcher's
  output goes to `state/launcher.log`.
- `tools/uninstall_boot.sh` puts everything back to the normal desktop.
- Over SSH the receiver can be controlled with `sudo systemctl status|restart
  desk-status`, and the launcher can be restarted by rebooting.
- The launcher re-applies the saved brightness each time it starts, because the
  screen resets to full brightness at boot.
- When changing the launcher, test it with `DESK_WINDOWED=1 python3 launcher.py`
  first. A launcher that crashes at boot falls back to the desktop after a few
  tries, so a mistake will not lock anyone out.

## Planned (not yet written)

1. **Notes:** hold TALK to record a voice note, transcribe it, and save it to a
   file that syncs to the owner's main computer.
2. Changing Wi-Fi from the screen, and sound volume.

## Known unknowns (update this file when verified)

- [ ] The audio card name. Run `aplay -l` and `arecord -l`, then set
      `AUDIO_CARD` in `hardware.py`.
- [ ] Whether the microphones need 2-channel recording (`RECORD_CHANNELS` in
      `hardware.py`).
- [ ] Whether the audio HAT has an onboard button, and which GPIO it uses. If it
      collides with a pin in the table above, fix the table.
- [ ] Display rotation: confirm 1280x720 landscape matches the case.
- [ ] Whether the launcher's full-screen mode behaves on the real display (it
      has only been tested headless).
