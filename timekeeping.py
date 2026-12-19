"""timekeeping.py - shared clock settings, time formats, stopwatch, timer, pomodoro.

Used by the launcher (the clock, the running-timer pill, the alarm popup), the
Clock app, and Settings (12/24-hour, time zone).

Anything that has to survive leaving an app lives in state/clock.json. The
stopwatch and the countdowns store absolute wall-clock times, so they keep
running while you are in another app, and the launcher can show them and ring
the alarm when you get back to the home screen.

Alarms ring on the home screen and inside the Clock app. An alarm that goes
off while another app is open waits, and rings when you return to the home
screen.
"""

import datetime
import json
import math
import os
import struct
import subprocess
import tempfile
import time
import wave

import hardware

try:
    import zoneinfo
except ImportError:             # very old Python
    zoneinfo = None

ROOT = os.path.dirname(os.path.abspath(__file__))
STATE_DIR = os.environ.get("DESK_STATE_DIR", os.path.join(ROOT, "state"))
SETTINGS_FILE = os.path.join(STATE_DIR, "settings.json")
CLOCK_FILE = os.path.join(STATE_DIR, "clock.json")


# --------------------------------------------------------------------------
# Small JSON files
# --------------------------------------------------------------------------
def _read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, type(default)) else default
    except (OSError, ValueError):
        return default


def _write_json(path, data):
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(tmp, path)
    except OSError:
        pass


def get_setting(key, default=None):
    return _read_json(SETTINGS_FILE, {}).get(key, default)


def set_setting(key, value):
    """Change one setting without disturbing the others."""
    settings = _read_json(SETTINGS_FILE, {})
    settings[key] = value
    _write_json(SETTINGS_FILE, settings)


def use_24h():
    return bool(get_setting("clock_24h", False))


# --------------------------------------------------------------------------
# Formatting
# --------------------------------------------------------------------------
def now_local():
    if hasattr(time, "tzset"):
        time.tzset()            # notice a time zone change made while we are running
    return datetime.datetime.now().astimezone()


def format_time(dt, h24=None, seconds=False):
    """'9:41 PM' or '21:41' (add seconds=True for '9:41:07 PM')."""
    if h24 is None:
        h24 = use_24h()
    tail = ":%02d" % dt.second if seconds else ""
    if h24:
        return "%02d:%02d%s" % (dt.hour, dt.minute, tail)
    return "%d:%02d%s %s" % (dt.hour % 12 or 12, dt.minute, tail, "AM" if dt.hour < 12 else "PM")


def format_date(dt):
    return "%s %d" % (dt.strftime("%A, %B"), dt.day)


def format_duration(seconds, hundredths=False, compact=False):
    """'04:32', '1:02:03', or with hundredths '04:32.07'. compact drops the
    leading zero on minutes ('4:32')."""
    centi = int(max(0.0, seconds) * 100 + 1e-6)      # whole hundredths, safe from float error
    whole = centi // 100
    hours, rest = divmod(whole, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        text = "%d:%02d:%02d" % (hours, minutes, secs)
    elif compact:
        text = "%d:%02d" % (minutes, secs)
    else:
        text = "%02d:%02d" % (minutes, secs)
    if hundredths:
        text += ".%02d" % (centi % 100)
    return text


def format_countdown(remaining):
    """Round up, so a countdown shows 00:01 until it really reaches zero."""
    return format_duration(math.ceil(remaining - 1e-9))


# --------------------------------------------------------------------------
# Countdowns (used by the timer and the pomodoro)
#   {"length": seconds, "end": epoch seconds while running, else None,
#    "left": seconds remaining while not running}
# --------------------------------------------------------------------------
def cd_new(length):
    return {"length": float(length), "end": None, "left": float(length)}


def cd_state(cd, now):
    """'idle', 'running', 'paused', or 'ringing' (ran out, not yet dismissed)."""
    if cd["end"] is not None:
        return "ringing" if now >= cd["end"] else "running"
    return "paused" if cd["left"] < cd["length"] - 0.001 else "idle"


def cd_remaining(cd, now):
    if cd["end"] is not None:
        return max(0.0, cd["end"] - now)
    return cd["left"]


def cd_start(cd, now):
    if cd["end"] is None:
        if cd["left"] <= 0:
            cd["left"] = cd["length"]
        cd["end"] = now + cd["left"]


def cd_pause(cd, now):
    if cd["end"] is not None:
        cd["left"] = max(0.0, cd["end"] - now)
        cd["end"] = None


def cd_reset(cd):
    cd["end"] = None
    cd["left"] = cd["length"]


def cd_set_length(cd, length):
    cd["length"] = float(length)
    cd["end"] = None
    cd["left"] = float(length)


# --------------------------------------------------------------------------
# Stopwatch
#   {"running": bool, "start": epoch of the current run, "elapsed": seconds
#    from earlier runs, "laps": [total elapsed at each lap]}
# --------------------------------------------------------------------------
def sw_new():
    return {"running": False, "start": 0.0, "elapsed": 0.0, "laps": []}


def sw_elapsed(sw, now):
    return sw["elapsed"] + (now - sw["start"] if sw["running"] else 0.0)


def sw_start(sw, now):
    if not sw["running"]:
        sw["running"], sw["start"] = True, now


def sw_stop(sw, now):
    if sw["running"]:
        sw["elapsed"] += now - sw["start"]
        sw["running"] = False


def sw_lap(sw, now):
    if sw["running"] and len(sw["laps"]) < 99:
        sw["laps"].append(sw_elapsed(sw, now))


def sw_reset(sw):
    sw.update(sw_new())


# --------------------------------------------------------------------------
# Pomodoro: focus, short break, focus, short break, ... a long break after
# every fourth focus session.
# --------------------------------------------------------------------------
POMO_LENGTHS = {"focus": 25 * 60, "short": 5 * 60, "long": 15 * 60}
POMO_LABELS = {"focus": "Focus", "short": "Short break", "long": "Long break"}


def pomo_new():
    return {"phase": "focus", "done": 0, "cd": cd_new(POMO_LENGTHS["focus"])}


def pomo_advance(p):
    """Move to the next phase (after one finishes, or when skipping)."""
    if p["phase"] == "focus":
        p["done"] += 1
        p["phase"] = "long" if p["done"] % 4 == 0 else "short"
    else:
        p["phase"] = "focus"
    p["cd"] = cd_new(POMO_LENGTHS[p["phase"]])


# --------------------------------------------------------------------------
# The saved clock state
# --------------------------------------------------------------------------
DEFAULT_WORLD = ["America/New_York", "Europe/London", "Asia/Tokyo", "Australia/Sydney"]
TIMER_DEFAULT = 5 * 60


def _number(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _valid_cd(cd):
    return (isinstance(cd, dict) and _number(cd.get("length")) and _number(cd.get("left"))
            and (cd.get("end") is None or _number(cd.get("end"))) and cd["length"] > 0)


def _valid_sw(sw):
    return (isinstance(sw, dict) and isinstance(sw.get("running"), bool) and _number(sw.get("start"))
            and _number(sw.get("elapsed")) and isinstance(sw.get("laps"), list))


def _valid_pomo(p):
    return (isinstance(p, dict) and p.get("phase") in POMO_LENGTHS and isinstance(p.get("done"), int)
            and _valid_cd(p.get("cd")))


def load_clock():
    """Read state/clock.json, replacing anything missing or damaged with defaults."""
    data = _read_json(CLOCK_FILE, {})
    clock = {
        "stopwatch": data["stopwatch"] if _valid_sw(data.get("stopwatch")) else sw_new(),
        "timer": data["timer"] if _valid_cd(data.get("timer")) else cd_new(TIMER_DEFAULT),
        "pomodoro": data["pomodoro"] if _valid_pomo(data.get("pomodoro")) else pomo_new(),
        "world": list(DEFAULT_WORLD),
        "tab": 0,
    }
    world = data.get("world")
    if isinstance(world, list) and all(isinstance(z, str) for z in world):
        clock["world"] = world[:5]
    if isinstance(data.get("tab"), int):
        clock["tab"] = data["tab"] % 4
    return clock


def save_clock(clock):
    _write_json(CLOCK_FILE, clock)


# --------------------------------------------------------------------------
# Alarms
# --------------------------------------------------------------------------
def ringing(clock, now=None):
    """Names of countdowns that have run out and not been dismissed."""
    now = time.time() if now is None else now
    names = []
    if cd_state(clock["timer"], now) == "ringing":
        names.append("timer")
    if cd_state(clock["pomodoro"]["cd"], now) == "ringing":
        names.append("pomodoro")
    return names


def alarm_text(clock, name):
    """(title, subtitle) to show while this alarm is ringing."""
    if name == "timer":
        return "Timer finished", "Time's up"
    if clock["pomodoro"]["phase"] == "focus":
        return "Focus complete", "Time for a break"
    return "Break over", "Back to focus"


def dismiss(clock, name):
    if name == "timer":
        cd_reset(clock["timer"])
    else:
        pomo_advance(clock["pomodoro"])


def active_summary(clock, now=None):
    """(label, text) for the thing the home screen should show as running, or None."""
    now = time.time() if now is None else now
    pomo = clock["pomodoro"]
    soonest = None
    for label, cd in (("Timer", clock["timer"]), (POMO_LABELS[pomo["phase"]], pomo["cd"])):
        if cd_state(cd, now) == "running":
            remaining = cd_remaining(cd, now)
            if soonest is None or remaining < soonest[0]:
                soonest = (remaining, label)
    if soonest:
        return soonest[1], format_duration(math.ceil(soonest[0] - 1e-9), compact=True)
    sw = clock["stopwatch"]
    if sw["running"]:
        return "Stopwatch", format_duration(sw_elapsed(sw, now), compact=True)
    return None


_alarm_file = [None]


def alarm_wav():
    """A short three-beep alarm, generated once into a temporary file."""
    if _alarm_file[0] and os.path.exists(_alarm_file[0]):
        return _alarm_file[0]
    rate = 22050
    frames = bytearray()
    for freq, secs in ((988, 0.14), (0, 0.08), (988, 0.14), (0, 0.08), (1319, 0.24)):
        count = int(rate * secs)
        for i in range(count):
            fade = min(1.0, i / (rate * 0.01), (count - i) / (rate * 0.03))
            value = int(15000 * fade * math.sin(2 * math.pi * freq * i / rate))
            frames += struct.pack("<hh", value, value)
    path = os.path.join(tempfile.mkdtemp(prefix="desk-alarm-"), "alarm.wav")
    with wave.open(path, "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(bytes(frames))
    _alarm_file[0] = path
    return path


def play_alarm():
    try:
        hardware.play_wav(alarm_wav())
    except Exception:           # no sound hardware set up yet: the screen still shows it
        pass


# --------------------------------------------------------------------------
# Time zones
# --------------------------------------------------------------------------
ZONES = [
    ("Eastern Time", "America/New_York"), ("Central Time", "America/Chicago"),
    ("Mountain Time", "America/Denver"), ("Arizona", "America/Phoenix"),
    ("Pacific Time", "America/Los_Angeles"), ("Alaska", "America/Anchorage"),
    ("Hawaii", "Pacific/Honolulu"), ("Toronto", "America/Toronto"),
    ("Mexico City", "America/Mexico_City"), ("Sao Paulo", "America/Sao_Paulo"),
    ("London", "Europe/London"), ("Paris", "Europe/Paris"), ("Berlin", "Europe/Berlin"),
    ("Moscow", "Europe/Moscow"), ("Dubai", "Asia/Dubai"), ("Mumbai", "Asia/Kolkata"),
    ("Bangkok", "Asia/Bangkok"), ("Singapore", "Asia/Singapore"),
    ("Shanghai", "Asia/Shanghai"), ("Tokyo", "Asia/Tokyo"), ("Seoul", "Asia/Seoul"),
    ("Sydney", "Australia/Sydney"), ("Auckland", "Pacific/Auckland"), ("UTC", "UTC"),
]
ZONE_NAMES = {zone: name for name, zone in ZONES}


def zone_label(zone):
    return ZONE_NAMES.get(zone) or zone.split("/")[-1].replace("_", " ")


def zone_now(zone):
    """The current time in a time zone, or None if it cannot be worked out."""
    if zoneinfo is None:
        return None
    try:
        return datetime.datetime.now(zoneinfo.ZoneInfo(zone))
    except Exception:
        return None


def current_timezone():
    """The device's time zone name, like 'America/Chicago' ('' if unknown)."""
    try:
        out = subprocess.run(["timedatectl", "show", "-p", "Timezone", "--value"],
                             capture_output=True, text=True, timeout=3)
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()
    except Exception:
        pass
    try:
        with open("/etc/timezone", encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def relative_label(zone_dt, local_dt):
    """'Tomorrow, +14 hr' - how another zone's time compares with local time."""
    days = (zone_dt.date() - local_dt.date()).days
    day = {0: "Today", 1: "Tomorrow", -1: "Yesterday"}.get(days, "")
    diff = (zone_dt.utcoffset() - local_dt.utcoffset()).total_seconds() / 3600
    if diff == 0:
        offset = "Same time"
    else:
        hours = int(abs(diff))
        minutes = int(round((abs(diff) - hours) * 60))
        amount = "%d:%02d" % (hours, minutes) if minutes else "%d" % hours
        offset = "%s%s hr" % ("+" if diff > 0 else "-", amount)
    return "%s, %s" % (day, offset) if day else offset
