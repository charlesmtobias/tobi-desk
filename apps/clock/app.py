"""Clock: stopwatch, timer, pomodoro, and world clock.

LEFT / RIGHT switch tabs. On each tab:
    Stopwatch   A start / stop        B lap (while running) or reset
    Timer       A start / pause       B reset      UP / DOWN set the minutes
    Pomodoro    A start / pause       B skip to the next phase
                UP reset the whole cycle (when paused)
    World Clock A edit the list of cities
Everything has an on-screen button too, so touch works for all of it.

The stopwatch, timer, and pomodoro keep running when you leave this app (their
end times are saved in state/clock.json). The home screen shows what is
running, and rings the alarm when a timer finishes. Inside this app, a
finished timer rings and switches to its tab. Press A or B to silence it.
"""

NAME = "Clock"

import math
import time

import pygame

import hardware
import theme
import timekeeping as tk

TABS = ["Stopwatch", "Timer", "Pomodoro", "World Clock"]
PRESETS = [1, 5, 10, 15, 30]            # minutes, for quick timer setup
MAX_CITIES = 5
WHITE = theme.TEXT_ON_ACCENT

KEYS = {
    pygame.K_UP: "UP", pygame.K_DOWN: "DOWN", pygame.K_LEFT: "LEFT", pygame.K_RIGHT: "RIGHT",
    pygame.K_SPACE: "A", pygame.K_RETURN: "A", pygame.K_BACKSPACE: "B", pygame.K_LCTRL: "B",
}


def draw_ring(surface, center, radius, width, fraction, color, track):
    """A circular progress ring that starts at the top and runs clockwise."""
    pygame.draw.circle(surface, track, center, radius, width)
    fraction = max(0.0, min(1.0, fraction))
    if fraction <= 0.0005:
        return
    if fraction >= 0.9995:
        pygame.draw.circle(surface, color, center, radius, width)
        return
    steps = max(3, int(140 * fraction))
    outer, inner = [], []
    for i in range(steps + 1):
        angle = -math.pi / 2 + 2 * math.pi * fraction * i / steps
        outer.append((center[0] + radius * math.cos(angle), center[1] + radius * math.sin(angle)))
        inner.append((center[0] + (radius - width) * math.cos(angle),
                      center[1] + (radius - width) * math.sin(angle)))
    pygame.draw.polygon(surface, color, outer + inner[::-1])


class ClockApp:
    def __init__(self, screen):
        self.screen = screen
        h = screen.get_height()
        self.fonts = {
            "huge": theme.font(int(h * 0.22), bold=True),
            "time": theme.font(int(h * 0.13), bold=True),
            "big": theme.font(int(h * 0.075), bold=True),
            "mid": theme.font(int(h * 0.050)),
            "small": theme.font(int(h * 0.038)),
            "tab": theme.font(int(h * 0.040), bold=True),
            "btn": theme.font(int(h * 0.036), bold=True),
        }
        self.data = tk.load_clock()
        self.tab = self.data["tab"]
        self.mode = "main"              # or "pick" while choosing world clock cities
        self.pick_sel = 0
        self.message = ""
        self.taps = []                  # [(rect, (kind, value))] rebuilt every frame
        self.quit = False
        self.hold = {}
        self.last_repeat = {}
        self.last_chime = 0.0
        self.was_ringing = set()
        self.local_zone = tk.current_timezone()

    def save(self):
        self.data["tab"] = self.tab
        tk.save_clock(self.data)

    # ---- actions ------------------------------------------------------------
    def act(self, name):
        """name is UP, DOWN, LEFT, RIGHT, A, or B."""
        now = time.time()
        self.message = ""
        if self.mode == "pick":
            return self.act_pick(name)
        ring = tk.ringing(self.data, now)
        if ring and name in ("A", "B"):             # silence the alarm first
            tk.dismiss(self.data, ring[0])
            self.save()
            return
        if name == "LEFT":
            self.tab = (self.tab - 1) % len(TABS)
            self.save()
        elif name == "RIGHT":
            self.tab = (self.tab + 1) % len(TABS)
            self.save()
        elif self.tab == 0:
            self.act_stopwatch(name, now)
        elif self.tab == 1:
            self.act_timer(name, now)
        elif self.tab == 2:
            self.act_pomodoro(name, now)
        elif name == "A":
            self.mode, self.pick_sel = "pick", 0

    def act_stopwatch(self, name, now):
        sw = self.data["stopwatch"]
        if name == "A":
            (tk.sw_stop if sw["running"] else tk.sw_start)(sw, now)
        elif name == "B":
            if sw["running"]:
                tk.sw_lap(sw, now)
            else:
                tk.sw_reset(sw)
        else:
            return
        self.save()

    def act_timer(self, name, now):
        cd = self.data["timer"]
        if name == "A":
            if tk.cd_state(cd, now) == "running":
                tk.cd_pause(cd, now)
            else:
                tk.cd_start(cd, now)
        elif name == "B":
            tk.cd_reset(cd)
        elif name in ("UP", "DOWN"):
            self.adjust_timer(1 if name == "UP" else -1)
            return
        else:
            return
        self.save()

    def adjust_timer(self, minutes):
        cd = self.data["timer"]
        if tk.cd_state(cd, time.time()) != "idle":
            return
        tk.cd_set_length(cd, min(180 * 60, max(60, cd["length"] + minutes * 60)))
        self.save()

    def set_timer_minutes(self, minutes):
        cd = self.data["timer"]
        if tk.cd_state(cd, time.time()) == "idle":
            tk.cd_set_length(cd, minutes * 60)
            self.save()

    def act_pomodoro(self, name, now):
        pomo = self.data["pomodoro"]
        cd = pomo["cd"]
        if name == "A":
            if tk.cd_state(cd, now) == "running":
                tk.cd_pause(cd, now)
            else:
                tk.cd_start(cd, now)
        elif name == "B":
            tk.pomo_advance(pomo)
        elif name == "UP":
            if tk.cd_state(cd, now) == "running":
                self.message = "Pause first to reset"
                return
            self.data["pomodoro"] = tk.pomo_new()
        else:
            return
        self.save()

    def act_pick(self, name):
        zones = tk.ZONES
        if name == "UP":
            self.pick_sel = (self.pick_sel - 1) % len(zones)
        elif name == "DOWN":
            self.pick_sel = (self.pick_sel + 1) % len(zones)
        elif name == "B":
            self.mode = "main"
        elif name == "A":
            zone = zones[self.pick_sel][1]
            world = self.data["world"]
            if zone in world:
                world.remove(zone)
            elif len(world) >= MAX_CITIES:
                self.message = "Up to %d cities" % MAX_CITIES
                return
            else:
                world.append(zone)
            self.save()

    def tap(self, pos):
        for rect, (kind, value) in self.taps:
            if not rect.collidepoint(pos):
                continue
            if kind == "tab":
                self.tab, self.mode = value, "main"
                self.save()
            elif kind == "act":
                self.act(value)
            elif kind == "preset":
                self.set_timer_minutes(value)
            elif kind == "step":
                self.adjust_timer(value)
            elif kind == "pick":
                self.pick_sel = value
                self.act_pick("A")
            return

    def update(self, controls, now):
        """Hold-to-repeat for the timer's UP / DOWN, and the alarm."""
        if self.mode == "main" and self.tab == 1:
            for name, sign in (("UP", 1), ("DOWN", -1)):
                if controls.is_down(name):
                    held = now - self.hold.setdefault(name, now)
                    if held > 0.5 and now - self.last_repeat.get(name, 0.0) > 0.12:
                        self.last_repeat[name] = now
                        self.adjust_timer(sign * (5 if held > 2.0 else 1))
                else:
                    self.hold.pop(name, None)
        else:
            self.hold.clear()
        ring = tk.ringing(self.data, now)
        for name in ring:
            if name not in self.was_ringing:        # newly ringing: jump to its tab
                self.tab, self.mode = (1 if name == "timer" else 2), "main"
        self.was_ringing = set(ring)
        if ring and now - self.last_chime > 3.0:
            self.last_chime = now
            tk.play_alarm()

    # ---- drawing helpers ------------------------------------------------------
    def text(self, string, font, color, cx, y):
        image = self.fonts[font].render(string, True, color)
        self.screen.blit(image, (cx - image.get_width() // 2, y))

    def button(self, cx, cy, label, fill, color, action):
        r = int(self.screen.get_height() * 0.085)
        pygame.draw.circle(self.screen, fill, (cx, cy), r)
        image = self.fonts["btn"].render(label, True, color)
        self.screen.blit(image, (cx - image.get_width() // 2, cy - image.get_height() // 2))
        self.taps.append((pygame.Rect(cx - r, cy - r, 2 * r, 2 * r), ("act", action)))

    def hint(self, w, h, string):
        if self.message:
            self.text(self.message, "small", theme.TEXT_RED, w // 2, int(h * 0.93))
        else:
            self.text(string, "small", theme.DIM, w // 2, int(h * 0.93))

    def draw_tabs(self, w, h):
        total, height = int(w * 0.84), int(h * 0.085)
        x0, y = (w - total) // 2, int(h * 0.035)
        pygame.draw.rect(self.screen, theme.TRACK, pygame.Rect(x0, y, total, height),
                         border_radius=height // 2)
        seg = total // len(TABS)
        for i, name in enumerate(TABS):
            rect = pygame.Rect(x0 + i * seg + 4, y + 4, seg - 8, height - 8)
            selected = i == self.tab and self.mode == "main"
            if selected:
                theme.card(self.screen, rect, theme.CARD, radius=rect.height // 2, border=False)
            image = self.fonts["tab"].render(name, True, theme.TEXT if selected else theme.DIM)
            self.screen.blit(image, (rect.centerx - image.get_width() // 2,
                                     rect.centery - image.get_height() // 2))
            self.taps.append((rect, ("tab", i)))

    # ---- the tabs ---------------------------------------------------------------
    def draw(self, now):
        w, h = self.screen.get_size()
        self.taps = []
        self.screen.blit(theme.background((w, h)), (0, 0))
        self.draw_tabs(w, h)
        if self.mode == "pick":
            self.draw_pick(w, h)
        elif self.tab == 0:
            self.draw_stopwatch(w, h, now)
        elif self.tab == 1:
            self.draw_timer(w, h, now)
        elif self.tab == 2:
            self.draw_pomodoro(w, h, now)
        else:
            self.draw_world(w, h)

    def draw_stopwatch(self, w, h, now):
        sw = self.data["stopwatch"]
        elapsed = tk.sw_elapsed(sw, now)
        self.text(tk.format_duration(elapsed, hundredths=True), "huge", theme.TEXT, w // 2, int(h * 0.19))
        laps = sw["laps"]
        y = int(h * 0.50)
        for n in range(len(laps), max(0, len(laps) - 3), -1):      # newest three, newest first
            total = laps[n - 1]
            split = total - (laps[n - 2] if n > 1 else 0.0)
            line = "Lap %d      %s      %s" % (n, tk.format_duration(split, True), tk.format_duration(total, True))
            self.text(line, "mid", theme.TEXT if n == len(laps) else theme.DIM, w // 2, y)
            y += int(h * 0.065)
        running = sw["running"]
        enabled = running or elapsed > 0
        cy = int(h * 0.80)
        self.button(int(w * 0.38), cy, "Lap" if running else "Reset", theme.TRACK,
                    theme.TEXT if enabled else theme.DIM, "B")
        self.button(int(w * 0.62), cy, "Stop" if running else "Start",
                    theme.RED if running else theme.GREEN, WHITE, "A")
        self.hint(w, h, "A start / stop   |   B lap / reset   |   LEFT / RIGHT change tab")

    def draw_timer(self, w, h, now):
        cd = self.data["timer"]
        state = tk.cd_state(cd, now)
        remaining = tk.cd_remaining(cd, now)
        if state == "ringing":
            blink = int(now * 2) % 2 == 0
            self.text("00:00", "huge", theme.ORANGE if blink else theme.TEXT, w // 2, int(h * 0.19))
            self.text(tk.alarm_text(self.data, "timer")[1], "big", theme.TEXT, w // 2, int(h * 0.48))
        else:
            self.text(tk.format_countdown(remaining), "huge", theme.TEXT, w // 2, int(h * 0.19))
        if state == "idle":
            r, cy = int(h * 0.06), int(h * 0.33)
            for sign, cx, label in ((-1, int(w * 0.16), "-"), (1, int(w * 0.84), "+")):
                pygame.draw.circle(self.screen, theme.TRACK, (cx, cy), r)
                image = self.fonts["big"].render(label, True, theme.TEXT)
                self.screen.blit(image, (cx - image.get_width() // 2, cy - image.get_height() // 2))
                self.taps.append((pygame.Rect(cx - r, cy - r, 2 * r, 2 * r), ("step", sign)))
            chip_w, chip_h, gap = int(w * 0.105), int(h * 0.07), int(w * 0.015)
            x = (w - (len(PRESETS) * chip_w + (len(PRESETS) - 1) * gap)) // 2
            for minutes in PRESETS:
                rect = pygame.Rect(x, int(h * 0.55), chip_w, chip_h)
                selected = cd["length"] == minutes * 60
                theme.card(self.screen, rect, theme.ACCENT if selected else theme.CARD,
                           radius=chip_h // 2, shadow_on=False)
                image = self.fonts["small"].render("%d min" % minutes, True, WHITE if selected else theme.TEXT)
                self.screen.blit(image, (rect.centerx - image.get_width() // 2,
                                         rect.centery - image.get_height() // 2))
                self.taps.append((rect, ("preset", minutes)))
                x += chip_w + gap
        elif state in ("running", "paused"):
            bar = pygame.Rect(int(w * 0.22), int(h * 0.55), int(w * 0.56), int(h * 0.02))
            pygame.draw.rect(self.screen, theme.TRACK, bar, border_radius=bar.height // 2)
            fill = bar.copy()
            fill.width = max(bar.height, int(bar.width * remaining / cd["length"]))
            pygame.draw.rect(self.screen, theme.ACCENT, fill, border_radius=bar.height // 2)
            if state == "paused":
                self.text("Paused", "mid", theme.DIM, w // 2, int(h * 0.42))
        labels = {"idle": ("Start", theme.GREEN), "running": ("Pause", theme.ORANGE),
                  "paused": ("Resume", theme.GREEN), "ringing": ("Dismiss", theme.ACCENT)}
        label, fill_color = labels[state]
        cy = int(h * 0.80)
        self.button(int(w * 0.38), cy, "Reset", theme.TRACK,
                    theme.TEXT if state in ("running", "paused") else theme.DIM, "B")
        self.button(int(w * 0.62), cy, label, fill_color, WHITE, "A")
        self.hint(w, h, "UP / DOWN set minutes   |   A start / pause   |   B reset")

    def draw_pomodoro(self, w, h, now):
        pomo = self.data["pomodoro"]
        cd = pomo["cd"]
        state = tk.cd_state(cd, now)
        phase = pomo["phase"]
        color = theme.RED if phase == "focus" else theme.GREEN
        remaining = tk.cd_remaining(cd, now)
        center, radius, width = (w // 2, int(h * 0.42)), int(h * 0.27), int(h * 0.035)
        draw_ring(self.screen, center, radius, width, remaining / cd["length"], color, theme.TRACK)
        if state == "ringing":
            blink = int(now * 2) % 2 == 0
            self.text(tk.alarm_text(self.data, "pomodoro")[0], "mid", theme.DIM, w // 2, center[1] - int(h * 0.13))
            self.text("00:00", "time", color if blink else theme.TEXT, w // 2, center[1] - int(h * 0.07))
        else:
            self.text(tk.POMO_LABELS[phase] + (" (paused)" if state == "paused" else ""), "mid",
                      theme.DIM, w // 2, center[1] - int(h * 0.13))
            self.text(tk.format_countdown(remaining), "time", theme.TEXT, w // 2, center[1] - int(h * 0.07))
        done = 4 if phase == "long" else pomo["done"] % 4
        dot_r, spacing = int(h * 0.013), int(h * 0.04)
        x0 = w // 2 - spacing * 3 // 2
        for i in range(4):
            position = (x0 + i * spacing, center[1] + int(h * 0.12))
            if i < done:
                pygame.draw.circle(self.screen, color, position, dot_r)
            else:
                pygame.draw.circle(self.screen, color if (i == done and phase == "focus") else theme.TRACK,
                                   position, dot_r, max(2, dot_r // 3))
        cy = int(h * 0.82)
        pomo_fresh = pomo["done"] == 0 and phase == "focus" and state == "idle"
        self.button(int(w * 0.30), cy, "Reset", theme.TRACK, theme.DIM if pomo_fresh else theme.TEXT, "UP")
        self.button(int(w * 0.50), cy, "Skip", theme.TRACK, theme.TEXT, "B")
        labels = {"idle": ("Start", theme.GREEN), "running": ("Pause", theme.ORANGE),
                  "paused": ("Resume", theme.GREEN), "ringing": ("Next", theme.ACCENT)}
        label, fill_color = labels[state]
        self.button(int(w * 0.70), cy, label, fill_color, WHITE, "A")
        self.hint(w, h, "A start / pause   |   B skip   |   UP reset the cycle")

    def draw_world(self, w, h):
        local = tk.now_local()
        h24 = tk.use_24h()
        entries = [("Local", None)] + [(tk.zone_label(z), z) for z in self.data["world"]]
        cols, gap = 3, int(w * 0.025)
        card_w = (int(w * 0.88) - gap * (cols - 1)) // cols
        card_h = int(h * 0.25)
        x0, y0 = (w - (card_w * cols + gap * (cols - 1))) // 2, int(h * 0.19)
        any_time = False
        for i, (label, zone) in enumerate(entries[:6]):
            rect = pygame.Rect(x0 + (i % cols) * (card_w + gap), y0 + (i // cols) * (card_h + gap),
                               card_w, card_h)
            theme.card(self.screen, rect, theme.CARD, radius=22)
            dt = local if zone is None else tk.zone_now(zone)
            self.screen.blit(self.fonts["small"].render(label, True, theme.DIM), (rect.x + 24, rect.y + int(h * 0.03)))
            if dt is None:
                time_text, sub = "--:--", "unavailable"
            else:
                any_time = True
                time_text = tk.format_time(dt, h24)
                sub = tk.zone_label(self.local_zone) if zone is None and self.local_zone else (
                    "Your time" if zone is None else tk.relative_label(dt, local))
            self.screen.blit(self.fonts["big"].render(time_text, True, theme.TEXT), (rect.x + 24, rect.y + int(h * 0.09)))
            self.screen.blit(self.fonts["small"].render(sub, True, theme.DIM), (rect.x + 24, rect.y + int(h * 0.175)))
        pill = pygame.Rect(0, 0, int(w * 0.26), int(h * 0.085))
        pill.center = (w // 2, int(h * 0.85))
        theme.card(self.screen, pill, theme.CARD, radius=pill.height // 2)
        image = self.fonts["btn"].render("Edit cities", True, theme.ACCENT)
        self.screen.blit(image, (pill.centerx - image.get_width() // 2, pill.centery - image.get_height() // 2))
        self.taps.append((pill, ("act", "A")))
        if not any_time and len(entries) > 1:
            self.message = "Time zones are not available on this system"
        self.hint(w, h, "A edit cities   |   LEFT / RIGHT change tab")

    def draw_pick(self, w, h):
        world = self.data["world"]
        self.text("Choose up to %d cities  (%d selected)" % (MAX_CITIES, len(world)), "mid",
                  theme.TEXT, w // 2, int(h * 0.15))
        visible, row_h = 5, int(h * 0.105)
        first = max(0, min(self.pick_sel - 2, len(tk.ZONES) - visible))
        margin = int(w * 0.12)
        for k in range(visible):
            index = first + k
            if index >= len(tk.ZONES):
                break
            name, zone = tk.ZONES[index]
            rect = pygame.Rect(margin, int(h * 0.23) + k * row_h, w - 2 * margin, row_h - 10)
            focused = index == self.pick_sel
            theme.card(self.screen, rect, theme.CARD, radius=16, shadow_on=focused)
            if focused:
                pygame.draw.rect(self.screen, theme.ACCENT, rect, width=3, border_radius=16)
            self.screen.blit(self.fonts["mid"].render(name, True, theme.TEXT),
                             (rect.x + 28, rect.centery - self.fonts["mid"].get_height() // 2))
            tag = self.fonts["small"].render(zone, True, theme.DIM)
            self.screen.blit(tag, (rect.right - 110 - tag.get_width(), rect.centery - tag.get_height() // 2))
            cx, cy = rect.right - 50, rect.centery
            if zone in world:
                pygame.draw.circle(self.screen, theme.ACCENT, (cx, cy), 19)
                pygame.draw.lines(self.screen, WHITE, False, [(cx - 8, cy), (cx - 2, cy + 7), (cx + 9, cy - 7)], 4)
            else:
                pygame.draw.circle(self.screen, theme.TRACK, (cx, cy), 19, 3)
            self.taps.append((rect, ("pick", index)))
        done = pygame.Rect(0, 0, int(w * 0.20), int(h * 0.075))
        done.center = (w // 2, int(h * 0.835))
        pygame.draw.rect(self.screen, theme.ACCENT, done, border_radius=done.height // 2)
        image = self.fonts["btn"].render("Done", True, WHITE)
        self.screen.blit(image, (done.centerx - image.get_width() // 2, done.centery - image.get_height() // 2))
        self.taps.append((done, ("act", "B")))
        self.hint(w, h, "UP / DOWN move   |   A add or remove   |   B done")


def main():
    screen = hardware.open_screen("Clock")
    controls = hardware.Controls()
    pygame.key.set_repeat(400, 120)             # laptop: hold UP / DOWN to repeat
    app = ClockApp(screen)
    clock = pygame.time.Clock()
    held_keys = set()
    while not app.quit:
        now = time.time()
        for name in controls.get_events():
            app.act("A" if name == "SELECT" else name)
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                app.quit = True
            elif event.type == pygame.KEYUP:
                held_keys.discard(event.key)
            elif event.type == pygame.KEYDOWN:
                if event.key == pygame.K_ESCAPE:
                    app.quit = True
                elif event.key in KEYS:
                    repeated = event.key in held_keys
                    held_keys.add(event.key)
                    if not repeated or event.key in (pygame.K_UP, pygame.K_DOWN):
                        app.act(KEYS[event.key])
            elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                app.tap(event.pos)
        app.update(controls, now)
        app.draw(now)
        pygame.display.flip()
        stopwatch_running = app.tab == 0 and app.data["stopwatch"]["running"]
        clock.tick(30 if stopwatch_running else 10)
    controls.close()
    pygame.quit()


if __name__ == "__main__":
    main()
