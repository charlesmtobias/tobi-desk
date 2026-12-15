"""hardware.py - single source of truth for this device's hardware.

Everything that touches the physical device (GPIO pins, buttons, screen,
audio) lives here. Apps should import from this module and never hardcode
GPIO numbers, so if a wire moves, it is a one-line change in this file.

Hardware: Raspberry Pi 4B, official 5" Touch Display 2, audio HAT with
built-in mics, a 5-way switch (4 directions plus a center press called
SELECT), 3 buttons (A, B, TALK), small speaker.

Run `python3 hardware.py` to test the controls. Press each one and watch
the terminal. Add --once to exit after the first press.

Pin numbers are BCM (GPIO) numbers, not physical header positions.
"""

import os
import queue
import subprocess
import threading
import time
import traceback

try:
    from gpiozero import InputDevice
    HAVE_GPIO = True
except Exception:  # gpiozero missing, or not running on a Pi
    HAVE_GPIO = False


# --------------------------------------------------------------------------
# Pins (BCM numbering). Physical header pin shown in the comment.
# Every input connects between its GPIO pin and any ground pin; the Pi's
# internal pull-up resistors are used, so no external resistors are needed.
# --------------------------------------------------------------------------
PINS = {
    "UP":     5,   # physical pin 29, joystick up
    "DOWN":   6,   # physical pin 31, joystick down
    "LEFT":   13,  # physical pin 33, joystick left
    "RIGHT":  23,  # physical pin 16, joystick right (was GPIO26, now damaged)
    "SELECT": 24,  # physical pin 18, joystick center press
    "A":      16,  # physical pin 36, primary action button
    "B":      22,  # physical pin 15, secondary action button
    "TALK":   12,  # physical pin 32, push-to-talk / record
}

# BCM pins used by the audio HAT. Do NOT assign these to anything else.
#   2, 3             I2C control bus for the audio chip
#   18, 19, 20, 21   I2S audio data
RESERVED_PINS = {2, 3, 18, 19, 20, 21}

# Not GPIO, listed so nothing else claims them:
#   Physical pins 2, 4, 6: power for the touch display (5V / GND)
#   Physical pin 1 (3.3V) + pin 9 (GND): cooling fan

# GPIO26 (physical pin 37) is damaged and does not work. Never use it.
DAMAGED_PINS = {26}

assert not (set(PINS.values()) & RESERVED_PINS), "a button pin clashes with the audio HAT"
assert not (set(PINS.values()) & DAMAGED_PINS), "a button is assigned to a damaged pin"


# --------------------------------------------------------------------------
# Screen. Native panel is 720x1280 (portrait). The case uses landscape,
# so the OS display rotation should be set to match. See CLAUDE.md.
# SCREEN_W / SCREEN_H are defaults; prefer screen.get_size() at runtime.
# --------------------------------------------------------------------------
SCREEN_W = 1280
SCREEN_H = 720


def open_screen(caption="Desk"):
    """Open the display and return a pygame surface.

    Full screen on the device. Set DESK_WINDOWED=1 to get a normal window
    instead (handy when developing on a laptop).
    """
    import pygame
    pygame.display.init()
    pygame.font.init()
    if os.environ.get("DESK_WINDOWED"):
        screen = pygame.display.set_mode((960, 540))
    else:
        screen = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
        pygame.mouse.set_visible(False)
    pygame.display.set_caption(caption)
    return screen


# --------------------------------------------------------------------------
# Controls
# --------------------------------------------------------------------------

# Hold these together for this long to force-quit an app and return to the
# launcher. It is handled here, on a background thread, so it works even if
# the app's own loop has hung. Do not remove it: without it, a bad app
# would need a power cycle to escape.
EXIT_COMBO = ("A", "B")
EXIT_COMBO_SECONDS = 1.5

# How often the pins are read. Presses are debounced in software.
POLL_SECONDS = 0.01


class Controls:
    """Reads the buttons and joystick.

    Two ways to use it:
      * polling:   controls.is_down("A") for held state
      * events:    for name in controls.get_events(): ...   (presses since
                   the last call; good for a game loop or menu)

    A small background thread reads the pins every POLL_SECONDS and debounces
    them in software. This deliberately does NOT use gpiozero's edge
    callbacks (Button.when_pressed and friends). Those run on one library
    thread shared by every pin, and it dies permanently if a late event
    arrives while pins are being released, which silently killed every button
    after the launcher handed the pins to an app. Do not add them back.

    Only ONE process can hold the buttons at a time. Create a single
    Controls per process. The launcher closes its own before starting an
    app and makes a new one when the app exits.

    Callbacks registered with on() run on the polling thread, so keep them
    short and avoid touching the screen from inside them.

    exit_combo=True (the default) makes holding A and B together for
    EXIT_COMBO_SECONDS end the whole process. The launcher passes False.

    If gpiozero is unavailable (for example while developing on a laptop),
    Controls still works but never reports presses, so apps can be tested.
    """

    def __init__(self, bounce=0.02, exit_combo=True):
        self._q = queue.Queue()
        self._devices = {}
        self._callbacks = {}
        self._down = {}
        self._stop = threading.Event()
        self._thread = None
        self._exit_combo = exit_combo
        if not HAVE_GPIO:
            print("hardware: gpiozero not available, controls disabled")
            return
        self._claim_pins()
        self._thread = threading.Thread(target=self._poll, args=(bounce,), daemon=True)
        self._thread.start()

    def _claim_pins(self, attempts=15):
        """Claim every pin, retrying for a few seconds. Another process may
        still be letting go of them (for example, the launcher handing the
        buttons to an app)."""
        for attempt in range(attempts):
            try:
                for name, pin in PINS.items():
                    self._devices[name] = InputDevice(pin, pull_up=True)
                return
            except Exception:
                for device in self._devices.values():
                    device.close()
                self._devices.clear()
                if attempt == attempts - 1:
                    raise
                time.sleep(0.2)

    def _poll(self, bounce):
        needed = max(1, round(bounce / POLL_SECONDS))    # samples that must agree
        stable = {name: False for name in self._devices}
        changing = {name: 0 for name in self._devices}
        combo_since = None
        while not self._stop.wait(POLL_SECONDS):
            for name, device in self._devices.items():
                try:
                    raw = bool(device.is_active)
                except Exception:
                    continue
                if raw == stable[name]:
                    changing[name] = 0
                    continue
                changing[name] += 1
                if changing[name] >= needed:
                    stable[name] = raw
                    changing[name] = 0
                    if raw:
                        self._pressed(name)
            self._down = dict(stable)
            if self._exit_combo and all(stable.get(n) for n in EXIT_COMBO):
                if combo_since is None:
                    combo_since = time.monotonic()
                elif time.monotonic() - combo_since >= EXIT_COMBO_SECONDS:
                    os._exit(0)
            else:
                combo_since = None

    def _pressed(self, name):
        self._q.put(name)
        for callback in self._callbacks.get(name, []):
            try:
                callback()
            except Exception:       # a buggy callback must not stop the polling
                traceback.print_exc()

    def on(self, name, callback):
        """Call callback() whenever the named control is pressed."""
        self._callbacks.setdefault(name, []).append(callback)

    def is_down(self, name):
        """True while the named control is held."""
        return bool(self._down.get(name, False))

    def get_events(self):
        """Return a list of control names pressed since the last call."""
        events = []
        while True:
            try:
                events.append(self._q.get_nowait())
            except queue.Empty:
                return events

    def close(self):
        """Release the GPIO pins so another process can use them.

        Closing the devices alone is not enough: gpiozero's lgpio backend
        keeps the pins claimed until its pin factory is closed, so that is
        closed here too. A new factory is created the next time Controls()
        is built.
        """
        self._stop.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=1.0)
        for device in self._devices.values():
            device.close()
        self._devices.clear()
        self._down = {}
        if HAVE_GPIO:
            from gpiozero import Device
            factory = Device.pin_factory
            if factory is not None:
                factory.close()
                Device.pin_factory = None


# Key mapping so pygame games can use normal keyboard-style events.
PYGAME_KEYMAP = {
    "UP": "K_UP",
    "DOWN": "K_DOWN",
    "LEFT": "K_LEFT",
    "RIGHT": "K_RIGHT",
    "SELECT": "K_RETURN",
    "A": "K_SPACE",
    "B": "K_LCTRL",
    "TALK": "K_t",
}


def post_pygame_events(controls):
    """Turn control presses into pygame KEYDOWN events.

    Call once per frame, before pygame.event.get(). Only KEYDOWN is posted;
    use controls.is_down(name) if you need to know a control is held.
    """
    import pygame
    for name in controls.get_events():
        key = getattr(pygame, PYGAME_KEYMAP[name])
        pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=key))


# --------------------------------------------------------------------------
# Audio. Uses ALSA command-line tools (aplay / arecord).
# --------------------------------------------------------------------------
# Set this once you know the HAT's card name. Run `aplay -l` and
# `arecord -l`, find the HAT, and use e.g. "hw:1,0". None means "system
# default", which may or may not be the HAT.
AUDIO_CARD = None

RECORD_RATE = 16000     # Hz, a good fit for speech
RECORD_CHANNELS = 2     # the audio chip may require 2; change to 1 if it works


def play_wav(path):
    """Play a WAV file without blocking. Returns the subprocess."""
    cmd = ["aplay", "-q"]
    if AUDIO_CARD:
        cmd += ["-D", AUDIO_CARD]
    cmd.append(path)
    return subprocess.Popen(cmd)


def start_recording(path):
    """Start recording from the mics to a WAV file. Returns the subprocess.

    Push-to-talk pattern: call this when TALK goes down, then pass the
    returned process to stop_recording() when TALK is released.
    """
    cmd = ["arecord", "-q", "-f", "S16_LE",
           "-r", str(RECORD_RATE), "-c", str(RECORD_CHANNELS)]
    if AUDIO_CARD:
        cmd += ["-D", AUDIO_CARD]
    cmd.append(path)
    return subprocess.Popen(cmd)


def stop_recording(proc):
    """Stop a recording started with start_recording()."""
    proc.terminate()
    proc.wait(timeout=2)


# --------------------------------------------------------------------------
# Self-test: python3 hardware.py [--once]
# --------------------------------------------------------------------------
if __name__ == "__main__":
    import sys

    once = "--once" in sys.argv
    ctl = Controls()
    print("Press each button and the joystick directions. Ctrl-C to quit.")
    try:
        while True:
            for event in ctl.get_events():
                print("pressed:", event)
                if once:
                    ctl.close()
                    sys.exit(0)
            time.sleep(0.01)
    except KeyboardInterrupt:
        print("\nbye")
        ctl.close()
