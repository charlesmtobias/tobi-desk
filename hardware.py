"""hardware.py - single source of truth for this device's hardware.

Everything that touches the physical device (GPIO pins, buttons, audio)
lives here. Apps should import from this module and never hardcode GPIO
numbers, so if a wire moves, it is a one-line change in this file.

Hardware: Raspberry Pi 4B, official 5" Touch Display 2, audio HAT with
built-in mics, 3 buttons, 4-way joystick, small speaker.

Run `python3 hardware.py` to test the controls. Press each one and watch
the terminal.

Pin numbers are BCM (GPIO) numbers, not physical header positions.
"""

import queue
import subprocess

try:
    from gpiozero import Button
    HAVE_GPIO = True
except Exception:  # gpiozero missing, or not running on a Pi
    HAVE_GPIO = False


# --------------------------------------------------------------------------
# Pins (BCM numbering). Physical header pin shown in the comment.
# Every input connects between its GPIO pin and any ground pin; the Pi's
# internal pull-up resistors are used, so no external resistors are needed.
# --------------------------------------------------------------------------
PINS = {
    "UP":    5,   # physical pin 29, joystick up
    "DOWN":  6,   # physical pin 31, joystick down
    "LEFT":  13,  # physical pin 33, joystick left
    "RIGHT": 26,  # physical pin 37, joystick right
    "A":     16,  # physical pin 36, primary action button
    "B":     22,  # physical pin 15, secondary action button
    "TALK":  12,  # physical pin 32, push-to-talk / record
}

# BCM pins used by the audio HAT. Do NOT assign these to anything else.
#   2, 3         I2C control bus for the audio chip
#   18, 19, 20, 21   I2S audio data
RESERVED_PINS = {2, 3, 18, 19, 20, 21}

# Not GPIO, listed so nothing else claims them:
#   Physical pins 2, 4, 6: power for the touch display (5V / GND)
#   Physical pin 1 (3.3V) + pin 9 (GND): cooling fan

assert not (set(PINS.values()) & RESERVED_PINS), "a button pin clashes with the audio HAT"


# --------------------------------------------------------------------------
# Screen. Native panel is 720x1280 (portrait). The case uses landscape,
# so the OS display rotation should be set to match. See CLAUDE.md.
# --------------------------------------------------------------------------
SCREEN_W = 1280
SCREEN_H = 720


# --------------------------------------------------------------------------
# Controls
# --------------------------------------------------------------------------
class Controls:
    """Reads the buttons and joystick.

    Two ways to use it:
      * polling:   controls.is_down("A") for held state
      * events:    for name in controls.get_events(): ...   (presses since
                   the last call; good for a game loop or menu)

    Callbacks registered with on() run on a background thread, so keep them
    short and avoid touching the screen from inside them.

    If gpiozero is unavailable (for example while developing on a laptop),
    Controls still works but never reports presses, so apps can be tested.
    """

    def __init__(self, bounce=0.03):
        self._q = queue.Queue()
        self._buttons = {}
        self._callbacks = {}
        if not HAVE_GPIO:
            print("hardware: gpiozero not available, controls disabled")
            return
        for name, pin in PINS.items():
            btn = Button(pin, pull_up=True, bounce_time=bounce)
            btn.when_pressed = lambda n=name: self._pressed(n)
            self._buttons[name] = btn

    def _pressed(self, name):
        self._q.put(name)
        for cb in self._callbacks.get(name, []):
            cb()

    def on(self, name, callback):
        """Call callback() whenever the named control is pressed."""
        self._callbacks.setdefault(name, []).append(callback)

    def is_down(self, name):
        """True while the named control is held."""
        btn = self._buttons.get(name)
        return bool(btn and btn.is_pressed)

    def get_events(self):
        """Return a list of control names pressed since the last call."""
        events = []
        while True:
            try:
                events.append(self._q.get_nowait())
            except queue.Empty:
                return events


# Key mapping so pygame games can use normal keyboard-style events.
PYGAME_KEYMAP = {
    "UP": "K_UP",
    "DOWN": "K_DOWN",
    "LEFT": "K_LEFT",
    "RIGHT": "K_RIGHT",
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
# Self-test: python3 hardware.py
# --------------------------------------------------------------------------
if __name__ == "__main__":
    import time

    ctl = Controls()
    print("Press each button and the joystick directions. Ctrl-C to quit.")
    try:
        while True:
            for event in ctl.get_events():
                print("pressed:", event)
            time.sleep(0.01)
    except KeyboardInterrupt:
        print("\nbye")
