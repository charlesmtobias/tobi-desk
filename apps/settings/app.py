"""Settings: device info and a few controls.

Pages:
    Network             Wi-Fi name, signal, IP address, how to log in over SSH
    Claude status setup receiver status, host, port, and password for the hook
    Display             brightness, dark mode
    Time & clock        12 or 24-hour clock, time zone
    System              temperature, memory, disk, uptime, power health
    Power               restart and shut down

Controls: UP / DOWN choose, A opens or confirms, B goes back (and leaves the
app from the top menu). LEFT / RIGHT change brightness. Touch works too.

Test mode: DESK_SETTINGS_DRY_RUN=1 changes nothing on the system (brightness
is simulated, restart and shut down only print what they would do).
On a laptop: DESK_WINDOWED=1 DESK_SETTINGS_DRY_RUN=1 python3 apps/settings/app.py
"""

NAME = "Settings"

import getpass
import glob
import json
import os
import shutil
import socket
import subprocess
import time
import urllib.request

import pygame

import hardware
import status_server
import theme
import timekeeping as tk

SETTINGS_FILE = os.path.join(status_server.STATE_DIR, "settings.json")
DRY_RUN = bool(os.environ.get("DESK_SETTINGS_DRY_RUN"))
MIN_BRIGHTNESS = 0.1        # never allow a screen too dark to see and fix

CARD = ACCENT = TEXT = DIM = WHITE = TRACK = None
TONES = {}


def refresh_colors():
    """Copy the theme's current colors. Called again when light / dark mode changes."""
    global CARD, ACCENT, TEXT, DIM, WHITE, TRACK, TONES
    CARD, ACCENT, TEXT, DIM = theme.CARD, theme.ACCENT, theme.TEXT, theme.DIM
    WHITE, TRACK = theme.TEXT_ON_ACCENT, theme.TRACK
    TONES = {"ok": theme.TEXT_GREEN, "warn": theme.TEXT_ORANGE, "bad": theme.TEXT_RED, None: TEXT}


refresh_colors()


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------
def run(cmd, timeout=3):
    """Run a command and return its output, or "" on any failure."""
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return result.stdout.strip() if result.returncode == 0 else ""
    except Exception:
        return ""


def read_text(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def load_settings():
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_settings(settings):
    try:
        os.makedirs(status_server.STATE_DIR, exist_ok=True)
        tmp = SETTINGS_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(settings, f)
        os.replace(tmp, SETTINGS_FILE)
    except OSError:
        pass


# --------------------------------------------------------------------------
# Network and Claude status pages
# --------------------------------------------------------------------------
def wifi_info():
    """Return (ssid, signal_percent_text); either may be None."""
    out = run(["nmcli", "-t", "-f", "active,signal,ssid", "dev", "wifi"])
    for line in out.splitlines():
        parts = line.split(":", 2)
        if len(parts) == 3 and parts[0] == "yes":
            return parts[2].replace("\\:", ":"), parts[1]
    return (run(["iwgetid", "-r"]) or None), None


def ip_address():
    for token in run(["hostname", "-I"]).split():
        if token.count(".") == 3:        # first IPv4 address
            return token
    return None


def network_rows():
    ssid, signal = wifi_info()
    ip = ip_address()
    host = socket.gethostname()
    user = getpass.getuser()
    if ssid:
        wifi, tone = ssid, "ok"
    elif ip:
        wifi, tone = "not on Wi-Fi", None
    else:
        wifi, tone = "not connected", "bad"
    return [
        ("Wi-Fi", wifi, tone),
        ("Signal", ("%s%%" % signal) if signal else "-", None),
        ("IP address", ip or "none", "ok" if ip else "bad"),
        ("Name", host + ".local", None),
        ("Log in with", "ssh %s@%s" % (user, ip or host + ".local"), None),
    ]


def receiver_running():
    try:
        url = "http://127.0.0.1:%d/health" % status_server.PORT
        with urllib.request.urlopen(url, timeout=0.5) as response:
            return response.status == 200
    except Exception:
        return False


def read_token():
    return os.environ.get("DESK_STATUS_TOKEN") or read_text(status_server.TOKEN_FILE) or None


def status_rows():
    running = receiver_running()
    try:
        sessions = len(status_server.read_active_sessions())
    except Exception:
        sessions = 0
    return [
        ("Receiver", "running" if running else "NOT running", "ok" if running else "bad"),
        ("Host", socket.gethostname() + ".local", None),
        ("IP address", ip_address() or "none", None),
        ("Port", str(status_server.PORT), None),
        ("Password", read_token() or "created when the receiver first starts", None),
        ("Sessions", str(sessions), None),
    ]


# --------------------------------------------------------------------------
# System page
# --------------------------------------------------------------------------
def cpu_temp():
    try:
        return int(read_text("/sys/class/thermal/thermal_zone0/temp")) / 1000.0
    except ValueError:
        return None


def memory_text():
    info = {}
    try:
        with open("/proc/meminfo", encoding="utf-8") as f:
            for line in f:
                key, _, rest = line.partition(":")
                info[key] = int(rest.split()[0])          # kB
    except (OSError, ValueError, IndexError):
        return None
    total, available = info.get("MemTotal"), info.get("MemAvailable")
    if not total or available is None:
        return None
    return "%.1f of %.1f GB free" % (available / 1048576, total / 1048576)


def uptime_text():
    try:
        seconds = int(float(read_text("/proc/uptime").split()[0]))
    except (ValueError, IndexError):
        return None
    if seconds < 3600:
        return "%d min" % (seconds // 60)
    if seconds < 86400:
        return "%d h %d min" % (seconds // 3600, (seconds % 3600) // 60)
    return "%d days %d h" % (seconds // 86400, (seconds % 86400) // 3600)


def power_health():
    """Decode the Pi's own under-voltage / throttling flags."""
    out = run(["vcgencmd", "get_throttled"])           # e.g. "throttled=0x50005"
    try:
        value = int(out.split("=")[1], 16)
    except (IndexError, ValueError):
        return None
    if value & 0x1:
        return "Under-voltage right now", "bad"
    if value & 0xE:
        return "Throttled right now", "bad"
    if value & 0xF0000:
        return "Dipped since boot", "warn"
    return "OK", "ok"


def system_rows():
    rows = []
    temp = cpu_temp()
    if temp is not None:
        rows.append(("Temperature", "%.1f C" % temp,
                     "bad" if temp >= 80 else "warn" if temp >= 70 else "ok"))
    memory = memory_text()
    if memory:
        rows.append(("Memory", memory, None))
    try:
        rows.append(("Disk", "%.1f GB free" % (shutil.disk_usage("/").free / 1e9), None))
    except OSError:
        pass
    uptime = uptime_text()
    if uptime:
        rows.append(("Uptime", uptime, None))
    health = power_health()
    if health:
        rows.append(("Power", health[0], health[1]))
    model = read_text("/proc/device-tree/model").strip("\x00")
    if model:
        rows.append(("Model", model, None))
    return rows or [("System", "no information available here", None)]


# --------------------------------------------------------------------------
# Brightness and power
# --------------------------------------------------------------------------
_simulated_brightness = [1.0]       # used in test mode


def backlight_dir():
    for folder in sorted(glob.glob("/sys/class/backlight/*")):
        if (os.path.isfile(os.path.join(folder, "brightness"))
                and os.path.isfile(os.path.join(folder, "max_brightness"))):
            return folder
    return None


def read_brightness():
    """Return brightness from 0 to 1, or None if it cannot be adjusted."""
    if DRY_RUN:
        return _simulated_brightness[0]
    folder = backlight_dir()
    if not folder:
        return None
    try:
        maximum = int(read_text(os.path.join(folder, "max_brightness")))
        current = int(read_text(os.path.join(folder, "brightness")))
        return current / maximum if maximum else None
    except ValueError:
        return None


def write_brightness(fraction):
    """Set brightness. Returns an error message, or None on success."""
    fraction = max(MIN_BRIGHTNESS, min(1.0, fraction))
    if DRY_RUN:
        _simulated_brightness[0] = fraction
        return None
    folder = backlight_dir()
    if not folder:
        return "No adjustable backlight found"
    try:
        maximum = int(read_text(os.path.join(folder, "max_brightness")))
        with open(os.path.join(folder, "brightness"), "w", encoding="utf-8") as f:
            f.write(str(int(round(fraction * maximum))))
    except PermissionError:
        return "No permission to change brightness"
    except (OSError, ValueError):
        return "Could not change brightness"
    return None


def power_command(action):
    """action is "reboot" or "poweroff". Returns an error message or None."""
    if DRY_RUN:
        print("settings (test mode): would run systemctl", action)
        return None
    try:
        result = subprocess.run(["systemctl", action], capture_output=True,
                                text=True, timeout=10)
    except Exception as error:
        return "Could not run: %s" % error
    if result.returncode != 0:
        lines = [ln for ln in result.stderr.splitlines() if ln.strip()]
        return lines[-1][:80] if lines else "The command failed"
    return None


_simulated_zone = ["America/Chicago"]      # used in test mode


def current_zone():
    return _simulated_zone[0] if DRY_RUN else tk.current_timezone()


def set_timezone(zone):
    """Change the device's time zone. Returns an error message or None."""
    if DRY_RUN:
        _simulated_zone[0] = zone
        print("settings (test mode): would run timedatectl set-timezone", zone)
        return None
    try:
        result = subprocess.run(["sudo", "-n", "timedatectl", "set-timezone", zone],
                                capture_output=True, text=True, timeout=10)
    except Exception as error:
        return "Could not run: %s" % error
    if result.returncode != 0:
        return "Could not change it (needs admin rights)"
    return None


# --------------------------------------------------------------------------
# The app
# --------------------------------------------------------------------------
MENU = [
    ("Network", "network"),
    ("Claude status setup", "status"),
    ("Display", "display"),
    ("Time & clock", "time"),
    ("System", "system"),
    ("Power", "power"),
]
INFO_PAGES = {
    "network": ("Network", network_rows, ""),
    "status": ("Claude status setup", status_rows,
               "Put these in ~/.desk_status.json on the computer that runs Claude Code"),
    "system": ("System", system_rows, ""),
}
POWER_ITEMS = [("Restart", "reboot"), ("Shut down", "poweroff")]
CONFIRM_TEXT = {"reboot": "Restart now?", "poweroff": "Shut down now?"}
BYE_TEXT = {"reboot": "Restarting...",
            "poweroff": "Shutting down. You can unplug the power in a few seconds."}


def make_fonts(height):
    return {
        "title": theme.font(int(height * 0.075), bold=True),
        "item": theme.font(int(height * 0.058)),
        "small": theme.font(int(height * 0.040)),
    }


class App:
    def __init__(self, screen):
        self.screen = screen
        self.fonts = make_fonts(screen.get_height())
        self.page = "menu"
        self.sel = 0                    # selected row on the main menu
        self.power_sel = 0
        self.time_sel = 0               # row on the Time & clock page
        self.display_sel = 0            # row on the Display page (0 brightness, 1 dark mode)
        self.zone_sel = 0               # row on the time zone list
        self.zone_current = ""
        self.confirm = None             # "reboot" / "poweroff" while confirming
        self.confirm_sel = 0            # 0 = Cancel, 1 = Yes
        self.message = ""
        self.bye_text = ""
        self.settings = load_settings()
        self.brightness = read_brightness()
        self.rows = []
        self.rows_time = 0.0
        self.taps = []                  # [(rect, (kind, value))] rebuilt each frame
        self.quit = False

    # ---- input ----------------------------------------------------------
    def go(self, page):
        self.page = page
        self.message = ""
        self.rows = []
        self.rows_time = 0.0
        if page == "display":
            self.brightness = read_brightness()
            self.display_sel = 0
        if page == "power":
            self.power_sel = 0
        if page in ("time", "zones"):
            self.zone_current = current_zone()
        if page == "time":
            self.time_sel = 0
        if page == "zones":
            zones = [zone for _, zone in tk.ZONES]
            self.zone_sel = zones.index(self.zone_current) if self.zone_current in zones else 0

    def act(self, name):
        """name is UP, DOWN, LEFT, RIGHT, A, or B."""
        if self.page == "bye":
            return
        if self.confirm:
            self._act_confirm(name)
        elif self.page == "menu":
            if name == "UP":
                self.sel = (self.sel - 1) % len(MENU)
            elif name == "DOWN":
                self.sel = (self.sel + 1) % len(MENU)
            elif name == "A":
                self.go(MENU[self.sel][1])
            elif name == "B":
                self.quit = True
        elif self.page == "display":
            if name in ("UP", "DOWN"):
                self.display_sel = 1 - self.display_sel
            elif name in ("LEFT", "RIGHT"):
                if self.display_sel == 0:
                    self.set_brightness((self.brightness or 1.0) + (0.1 if name == "RIGHT" else -0.1))
                else:
                    self.toggle_dark()
            elif name == "A" and self.display_sel == 1:
                self.toggle_dark()
            elif name == "B":
                self.go("menu")
        elif self.page == "power":
            if name in ("UP", "DOWN"):
                self.power_sel = 1 - self.power_sel
            elif name == "A":
                self.confirm = POWER_ITEMS[self.power_sel][1]
                self.confirm_sel = 0
            elif name == "B":
                self.go("menu")
        elif self.page == "time":
            if name in ("UP", "DOWN"):
                self.time_sel = 1 - self.time_sel
            elif name == "A":
                self.activate_time_row(self.time_sel)
            elif name == "B":
                self.go("menu")
        elif self.page == "zones":
            if name == "UP":
                self.zone_sel = (self.zone_sel - 1) % len(tk.ZONES)
            elif name == "DOWN":
                self.zone_sel = (self.zone_sel + 1) % len(tk.ZONES)
            elif name == "A":
                self.apply_zone(self.zone_sel)
            elif name == "B":
                self.go("time")
        elif name in ("A", "B"):        # info pages
            self.go("menu")

    def toggle_dark(self):
        tk.set_setting("dark_mode", not theme.is_dark())
        theme.reload()                  # switch this app's colors right away
        refresh_colors()

    def activate_time_row(self, row):
        if row == 0:
            tk.set_setting("clock_24h", not tk.use_24h())
        else:
            self.go("zones")

    def apply_zone(self, index):
        name, zone = tk.ZONES[index]
        error = set_timezone(zone)
        if error:
            self.message = error
        else:
            self.zone_current = zone
            self.message = "Time zone set to %s" % name

    def _act_confirm(self, name):
        if name in ("UP", "DOWN", "LEFT", "RIGHT"):
            self.confirm_sel = 1 - self.confirm_sel
        elif name == "B":
            self.confirm = None
        elif name == "A":
            action, yes = self.confirm, self.confirm_sel == 1
            self.confirm = None
            if yes:
                self.do_power(action)

    def do_power(self, action):
        error = power_command(action)
        if error:
            self.message = error
        elif DRY_RUN:
            self.message = "(test mode) would run: systemctl %s" % action
        else:
            self.bye_text = BYE_TEXT[action]
            self.page = "bye"

    def set_brightness(self, fraction):
        if self.brightness is None and not DRY_RUN:
            self.message = "No adjustable backlight found"
            return
        error = write_brightness(fraction)
        if error:
            self.message = error
            return
        self.message = ""
        self.brightness = round(max(MIN_BRIGHTNESS, min(1.0, fraction)), 2)
        tk.set_setting("brightness", self.brightness)

    def tap(self, pos):
        for rect, (kind, value) in self.taps:
            if not rect.collidepoint(pos):
                continue
            if kind == "act":
                self.act(value)
            elif kind == "open":
                self.sel = value
                self.go(MENU[value][1])
            elif kind == "power":
                self.power_sel = value
                self.act("A")
            elif kind == "confirm":
                self.confirm_sel = value
                self.act("A")
            elif kind == "bar":
                self.display_sel = 0
                self.set_brightness((pos[0] - value.x) / value.width)
            elif kind == "display_row":
                self.display_sel = value
                if value == 1:
                    self.toggle_dark()
            elif kind == "time_row":
                self.time_sel = value
                self.activate_time_row(value)
            elif kind == "zone":
                self.zone_sel = value
                self.apply_zone(value)
            return

    # ---- drawing --------------------------------------------------------
    def draw(self):
        self.taps = []
        self.screen.blit(theme.background(self.screen.get_size()), (0, 0))
        if self.page == "menu":
            self.draw_menu()
        elif self.page == "display":
            self.draw_display()
        elif self.page == "power":
            self.draw_power()
        elif self.page == "time":
            self.draw_time()
        elif self.page == "zones":
            self.draw_zones()
        elif self.page == "bye":
            self.draw_bye()
        else:
            self.draw_info()
        if self.confirm:
            self.draw_confirm()

    def text(self, string, font, color, x, y):
        surface = self.fonts[font].render(string, True, color)
        self.screen.blit(surface, (x, y))
        return surface

    def center(self, string, font, color, y):
        surface = self.fonts[font].render(string, True, color)
        self.screen.blit(surface, ((self.screen.get_width() - surface.get_width()) // 2, y))

    def header(self, title, back_label):
        w, h = self.screen.get_size()
        x, y, height = int(w * 0.04), int(h * 0.04), int(h * 0.09)
        label = self.fonts["small"].render(back_label, True, ACCENT)
        rect = pygame.Rect(x, y, label.get_width() + 40, height)
        theme.card(self.screen, rect, CARD, radius=14)
        self.screen.blit(label, (rect.x + 20, rect.centery - label.get_height() // 2))
        self.taps.append((rect, ("act", "B")))
        heading = self.fonts["title"].render(title, True, TEXT)
        self.screen.blit(heading, (rect.right + 30, y + (height - heading.get_height()) // 2))

    def draw_menu(self):
        w, h = self.screen.get_size()
        self.header("Settings", "< Exit")
        margin, row_h, gap, top = int(w * 0.04), int(h * 0.095), int(h * 0.015), int(h * 0.20)
        for i, (label, _) in enumerate(MENU):
            rect = pygame.Rect(margin, top + i * (row_h + gap), w - 2 * margin, row_h)
            theme.card(self.screen, rect, ACCENT if i == self.sel else CARD, radius=18)
            surface = self.fonts["item"].render(label, True, WHITE if i == self.sel else TEXT)
            self.screen.blit(surface, (rect.x + 30, rect.centery - surface.get_height() // 2))
            self.taps.append((rect, ("open", i)))
        self.text("UP / DOWN choose  |  A opens  |  B leaves", "small", DIM, margin, int(h * 0.93))

    def draw_info(self):
        w, h = self.screen.get_size()
        title, gather, hint = INFO_PAGES[self.page]
        if time.time() - self.rows_time > 2.0:
            self.rows = gather()
            self.rows_time = time.time()
        self.header(title, "< Back")
        margin, row_h, top = int(w * 0.04), int(h * 0.105), int(h * 0.20)
        for i, (label, value, tone) in enumerate(self.rows):
            rect = pygame.Rect(margin, top + i * row_h, w - 2 * margin, row_h - 8)
            theme.card(self.screen, rect, CARD, radius=14, shadow_on=False)
            mid = rect.centery
            surface = self.fonts["small"].render(label, True, DIM)
            self.screen.blit(surface, (rect.x + 24, mid - surface.get_height() // 2))
            surface = self.fonts["item"].render(str(value)[:44], True, TONES[tone])
            self.screen.blit(surface, (rect.x + int(w * 0.26), mid - surface.get_height() // 2))
        self.text(hint or "B or tap Back to return", "small", DIM, margin, int(h * 0.93))

    def switch(self, right, cy, on):
        """An on / off switch whose right edge is at `right`."""
        track = pygame.Rect(right - 100, cy - 28, 100, 56)
        pygame.draw.rect(self.screen, theme.GREEN if on else TRACK, track, border_radius=28)
        knob = (track.right - 28 if on else track.x + 28, track.centery)
        pygame.draw.circle(self.screen, WHITE, knob, 23)
        pygame.draw.circle(self.screen, theme.CARD_BORDER, knob, 23, 2)

    def draw_display(self):
        w, h = self.screen.get_size()
        self.header("Display", "< Back")
        margin, top, gap = int(w * 0.04), int(h * 0.20), int(h * 0.02)

        # Brightness: a card with a slider
        card = pygame.Rect(margin, top, w - 2 * margin, int(h * 0.24))
        selected = self.display_sel == 0
        theme.card(self.screen, card, ACCENT if selected else CARD, radius=18)
        fg = WHITE if selected else TEXT
        self.screen.blit(self.fonts["item"].render("Brightness", True, fg), (card.x + 30, card.y + int(h * 0.03)))
        if self.brightness is None:
            note = self.fonts["small"].render("No adjustable backlight found", True, WHITE if selected else TONES["bad"])
            self.screen.blit(note, (card.x + 30, card.y + int(h * 0.13)))
        else:
            percent = self.fonts["item"].render("%d%%" % round(self.brightness * 100), True, fg)
            self.screen.blit(percent, (card.right - 30 - percent.get_width(), card.y + int(h * 0.03)))
            bar = pygame.Rect(card.x + 30, card.y + int(h * 0.145), card.width - 60, int(h * 0.05))
            track = tuple(int(c * 0.72) for c in ACCENT) if selected else TRACK
            pygame.draw.rect(self.screen, track, bar, border_radius=bar.height // 2)
            fill = bar.copy()
            fill.width = max(bar.height, int(bar.width * self.brightness))
            pygame.draw.rect(self.screen, WHITE if selected else ACCENT, fill, border_radius=bar.height // 2)
            self.taps.append((bar.inflate(0, 40), ("bar", bar)))     # checked before the card
        self.taps.append((card, ("display_row", 0)))

        # Dark mode: a card with a switch
        row = pygame.Rect(margin, card.bottom + gap, w - 2 * margin, int(h * 0.12))
        selected = self.display_sel == 1
        theme.card(self.screen, row, ACCENT if selected else CARD, radius=18)
        label = self.fonts["item"].render("Dark mode", True, WHITE if selected else TEXT)
        self.screen.blit(label, (row.x + 30, row.centery - label.get_height() // 2))
        self.switch(row.right - 30, row.centery, theme.is_dark())
        self.taps.append((row, ("display_row", 1)))

        if self.message:
            self.center(self.message, "small", TONES["bad"], int(h * 0.74))
        self.text("UP / DOWN choose  |  LEFT / RIGHT change  |  B goes back", "small", DIM, margin, int(h * 0.93))

    def draw_time(self):
        w, h = self.screen.get_size()
        self.header("Time & clock", "< Back")
        margin, row_h, gap, top = int(w * 0.04), int(h * 0.12), int(h * 0.02), int(h * 0.20)
        zone = tk.zone_label(self.zone_current) if self.zone_current else "unknown"
        for i, label in enumerate(("24-hour clock", "Time zone")):
            rect = pygame.Rect(margin, top + i * (row_h + gap), w - 2 * margin, row_h)
            selected = i == self.time_sel
            theme.card(self.screen, rect, ACCENT if selected else CARD, radius=18)
            surface = self.fonts["item"].render(label, True, WHITE if selected else TEXT)
            self.screen.blit(surface, (rect.x + 30, rect.centery - surface.get_height() // 2))
            if i == 0:
                self.switch(rect.right - 30, rect.centery, tk.use_24h())
            else:
                surface = self.fonts["item"].render(zone + "   >", True, WHITE if selected else DIM)
                self.screen.blit(surface, (rect.right - 30 - surface.get_width(),
                                           rect.centery - surface.get_height() // 2))
            self.taps.append((rect, ("time_row", i)))
        now = tk.now_local()
        preview = "Now:  %s   %s" % (tk.format_time(now), tk.format_date(now))
        self.text(preview, "small", DIM, margin, top + 2 * (row_h + gap) + int(h * 0.03))
        self.text("UP / DOWN choose  |  A changes it  |  B goes back", "small", DIM, margin, int(h * 0.93))

    def draw_zones(self):
        w, h = self.screen.get_size()
        self.header("Time zone", "< Back")
        visible, row_h, margin = 5, int(h * 0.105), int(w * 0.04)
        first = max(0, min(self.zone_sel - 2, len(tk.ZONES) - visible))
        for k in range(visible):
            index = first + k
            if index >= len(tk.ZONES):
                break
            name, zone = tk.ZONES[index]
            rect = pygame.Rect(margin, int(h * 0.20) + k * row_h, w - 2 * margin, row_h - 10)
            selected = index == self.zone_sel
            theme.card(self.screen, rect, ACCENT if selected else CARD, radius=16, shadow_on=selected)
            surface = self.fonts["item"].render(name, True, WHITE if selected else TEXT)
            self.screen.blit(surface, (rect.x + 28, rect.centery - surface.get_height() // 2))
            tag = "current" if zone == self.zone_current else zone
            surface = self.fonts["small"].render(tag, True, WHITE if selected else (
                theme.TEXT_GREEN if zone == self.zone_current else DIM))
            self.screen.blit(surface, (rect.right - 28 - surface.get_width(),
                                       rect.centery - surface.get_height() // 2))
            self.taps.append((rect, ("zone", index)))
        if self.message:
            ok = self.message.startswith("Time zone set")
            self.center(self.message, "small", TONES["ok"] if ok else TONES["bad"], int(h * 0.86))
        self.text("UP / DOWN choose  |  A applies  |  B goes back", "small", DIM, margin, int(h * 0.93))

    def draw_power(self):
        w, h = self.screen.get_size()
        self.header("Power", "< Back")
        margin, row_h, gap, top = int(w * 0.04), int(h * 0.13), int(h * 0.03), int(h * 0.22)
        for i, (label, _) in enumerate(POWER_ITEMS):
            rect = pygame.Rect(margin, top + i * (row_h + gap), w - 2 * margin, row_h)
            theme.card(self.screen, rect, ACCENT if i == self.power_sel else CARD, radius=18)
            surface = self.fonts["item"].render(label, True, WHITE if i == self.power_sel else TEXT)
            self.screen.blit(surface, (rect.x + 30, rect.centery - surface.get_height() // 2))
            self.taps.append((rect, ("power", i)))
        if self.message:
            self.center(self.message, "small", TONES["bad"], int(h * 0.74))
        self.text("UP / DOWN choose  |  A selects  |  B goes back", "small", DIM, margin, int(h * 0.93))

    def draw_confirm(self):
        w, h = self.screen.get_size()
        shade = pygame.Surface((w, h), pygame.SRCALPHA)
        shade.fill((0, 0, 0, 85))
        self.screen.blit(shade, (0, 0))
        self.taps = []                  # the dialog takes over all taps
        box = pygame.Rect(int(w * 0.18), int(h * 0.28), int(w * 0.64), int(h * 0.44))
        theme.card(self.screen, box, CARD, radius=24)
        self.center(CONFIRM_TEXT[self.confirm], "title", TEXT, box.y + int(h * 0.06))
        for i, label in enumerate(("Cancel", "Yes")):
            rect = pygame.Rect(box.x + int(box.width * (0.07 + 0.47 * i)), box.y + int(h * 0.22),
                               int(box.width * 0.39), int(h * 0.12))
            pygame.draw.rect(self.screen, ACCENT if i == self.confirm_sel else TRACK, rect, border_radius=16)
            surface = self.fonts["item"].render(label, True, WHITE if i == self.confirm_sel else TEXT)
            self.screen.blit(surface, (rect.centerx - surface.get_width() // 2,
                                       rect.centery - surface.get_height() // 2))
            self.taps.append((rect, ("confirm", i)))

    def draw_bye(self):
        h = self.screen.get_height()
        self.center(self.bye_text, "item", TEXT, int(h * 0.42))


# --------------------------------------------------------------------------
# Main loop
# --------------------------------------------------------------------------
KEYS = {
    pygame.K_UP: "UP", pygame.K_DOWN: "DOWN", pygame.K_LEFT: "LEFT", pygame.K_RIGHT: "RIGHT",
    pygame.K_SPACE: "A", pygame.K_RETURN: "A",
    pygame.K_ESCAPE: "B", pygame.K_BACKSPACE: "B", pygame.K_LCTRL: "B",
}


def main():
    screen = hardware.open_screen("Settings")
    controls = hardware.Controls()
    app = App(screen)
    clock = pygame.time.Clock()
    while not app.quit:
        for name in controls.get_events():
            app.act("A" if name == "SELECT" else name)
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                app.quit = True
            elif event.type == pygame.KEYDOWN and event.key in KEYS:
                app.act(KEYS[event.key])
            elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                app.tap(event.pos)
        app.draw()
        pygame.display.flip()
        clock.tick(10)
    controls.close()
    pygame.quit()


if __name__ == "__main__":
    main()
