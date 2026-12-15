"""Asteroids: a classic vector-style arcade game for the desk device.

Controls (on the device, and on a laptop with DESK_WINDOWED=1):
  LEFT / RIGHT  rotate the ship            arrow keys
  UP            thrust                     arrow key
  A             fire (hold for steady)     SPACE
  B             hyperspace (tap)           LEFT CTRL
  TALK          pause / unpause            T
  A or a tap    start / restart
  ESC           quit (holding A + B for 1.5 s also quits, built into Controls)

Everything is drawn with pygame.draw, and sounds are generated in code.
"""

NAME = "Asteroids"

import json
import math
import os
import random
import shutil
import tempfile
import wave
from array import array

import pygame

import hardware

TAU = math.tau
WHITE = (255, 255, 255)
BLACK = (0, 0, 0)
GREYS = tuple((v, v, v) for v in range(0, 256, 17))  # 16 shades, for fading

# --------------------------------------------------------------------------
# Rules and tuning. Distances and speeds are in pixels at 1280x720 and are
# multiplied by the screen scale at runtime.
# --------------------------------------------------------------------------
START_LIVES = 3
EXTRA_LIFE_EVERY = 10000          # an extra ship at 10,000, 20,000, ...
MAX_PLAYER_BULLETS = 4
MAX_UFO_BULLETS = 3
HYPERSPACE_DEATH_CHANCE = 0.10
RESPAWN_DELAY = 1.5
GAMEOVER_DELAY = 2.0
INVULN_TIME = 3.0
RESTART_LOCKOUT = 1.0
WAVE_DELAY = 2.0
MAX_DT = 0.05
TARGET_FPS = 60

ROT_SPEED = 4.6                   # radians per second
THRUST_ACCEL = 360.0
DRAG = 0.45                       # fraction of speed lost per second
MAX_SPEED = 520.0
BULLET_SPEED = 640.0
BULLET_LIFE = 1.0
FIRE_COOLDOWN = 0.17
UFO_BULLET_SPEED = 330.0

# Asteroid sizes: 0 small, 1 medium, 2 large
AST_RADIUS = (14.0, 28.0, 55.0)
AST_SCORE = (100, 50, 20)
AST_SPEED = (1.9, 1.4, 1.0)
AST_VARIANTS = 5
UFO_SCORE = 1000
UFO_RADIUS = 17.0
PART_FX = ((9, 90.0, 0.45), (14, 110.0, 0.60), (20, 130.0, 0.80))  # count, speed, life
BANG = ("bang_s", "bang_m", "bang_l")

STATE_TITLE, STATE_PLAY, STATE_OVER = 0, 1, 2

KEY_FOR = {
    "UP": pygame.K_UP, "LEFT": pygame.K_LEFT, "RIGHT": pygame.K_RIGHT,
    "A": pygame.K_SPACE, "B": pygame.K_LCTRL, "TALK": pygame.K_t,
}

# The state/ folder sits above apps/ (this file is apps/asteroids/app.py).
PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
STATE_DIR = os.path.join(PROJECT_DIR, "state")
SCORE_FILE = os.path.join(STATE_DIR, "asteroids.json")


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------
def wdist2(ax, ay, bx, by, w, h):
    """Squared distance between two points on a wrapping screen."""
    dx = abs(ax - bx)
    if dx > w * 0.5:
        dx = w - dx
    dy = abs(ay - by)
    if dy > h * 0.5:
        dy = h - dy
    return dx * dx + dy * dy


def blit_wrapped(screen, surf, x, y, half, w, h):
    """Blit a pre-rendered sprite centred on (x, y), plus wrapped copies."""
    screen.blit(surf, (x - half, y - half))
    ox = w if x < half else (-w if x > w - half else 0)
    oy = h if y < half else (-h if y > h - half else 0)
    if ox:
        screen.blit(surf, (x + ox - half, y - half))
    if oy:
        screen.blit(surf, (x - half, y + oy - half))
    if ox and oy:
        screen.blit(surf, (x + ox - half, y + oy - half))


def held(controls, keys, name):
    """A control is held if the hardware says so or the matching key is down."""
    return controls.is_down(name) or keys[KEY_FOR[name]]


# --------------------------------------------------------------------------
# High score (state/asteroids.json)
# --------------------------------------------------------------------------
def load_high_score():
    try:
        with open(SCORE_FILE, "r", encoding="utf-8") as f:
            value = json.load(f)["high_score"]
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            return value
        raise ValueError("high_score is not a non-negative integer")
    except FileNotFoundError:
        return 0
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print("asteroids: ignoring unreadable high score file (%s)" % exc)
        return 0


def save_high_score(value):
    """Write the high score atomically. Returns True on success."""
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        tmp = SCORE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"high_score": int(value)}, f)
        os.replace(tmp, SCORE_FILE)
        return True
    except OSError as exc:
        print("asteroids: could not save high score (%s)" % exc)
        return False


# --------------------------------------------------------------------------
# Sound: tones generated in code, written as WAVs to a temp folder, played
# with hardware.play_wav (aplay). Every playback is wrapped so a missing
# sound card never crashes the game.
# --------------------------------------------------------------------------
RATE = 22050


def _sweep(f0, f1, dur, vol, square=True):
    n = int(RATE * dur)
    out = array("h")
    phase = 0.0
    for i in range(n):
        t = i / n
        phase += (f0 + (f1 - f0) * t) / RATE
        if square:
            s = 1.0 if (phase % 1.0) < 0.5 else -1.0
        else:
            s = math.sin(TAU * phase)
        env = min(1.0, i / 80.0) * (1.0 - t)
        out.append(int(32767 * vol * env * s))
    return out


def _noise(dur, vol, smooth, gain, power=2.0):
    n = int(RATE * dur)
    out = array("h")
    y = 0.0
    for i in range(n):
        t = i / n
        y += smooth * (random.uniform(-1.0, 1.0) - y)
        v = max(-1.0, min(1.0, y * gain))
        env = min(1.0, i / 80.0) * (1.0 - t) ** power
        out.append(int(32767 * vol * env * v))
    return out


def _sound_samples():
    return {
        "fire": _sweep(1200, 260, 0.13, 0.35),
        "ufo_shot": _sweep(500, 1300, 0.16, 0.30),
        "thrust": _noise(0.18, 0.40, 0.12, 3.0, 0.5),
        "bang_s": _noise(0.20, 0.70, 0.30, 2.0),
        "bang_m": _noise(0.35, 0.80, 0.14, 3.5),
        "bang_l": _noise(0.55, 0.90, 0.07, 5.0),
        "ship_boom": _noise(0.80, 0.95, 0.05, 6.0, 1.5),
        "hyper": _sweep(250, 1800, 0.25, 0.35, square=False),
        "extra": (_sweep(660, 660, 0.10, 0.35) + _sweep(880, 880, 0.10, 0.35)
                  + _sweep(1320, 1320, 0.22, 0.35)),
    }


def _write_wav(path, samples):
    with wave.open(path, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(RATE)
        f.writeframes(samples.tobytes())


class Sound:
    def __init__(self):
        self.enabled = True
        self.dir = None
        self.paths = {}
        self.procs = []
        self.failures = 0
        try:
            self.dir = tempfile.mkdtemp(prefix="asteroids_")
            for name, samples in _sound_samples().items():
                path = os.path.join(self.dir, name + ".wav")
                _write_wav(path, samples)
                self.paths[name] = path
        except OSError as exc:
            print("asteroids: sound disabled, could not write WAV files (%s)" % exc)
            self.enabled = False

    def reap(self):
        """Collect finished aplay processes; give up if playback keeps failing."""
        procs = self.procs
        i = len(procs) - 1
        while i >= 0:
            rc = procs[i].poll()
            if rc is not None:
                del procs[i]
                if rc == 0:
                    self.failures = 0
                else:
                    self.failures += 1
                    if self.failures >= 3 and self.enabled:
                        self.enabled = False
                        print("asteroids: audio playback keeps failing, sound disabled")
            i -= 1

    def play(self, name, limit=3):
        """Start a sound unless `limit` sounds are already playing."""
        if not self.enabled or len(self.procs) >= limit:
            return
        try:
            self.procs.append(hardware.play_wav(self.paths[name]))
        except Exception as exc:  # deliberate: sound must never crash the game
            self.enabled = False
            print("asteroids: sound disabled (%s)" % exc)

    def close(self):
        for p in self.procs:
            try:
                p.terminate()
            except OSError:
                pass
        del self.procs[:]
        if self.dir:
            shutil.rmtree(self.dir, ignore_errors=True)


# --------------------------------------------------------------------------
# Game objects
# --------------------------------------------------------------------------
class Asteroid:
    __slots__ = ("x", "y", "vx", "vy", "size", "surf", "half", "r")

    def __init__(self, x, y, vx, vy, size, surf, half, r):
        self.x, self.y, self.vx, self.vy = x, y, vx, vy
        self.size, self.surf, self.half, self.r = size, surf, half, r


class Bullet:
    __slots__ = ("x", "y", "vx", "vy", "life", "alive")

    def __init__(self):
        self.x = self.y = self.vx = self.vy = self.life = 0.0
        self.alive = False


class UFO:
    __slots__ = ("x", "y", "base_y", "vx", "t", "freq", "amp", "shoot_t")


class Particles:
    """Fixed-size particle pool: nothing is allocated while the game runs."""

    def __init__(self, cap=260):
        self.cap = cap
        self.n = 0
        self.x = [0.0] * cap
        self.y = [0.0] * cap
        self.vx = [0.0] * cap
        self.vy = [0.0] * cap
        self.life = [0.0] * cap
        self.maxlife = [1.0] * cap

    def burst(self, x, y, count, speed, life):
        for _ in range(count):
            if self.n >= self.cap:
                return
            i = self.n
            self.n += 1
            a = random.random() * TAU
            s = speed * random.uniform(0.3, 1.0)
            self.x[i], self.y[i] = x, y
            self.vx[i], self.vy[i] = math.cos(a) * s, math.sin(a) * s
            self.life[i] = self.maxlife[i] = life * random.uniform(0.6, 1.0)

    def update(self, dt, w, h):
        i = 0
        while i < self.n:
            self.life[i] -= dt
            if self.life[i] <= 0.0:
                last = self.n - 1
                self.x[i], self.y[i] = self.x[last], self.y[last]
                self.vx[i], self.vy[i] = self.vx[last], self.vy[last]
                self.life[i], self.maxlife[i] = self.life[last], self.maxlife[last]
                self.n = last
                continue
            self.x[i] = (self.x[i] + self.vx[i] * dt) % w
            self.y[i] = (self.y[i] + self.vy[i] * dt) % h
            i += 1

    def draw(self, screen, lw):
        x, y, vx, vy = self.x, self.y, self.vx, self.vy
        life, maxlife = self.life, self.maxlife
        for i in range(self.n):
            shade = int(15 * life[i] / maxlife[i])
            if shade > 15:
                shade = 15
            px, py = x[i], y[i]
            pygame.draw.line(screen, GREYS[shade], (px, py),
                             (px - vx[i] * 0.04, py - vy[i] * 0.04), lw)


class Label:
    """Text that is only re-rendered when its string changes."""

    def __init__(self, font):
        self.font = font
        self.text = None
        self.surf = None

    def set(self, text):
        if text != self.text:
            self.text = text
            self.surf = self.font.render(text, True, WHITE)
        return self.surf


# --------------------------------------------------------------------------
# The game
# --------------------------------------------------------------------------
class Game:
    def __init__(self, screen, sound, high_score):
        self.screen = screen
        self.sound = sound
        self.w, self.h = screen.get_size()
        sc = min(self.w / 1280.0, self.h / 720.0)
        self.sc = sc
        ref = 720.0 * sc  # reference height used to size fonts
        self.margin = int(22 * sc)
        self.lw = max(2, int(round(2 * sc)))
        self.bullet_px = max(2, int(round(3 * sc)))
        self.bullet_r = 3.0 * sc

        self.fonts = {
            "big": pygame.font.Font(None, int(ref * 0.17)),
            "banner": pygame.font.Font(None, int(ref * 0.10)),
            "hud": pygame.font.Font(None, int(ref * 0.075)),
            "mid": pygame.font.Font(None, int(ref * 0.065)),
            "small": pygame.font.Font(None, int(ref * 0.05)),
        }
        self._tcache = {}
        self.score_label = Label(self.fonts["hud"])
        self.hi_label = Label(self.fonts["small"])
        self.wave_label = Label(self.fonts["small"])

        # Ship geometry (nose up), local coordinates.
        s = 13.0 * sc
        self.ship_s = s
        self.ship_r = 11.0 * sc
        self.hull_local = ((0.0, -1.5 * s), (-0.95 * s, 1.0 * s),
                           (0.0, 0.5 * s), (0.95 * s, 1.0 * s))
        self.rel_hull = [[0.0, 0.0] for _ in range(4)]
        self.pts_hull = [[0.0, 0.0] for _ in range(4)]
        self.rel_flame = [[0.0, 0.0] for _ in range(3)]
        self.pts_flame = [[0.0, 0.0] for _ in range(3)]

        self.ast_r = [r * sc for r in AST_RADIUS]
        self.ast_surfs = [[self._make_asteroid(self.ast_r[size])
                           for _ in range(AST_VARIANTS)] for size in range(3)]
        self.ufo_r = UFO_RADIUS * sc
        self.ufo_surf, self.ufo_half = self._make_ufo()
        self.life_icon, self.life_half, self.life_step = self._make_life_icon()

        self.thrust_acc = THRUST_ACCEL * sc
        self.max_speed = MAX_SPEED * sc
        self.bullet_speed = BULLET_SPEED * sc
        self.ufo_bullet_speed = UFO_BULLET_SPEED * sc

        self.asteroids = []
        self.pbul = [Bullet() for _ in range(MAX_PLAYER_BULLETS)]
        self.ubul = [Bullet() for _ in range(MAX_UFO_BULLETS)]
        self.all_bullets = self.pbul + self.ubul
        self.particles = Particles()
        self.ufo = None

        self.high = high_score
        self.saved_high = high_score
        self.start_high = high_score
        self.new_high = False
        self.state = STATE_TITLE
        self.paused = False
        self.score = 0
        self.lives = 0
        self.wave = 0
        self.next_extra = EXTRA_LIFE_EVERY
        self.speed_mult = 1.0
        self.ufo_err = 0.5
        self.ufo_gap = 1.4
        self.ufo_timer = 0.0
        self.waiting = False
        self.wave_wait = 0.0
        self.banner_text = ""
        self.banner_timer = 0.0
        self.idle_time = 0.0

        self.ship_alive = False
        self.sx = self.sy = self.svx = self.svy = 0.0
        self.angle = 0.0
        self.invuln = 0.0
        self.fire_cd = 0.0
        self.respawn_timer = 0.0
        self.thrusting = False
        self.thrust_snd = 0.0

        self.spawn_attract()

    # ---- sprite building (done once at startup) --------------------------
    def _make_asteroid(self, radius):
        n = random.randint(10, 13)
        half = int(radius * 1.2) + 4
        surf = pygame.Surface((half * 2, half * 2))
        surf.set_colorkey(BLACK)
        pts = []
        for i in range(n):
            ang = TAU * i / n
            rr = radius * random.uniform(0.72, 1.12)
            pts.append((half + math.sin(ang) * rr, half - math.cos(ang) * rr))
        pygame.draw.lines(surf, WHITE, True, pts, self.lw)
        return surf, half

    def _make_ufo(self):
        u = self.ufo_r
        half = int(u * 1.2) + 4
        surf = pygame.Surface((half * 2, half * 2))
        surf.set_colorkey(BLACK)

        def conv(points):
            return [(half + px * u, half + py * u) for px, py in points]

        pygame.draw.lines(surf, WHITE, True, conv(
            ((-1.0, 0.0), (-0.55, 0.45), (0.55, 0.45), (1.0, 0.0),
             (0.55, -0.35), (-0.55, -0.35))), self.lw)
        pygame.draw.lines(surf, WHITE, False, conv(
            ((-0.35, -0.35), (-0.2, -0.8), (0.2, -0.8), (0.35, -0.35))), self.lw)
        pygame.draw.line(surf, WHITE, conv(((-1.0, 0.0),))[0], conv(((1.0, 0.0),))[0], self.lw)
        return surf, half

    def _make_life_icon(self):
        s = self.ship_s * 0.75
        half = int(s * 1.6) + 3
        surf = pygame.Surface((half * 2, half * 2))
        surf.set_colorkey(BLACK)
        pts = [(half, half - 1.5 * s), (half - 0.95 * s, half + 1.0 * s),
               (half, half + 0.5 * s), (half + 0.95 * s, half + 1.0 * s)]
        pygame.draw.lines(surf, WHITE, True, pts, max(1, self.lw - 1))
        return surf, half, int(2.3 * s)

    # ---- text -------------------------------------------------------------
    def text(self, font_key, s):
        key = (font_key, s)
        surf = self._tcache.get(key)
        if surf is None:
            surf = self.fonts[font_key].render(s, True, WHITE)
            self._tcache[key] = surf
        return surf

    def draw_center(self, font_key, s, cy):
        surf = self.text(font_key, s)
        self.screen.blit(surf, ((self.w - surf.get_width()) // 2,
                                int(cy - surf.get_height() / 2)))

    # ---- game flow --------------------------------------------------------
    def spawn_attract(self):
        """Drifting asteroids for the title screen."""
        sc = self.sc
        for _ in range(6):
            ang = random.uniform(0, TAU)
            spd = random.uniform(40, 90) * sc
            self.add_asteroid(2, random.uniform(0, self.w), random.uniform(0, self.h),
                              math.cos(ang) * spd, math.sin(ang) * spd)

    def new_game(self):
        self.state = STATE_PLAY
        self.paused = False
        self.score = 0
        self.lives = START_LIVES
        self.wave = 0
        self.next_extra = EXTRA_LIFE_EVERY
        self.start_high = self.high
        self.new_high = False
        del self.asteroids[:]
        for b in self.all_bullets:
            b.alive = False
        self.ufo = None
        self.particles.n = 0
        self.banner_timer = 0.0
        self.waiting = False
        self.spawn_ship()
        self.start_wave()

    def end_game(self):
        self.state = STATE_OVER
        self.idle_time = 0.0
        self.paused = False
        self.ufo = None
        for b in self.all_bullets:
            b.alive = False
        self.new_high = self.score > 0 and self.score > self.start_high
        self.save_high_if_needed()

    def save_high_if_needed(self):
        if self.high > self.saved_high and save_high_score(self.high):
            self.saved_high = self.high

    def spawn_ship(self):
        self.sx, self.sy = self.w / 2.0, self.h / 2.0
        self.svx = self.svy = 0.0
        self.angle = 0.0
        self.ship_alive = True
        self.invuln = INVULN_TIME
        self.fire_cd = 0.0
        self.thrust_snd = 0.0

    def show_banner(self, text, seconds):
        self.banner_text = text
        self.banner_timer = seconds

    def start_wave(self):
        self.wave += 1
        wave_no = self.wave
        self.waiting = False
        self.speed_mult = min(1.0 + 0.10 * (wave_no - 1), 2.0)
        self.ufo_err = max(0.12, 0.5 - 0.06 * (wave_no - 1))
        self.ufo_gap = max(0.7, 1.4 - 0.07 * (wave_no - 1))
        for _ in range(min(2 + 2 * wave_no, 11)):
            self.spawn_edge_asteroid()
        self.ufo_timer = self.next_ufo_delay()
        self.show_banner("WAVE %d" % wave_no, 1.8)

    def next_ufo_delay(self):
        return max(6.0, random.uniform(14.0, 22.0) - 1.2 * self.wave)

    def add_asteroid(self, size, x, y, vx, vy):
        surf, half = random.choice(self.ast_surfs[size])
        self.asteroids.append(Asteroid(x, y, vx, vy, size, surf, half, self.ast_r[size] * 0.9))

    def spawn_edge_asteroid(self):
        w, h, sc = self.w, self.h, self.sc
        far = (self.ast_r[2] + 160 * sc) ** 2
        for _ in range(12):
            if random.random() < 0.5:
                x, y = (0.0 if random.random() < 0.5 else float(w)), random.uniform(0, h)
            else:
                x, y = random.uniform(0, w), (0.0 if random.random() < 0.5 else float(h))
            if not self.ship_alive or wdist2(x, y, self.sx, self.sy, w, h) > far:
                break
        ang = random.uniform(0, TAU)
        spd = random.uniform(40, 90) * sc * self.speed_mult
        self.add_asteroid(2, x, y, math.cos(ang) * spd, math.sin(ang) * spd)

    def add_score(self, pts):
        self.score += pts
        if self.score > self.high:
            self.high = self.score
        while self.score >= self.next_extra:
            self.next_extra += EXTRA_LIFE_EVERY
            self.lives += 1
            self.sound.play("extra", 6)
            self.show_banner("EXTRA SHIP", 1.5)

    # ---- per-frame update -------------------------------------------------
    def update(self, dt, left, right, thrust, fire_held, a_tap, b_tap, talk_tap, touch):
        self.sound.reap()
        if self.state == STATE_PLAY:
            if talk_tap:
                self.paused = not self.paused
            if not self.paused:
                self.update_play(dt, left, right, thrust, fire_held, a_tap, b_tap)
            return
        # Title and game-over screens: asteroids keep drifting.
        self.idle_time += dt
        self.update_asteroids(dt)
        self.particles.update(dt, self.w, self.h)
        if (a_tap or touch) and (self.state == STATE_TITLE or self.idle_time >= RESTART_LOCKOUT):
            self.new_game()

    def update_play(self, dt, left, right, thrust, fire_held, fire_tap, hyper):
        self.thrusting = False
        if self.ship_alive:
            self.update_ship(dt, left, right, thrust, fire_held, fire_tap, hyper)
        else:
            self.handle_respawn(dt)
            if self.state != STATE_PLAY:
                return
        self.update_asteroids(dt)
        self.update_bullets(dt)
        self.update_ufo(dt)
        self.particles.update(dt, self.w, self.h)
        self.collisions()
        if self.banner_timer > 0.0:
            self.banner_timer -= dt
        if self.waiting:
            self.wave_wait -= dt
            if self.wave_wait <= 0.0:
                self.start_wave()
        elif not self.asteroids:
            self.waiting = True
            self.wave_wait = WAVE_DELAY

    def update_ship(self, dt, left, right, thrust, fire_held, fire_tap, hyper):
        if left:
            self.angle -= ROT_SPEED * dt
        if right:
            self.angle += ROT_SPEED * dt
        sa, ca = math.sin(self.angle), math.cos(self.angle)
        if thrust:
            self.svx += sa * self.thrust_acc * dt
            self.svy -= ca * self.thrust_acc * dt
            self.thrusting = True
            self.thrust_snd -= dt
            if self.thrust_snd <= 0.0:
                self.thrust_snd = 0.22
                self.sound.play("thrust", 2)
        else:
            self.thrust_snd = 0.0
        damp = math.exp(-DRAG * dt)
        self.svx *= damp
        self.svy *= damp
        sp2 = self.svx * self.svx + self.svy * self.svy
        if sp2 > self.max_speed * self.max_speed:
            k = self.max_speed / math.sqrt(sp2)
            self.svx *= k
            self.svy *= k
        self.sx = (self.sx + self.svx * dt) % self.w
        self.sy = (self.sy + self.svy * dt) % self.h
        if self.invuln > 0.0:
            self.invuln -= dt
        self.fire_cd -= dt
        if (fire_held or fire_tap) and self.fire_cd <= 0.0:
            self.fire_player(sa, ca)
        if hyper:
            self.hyperspace()

    def fire_player(self, sa, ca):
        for b in self.pbul:
            if not b.alive:
                nose = 1.5 * self.ship_s
                b.x = self.sx + sa * nose
                b.y = self.sy - ca * nose
                b.vx = self.svx + sa * self.bullet_speed
                b.vy = self.svy - ca * self.bullet_speed
                b.life = BULLET_LIFE
                b.alive = True
                self.fire_cd = FIRE_COOLDOWN
                self.sound.play("fire", 3)
                return

    def hyperspace(self):
        self.sound.play("hyper", 4)
        m = 40.0 * self.sc
        self.sx = random.uniform(m, self.w - m)
        self.sy = random.uniform(m, self.h - m)
        self.svx = self.svy = 0.0
        if random.random() < HYPERSPACE_DEATH_CHANCE:
            self.kill_ship()

    def kill_ship(self):
        self.ship_alive = False
        self.particles.burst(self.sx, self.sy, 36, 240 * self.sc, 1.3)
        self.sound.play("ship_boom", 6)
        self.lives -= 1
        self.respawn_timer = RESPAWN_DELAY if self.lives > 0 else GAMEOVER_DELAY
        self.save_high_if_needed()

    def handle_respawn(self, dt):
        self.respawn_timer -= dt
        if self.respawn_timer > 0.0:
            return
        if self.lives <= 0:
            self.end_game()
            return
        w, h = self.w, self.h
        cx, cy = w / 2.0, h / 2.0
        clear = True
        for a in self.asteroids:
            rr = a.r + 100.0 * self.sc
            if wdist2(cx, cy, a.x, a.y, w, h) < rr * rr:
                clear = False
                break
        if clear or self.respawn_timer < -3.0:
            self.spawn_ship()

    def update_asteroids(self, dt):
        w, h = self.w, self.h
        for a in self.asteroids:
            a.x = (a.x + a.vx * dt) % w
            a.y = (a.y + a.vy * dt) % h

    def update_bullets(self, dt):
        w, h = self.w, self.h
        for b in self.all_bullets:
            if b.alive:
                b.x = (b.x + b.vx * dt) % w
                b.y = (b.y + b.vy * dt) % h
                b.life -= dt
                if b.life <= 0.0:
                    b.alive = False

    def update_ufo(self, dt):
        u = self.ufo
        if u is None:
            if self.asteroids:
                self.ufo_timer -= dt
                if self.ufo_timer <= 0.0:
                    self.spawn_ufo()
            return
        u.x += u.vx * dt
        u.t += dt
        u.y = u.base_y + u.amp * math.sin(u.t * u.freq)
        if u.x < -self.ufo_r * 2.0 or u.x > self.w + self.ufo_r * 2.0:
            self.ufo = None
            self.ufo_timer = self.next_ufo_delay()
            return
        u.shoot_t -= dt
        if u.shoot_t <= 0.0 and 0.0 < u.x < self.w:
            self.ufo_shoot(u)

    def spawn_ufo(self):
        u = UFO()
        going_right = random.random() < 0.5
        speed = random.uniform(110, 150) * self.sc * min(1.0 + 0.05 * self.wave, 1.6)
        u.x = -self.ufo_r * 1.5 if going_right else self.w + self.ufo_r * 1.5
        u.vx = speed if going_right else -speed
        u.base_y = random.uniform(0.2, 0.8) * self.h
        u.amp = random.uniform(0.05, 0.12) * self.h
        u.freq = random.uniform(1.2, 2.2)
        u.t = 0.0
        u.y = u.base_y
        u.shoot_t = random.uniform(0.8, 1.6)
        self.ufo = u

    def ufo_shoot(self, u):
        u.shoot_t = random.uniform(self.ufo_gap, self.ufo_gap + 1.0)
        for b in self.ubul:
            if not b.alive:
                if self.ship_alive:
                    ang = math.atan2(self.sy - u.y, self.sx - u.x) + random.gauss(0.0, self.ufo_err)
                else:
                    ang = random.uniform(0, TAU)
                b.x, b.y = u.x, u.y
                b.vx = math.cos(ang) * self.ufo_bullet_speed
                b.vy = math.sin(ang) * self.ufo_bullet_speed
                b.life = 1.8
                b.alive = True
                self.sound.play("ufo_shot", 3)
                return

    def destroy_ufo(self):
        u = self.ufo
        self.add_score(UFO_SCORE)
        self.particles.burst(u.x, u.y, 22, 160 * self.sc, 0.9)
        self.sound.play("bang_m", 5)
        self.ufo = None
        self.ufo_timer = self.next_ufo_delay()

    def break_asteroid(self, i):
        a = self.asteroids.pop(i)
        size = a.size
        self.add_score(AST_SCORE[size])
        count, speed, life = PART_FX[size]
        self.particles.burst(a.x, a.y, count, speed * self.sc, life)
        self.sound.play(BANG[size], 5)
        if size > 0:
            for _ in range(2):
                ang = random.uniform(0, TAU)
                spd = random.uniform(45, 100) * self.sc * self.speed_mult * AST_SPEED[size - 1]
                self.add_asteroid(size - 1, a.x, a.y,
                                  a.vx * 0.4 + math.cos(ang) * spd,
                                  a.vy * 0.4 + math.sin(ang) * spd)

    def collisions(self):
        w, h = self.w, self.h
        ast = self.asteroids
        br = self.bullet_r
        for b in self.pbul:
            if not b.alive:
                continue
            u = self.ufo
            if u is not None:
                rr = self.ufo_r + br
                if wdist2(b.x, b.y, u.x, u.y, w, h) < rr * rr:
                    b.alive = False
                    self.destroy_ufo()
                    continue
            for i in range(len(ast)):
                a = ast[i]
                rr = a.r + br
                if wdist2(b.x, b.y, a.x, a.y, w, h) < rr * rr:
                    b.alive = False
                    self.break_asteroid(i)
                    break

        if self.ship_alive and self.invuln <= 0.0:
            sr = self.ship_r
            for i in range(len(ast)):
                a = ast[i]
                rr = a.r + sr
                if wdist2(self.sx, self.sy, a.x, a.y, w, h) < rr * rr:
                    self.break_asteroid(i)
                    self.kill_ship()
                    break
        if self.ship_alive and self.invuln <= 0.0:
            rr = self.ship_r + br
            for b in self.ubul:
                if b.alive and wdist2(b.x, b.y, self.sx, self.sy, w, h) < rr * rr:
                    b.alive = False
                    self.kill_ship()
                    break
        u = self.ufo
        if u is not None and self.ship_alive and self.invuln <= 0.0:
            rr = self.ufo_r + self.ship_r
            if wdist2(u.x, u.y, self.sx, self.sy, w, h) < rr * rr:
                self.destroy_ufo()
                self.kill_ship()

    # ---- drawing ----------------------------------------------------------
    def draw(self):
        scr = self.screen
        scr.fill(BLACK)
        w, h = self.w, self.h
        for a in self.asteroids:
            blit_wrapped(scr, a.surf, a.x, a.y, a.half, w, h)
        for b in self.all_bullets:
            if b.alive:
                pygame.draw.circle(scr, WHITE, (int(b.x), int(b.y)), self.bullet_px)
        u = self.ufo
        if u is not None:
            scr.blit(self.ufo_surf, (int(u.x) - self.ufo_half, int(u.y) - self.ufo_half))
        if self.ship_alive and (self.invuln <= 0.0 or int(self.invuln * 8) % 2 == 0):
            self.draw_ship()
        self.particles.draw(scr, max(1, self.lw - 1))

        if self.state == STATE_TITLE:
            self.draw_title()
            return
        self.draw_hud()
        if self.state == STATE_OVER:
            self.draw_over()
        elif self.paused:
            self.draw_center("banner", "PAUSED", h * 0.40)
            self.draw_center("mid", "PRESS TALK TO RESUME", h * 0.53)
        elif self.banner_timer > 0.0:
            self.draw_center("banner", self.banner_text, h * 0.30)

    def draw_ship(self):
        ca, sa = math.cos(self.angle), math.sin(self.angle)
        for i, (lx, ly) in enumerate(self.hull_local):
            self.rel_hull[i][0] = lx * ca - ly * sa
            self.rel_hull[i][1] = lx * sa + ly * ca
        s = self.ship_s
        tip = 0.8 * s + s * (1.0 + 0.5 * ((pygame.time.get_ticks() // 60) & 1))
        flame = ((-0.45 * s, 0.75 * s), (0.0, tip), (0.45 * s, 0.75 * s))
        for i, (lx, ly) in enumerate(flame):
            self.rel_flame[i][0] = lx * ca - ly * sa
            self.rel_flame[i][1] = lx * sa + ly * ca
        x, y = self.sx, self.sy
        m = s * 2.0
        ox = self.w if x < m else (-self.w if x > self.w - m else 0)
        oy = self.h if y < m else (-self.h if y > self.h - m else 0)
        self._ship_at(x, y)
        if ox:
            self._ship_at(x + ox, y)
        if oy:
            self._ship_at(x, y + oy)
        if ox and oy:
            self._ship_at(x + ox, y + oy)

    def _ship_at(self, px, py):
        for i in range(4):
            self.pts_hull[i][0] = self.rel_hull[i][0] + px
            self.pts_hull[i][1] = self.rel_hull[i][1] + py
        pygame.draw.lines(self.screen, WHITE, True, self.pts_hull, self.lw)
        if self.thrusting:
            for i in range(3):
                self.pts_flame[i][0] = self.rel_flame[i][0] + px
                self.pts_flame[i][1] = self.rel_flame[i][1] + py
            pygame.draw.lines(self.screen, WHITE, False, self.pts_flame, self.lw)

    def draw_hud(self):
        scr, m = self.screen, self.margin
        s = self.score_label.set(str(self.score))
        scr.blit(s, (m, m))
        ly = m + s.get_height() + int(4 * self.sc)
        for i in range(self.lives):
            scr.blit(self.life_icon, (m + i * self.life_step, ly))
        hi = self.hi_label.set("HI %d" % self.high)
        scr.blit(hi, ((self.w - hi.get_width()) // 2, m))
        wv = self.wave_label.set("WAVE %d" % self.wave)
        scr.blit(wv, (self.w - m - wv.get_width(), m))

    def draw_title(self):
        h = self.h
        self.draw_center("big", "ASTEROIDS", h * 0.28)
        self.draw_center("mid", "HIGH SCORE %d" % self.high, h * 0.45)
        if (pygame.time.get_ticks() // 500) % 2 == 0:
            self.draw_center("mid", "PRESS A OR TAP TO START", h * 0.60)
        self.draw_center("small", "LEFT / RIGHT turn     UP thrust", h * 0.80)
        self.draw_center("small", "A fire     B hyperspace     TALK pause", h * 0.88)

    def draw_over(self):
        h = self.h
        self.draw_center("big", "GAME OVER", h * 0.36)
        if self.new_high:
            self.draw_center("mid", "NEW HIGH SCORE!", h * 0.52)
        if self.idle_time >= RESTART_LOCKOUT and (pygame.time.get_ticks() // 500) % 2 == 0:
            self.draw_center("mid", "PRESS A OR TAP TO PLAY AGAIN", h * 0.68)


# --------------------------------------------------------------------------
def main():
    screen = hardware.open_screen("Asteroids")
    controls = None
    sound = None
    game = None
    try:
        controls = hardware.Controls()
        sound = Sound()
        game = Game(screen, sound, load_high_score())
        clock = pygame.time.Clock()
        running = True
        while running:
            dt = min(clock.tick(TARGET_FPS) / 1000.0, MAX_DT)
            hardware.post_pygame_events(controls)  # device presses -> KEYDOWN
            a_tap = b_tap = talk_tap = touch = False
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    running = False
                elif event.type == pygame.KEYDOWN:
                    if event.key == pygame.K_ESCAPE:
                        running = False
                    elif event.key == pygame.K_SPACE:
                        a_tap = True
                    elif event.key == pygame.K_LCTRL:
                        b_tap = True
                    elif event.key == pygame.K_t:
                        talk_tap = True
                elif event.type == pygame.MOUSEBUTTONDOWN:
                    touch = True
            keys = pygame.key.get_pressed()
            game.update(dt,
                        held(controls, keys, "LEFT"), held(controls, keys, "RIGHT"),
                        held(controls, keys, "UP"), held(controls, keys, "A"),
                        a_tap, b_tap, talk_tap, touch)
            game.draw()
            pygame.display.flip()
    finally:
        if game is not None:
            game.save_high_if_needed()
        if sound is not None:
            sound.close()
        if controls is not None:
            controls.close()
        pygame.quit()


if __name__ == "__main__":
    main()
