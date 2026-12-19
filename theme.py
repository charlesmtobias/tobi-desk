"""theme.py - the shared look of the device: a light, Apple-style theme.

The launcher, Settings, Status, and Hello all use this so they match. A new
app should use it too (import theme) unless it wants its own style, as games
usually do.

    import theme
    screen.blit(theme.background(screen.get_size()), (0, 0))
    theme.card(screen, rect)                       # white rounded card
    font = theme.font(36, bold=True)               # a clean system font
    icon = theme.make_icon(144, theme.GREEN, "status", "S")

Colors follow Apple's system palette. Text on a card or background uses TEXT
and DIM; text on an ACCENT or colored fill uses TEXT_ON_ACCENT.

There is a light and a dark mode (Settings > Display). The neutral colors (BG_*,
CARD, TRACK, TEXT, DIM, ...) change with the mode, so ALWAYS write theme.TEXT,
theme.CARD and so on where you draw, and never copy them into your own
constants. An app picks up the current mode when it starts. The launcher and
Settings switch live by calling theme.reload(). The bright accent colors (GREEN,
ORANGE, ACCENT, ...) are the same in both modes. For testing, DESK_THEME=dark or
DESK_THEME=light forces a mode.

Icons are drawn in code by default. Built-in glyphs: status, settings, hello,
asteroids, clock, notes, photos, game. Anything else gets the app's first letter on a
colored tile. An app can instead supply its own picture as icon.png in its
folder (see make_image_icon).
"""

import json
import math
import os

import pygame

# --------------------------------------------------------------------------
# Colors
# --------------------------------------------------------------------------
# The colors that change with the mode. reload() copies the chosen set into this
# module, so theme.TEXT, theme.CARD, ... always hold the current mode's colors.
LIGHT = {
    "BG_TOP": (250, 250, 252), "BG_BOTTOM": (233, 235, 241),
    "CARD": (255, 255, 255), "CARD_BORDER": (226, 228, 234),
    "TRACK": (229, 229, 234),              # empty slider tracks, unselected buttons
    "TEXT": (28, 28, 30), "DIM": (110, 110, 118),
    "TEXT_GREEN": (36, 138, 61), "TEXT_ORANGE": (201, 110, 0), "TEXT_RED": (215, 0, 21),
    "GRAPHITE": (44, 44, 46),
    "IDLE_BG": (242, 242, 247),            # the Status screen when nothing is happening
    "DOT_INACTIVE": (190, 190, 196),       # page dots
}
DARK = {
    "BG_TOP": (30, 30, 33), "BG_BOTTOM": (12, 12, 14),
    "CARD": (44, 44, 48), "CARD_BORDER": (68, 68, 74),
    "TRACK": (62, 62, 66),
    "TEXT": (245, 245, 247), "DIM": (160, 160, 168),
    "TEXT_GREEN": (52, 199, 89), "TEXT_ORANGE": (255, 159, 10), "TEXT_RED": (255, 87, 76),
    "GRAPHITE": (74, 74, 80),
    "IDLE_BG": (18, 18, 20),
    "DOT_INACTIVE": (88, 88, 94),
}
globals().update(LIGHT)                    # defaults; the saved mode is applied at the bottom

TEXT_ON_ACCENT = (255, 255, 255)

# Bright colors, the same in both modes.
ACCENT = (0, 122, 255)
BLUE = ACCENT
GREEN = (52, 199, 89)
ORANGE = (255, 149, 0)
RED = (255, 59, 48)
PURPLE = (175, 82, 222)
TEAL = (48, 176, 199)
INDIGO = (88, 86, 214)
PINK = (255, 45, 85)
YELLOW = (255, 204, 0)
GRAY = (142, 142, 147)
PALETTE = [BLUE, GREEN, ORANGE, PURPLE, TEAL, PINK, INDIGO, RED]   # default tile colors

BLUR = 16                           # shadow softness in pixels


def _mix(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


# --------------------------------------------------------------------------
# Fonts and background
# --------------------------------------------------------------------------
_font_cache = {}
FONT_NAMES = "helveticaneue,helvetica,arial,liberationsans,dejavusans,freesans"


def font(size, bold=False):
    """A clean sans-serif at the given pixel size (cached)."""
    key = (int(size), bool(bold))
    if key not in _font_cache:
        _font_cache[key] = pygame.font.SysFont(FONT_NAMES, int(size), bold=bold)
    return _font_cache[key]


_background_cache = {}


def background(size):
    """A soft light gradient the size of the screen (cached)."""
    size = tuple(size)
    if size not in _background_cache:
        w, h = size
        surface = pygame.Surface(size)
        for y in range(h):
            pygame.draw.line(surface, _mix(BG_TOP, BG_BOTTOM, y / max(1, h - 1)), (0, y), (w, y))
        _background_cache[size] = surface
    return _background_cache[size]


# --------------------------------------------------------------------------
# Cards and shadows
# --------------------------------------------------------------------------
_shadow_cache = {}


def shadow(width, height, radius=18, alpha=40):
    """A soft drop shadow for a rounded rectangle, BLUR pixels bigger on each side."""
    key = (width, height, radius, alpha)
    if key not in _shadow_cache:
        surface = pygame.Surface((width + 2 * BLUR, height + 2 * BLUR), pygame.SRCALPHA)
        for i in range(BLUR, 0, -1):                 # faintest, outermost first
            a = int(alpha * (1 - i / BLUR) ** 2)
            rect = pygame.Rect(BLUR - i, BLUR - i, width + 2 * i, height + 2 * i)
            pygame.draw.rect(surface, (0, 0, 0, a), rect, border_radius=radius + i)
        pygame.draw.rect(surface, (0, 0, 0, alpha),
                         pygame.Rect(BLUR, BLUR, width, height), border_radius=radius)
        _shadow_cache[key] = surface
    return _shadow_cache[key]


def card(surface, rect, color=CARD, radius=18, shadow_on=True, border=True):
    """Draw a rounded card, with a soft shadow and a hairline border."""
    if shadow_on:
        surface.blit(shadow(rect.width, rect.height, radius), (rect.x - BLUR, rect.y - BLUR + 6))
    pygame.draw.rect(surface, color, rect, border_radius=radius)
    if border:
        pygame.draw.rect(surface, CARD_BORDER, rect, width=1, border_radius=radius)


# --------------------------------------------------------------------------
# App icons
# --------------------------------------------------------------------------
def _gradient_tile(S, base):
    """A square of S pixels with the soft top-to-bottom gradient icons sit on."""
    tile = pygame.Surface((S, S), pygame.SRCALPHA)
    top, bottom = _mix(base, (255, 255, 255), 0.22), _mix(base, (0, 0, 0), 0.10)
    for y in range(S):
        pygame.draw.line(tile, _mix(top, bottom, y / (S - 1)), (0, y), (S, y))
    return tile


def _round_and_shrink(tile, size):
    """Cut the corners of a double-size tile and shrink it, for smooth edges."""
    S = tile.get_width()
    mask = pygame.Surface((S, S), pygame.SRCALPHA)
    pygame.draw.rect(mask, (255, 255, 255, 255), mask.get_rect(), border_radius=int(S * 0.225))
    tile.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
    return pygame.transform.smoothscale(tile, (size, size))


def make_icon(size, base, glyph, letter="?"):
    """A rounded-square app icon with a gradient and a white glyph."""
    tile = _gradient_tile(size * 2, base)
    draw_glyph(tile, glyph, base, letter)
    return _round_and_shrink(tile, size)


MAX_ICON_FILE_BYTES = 10 * 1024 * 1024


def make_image_icon(size, path, base):
    """An app icon from a picture file (usually icon.png in the app's folder).

    The picture is scaled to fill the rounded square and cropped to fit, so a
    wide picture loses its sides. Transparent parts show the app's color.
    Returns None if the file is missing, too big, or not a readable picture,
    so the caller can fall back to a drawn icon.
    """
    try:
        if os.path.getsize(path) > MAX_ICON_FILE_BYTES:
            return None
        image = pygame.image.load(path).convert_alpha()
    except (pygame.error, OSError):
        return None
    iw, ih = image.get_size()
    if iw < 1 or ih < 1:
        return None
    S = size * 2
    scale = max(S / iw, S / ih)                      # cover the whole tile
    fitted = pygame.transform.smoothscale(image, (max(S, round(iw * scale)), max(S, round(ih * scale))))
    tile = _gradient_tile(S, base)
    tile.blit(fitted, ((S - fitted.get_width()) // 2, (S - fitted.get_height()) // 2))
    return _round_and_shrink(tile, size)


def make_ring(size, color=ACCENT, width=5, pad=10):
    """A selection ring that goes around an icon of the given size."""
    total = size + 2 * pad
    big = pygame.Surface((total * 2, total * 2), pygame.SRCALPHA)
    pygame.draw.rect(big, color, big.get_rect(), width=width * 2,
                     border_radius=int(size * 2 * 0.225 + pad * 2))
    return pygame.transform.smoothscale(big, (total, total))


def draw_glyph(surface, name, bg, letter="?"):
    """Draw a white symbol centered on a square surface. bg is the tile color,
    used for the 'holes' in some symbols."""
    S = surface.get_width()
    u = S / 100.0
    cx = cy = S // 2
    white = (255, 255, 255)
    hole = _mix(bg, white, 0.06)

    def P(x, y):
        return (int(x * u), int(y * u))

    if name == "status":
        pygame.draw.circle(surface, white, (cx, cy), int(31 * u), int(7 * u))
        pygame.draw.circle(surface, white, (cx, cy), int(12 * u))
    elif name == "settings":
        for i in range(8):
            a = math.radians(i * 45)
            pts = []
            for radius, spread in ((22, -11), (32, -7), (32, 7), (22, 11)):
                ang = a + math.radians(spread)
                pts.append((cx + radius * u * math.cos(ang), cy + radius * u * math.sin(ang)))
            pygame.draw.polygon(surface, white, pts)
        pygame.draw.circle(surface, white, (cx, cy), int(25 * u))
        pygame.draw.circle(surface, hole, (cx, cy), int(11 * u))
    elif name == "hello":
        pygame.draw.circle(surface, white, (cx, cy), int(32 * u), int(6 * u))
        for dx in (-11, 11):
            pygame.draw.circle(surface, white, (cx + int(dx * u), cy - int(8 * u)), int(4.5 * u))
        smile = pygame.Rect(cx - int(17 * u), cy - int(15 * u), int(34 * u), int(34 * u))
        pygame.draw.arc(surface, white, smile, math.radians(200), math.radians(340), int(5 * u))
    elif name == "asteroids":
        width = max(2, int(4 * u))
        ship = [P(36, 16), P(22, 52), P(36, 45), P(50, 52)]
        rock = [P(50, 72), P(56, 58), P(70, 54), P(82, 62), P(84, 76), P(70, 86), P(56, 82)]
        pygame.draw.lines(surface, white, True, ship, width)
        pygame.draw.lines(surface, white, True, rock, width)
    elif name == "clock":
        pygame.draw.circle(surface, white, (cx, cy), int(32 * u), int(6 * u))
        for tip in ((50, 27), (65, 54)):
            pygame.draw.line(surface, white, (cx, cy), P(*tip), int(6 * u))
            pygame.draw.circle(surface, white, P(*tip), int(3 * u))
        pygame.draw.circle(surface, white, (cx, cy), int(4 * u))
    elif name == "notes":
        page = pygame.Rect(int(24 * u), int(16 * u), int(52 * u), int(68 * u))
        pygame.draw.rect(surface, white, page, border_radius=int(8 * u))
        for y in (36, 50, 64):
            pygame.draw.line(surface, hole, P(34, y), P(66, y), int(5 * u))
    elif name == "photos":
        frame = pygame.Rect(int(16 * u), int(24 * u), int(68 * u), int(52 * u))
        pygame.draw.rect(surface, white, frame, width=int(6 * u), border_radius=int(9 * u))
        pygame.draw.circle(surface, white, P(36, 41), int(6 * u))
        pygame.draw.polygon(surface, white, [P(26, 66), P(43, 48), P(54, 59), P(64, 50), P(75, 66)])
    elif name == "game":
        body = pygame.Rect(int(12 * u), int(30 * u), int(76 * u), int(42 * u))
        pygame.draw.rect(surface, white, body, border_radius=int(21 * u))
        pygame.draw.rect(surface, hole, pygame.Rect(int(24 * u), int(45 * u), int(20 * u), int(8 * u)),
                         border_radius=int(3 * u))
        pygame.draw.rect(surface, hole, pygame.Rect(int(30 * u), int(39 * u), int(8 * u), int(20 * u)),
                         border_radius=int(3 * u))
        for x, y in ((62, 52), (74, 44)):
            pygame.draw.circle(surface, hole, P(x, y), int(5 * u))
    else:                                            # the app's first letter
        image = font(int(S * 0.58), bold=True).render(letter, True, white)
        surface.blit(image, (cx - image.get_width() // 2, cy - image.get_height() // 2))


# --------------------------------------------------------------------------
# Light and dark mode
# --------------------------------------------------------------------------
STATE_DIR = os.environ.get("DESK_STATE_DIR", os.path.join(os.path.dirname(os.path.abspath(__file__)), "state"))
_dark = False


def _wanted_dark():
    """The mode the owner chose (Settings > Display), or the DESK_THEME override."""
    forced = os.environ.get("DESK_THEME", "").strip().lower()
    if forced in ("dark", "light"):
        return forced == "dark"
    try:
        with open(os.path.join(STATE_DIR, "settings.json"), encoding="utf-8") as f:
            return bool(json.load(f).get("dark_mode", False))
    except (OSError, ValueError, AttributeError):
        return False


def is_dark():
    return _dark


def apply(dark):
    """Switch this module's neutral colors to the dark or light set."""
    global _dark
    _dark = bool(dark)
    globals().update(DARK if _dark else LIGHT)
    _background_cache.clear()


def reload():
    """Re-read the saved mode. Returns True if it changed."""
    wanted = _wanted_dark()
    if wanted == _dark:
        return False
    apply(wanted)
    return True


apply(_wanted_dark())
