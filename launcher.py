#!/usr/bin/env python3
"""launcher.py - the menu this device boots into.

Lists every folder in apps/ that contains an app.py, and starts the one the
owner picks. Each app runs as its own process, so a crashed or frozen app
cannot take the menu down. While an app runs, the launcher releases the
screen and the buttons (only one process can hold them at a time) and takes
them back when the app exits.

Controls:  UP / DOWN choose, A (or a tap on the screen) opens.
           Hold A + B for about 1.5 seconds inside an app to leave it.
Laptop:    DESK_WINDOWED=1 python3 launcher.py
           Arrow keys, SPACE or ENTER to open, ESC quits the launcher.
"""

import os
import re
import subprocess
import sys

import pygame

import hardware

ROOT = os.path.dirname(os.path.abspath(__file__))
APPS_DIR = os.path.join(ROOT, "apps")

BG = (16, 18, 24)
CARD = (34, 38, 50)
CARD_SELECTED = (217, 119, 87)
TEXT = (235, 235, 240)
TEXT_DIM = (150, 155, 170)
ERROR = (240, 120, 120)


# --------------------------------------------------------------------------
# Finding and running apps
# --------------------------------------------------------------------------
def _read_name(path, folder):
    """Read NAME = "..." from the top of app.py without importing it."""
    try:
        with open(path, encoding="utf-8") as f:
            head = f.read(4000)
        match = re.search(r'^NAME\s*=\s*["\'](.+?)["\']', head, re.MULTILINE)
        if match:
            return match.group(1)
    except OSError:
        pass
    return folder.replace("_", " ").replace("-", " ").title()


def discover_apps():
    """Return a list of {"name", "path", "dir"} for each app found."""
    apps = []
    if not os.path.isdir(APPS_DIR):
        return apps
    for folder in sorted(os.listdir(APPS_DIR)):
        path = os.path.join(APPS_DIR, folder, "app.py")
        if os.path.isfile(path):
            apps.append({
                "name": _read_name(path, folder),
                "path": path,
                "dir": os.path.dirname(path),
            })
    return apps


def run_app(app):
    """Run an app to completion. Returns an error string, or None if it
    exited cleanly (including the A+B exit combo)."""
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
# Drawing
# --------------------------------------------------------------------------
def make_fonts(height):
    return {
        "title": pygame.font.Font(None, int(height * 0.10)),
        "item": pygame.font.Font(None, int(height * 0.08)),
        "small": pygame.font.Font(None, int(height * 0.045)),
    }


def draw(screen, fonts, apps, selected, first, visible, message):
    """Draw the menu. Returns [(rect, app_index)] for tap detection."""
    w, h = screen.get_size()
    margin = int(w * 0.04)
    row_h = int(h * 0.15)
    gap = int(h * 0.02)
    top = int(h * 0.17)

    screen.fill(BG)
    screen.blit(fonts["title"].render("Desk", True, TEXT), (margin, int(h * 0.04)))

    hit_areas = []
    if not apps:
        text = fonts["item"].render("No apps found in apps/", True, TEXT_DIM)
        screen.blit(text, (margin, top))
    for row in range(visible):
        index = first + row
        if index >= len(apps):
            break
        rect = pygame.Rect(margin, top + row * (row_h + gap), w - 2 * margin, row_h)
        is_selected = index == selected
        pygame.draw.rect(screen, CARD_SELECTED if is_selected else CARD, rect, border_radius=18)
        label = fonts["item"].render(apps[index]["name"], True, TEXT)
        screen.blit(label, (rect.x + 30, rect.centery - label.get_height() // 2))
        hit_areas.append((rect, index))

    footer = "UP / DOWN choose  |  A or tap to open  |  hold A + B to leave an app"
    if len(apps) > visible:
        footer += "  |  %d of %d" % (selected + 1, len(apps))
    screen.blit(fonts["small"].render(footer, True, TEXT_DIM), (margin, int(h * 0.93)))

    if message:
        text = fonts["small"].render(message[:90], True, ERROR)
        screen.blit(text, (margin, int(h * 0.88)))

    pygame.display.flip()
    return hit_areas


# --------------------------------------------------------------------------
# Main loop
# --------------------------------------------------------------------------
def main():
    controls = hardware.Controls(exit_combo=False)
    screen = hardware.open_screen("Desk")
    fonts = make_fonts(screen.get_height())
    clock = pygame.time.Clock()

    apps = discover_apps()
    selected = 0
    first = 0
    message = None          # (text, expires_at_ms)
    hit_areas = []

    try:
        while True:
            h = screen.get_height()
            visible = max(1, (h - int(h * 0.17) - int(h * 0.10)) // (int(h * 0.15) + int(h * 0.02)))
            launch = None

            hardware.post_pygame_events(controls)
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    return
                if event.type == pygame.KEYDOWN:
                    if event.key == pygame.K_ESCAPE:
                        return
                    if apps and event.key == pygame.K_UP:
                        selected = (selected - 1) % len(apps)
                    elif apps and event.key == pygame.K_DOWN:
                        selected = (selected + 1) % len(apps)
                    elif apps and event.key in (pygame.K_SPACE, pygame.K_RETURN):
                        launch = apps[selected]
                elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                    for rect, index in hit_areas:
                        if rect.collidepoint(event.pos):
                            selected = index
                            launch = apps[index]

            if launch:
                # Hand the screen and buttons to the app, then take them back.
                controls.close()
                pygame.display.quit()
                error = run_app(launch)
                screen = hardware.open_screen("Desk")
                fonts = make_fonts(screen.get_height())
                controls = hardware.Controls(exit_combo=False)
                pygame.event.clear()
                apps = discover_apps()          # pick up apps added meanwhile
                selected = min(selected, max(len(apps) - 1, 0))
                message = None
                if error:
                    message = ("%s: %s" % (launch["name"], error),
                               pygame.time.get_ticks() + 8000)
                continue

            if selected < first:
                first = selected
            elif selected >= first + visible:
                first = selected - visible + 1

            if message and pygame.time.get_ticks() > message[1]:
                message = None
            hit_areas = draw(screen, fonts, apps, selected, first, visible,
                             message[0] if message else None)
            clock.tick(30)
    finally:
        controls.close()
        pygame.quit()


if __name__ == "__main__":
    main()
