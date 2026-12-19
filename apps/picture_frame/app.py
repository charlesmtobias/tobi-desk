"""Picture Frame: show photos full screen, one at a time or as an automatic slideshow.

Put photos (JPG, PNG, BMP, GIF, WebP) in the pictures folder, the folder named
"pictures" inside the project (the empty screen shows the exact path and a
command to copy photos over from a computer). Sub-folders are included.
iPhone HEIC photos are not supported: export them as JPEG first.

Controls
    LEFT / RIGHT   previous / next photo
    A              pause or resume the slideshow. Paused on one photo is a
                   plain full-screen picture, and it stays that way next time.
    B              settings (how often, shuffle, fit or fill, fade, clock)
    SELECT         show or hide the on-screen controls
Touch: swipe left or right for previous / next, tap to show the controls.

Photos are prepared in the background, one ahead, so changes are smooth even
with large phone photos. With Pillow installed (python3-pil, normally already
on the Pi) phone photos are rotated correctly and portrait photos get softly
blurred sides instead of black bars.
"""

NAME = "Picture Frame"

import os
import queue
import random
import socket
import getpass
import threading
import time

import pygame

import hardware
import theme
import timekeeping as tk

try:
    from PIL import Image, ImageEnhance, ImageFilter, ImageOps
    HAVE_PIL = True
    _resampling = getattr(Image, "Resampling", Image)
    LANCZOS, BILINEAR = _resampling.LANCZOS, _resampling.BILINEAR
except Exception:                       # Pillow missing: pygame still shows photos
    HAVE_PIL = False

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PICTURES_DIR = os.environ.get("DESK_PICTURES_DIR", os.path.join(ROOT, "pictures"))
EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".gif", ".webp"}
UNSUPPORTED = {".heic", ".heif"}

INTERVALS = [(5, "5 seconds"), (10, "10 seconds"), (30, "30 seconds"), (60, "1 minute"),
             (300, "5 minutes"), (900, "15 minutes"), (3600, "1 hour")]
DEFAULTS = {"interval": 30, "shuffle": True, "fill": False, "fade": True, "clock": False,
            "paused": False, "last": ""}
FADE_SECONDS = 0.8
OVERLAY_SECONDS = 5.0
RESCAN_SECONDS = 60.0

KEYS = {
    pygame.K_LEFT: "LEFT", pygame.K_RIGHT: "RIGHT", pygame.K_UP: "UP", pygame.K_DOWN: "DOWN",
    pygame.K_SPACE: "A", pygame.K_RETURN: "SELECT", pygame.K_BACKSPACE: "B", pygame.K_LCTRL: "B",
}


# --------------------------------------------------------------------------
# Finding photos
# --------------------------------------------------------------------------
def scan_pictures(folder=None):
    """Return (sorted list of photo paths, number of unsupported HEIC files)."""
    folder = folder or PICTURES_DIR
    found, skipped = [], 0
    for base, dirs, files in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for name in sorted(files):
            if name.startswith("."):
                continue
            ext = os.path.splitext(name)[1].lower()
            if ext in EXTENSIONS:
                found.append(os.path.join(base, name))
            elif ext in UNSUPPORTED:
                skipped += 1
    return found, skipped


# --------------------------------------------------------------------------
# Preparing a photo for the screen
# --------------------------------------------------------------------------
def _to_surface(image):
    make = getattr(pygame.image, "frombytes", None) or pygame.image.fromstring
    return make(image.tobytes(), image.size, "RGB")


def _backdrop(img, size):
    """A soft, dimmed, blurred version of the photo to fill the empty sides."""
    w, h = size
    sw, sh = max(8, w // 10), max(8, h // 10)
    scale = max(sw / img.width, sh / img.height)
    tiny = img.resize((max(sw, round(img.width * scale)), max(sh, round(img.height * scale))), BILINEAR)
    left, top = (tiny.width - sw) // 2, (tiny.height - sh) // 2
    tiny = tiny.crop((left, top, left + sw, top + sh)).filter(ImageFilter.GaussianBlur(3))
    tiny = ImageEnhance.Brightness(tiny).enhance(0.55)
    return tiny.resize((w, h), BILINEAR)


def compose_pillow(path, size, fill):
    w, h = size
    img = Image.open(path)
    try:
        img.draft("RGB", (w * 2, h * 2))        # JPEG: decode at reduced size (much faster)
    except Exception:
        pass
    img = ImageOps.exif_transpose(img).convert("RGB")   # honor the camera's rotation
    iw, ih = img.size
    if iw < 1 or ih < 1:
        raise ValueError("empty image")
    if fill:                                    # cover the screen, crop the overflow
        scale = max(w / iw, h / ih)
        big = img.resize((max(w, round(iw * scale)), max(h, round(ih * scale))), LANCZOS)
        left, top = (big.width - w) // 2, (big.height - h) // 2
        canvas = big.crop((left, top, left + w, top + h))
    else:                                       # show the whole photo
        scale = min(w / iw, h / ih)
        fw, fh = max(1, round(iw * scale)), max(1, round(ih * scale))
        fitted = img.resize((fw, fh), LANCZOS)
        if fw >= w - 2 and fh >= h - 2:
            canvas = fitted.resize((w, h), BILINEAR) if (fw, fh) != (w, h) else fitted
        else:
            canvas = _backdrop(img, size)
            canvas.paste(fitted, ((w - fw) // 2, (h - fh) // 2))
    return _to_surface(canvas)


def compose_pygame(path, size, fill):
    w, h = size
    img = pygame.image.load(path)
    img = img.convert_alpha() if img.get_flags() & pygame.SRCALPHA else img.convert()
    iw, ih = img.get_size()
    scale = max(w / iw, h / ih) if fill else min(w / iw, h / ih)
    big = pygame.transform.smoothscale(img, (max(1, round(iw * scale)), max(1, round(ih * scale))))
    canvas = pygame.Surface((w, h))
    canvas.fill((0, 0, 0))
    canvas.blit(big, ((w - big.get_width()) // 2, (h - big.get_height()) // 2))
    return canvas


def compose(path, size, fill):
    """A screen-sized picture of the photo. Raises if the file is not a usable image."""
    if HAVE_PIL:
        try:
            return compose_pillow(path, size, fill)
        except Exception:
            pass                                # fall back to pygame's own loader
    return compose_pygame(path, size, fill)


class Loader:
    """Prepares photos on a background thread so the screen never stalls."""

    CACHE = 6

    def __init__(self):
        self.lock = threading.Lock()
        self.queue = queue.Queue()
        self.done, self.wanted, self.failed = {}, set(), set()
        threading.Thread(target=self._run, daemon=True).start()

    def request(self, path, size, fill):
        key = (path, size, fill)
        with self.lock:
            if key in self.done or key in self.wanted or key in self.failed:
                return
            self.wanted.add(key)
        self.queue.put(key)

    def get(self, path, size, fill):
        with self.lock:
            return self.done.get((path, size, fill))

    def failed_path(self, path, size, fill):
        with self.lock:
            return (path, size, fill) in self.failed

    def _run(self):
        while True:
            key = self.queue.get()
            try:
                surface = compose(*key)
            except Exception:
                surface = None
            with self.lock:
                self.wanted.discard(key)
                if surface is None:
                    self.failed.add(key)
                else:
                    self.done[key] = surface
                    while len(self.done) > self.CACHE:           # drop the oldest
                        self.done.pop(next(iter(self.done)))


# --------------------------------------------------------------------------
# The frame
# --------------------------------------------------------------------------
def nice_path(path):
    home = os.path.expanduser("~")
    return "~" + path[len(home):] if path.startswith(home + os.sep) else path


class Frame:
    SETTING_ROWS = ["interval", "shuffle", "fill", "fade", "clock"]

    def __init__(self, screen, now):
        self.screen = screen
        self.size = screen.get_size()
        saved = tk.get_setting("frame", {})
        self.cfg = dict(DEFAULTS)
        if isinstance(saved, dict):
            for key, default in DEFAULTS.items():
                if key in saved and type(saved[key]) is type(default):
                    self.cfg[key] = saved[key]
        if self.cfg["interval"] not in dict(INTERVALS):
            self.cfg["interval"] = DEFAULTS["interval"]
        self.loader = Loader()
        self.bad = {}                   # unreadable photos -> their modified time (retry if it changes)
        self.photos, self.skipped = [], 0
        self.order, self.pos = [], 0
        self.shown = None               # the picture on screen
        self.shown_key = None
        self.shown_path = None
        self.fading = None              # (old picture, start time) during a cross-fade
        self.next_at = now
        self.last_scan = 0.0
        self.overlay_until = 0.0
        self.indicator_until = 0.0
        self.settings_open = False
        self.sel = 0
        self.taps = []
        self.quit = False
        self.clock_cache = ("", None)
        self.fonts = {}
        self.rescan(now, first=True)

    # ---- settings --------------------------------------------------------------
    def persist(self):
        data = dict(self.cfg)
        data["last"] = self.shown_path or self.cfg.get("last", "")
        tk.set_setting("frame", data)

    # ---- the list of photos ----------------------------------------------------
    def rescan(self, now, first=False):
        self.last_scan = now
        photos, self.skipped = scan_pictures()
        photos = [p for p in photos if not self.is_bad(p)]
        if photos == self.photos and not first:
            return
        keep = self.shown_path or (self.cfg["last"] if self.cfg["paused"] else "")
        self.photos = photos
        self.rebuild_order(keep)

    def is_bad(self, path):
        if path not in self.bad:
            return False
        try:
            return os.path.getmtime(path) == self.bad[path]     # replaced by a new file: try again
        except OSError:
            return True

    def drop_photo(self, path):
        """Forget an unreadable photo and move on to the one after it."""
        try:
            self.bad[path] = os.path.getmtime(path)
        except OSError:
            self.bad[path] = 0
        if path not in self.photos:
            return
        gone = self.photos.index(path)
        place = self.order.index(gone)
        self.photos.pop(gone)
        self.order = [i - (1 if i > gone else 0) for i in self.order if i != gone]
        self.pos = place if place < len(self.order) else 0

    def rebuild_order(self, keep=""):
        n = len(self.photos)
        order = list(range(n))
        k = self.photos.index(keep) if keep in self.photos else None
        if self.cfg["shuffle"]:
            random.shuffle(order)
            if k is not None:
                order.remove(k)
                order.insert(0, k)
            self.pos = 0
        else:
            self.pos = k or 0
        self.order = order

    def current_path(self):
        return self.photos[self.order[self.pos]] if self.photos else None

    def step(self, delta, now):
        n = len(self.photos)
        if n < 2:
            return
        new = self.pos + delta
        if new >= n and self.cfg["shuffle"]:
            last = self.order[self.pos]
            random.shuffle(self.order)
            if self.order[0] == last:                        # no repeat across the reshuffle
                self.order[0], self.order[-1] = self.order[-1], self.order[0]
        self.pos = new % n
        self.next_at = now + self.cfg["interval"]

    # ---- input ---------------------------------------------------------------
    def act(self, name, now):
        if self.settings_open:
            return self.act_settings(name)
        if name == "RIGHT":
            self.step(1, now)
        elif name == "LEFT":
            self.step(-1, now)
        elif name == "A":
            self.toggle_pause(now)
        elif name == "B":
            self.settings_open, self.sel = True, 0
        elif name == "SELECT":
            self.overlay_until = 0.0 if now < self.overlay_until else now + OVERLAY_SECONDS

    def toggle_pause(self, now):
        self.cfg["paused"] = not self.cfg["paused"]
        self.next_at = now + self.cfg["interval"]
        self.indicator_until = now + 2.0
        self.persist()

    def change(self, key, direction=1):
        if key == "interval":
            values = [v for v, _ in INTERVALS]
            self.cfg["interval"] = values[(values.index(self.cfg["interval"]) + direction) % len(values)]
        else:
            self.cfg[key] = not self.cfg[key]
        if key == "shuffle":
            self.rebuild_order(self.shown_path or "")
        self.persist()

    def act_settings(self, name):
        rows = len(self.SETTING_ROWS) + 1                    # the last row is "Done"
        if name == "UP":
            self.sel = (self.sel - 1) % rows
        elif name == "DOWN":
            self.sel = (self.sel + 1) % rows
        elif name in ("LEFT", "RIGHT"):
            if self.sel < len(self.SETTING_ROWS):
                self.change(self.SETTING_ROWS[self.sel], 1 if name == "RIGHT" else -1)
        elif name in ("A", "SELECT"):
            if self.sel < len(self.SETTING_ROWS):
                self.change(self.SETTING_ROWS[self.sel])
            else:
                self.settings_open = False
        elif name == "B":
            self.settings_open = False

    def tap(self, pos, now):
        for rect, (kind, value) in self.taps:
            if not rect.collidepoint(pos):
                continue
            if kind == "row":
                self.sel = value
                self.act_settings("A")
            elif kind == "button":
                if value == "prev":
                    self.step(-1, now)
                elif value == "next":
                    self.step(1, now)
                elif value == "play":
                    self.toggle_pause(now)
                elif value == "settings":
                    self.settings_open, self.sel = True, 0
                self.overlay_until = now + OVERLAY_SECONDS
            return
        if self.settings_open:
            return
        self.overlay_until = 0.0 if now < self.overlay_until else now + OVERLAY_SECONDS

    def swipe(self, dx, now):
        if not self.settings_open:
            self.step(1 if dx < 0 else -1, now)

    # ---- time passing ----------------------------------------------------------
    def update(self, now):
        if now - self.last_scan > RESCAN_SECONDS:
            self.rescan(now)
        if not self.photos:
            self.shown, self.shown_key, self.shown_path = None, None, None
            return
        fill, size = self.cfg["fill"], self.size
        target = self.current_path()
        if self.loader.failed_path(target, size, fill):      # unreadable photo: skip it
            self.drop_photo(target)
            return
        self.loader.request(target, size, fill)
        picture = self.loader.get(target, size, fill)
        if picture is not None and (target, size, fill) != self.shown_key:
            if self.shown is not None and self.cfg["fade"]:
                self.fading = (self.shown, now)
            self.shown = picture.convert()
            self.shown_key, self.shown_path = (target, size, fill), target
            self.next_at = now + self.cfg["interval"]
        elif picture is not None and not self.cfg["paused"] and now >= self.next_at:
            self.step(1, now)
        n = len(self.photos)                                  # get the neighbors ready
        if n > 1:
            for offset in (1, -1):
                self.loader.request(self.photos[self.order[(self.pos + offset) % n]], size, fill)

    # ---- drawing ---------------------------------------------------------------
    def font(self, size, bold=False):
        return theme.font(int(self.size[1] * size), bold=bold)

    def draw(self, now):
        self.taps = []
        w, h = self.size
        if not self.photos:
            self.draw_empty()
        else:
            if self.shown is not None:
                self.screen.blit(self.shown, (0, 0))
                if self.fading:
                    old, started = self.fading
                    t = (now - started) / FADE_SECONDS
                    if t >= 1:
                        self.fading = None
                    else:
                        old.set_alpha(int(255 * (1 - t)))
                        self.screen.blit(old, (0, 0))
            else:
                self.screen.blit(theme.background((w, h)), (0, 0))
                self.center("Loading...", "mid", theme.DIM, int(h * 0.47))
            if self.cfg["clock"]:
                self.draw_clock()
            if now < self.indicator_until:
                self.draw_indicator()
            if now < self.overlay_until and not self.settings_open:
                self.draw_controls()
        if self.settings_open:
            self.draw_settings()

    def center(self, text, size, color, y, bold=False):
        image = self.font({"big": 0.075, "mid": 0.05, "small": 0.038}[size], bold).render(text, True, color)
        self.screen.blit(image, ((self.size[0] - image.get_width()) // 2, y))

    def panel(self, rect, alpha=150, radius=24):
        surface = pygame.Surface(rect.size, pygame.SRCALPHA)
        pygame.draw.rect(surface, (0, 0, 0, alpha), surface.get_rect(), border_radius=radius)
        self.screen.blit(surface, rect.topleft)

    def draw_clock(self):
        w, h = self.size
        text = tk.format_time(tk.now_local())
        if self.clock_cache[0] != text:
            font = self.font(0.10, bold=True)
            self.clock_cache = (text, (font.render(text, True, (0, 0, 0)), font.render(text, True, (255, 255, 255))))
        shadow, face = self.clock_cache[1]
        x, y = int(w * 0.04), h - face.get_height() - int(h * 0.05)
        for dx, dy in ((3, 3), (2, 2), (4, 4)):
            shadow.set_alpha(90)
            self.screen.blit(shadow, (x + dx, y + dy))
        self.screen.blit(face, (x, y))

    def draw_indicator(self):
        w, h = self.size
        rect = pygame.Rect(0, 0, int(h * 0.15), int(h * 0.15))
        rect.center = (w // 2, h // 2)
        self.panel(rect, 140, rect.width // 2)
        if self.cfg["paused"]:
            for dx in (-0.017, 0.017):
                bar = pygame.Rect(0, 0, int(h * 0.02), int(h * 0.07))
                bar.center = (rect.centerx + int(h * dx), rect.centery)
                pygame.draw.rect(self.screen, (255, 255, 255), bar, border_radius=4)
        else:
            c, r = rect.center, int(h * 0.04)
            pygame.draw.polygon(self.screen, (255, 255, 255), [(c[0] - r // 2, c[1] - r), (c[0] - r // 2, c[1] + r), (c[0] + r, c[1])])

    def draw_controls(self):
        w, h = self.size
        white = (255, 255, 255)
        bar = pygame.Rect(0, 0, int(w * 0.46), int(h * 0.14))
        bar.midbottom = (w // 2, h - int(h * 0.05))
        self.panel(bar)
        slot = bar.width // 4
        r = int(h * 0.035)
        for i, name in enumerate(("prev", "play", "next", "settings")):
            c = (bar.x + slot * i + slot // 2, bar.centery)
            if name == "prev":               # a triangle with a bar: skip back
                pygame.draw.polygon(self.screen, white, [(c[0] + r, c[1] - r), (c[0] + r, c[1] + r), (c[0] - r // 2, c[1])])
                pygame.draw.rect(self.screen, white, pygame.Rect(c[0] - r, c[1] - r, max(4, r // 3), 2 * r), border_radius=2)
            elif name == "next":
                pygame.draw.polygon(self.screen, white, [(c[0] - r, c[1] - r), (c[0] - r, c[1] + r), (c[0] + r // 2, c[1])])
                pygame.draw.rect(self.screen, white, pygame.Rect(c[0] + r - max(4, r // 3), c[1] - r, max(4, r // 3), 2 * r), border_radius=2)
            elif name == "play":
                if self.cfg["paused"]:
                    pygame.draw.polygon(self.screen, white, [(c[0] - r // 2, c[1] - r), (c[0] - r // 2, c[1] + r), (c[0] + r, c[1])])
                else:
                    for dx in (-r // 2, r // 2):
                        pygame.draw.rect(self.screen, white, pygame.Rect(c[0] + dx - r // 4, c[1] - r, r // 2, 2 * r), border_radius=3)
            else:                                           # settings: three sliders
                for k, knob in enumerate((-0.3, 0.4, -0.1)):
                    y = c[1] + (k - 1) * int(r * 0.8)
                    pygame.draw.line(self.screen, white, (c[0] - r, y), (c[0] + r, y), 3)
                    pygame.draw.circle(self.screen, white, (c[0] + int(r * knob), y), max(4, r // 4))
            self.taps.append((pygame.Rect(c[0] - slot // 2, bar.y, slot, bar.height), ("button", name)))
        caption = "%s     %d / %d%s" % (os.path.splitext(os.path.basename(self.shown_path or ""))[0][:40],
                                      self.order.index(self.photos.index(self.shown_path)) + 1 if self.shown_path in self.photos else 0,
                                      len(self.photos), "     Paused" if self.cfg["paused"] else "")
        image = self.font(0.040).render(caption, True, white)
        top = pygame.Rect(0, 0, image.get_width() + 56, image.get_height() + 28)
        top.topleft = (int(w * 0.03), int(h * 0.04))
        self.panel(top, 150, top.height // 2)
        self.screen.blit(image, (top.x + 28, top.y + 14))

    def row_text(self, key):
        c = self.cfg
        return {
            "interval": ("Change photo every", dict(INTERVALS)[c["interval"]]),
            "shuffle": ("Order", "Shuffle" if c["shuffle"] else "In order"),
            "fill": ("Photo size", "Fill the screen" if c["fill"] else "Show whole photo"),
            "fade": ("Transition", "Fade" if c["fade"] else "None"),
            "clock": ("Show the time", "On" if c["clock"] else "Off"),
        }[key]

    def draw_settings(self):
        w, h = self.size
        shade = pygame.Surface((w, h), pygame.SRCALPHA)
        shade.fill((0, 0, 0, 120))
        self.screen.blit(shade, (0, 0))
        self.taps = []
        box = pygame.Rect(0, 0, int(w * 0.66), int(h * 0.80))
        box.center = (w // 2, h // 2)
        theme.card(self.screen, box, theme.CARD, radius=28)
        title = self.font(0.060, bold=True).render("Picture frame", True, theme.TEXT)
        self.screen.blit(title, (box.x + 36, box.y + int(h * 0.03)))
        row_h, top = int(h * 0.085), box.y + int(h * 0.125)
        labels = self.SETTING_ROWS + ["done"]
        for i, key in enumerate(labels):
            rect = pygame.Rect(box.x + 24, top + i * (row_h + 6), box.width - 48, row_h)
            selected = i == self.sel
            if selected:
                pygame.draw.rect(self.screen, theme.ACCENT, rect, border_radius=16)
            fg = theme.TEXT_ON_ACCENT if selected else theme.TEXT
            if key == "done":
                image = self.font(0.045, bold=True).render("Done", True, theme.TEXT_ON_ACCENT if selected else theme.ACCENT)
                self.screen.blit(image, (rect.centerx - image.get_width() // 2, rect.centery - image.get_height() // 2))
            else:
                label, value = self.row_text(key)
                self.screen.blit(self.font(0.043).render(label, True, fg), (rect.x + 24, rect.centery - self.font(0.043).get_height() // 2))
                v = self.font(0.043, bold=True).render(value, True, theme.TEXT_ON_ACCENT if selected else theme.ACCENT)
                self.screen.blit(v, (rect.right - 24 - v.get_width(), rect.centery - v.get_height() // 2))
            self.taps.append((rect, ("row", i)))
        note = "%d photo%s in the pictures folder" % (len(self.photos), "" if len(self.photos) == 1 else "s")
        if self.skipped:
            note += "   (%d HEIC skipped)" % self.skipped
        self.screen.blit(self.font(0.035).render(note, True, theme.DIM), (box.x + 36, box.bottom - int(h * 0.065)))

    def draw_empty(self):
        w, h = self.size
        self.screen.blit(theme.background((w, h)), (0, 0))
        self.center("No photos yet", "big", theme.TEXT, int(h * 0.16), bold=True)
        self.center("Copy pictures into this folder on the device:", "mid", theme.DIM, int(h * 0.31))
        self.center(nice_path(PICTURES_DIR), "mid", theme.TEXT, int(h * 0.40), bold=True)
        rel = os.path.relpath(PICTURES_DIR, os.path.expanduser("~")) if PICTURES_DIR.startswith(os.path.expanduser("~")) else PICTURES_DIR
        try:
            user, host = getpass.getuser(), socket.gethostname() + ".local"
        except Exception:
            user, host = "user", "device.local"
        self.center("From a computer:   scp *.jpg %s@%s:%s/" % (user, host, rel), "small", theme.DIM, int(h * 0.55))
        self.center("JPG, PNG, BMP, GIF and WebP work. iPhone HEIC photos need exporting as JPEG first.",
                    "small", theme.DIM, int(h * 0.63))
        if self.skipped:
            self.center("%d HEIC photo%s skipped." % (self.skipped, "" if self.skipped == 1 else "s"),
                        "small", theme.TEXT_ORANGE, int(h * 0.72))
        if not HAVE_PIL:
            self.center("Tip: sudo apt install python3-pil  (faster, and rotates phone photos correctly)",
                        "small", theme.DIM, int(h * 0.82))


def main():
    os.makedirs(PICTURES_DIR, exist_ok=True)
    screen = hardware.open_screen("Picture Frame")
    controls = hardware.Controls()
    clock = pygame.time.Clock()
    frame = Frame(screen, time.time())
    down = None
    try:
        while not frame.quit:
            now = time.time()
            for name in controls.get_events():
                frame.act(name, now)
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    frame.quit = True
                elif event.type == pygame.KEYDOWN:
                    if event.key == pygame.K_ESCAPE:
                        if frame.settings_open:
                            frame.settings_open = False
                        else:
                            frame.quit = True
                    elif event.key in KEYS:
                        frame.act(KEYS[event.key], now)
                elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                    down = event.pos
                elif event.type == pygame.MOUSEBUTTONUP and event.button == 1 and down:
                    dx, dy = event.pos[0] - down[0], event.pos[1] - down[1]
                    if abs(dx) > frame.size[0] * 0.10 and abs(dx) > abs(dy) * 1.5:
                        frame.swipe(dx, now)
                    elif abs(dx) < 25 and abs(dy) < 25:
                        frame.tap(event.pos, now)
                    down = None
            frame.update(now)
            frame.draw(now)
            pygame.display.flip()
            clock.tick(30 if frame.fading else 10)
    finally:
        frame.persist()
        controls.close()
        pygame.quit()


if __name__ == "__main__":
    main()
