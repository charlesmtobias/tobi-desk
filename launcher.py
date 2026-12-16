#!/usr/bin/env python3
"""launcher.py - the home screen this device boots into.

An icon grid, like a phone's home screen. Every folder in apps/ that contains
an app.py becomes an icon. Each app runs as its own process, so a crashed or
frozen app cannot take the home screen down. While an app runs, the launcher
releases the screen and the buttons (only one process can hold them at a time)
and takes them back when the app exits.

Controls:  the joystick moves, pressing it (SELECT) or A opens, or tap an icon.
           Hold A + B for about 1.5 seconds inside an app to leave it.
Laptop:    DESK_WINDOWED=1 python3 launcher.py
           Arrow keys move, ENTER or SPACE opens, ESC quits the launcher.

Giving an app its own icon: near the top of the app's app.py, add

    NAME = "My Game"
    ICON = "game"              # status, settings, hello, asteroids, clock,
                               # notes, game; anything else shows the first letter
    ICON_COLOR = "#FF9500"     # optional; otherwise a color is picked for it

or put a picture named icon.png in the app's folder (apps/my_game/icon.png).
A picture replaces the drawn icon. Square, at least 300 x 300 pixels, works best.
"""

import math
import os
import re
import subprocess
import sys
import time

import pygame

import hardware
import status_server
import theme

ROOT = os.path.dirname(os.path.abspath(__file__))
APPS_DIR = os.path.join(ROOT, "apps")

COLUMNS = 6

# Icons for the apps that ship with the device (matched by folder name).
# An app can override these with ICON and ICON_COLOR in its own file.
BUILTIN_ICONS = {
    "status":    ("status", theme.GREEN),
    "settings":  ("settings", theme.GRAY),
    "hello":     ("hello", theme.ORANGE),
    "asteroids": ("asteroids", theme.GRAPHITE),
    "clock":     ("clock", theme.GRAPHITE),
    "notes":     ("notes", theme.YELLOW),
}

CLAUDE_LABELS = {"needs_you": "Needs you", "working": "Working", "done": "Done", "idle": "Idle"}
CLAUDE_COLORS = {"needs_you": theme.ORANGE, "working": theme.BLUE,
                 "done": theme.GREEN, "idle": theme.GRAY}


# --------------------------------------------------------------------------
# Finding and running apps
# --------------------------------------------------------------------------
def _read_meta(path, folder):
    """Read NAME, ICON, ICON_COLOR from the top of app.py without importing it."""
    head = ""
    try:
        with open(path, encoding="utf-8") as f:
            head = f.read(4000)
    except OSError:
        pass

    def grab(pattern):
        match = re.search(pattern, head, re.MULTILINE)
        return match.group(1) if match else None

    name = grab(r'^NAME\s*=\s*["\'](.+?)["\']') or folder.replace("_", " ").replace("-", " ").title()
    glyph = grab(r'^ICON\s*=\s*["\'](\w+)["\']')
    hex_color = grab(r'^ICON_COLOR\s*=\s*["\']#?([0-9a-fA-F]{6})["\']')
    builtin = BUILTIN_ICONS.get(folder)
    if glyph is None and builtin:
        glyph = builtin[0]
    if hex_color:
        color = tuple(int(hex_color[i:i + 2], 16) for i in (0, 2, 4))
    elif builtin:
        color = builtin[1]
    else:
        color = theme.PALETTE[sum(ord(c) for c in name) % len(theme.PALETTE)]
    return name, glyph or "letter", color


def discover_apps():
    """Return a list of {"name", "path", "dir", "glyph", "color"} for each app."""
    apps = []
    if not os.path.isdir(APPS_DIR):
        return apps
    for folder in sorted(os.listdir(APPS_DIR)):
        path = os.path.join(APPS_DIR, folder, "app.py")
        if os.path.isfile(path):
            name, glyph, color = _read_meta(path, folder)
            image = os.path.join(os.path.dirname(path), "icon.png")
            apps.append({"name": name, "path": path, "dir": os.path.dirname(path),
                         "glyph": glyph, "color": color,
                         "image": image if os.path.isfile(image) else None})
    return apps


def run_app(app):
    """Run an app to completion. Returns an error string, or None if it
    exited cleanly (including the A + B exit combo)."""
    env = dict(os.environ)
    env["PYTHONPATH"] = ROOT + os.pathsep + env.get("PYTHONPATH", "")
    result = subprocess.run(
        [sys.executable, app["path"]],
        cwd=app["dir"], env=env,
        stderr=subprocess.PIPE, text=True,
    )
    if result.stderr:
        sys.stderr.write(result.stderr)
    if result.returncode != 0:
        lines = [ln for ln in result.stderr.splitlines() if ln.strip()]
        return lines[-1] if lines else "exited with code %d" % result.returncode
    return None


# --------------------------------------------------------------------------
# Moving around the grid
# --------------------------------------------------------------------------
def move(sel, key, count, cols=COLUMNS):
    """Return the new selection after pressing an arrow key. Wraps around."""
    if count <= 0:
        return 0
    if key == pygame.K_LEFT:
        return (sel - 1) % count
    if key == pygame.K_RIGHT:
        return (sel + 1) % count
    if key == pygame.K_DOWN:
        nxt = sel + cols
        return nxt if nxt < count else sel % cols if sel % cols < count else 0
    if key == pygame.K_UP:
        nxt = sel - cols
        if nxt >= 0:
            return nxt
        last = ((count - 1) // cols) * cols + sel % cols      # bottom of the same column
        return last if last < count else max(0, last - cols)
    return sel


# --------------------------------------------------------------------------
# The home screen
# --------------------------------------------------------------------------
def fit(text, font, max_width):
    """Shorten text with ... so it fits in max_width pixels."""
    if font.size(text)[0] <= max_width:
        return text
    while text and font.size(text + "...")[0] > max_width:
        text = text[:-1]
    return text + "..."


class Home:
    def __init__(self, screen):
        self.screen = screen
        self.apps = discover_apps()
        self.sel = 0
        self.message = None             # (text, expires_at_ms)
        self.taps = []                  # [(rect, app_index)] rebuilt each frame
        self.cache = {}                 # icon and ring pictures
        self._claude = "idle"
        self._claude_read = 0.0

    def refresh_apps(self):
        self.apps = discover_apps()
        self.sel = min(self.sel, max(len(self.apps) - 1, 0))

    # ---- Claude status (for the small pill at the top right) -------------
    def claude_state(self):
        now = time.time()
        if now - self._claude_read > 0.5:
            self._claude_read = now
            try:
                states = [s.get("state") for s in status_server.read_active_sessions().values()]
            except Exception:
                states = []
            self._claude = next((s for s in ("needs_you", "working", "done") if s in states), "idle")
        return self._claude

    # ---- layout ------------------------------------------------------------
    def layout(self):
        w, h = self.screen.get_size()
        pad = int(w * 0.045)
        L = {"w": w, "h": h, "cols": COLUMNS, "tile": int(h * 0.20), "pad": pad,
             "col_w": (w - 2 * pad) // COLUMNS,
             "row_pitch": int(h * 0.31), "status_h": int(h * 0.15), "bottom_h": int(h * 0.12),
             "label_h": int(h * 0.07)}
        available = h - L["status_h"] - L["bottom_h"]
        L["rows"] = max(1, (available + int(h * 0.04)) // L["row_pitch"])
        L["per_page"] = L["cols"] * L["rows"]
        return L

    def icon(self, app, tile):
        letter = app["name"][:1].upper()
        stamp = None
        if app.get("image"):
            try:
                stamp = os.path.getmtime(app["image"])     # a changed file is reloaded
            except OSError:
                stamp = None
        key = ("icon", app["glyph"], app["color"], letter, tile, app.get("image"), stamp)
        if key not in self.cache:
            picture = None
            if stamp is not None:
                picture = theme.make_image_icon(tile, app["image"], app["color"])
            self.cache[key] = picture or theme.make_icon(tile, app["color"], app["glyph"], letter)
        return self.cache[key]

    def ring(self, tile):
        key = ("ring", tile)
        if key not in self.cache:
            self.cache[key] = theme.make_ring(tile, theme.ACCENT, 5, 10)
        return self.cache[key]

    # ---- drawing -------------------------------------------------------------
    def draw(self):
        L = self.layout()
        w, h = L["w"], L["h"]
        self.screen.blit(theme.background((w, h)), (0, 0))
        self.draw_status_bar(L)
        self.draw_grid(L)
        self.draw_bottom(L)
        pygame.display.flip()

    def draw_status_bar(self, L):
        w, h = L["w"], L["h"]
        margin = int(w * 0.05)
        now = time.localtime()
        clock_text = time.strftime("%I:%M %p", now).lstrip("0")
        date_text = time.strftime("%A, %B %d", now).replace(" 0", " ")
        big = theme.font(int(h * 0.070), bold=True)
        small = theme.font(int(h * 0.036))
        clock_img = big.render(clock_text, True, theme.TEXT)
        self.screen.blit(clock_img, (margin, int(h * 0.030)))
        self.screen.blit(small.render(date_text, True, theme.DIM),
                         (margin, int(h * 0.030) + clock_img.get_height() - 2))

        state = self.claude_state()
        label = theme.font(int(h * 0.036)).render("Claude: %s" % CLAUDE_LABELS[state], True, theme.TEXT)
        dot = int(h * 0.026)
        height = int(h * 0.075)
        width = label.get_width() + dot + int(h * 0.075)
        rect = pygame.Rect(w - margin - width, int(h * 0.045), width, height)
        theme.card(self.screen, rect, theme.CARD, radius=height // 2)
        pygame.draw.circle(self.screen, CLAUDE_COLORS[state],
                           (rect.x + int(h * 0.030) + dot // 2, rect.centery), dot // 2)
        self.screen.blit(label, (rect.x + int(h * 0.030) + dot + int(h * 0.014),
                                 rect.centery - label.get_height() // 2))

    def draw_grid(self, L):
        w, h, cols, tile = L["w"], L["h"], L["cols"], L["tile"]
        self.taps = []
        if not self.apps:
            text = theme.font(int(h * 0.05)).render("No apps found in apps/", True, theme.DIM)
            self.screen.blit(text, ((w - text.get_width()) // 2, h // 2))
            return
        first = (self.sel // L["per_page"]) * L["per_page"]
        items = self.apps[first:first + L["per_page"]]
        rows_used = (len(items) + cols - 1) // cols
        block_h = (rows_used - 1) * L["row_pitch"] + tile + L["label_h"]
        top = L["status_h"] + (h - L["status_h"] - L["bottom_h"] - block_h) // 2
        centered = len(items) <= cols            # one row: center it; more: a left-aligned grid
        label_normal = theme.font(int(h * 0.036))
        label_bold = theme.font(int(h * 0.036), bold=True)

        for k, app in enumerate(items):
            index = first + k
            col, row = k % cols, k // cols
            offset = (cols - len(items)) * L["col_w"] // 2 if centered else 0
            cx = L["pad"] + offset + col * L["col_w"] + L["col_w"] // 2
            x, y = cx - tile // 2, top + row * L["row_pitch"]
            selected = index == self.sel

            self.screen.blit(theme.shadow(tile, tile, int(tile * 0.225), alpha=34),
                             (x - theme.BLUR, y - theme.BLUR + 8))
            self.screen.blit(self.icon(app, tile), (x, y))
            if selected:
                self.screen.blit(self.ring(tile), (x - 10, y - 10))

            font = label_bold if selected else label_normal
            text = fit(app["name"], font, L["col_w"] - 4)
            image = font.render(text, True, theme.TEXT if selected else theme.DIM)
            self.screen.blit(image, (cx - image.get_width() // 2, y + tile + int(h * 0.022)))
            self.taps.append((pygame.Rect(cx - L["col_w"] // 2 + 8, y - 12,
                                          L["col_w"] - 16, tile + L["label_h"] + 12), index))

    def draw_bottom(self, L):
        w, h = L["w"], L["h"]
        margin = int(w * 0.05)
        small = theme.font(int(h * 0.034))
        pages = max(1, math.ceil(len(self.apps) / L["per_page"]))
        if pages > 1:
            current = self.sel // L["per_page"]
            radius = max(4, int(h * 0.009))
            spacing = radius * 4
            x0 = w // 2 - spacing * (pages - 1) // 2
            for p in range(pages):
                color = theme.TEXT if p == current else (190, 190, 196)
                pygame.draw.circle(self.screen, color, (x0 + p * spacing, h - int(h * 0.07)), radius)
        self.screen.blit(small.render("Joystick to move, press it to open", True, theme.DIM),
                         (margin, h - int(h * 0.075)))
        if self.message and pygame.time.get_ticks() < self.message[1]:
            image = small.render(self.message[0][:90], True, theme.TEXT_RED)
            rect = image.get_rect(center=(w // 2, int(h * 0.865))).inflate(40, 22)
            theme.card(self.screen, rect, theme.CARD, radius=rect.height // 2)
            self.screen.blit(image, image.get_rect(center=rect.center))


# --------------------------------------------------------------------------
# Main loop
# --------------------------------------------------------------------------
def main():
    controls = hardware.Controls(exit_combo=False)
    screen = hardware.open_screen("Desk")
    home = Home(screen)
    clock = pygame.time.Clock()

    try:
        while True:
            launch = None
            hardware.post_pygame_events(controls)
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    return
                if event.type == pygame.KEYDOWN:
                    if event.key == pygame.K_ESCAPE:
                        return
                    if event.key in (pygame.K_LEFT, pygame.K_RIGHT, pygame.K_UP, pygame.K_DOWN):
                        home.sel = move(home.sel, event.key, len(home.apps))
                    elif home.apps and event.key in (pygame.K_SPACE, pygame.K_RETURN):
                        launch = home.apps[home.sel]
                elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                    for rect, index in home.taps:
                        if rect.collidepoint(event.pos):
                            home.sel = index
                            launch = home.apps[index]

            if launch:
                # Hand the screen and buttons to the app, then take them back.
                controls.close()
                pygame.display.quit()
                error = run_app(launch)
                screen = hardware.open_screen("Desk")
                home.screen = screen
                controls = hardware.Controls(exit_combo=False)
                pygame.event.clear()
                home.refresh_apps()         # pick up apps added meanwhile
                home.message = None
                if error:
                    home.message = ("%s: %s" % (launch["name"], error),
                                    pygame.time.get_ticks() + 8000)
                continue

            home.draw()
            clock.tick(15)
    finally:
        controls.close()
        pygame.quit()


if __name__ == "__main__":
    main()
