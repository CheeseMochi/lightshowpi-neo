"""
The shared parts of every scene: colours, pixel-art sprites, the bold font, the night and day
looks with their sky, hills, road and snow, and the ``scene`` registry.

A scene is a function ``draw(width, height, **options) -> [frame, ...]`` where a frame is an
``(height, width, 3)`` uint8 array. Drawings are chunky on purpose: the grid is about 28x18
bulbs seen from the street, so text uses the bold 7-row font from ``py/led_bigfont.py`` and
sprites are pixel art with 2-pixel strokes where they matter. Black is off.
"""

import math
import os
import sys
from typing import Callable, Dict, List, Sequence, Tuple

import numpy as np

# ---------------------------------------------------------------------------
# The registry: storyboard ``draw`` name -> (function, cue defaults)
# ---------------------------------------------------------------------------

SCENES: Dict[str, Tuple[Callable, dict]] = {}


def scene(name: str = None, **defaults):
    """Register a drawing as a storyboard scene under ``name`` (default: the function's name).
    ``defaults`` are its cue settings (step, beats_per_frame, fps, accent, once), which a
    storyboard can override. Two different drawings can't share a name."""
    def register(fn: Callable) -> Callable:
        key = name or fn.__name__
        old = SCENES.get(key)
        if old and (old[0].__module__, old[0].__qualname__) != (fn.__module__, fn.__qualname__):
            raise ValueError(f"two scenes are named {key!r}: in {old[0].__module__} and {fn.__module__}")
        SCENES[key] = (fn, dict(defaults))
        return fn
    return register


# ---------------------------------------------------------------------------
# Colours and sprites: pixel art as strings, one character per pixel, '.' transparent
# ---------------------------------------------------------------------------

COLORS = {
    "black": (0, 0, 0), "white": (220, 220, 220), "snow": (150, 160, 190),
    "red": (210, 20, 30), "green": (0, 150, 50), "gold": (255, 170, 0),
    "yellow": (255, 220, 60), "blue": (30, 60, 220), "pink": (255, 70, 130),
    "brown": (120, 70, 30), "grey": (120, 105, 95), "darkgrey": (60, 45, 35),
    "skin": (230, 150, 110), "orange": (255, 90, 0), "purple": (150, 40, 200),
}


ITALIA = ("green", "white", "red")


def color(c) -> Tuple[int, int, int]:
    """A colour name or an (r, g, b) triple."""
    if isinstance(c, str):
        if c not in COLORS:
            raise ValueError(f"unknown colour {c!r} (known: {', '.join(sorted(COLORS))})")
        return COLORS[c]
    r, g, b = (int(v) for v in c)
    return (r, g, b)


def sprite(art: Sequence[str], palette: Dict[str, Tuple[int, int, int]]) -> np.ndarray:
    """Pixel art -> (h, w, 4) array: RGB plus a 0/1 mask."""
    h, w = len(art), max(len(r) for r in art)
    out = np.zeros((h, w, 4), dtype=np.int32)
    for y, row in enumerate(art):
        for x, ch in enumerate(row):
            if ch == ".":
                continue
            out[y, x, :3] = palette[ch]
            out[y, x, 3] = 1
    return out


def solid(art: Sequence[str], c) -> np.ndarray:
    """One-colour pixel art: every non-'.' character in colour ``c``."""
    return sprite(["".join("." if ch == "." else "X" for ch in row) for row in art],
                  {"X": color(c)})


def flip(spr: np.ndarray) -> np.ndarray:
    return spr[:, ::-1]


def blit(frame: np.ndarray, spr: np.ndarray, x: int, y: int) -> np.ndarray:
    """Draw ``spr`` with its top-left corner at (x, y), clipped to the frame."""
    h, w = frame.shape[:2]
    sh, sw = spr.shape[:2]
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(w, x + sw), min(h, y + sh)
    if x1 <= x0 or y1 <= y0:
        return frame
    part = spr[y0 - y:y1 - y, x0 - x:x1 - x]
    mask = part[..., 3:4] > 0
    frame[y0:y1, x0:x1] = np.where(mask, part[..., :3], frame[y0:y1, x0:x1])
    return frame


def shear(spr: np.ndarray, k: float) -> np.ndarray:
    """Tilt a hanging sprite: each row moves ``k`` pixels per row below the top."""
    h, w = spr.shape[:2]
    pad = int(math.ceil(abs(k) * h))
    out = np.zeros((h, w + 2 * pad, 4), dtype=spr.dtype)
    for y in range(h):
        dx = int(round(k * y))
        out[y, pad + dx:pad + dx + w] = spr[y]
    return out


def outline(spr: np.ndarray, c=(0, 0, 0)) -> np.ndarray:
    """``spr`` with a 1-pixel border of colour ``c`` (default off) round it, so it
    stands apart from whatever is behind. One pixel bigger on every side."""
    h, w = spr.shape[:2]
    mask = np.zeros((h + 2, w + 2), dtype=bool)
    mask[1:-1, 1:-1] = spr[..., 3] > 0
    grown = mask.copy()
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            grown |= np.roll(np.roll(mask, dy, axis=0), dx, axis=1)
    out = np.zeros((h + 2, w + 2, 4), dtype=spr.dtype)
    out[grown, :3] = color(c)
    out[grown, 3] = 1
    inner = mask[1:-1, 1:-1]
    out[1:-1, 1:-1][inner] = spr[inner]
    return out


def blit_outlined(frame: np.ndarray, spr: np.ndarray, x: int, y: int) -> np.ndarray:
    """:func:`blit` with a dark border round the sprite."""
    return blit(frame, outline(spr), x - 1, y - 1)


def blank(width: int, height: int) -> np.ndarray:
    return np.zeros((height, width, 3), dtype=np.int32)


def finish(frames: List[np.ndarray]) -> List[np.ndarray]:
    return [np.clip(f, 0, 255).astype(np.uint8) for f in frames]


# ---------------------------------------------------------------------------
# Text, in the bold font the idle screens use
# ---------------------------------------------------------------------------

def _bigfont():
    here = os.path.dirname(os.path.abspath(__file__))          # research/lspcompose/scenes
    py = os.path.join(here, os.pardir, os.pardir, os.pardir, "py")
    py = os.path.normpath(py)
    if py not in sys.path:
        sys.path.insert(0, py)
    import led_bigfont
    return led_bigfont


def text_width(text: str) -> int:
    return _bigfont().width(text.upper())


def text_sprite(text: str, colors=ITALIA) -> np.ndarray:
    """``text`` in the bold 7-row font, each letter the next of ``colors`` (spaces skip)."""
    font = _bigfont()
    text = text.upper()
    missing = sorted({c for c in text if c not in font.GLYPHS})
    if missing:
        raise ValueError(f"the bold font has no {''.join(missing)!r}")
    cols = [color(c) for c in colors] or [COLORS["white"]]
    out = np.zeros((font.HEIGHT, max(1, font.width(text)), 4), dtype=np.int32)
    x, k = 0, 0
    for i, ch in enumerate(text):
        glyph = font.GLYPHS[ch]
        rgb = cols[k % len(cols)]
        for y, row in enumerate(glyph):
            for gx, bit in enumerate(row):
                if bit == "#":
                    out[y, x + gx, :3] = rgb
                    out[y, x + gx, 3] = 1
        x += len(glyph[0]) + font.SEP
        if ch != " ":
            k += 1
    return out


# ---------------------------------------------------------------------------
# Backgrounds (periodic, so looping animations don't jump)
# ---------------------------------------------------------------------------

GROUND = 2   # the road: a row of snow and one row of grass; sprites stand on it


# Two looks for the scenes with the donkey (and the snowy backgrounds):
#   night - a bright donkey on black, white flakes
#   day   - a dark donkey on white snow, black flakes
STYLES = {
    "night": {"sky": (0, 0, 0), "flakes": ((220, 220, 220), (150, 160, 190)),
              "hill": (0, 45, 12), "ridge": (90, 100, 125), "road": (150, 160, 190),
              "grass": (0, 90, 25), "outline": (0, 0, 0),
              "donkey": {"B": (215, 170, 120), "D": (120, 80, 50), "M": (120, 80, 50),
                         "W": (255, 255, 255), "P": (255, 110, 160), "e": (0, 0, 0)}},
    "day": {"sky": (190, 195, 210), "flakes": ((0, 0, 0), (0, 0, 0)),
            "hill": (0, 110, 35), "ridge": (0, 70, 20), "road": (190, 195, 210),
            "grass": (0, 90, 25), "outline": (0, 0, 0),
            "donkey": {"B": (95, 55, 25), "D": (35, 20, 8), "M": (35, 20, 8),
                       "W": (175, 120, 75), "P": (255, 90, 140), "e": (0, 0, 0)}},
}


STYLE = "night"


def style_of(name: str) -> dict:
    if name not in STYLES:
        raise ValueError(f"unknown style {name!r} (known: {', '.join(STYLES)})")
    return STYLES[name]


def sky(width: int, height: int, style: str = STYLE) -> np.ndarray:
    frame = blank(width, height)
    frame[:] = style_of(style)["sky"]
    return frame


def road(frame: np.ndarray, style: str = STYLE) -> np.ndarray:
    """The road along the bottom: one row of snow, one of grass."""
    st = style_of(style)
    h = frame.shape[0]
    frame[h - GROUND:] = st["grass"]
    frame[h - GROUND] = st["road"]
    return frame


def hills(width: int, height: int, shift: int = 0, top: int = None,
          style: str = STYLE) -> np.ndarray:
    """Green hills with a snowy ridge behind the road. The hills repeat every
    ``width`` columns, so ``shift`` can roll them past."""
    st = style_of(style)
    frame = sky(width, height, style)
    top = height - 6 if top is None else top
    for x in range(width):
        u = 2 * math.pi * (x + shift) / width
        ridge = int(round(top + 1.6 * math.sin(u) + 1.0 * math.sin(2 * u + 1.3)))
        ridge = min(max(ridge, 0), height - 1)
        frame[ridge:, x] = st["hill"]
        frame[ridge, x] = st["ridge"]
    return road(frame, style)


def on_ground(height: int, sprite_height: int) -> int:
    """The y that stands a sprite on the road."""
    return height - GROUND - sprite_height


def snow(frame: np.ndarray, t: int, n: int, count: int = None, seed: int = 7,
         style: str = STYLE) -> np.ndarray:
    """Falling flakes at frame ``t`` of an ``n``-frame loop, only on the sky."""
    st = style_of(style)
    sky_rgb = np.array(st["sky"])
    h, w = frame.shape[:2]
    rng = np.random.default_rng(seed)
    count = count or max(4, w // 3)
    for i in range(count):
        x0, y0 = int(rng.integers(0, w)), int(rng.integers(0, 2 * h))
        speed = 1 + (i % 2)                      # loops: speed * 2h rows over n frames
        y = (y0 + (t * speed * 2 * h) // n) % (2 * h) - h // 2
        x = (x0 + (t * speed) // max(1, n // 4)) % w if i % 3 == 0 else x0
        if 0 <= y < h and np.array_equal(frame[y, x], sky_rgb):
            frame[y, x] = st["flakes"][0] if speed == 2 else st["flakes"][1]
    return frame


# ---------------------------------------------------------------------------
# Helpers for drawings: scaling, a border, a 'no' sign
# ---------------------------------------------------------------------------

def scaled(spr: np.ndarray, k: int) -> np.ndarray:
    """``spr`` drawn ``k`` times bigger (each pixel a k x k block)."""
    k = max(1, int(k))
    return spr if k == 1 else np.repeat(np.repeat(spr, k, axis=0), k, axis=1)


def border(frame: np.ndarray, c) -> np.ndarray:
    frame[:2, :] = frame[-2:, :] = color(c)
    frame[:, :2] = frame[:, -2:] = color(c)
    return frame


def no_sign(frame: np.ndarray, c="red") -> np.ndarray:
    """A 2-pixel 'no' sign (circle and slash) over the middle of the frame."""
    h, w = frame.shape[:2]
    cy, cx = (h - 1) / 2, (w - 1) / 2
    r = min(h, w) / 2 - 0.5
    yy, xx = np.mgrid[0:h, 0:w]
    d = np.hypot(yy - cy, xx - cx)
    ring = (d <= r) & (d >= r - 2)
    slash = (np.abs((xx - cx) - (yy - cy)) <= 1.0) & (d <= r)
    frame[ring | slash] = color(c)
    return frame
