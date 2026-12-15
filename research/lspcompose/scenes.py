"""
Scene drawings for storyboarded matrix shows (see storyboard.py).

Each scene is a function ``draw(width, height, **options) -> [frame, ...]``
where a frame is an ``(height, width, 3)`` uint8 array. The storyboard saves
the frames as a GIF under ``research/animations/<song>/`` and the lab's Matrix
tab plays them like any other animation, so the Pi needs nothing new.

Drawings are chunky on purpose: the grid is about 28x18 bulbs seen from the
street, so text uses the bold 7-row font from ``py/led_bigfont.py`` and
sprites are pixel art with 2-pixel strokes where they matter. Black is off.

``SCENES`` maps a storyboard ``draw`` name to ``(function, cue defaults)``;
the defaults (step, beats_per_frame, fps, accent, once) can be overridden in
the storyboard.
"""

import math
import os
import sys
from typing import Callable, Dict, List, Sequence, Tuple

import numpy as np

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


# ---------------------------------------------------------------------------
# Sprites: pixel art as strings, one character per pixel, '.' transparent
# ---------------------------------------------------------------------------

# 21x15, facing right: long ears, big head and muzzle, dark mane, a 5-row body.
# On an 18-row grid it leaves one row above for the trot's bob. Colours come from
# the style (STYLES).
DONKEY_W, DONKEY_H = 21, 15
DONKEY_TOP = (
    "...............BB.BB.",
    "...............BP.BP.",
    "...............BP.BP.",
    "..............MBBBBB.",
    ".............MBBBBeBB",
    "............MBBBBBBWW",
    "...........MBBBBBBWWW",
    "..........MBBBBBB.WW.",
    "..BBBBBBBBBBBBBB.....",
    ".BBBBBBBBBBBBBBB.....",
    "DBBBBBBBBBBBBBBB.....",
    "DBBBBBBBBBBBBBB......",
    "D.BBBBBBBBBBBBB......",
)
LEGS = {
    "stand": ("..BB..BB....BB..BB...",
              "..DD..DD....DD..DD..."),
    "stride": (".BB....BB..BB....BB..",
               ".DD....DD..DD....DD.."),
}
# Rump up, hind legs thrown back, front legs planted (the whole sprite)
DONKEY_KICK = (
    "...............BB.BB.",
    "...............BP.BP.",
    "D..............BP.BP.",
    "DBB...........MBBBBB.",
    ".BBBBB.......MBBBBeBB",
    "..BBBBBBBB..MBBBBBBWW",
    "..BBBBBBBBBMBBBBBBWWW",
    "BBBBBBBBBBBBBBBBB.WW.",
    "DD.BBBBBBBBBBBBB.....",
    "....BBBBBBBBBBBB.....",
    "..........BBBBBB.....",
    "...........BB..BB....",
    "...........BB..BB....",
    "...........BB..BB....",
    "...........DD..DD....",
)

BELL = (
    "....R....",
    "...RRR...",
    "...YYY...",
    "..YYYYY..",
    "..YLYYY..",
    ".YYLYYYY.",
    ".YYYYYYY.",
    "YYYYYYYYY",
    "....D....",
)
BELL_PALETTE = {"R": (210, 20, 30), "Y": (255, 170, 0), "L": (255, 240, 160),
                "D": (120, 60, 0)}

# 16x15: Santa with a 6x7 head (hat, fur brim, eyes, beard) in a sleigh with a present
SLEIGH = (
    "....RRRRW.......",
    "...RRRRRR.......",
    "...WWWWWW.......",
    "...SeSSeS.......",
    "...WSSSSW.......",
    "...WWWWWW.GGYGG.",
    "....WWWW..YYYYY.",
    "R..RRRRRR.GGYGG.",
    "RRRRRRRRRRRRRRRR",
    "YYYYYYYYYYYYYYYY",
    "RRRRRRRRRRRRRRRR",
    ".RRRRRRRRRRRRRR.",
    "..RRRRRRRRRRRR..",
    "...Y........Y...",
    "YYYYYYYYYYYYYYYY",
)
SLEIGH_PALETTE = {"R": (210, 20, 30), "W": (230, 230, 230), "S": (235, 160, 120),
                  "G": (0, 150, 50), "Y": (255, 170, 0), "e": (0, 0, 0)}

HEART = (
    ".R.R.",
    "RRRRR",
    "RRRRR",
    ".RRR.",
    "..R..",
)
NOTE = (
    "..NN",
    "..N.",
    "..N.",
    "NNN.",
    "NNN.",
)
DERBY = (
    "..KKK..",
    "..YYY..",
    "KKKKKKK",
)
DERBY_PALETTE = {"K": (110, 60, 20), "Y": (255, 170, 0)}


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
    py = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                      "py")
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


def on_ground(height: int, sprite_height: int = DONKEY_H) -> int:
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
# The donkey
# ---------------------------------------------------------------------------

def _donkey(legs: str = "stand", style: str = STYLE) -> np.ndarray:
    """The donkey, DONKEY_W x DONKEY_H, facing right. ``legs``: stand, stride or kick."""
    art = DONKEY_KICK if legs == "kick" else list(DONKEY_TOP) + list(LEGS[legs])
    return sprite([r.ljust(DONKEY_W, ".") for r in art], style_of(style)["donkey"])


def donkey(legs: str = "stand", facing: str = "right", style: str = STYLE) -> np.ndarray:
    spr = _donkey(legs, style)
    return spr if facing == "right" else flip(spr)


def _put_donkey(frame, spr, x, y, style):
    return blit(frame, outline(spr, style_of(style)["outline"]), x - 1, y - 1)


# ---------------------------------------------------------------------------
# Scenes
# ---------------------------------------------------------------------------

def _donkey_x(width: int) -> int:
    return (width - DONKEY_W) // 2


def trot(width, height, flakes=True, style=STYLE):
    """The donkey trotting over snowy hills that roll past; loops every ``width`` frames."""
    n = width
    frames = []
    d = [donkey("stand", style=style), donkey("stride", style=style)]
    for t in range(n):
        f = hills(width, height, shift=t, style=style)
        if flakes:
            snow(f, t, n, style=style)
        bob = t % 2                          # up a pixel every other frame
        _put_donkey(f, d[(t // 2) % 2], _donkey_x(width), on_ground(height) - bob, style)
        frames.append(f)
    return finish(frames)


def kick(width, height, style=STYLE):
    """The donkey kicking up its hind legs, one pose per frame (4 frames)."""
    frames = []
    x, y = _donkey_x(width), on_ground(height)
    for pose in ("stand", "kick", "stand", "kick"):
        f = hills(width, height, style=style)
        _put_donkey(f, donkey(pose, style=style), x, y, style)
        if pose == "kick":                   # a spark where the hooves fly
            for dx, dy in ((-1, 0), (-2, -1), (-2, 1), (-3, 0)):
                sx, sy = x + dx, y + 8 + dy
                if 0 <= sx < width and 0 <= sy < height:
                    f[sy, sx] = COLORS["gold"]
        frames.append(f)
    return finish(frames)


def dance(width, height, style=STYLE):
    """The donkey prancing and turning round on the beat (4 frames)."""
    frames = []
    for facing, legs in (("right", "stand"), ("right", "stride"),
                         ("left", "stand"), ("left", "stride")):
        f = road(sky(width, height, style), style)
        for i, x in enumerate(range(1, width, 6)):      # stage lights in flag colours
            f[0, x:x + 3] = COLORS[ITALIA[(i + (facing == "left")) % 3]]
        _put_donkey(f, donkey(legs, facing, style), _donkey_x(width), on_ground(height), style)
        frames.append(f)
    return finish(frames)


def hearts(width, height, style=STYLE):
    """The donkey standing still while hearts float up around him (8 frames)."""
    n = 8
    heart = sprite(HEART, {"R": COLORS["pink"]})
    spots = [(0, 0), (width - 5, 3), (1, 5), (width - 6, 7)]
    frames = []
    for t in range(n):
        f = hills(width, height, style=style)
        _put_donkey(f, donkey("stand", style=style), _donkey_x(width), on_ground(height), style)
        for i, (x, phase) in enumerate(spots):
            y = height - GROUND - 5 - ((t * 2 + phase * 2) % (height + 2))
            blit_outlined(f, heart, x, y)
        frames.append(f)
    return finish(frames)


def derby(width, height, style=STYLE):
    """The donkey wearing a derby hat over his ears, tipping it on every beat (2 frames)."""
    hat = sprite(DERBY, DERBY_PALETTE)
    x, y = _donkey_x(width), on_ground(height)
    frames = []
    for tip in (0, 1):
        f = hills(width, height, style=style)
        _put_donkey(f, donkey("stand", style=style), x, y, style)
        blit_outlined(f, hat, x + 14 - tip, y + 1 - tip)
        frames.append(f)
    return finish(frames)


def sleigh(width, height, flakes=True, style=STYLE):
    """The donkey pulling Santa's sleigh right across the grid, once."""
    st = style_of(style)
    sleigh_spr = outline(sprite(SLEIGH, SLEIGH_PALETTE), st["outline"])
    legs = [outline(donkey("stand", style=style), st["outline"]),
            outline(donkey("stride", style=style), st["outline"])]
    sw = len(SLEIGH[0])
    gap = 2
    team_w = sw + gap + DONKEY_W
    n = width + team_w
    frames = []
    for t in range(n):
        f = hills(width, height, shift=t // 2, style=style)
        if flakes:
            snow(f, t, n, style=style)
        x = t - team_w
        sy = on_ground(height, len(SLEIGH))
        blit(f, sleigh_spr, x - 1, sy - 1)
        harness = np.zeros((1, gap + 4, 4), dtype=np.int32)   # behind the donkey
        harness[..., :3], harness[..., 3] = COLORS["gold"], 1
        blit(f, harness, x + sw, sy + 9)
        blit(f, legs[(t // 2) % 2], x + sw + gap - 1, on_ground(height) - 1)
        frames.append(f)
    return finish(frames)


def bells(width, height, n=4):
    """Two gold bells swinging against each other, with sparkles (``n`` frames)."""
    bell = sprite(BELL, BELL_PALETTE)
    rng = np.random.default_rng(3)
    frames = []
    for t in range(n):
        f = blank(width, height)
        k = (0.35, 0.0, -0.35, 0.0)[t % 4]
        left, right = shear(bell, k), shear(bell, -k)
        pad = (left.shape[1] - bell.shape[1]) // 2
        y = (height - bell.shape[0]) // 2
        blit(f, left, width // 4 - 4 - pad, y)
        blit(f, right, 3 * width // 4 - 5 - pad, y)
        for _ in range(4):
            sx, sy = int(rng.integers(0, width)), int(rng.integers(0, height))
            if not f[sy, sx].any():
                f[sy, sx] = COLORS["white"]
        frames.append(f)
    return finish(frames)


def bells_words(width, height, words=("HO", "HO"), colors=("green", "red")):
    """One bar on half beats: four frames of swinging bells, then the two words taking
    turns, twice. Use ``beats_per_frame = 0.5``."""
    frames = list(bells(width, height, 4))
    for i in range(4):
        word = words[i % len(words)]
        f = blank(width, height)
        spr = text_sprite(word, [colors[i % len(colors)]])
        blit(f, spr, (width - spr.shape[1]) // 2, (height - spr.shape[0]) // 2)
        frames.append(finish([f])[0])
    return frames


def scaled(spr: np.ndarray, k: int) -> np.ndarray:
    """``spr`` drawn ``k`` times bigger (each pixel a k x k block)."""
    k = max(1, int(k))
    return spr if k == 1 else np.repeat(np.repeat(spr, k, axis=0), k, axis=1)


def text(width, height, text="HELLO", colors=ITALIA, background="none", flakes=False,
         pulse=2, style=STYLE, scale=1):
    """Words held still in the middle: ``pulse`` frames, the colours rotating each one.
    ``background`` = none or hills. ``scale = 2`` doubles the letters (for a short
    number or word: 2x is 14 rows tall)."""
    frames = []
    cols = list(colors)
    for t in range(max(1, pulse)):
        f = hills(width, height, style=style) if background == "hills" else blank(width, height)
        if flakes:
            snow(f, t, pulse, style=style if background == "hills" else "night")
        spr = scaled(text_sprite(text, cols[t % len(cols):] + cols[:t % len(cols)]), scale)
        y = (height - spr.shape[0]) // 2 - (3 if background == "hills" else 0)
        put = blit_outlined if background == "hills" else blit   # words on a lit sky need an edge
        put(f, spr, (width - spr.shape[1]) // 2, max(0, y))
        frames.append(f)
    return finish(frames)


def scroll(width, height, text="HELLO", colors=ITALIA, flakes=False, background="none",
           style=STYLE):
    """Words sliding right to left, one pixel a frame, from off the right edge until
    they're gone. Pair with ``once = true`` so it fits the section exactly."""
    spr = text_sprite(text, colors)
    n = width + spr.shape[1]
    frames = []
    for t in range(n):
        f = hills(width, height, style=style) if background == "hills" else blank(width, height)
        if flakes:
            snow(f, t, n, style=style if background == "hills" else "night")
        y = (height - spr.shape[0]) // 2 - (3 if background == "hills" else 0)
        put = blit_outlined if background == "hills" else blit
        put(f, spr, width - t, max(0, y))
        frames.append(f)
    return finish(frames)


def flag(width, height, n=8, colors=ITALIA):
    """A flag of three upright bands, waving (``n`` frames)."""
    rgb = [color(c) for c in colors]
    fh = min(height - 4, 12)
    frames = []
    for t in range(n):
        f = blank(width, height)
        for x in range(width):
            band = rgb[min(len(rgb) - 1, x * len(rgb) // width)]
            dy = int(round(1.5 * math.sin(2 * math.pi * (x / width * 1.5 - t / n))))
            y0 = (height - fh) // 2 + dy
            f[max(0, y0):min(height, y0 + fh), x] = band
        frames.append(f)
    return finish(frames)


def pinwheel(width, height, n=12, colors=ITALIA, wedges=6):
    """Wedges of the flag colours turning round the centre (a tarantella spin)."""
    rgb = [color(c) for c in colors]
    cy, cx = (height - 1) / 2, (width - 1) / 2
    yy, xx = np.mgrid[0:height, 0:width]
    angle = np.arctan2(yy - cy, xx - cx)
    radius = np.hypot(yy - cy, (xx - cx) * 0.9)
    frames = []
    for t in range(n):
        a = (angle / (2 * math.pi) * wedges + t * wedges / n / 2) % wedges
        idx = np.floor(a).astype(int) % len(rgb)
        f = np.array(rgb, dtype=np.int32)[idx]
        f[radius > min(height, width) / 2 + 1] = 0
        f[radius < 1.5] = COLORS["gold"]
        frames.append(f)
    return finish(frames)


def presents(width, height):
    """Presents dropping in one per frame until five are stacked (6 frames)."""
    boxes = [("red", "gold"), ("green", "white"), ("blue", "gold"), ("gold", "red"),
             ("purple", "white")]
    spots = [(2, height - 6), (9, height - 6), (16, height - 6), (5, height - 12),
             (12, height - 12)]
    frames = []
    for t in range(len(boxes) + 1):
        f = blank(width, height)
        f[height - 1:] = (0, 70, 20)
        for i in range(t):
            body, ribbon = color(boxes[i][0]), color(boxes[i][1])
            x, y = spots[i]
            x = min(x, width - 6)
            f[max(0, y):y + 5, x:x + 6] = body
            f[max(0, y):y + 5, x + 2:x + 4] = ribbon
            f[y + 2, x:x + 6] = ribbon
        frames.append(f)
    return finish(frames)


def notes(width, height, n=8, colors=ITALIA):
    """Music notes bobbing along in a row (``n`` frames)."""
    frames = []
    for t in range(n):
        f = blank(width, height)
        for i, x in enumerate(range(1, width - 3, 6)):
            spr = solid(NOTE, colors[i % len(colors)])
            y = (height - 5) // 2 + int(round(3 * math.sin(2 * math.pi * (t / n + i / 4))))
            blit(f, spr, x, y)
        frames.append(f)
    return finish(frames)


# ---------------------------------------------------------------------------
# A green grump, his dog and the things he can't stand
# ---------------------------------------------------------------------------

GRUMP_W = 18
# The face, 18x14: G fur, g shade. Eyes, brows, nose and mouth are drawn on per pose.
GRUMP_FACE = (
    "...GGGGGGGGGGGG...",
    "..GGGGGGGGGGGGGG..",
    "..GGGGGGGGGGGGGG..",
    ".GGGGGGGGGGGGGGGG.",
    ".GGGGGGGGGGGGGGGG.",
    "GGGGGGGGGGGGGGGGGG",
    "GGGGGGGGGGGGGGGGGG",
    "GGGGGGGGGGGGGGGGGG",
    "gGGGGGGGGGGGGGGGGg",
    "GgGGGGGGGGGGGGGGgG",
    ".GGGGGGGGGGGGGGGG.",
    "..GGGGGGGGGGGGGG..",
    "...GGGGGGGGGGGG...",
    ".....GGGGGGGG.....",
)
# A floppy Santa hat over the forehead, 18x4: H red, F white fur.
GRUMP_HAT = (
    "......HHHHH.......",
    "....HHHHHHHHH.....",
    "...HHHHHHHHHHHHFF.",
    "..FFFFFFFFFFFFFFF.",
)
GRUMP_PALETTE = {"G": (70, 160, 15), "g": (20, 70, 5), "Y": (255, 220, 0),
                 "R": (210, 0, 0), "K": (0, 0, 0), "W": (230, 230, 230),
                 "H": (210, 20, 30), "F": (230, 230, 230)}
GRUMP_POSES = ("sneer", "grin", "left", "right", "blink")


def _grump_features(art: List[List[str]], pose: str, top: int) -> None:
    """Brows, eyes, nose and mouth for ``pose`` on the face rows starting at ``top``."""
    if pose not in GRUMP_POSES:
        raise ValueError(f"unknown pose {pose!r} (known: {', '.join(GRUMP_POSES)})")

    def put(x, y, ch):
        if 0 <= top + y < len(art):
            art[top + y][x] = ch

    lift = 1 if pose == "grin" else 0          # a grin raises the brows
    for x, y in ((2, 2), (3, 2), (4, 2), (4, 3), (5, 3), (6, 3), (6, 4), (7, 4)):
        put(x, y - lift, "g")
        put(GRUMP_W - 1 - x, y - lift, "g")
    for ex in (3, 11):                          # 4x2 yellow eyes
        for dx in range(4):
            if pose == "blink":
                put(ex + dx, 6, "g")
            else:
                put(ex + dx, 5, "Y")
                put(ex + dx, 6, "Y")
    if pose != "blink":
        pupils = {"sneer": (5, 11), "grin": (5, 11), "left": (3, 11), "right": (5, 13)}[pose]
        for px in pupils:                       # 2x2 red pupils
            for dx in (0, 1):
                put(px + dx, 5, "R")
                put(px + dx, 6, "R")
    put(7, 8, "g")
    put(10, 8, "g")
    if pose == "grin":                          # wide open grin with teeth
        put(2, 9, "K")
        put(15, 9, "K")
        for x in range(3, 15):
            put(x, 10, "W" if 5 <= x <= 12 else "K")
        for x in range(5, 13):
            put(x, 11, "K")
    else:                                       # a sneer: one corner hooked up
        put(3, 8, "K")
        put(3, 9, "K")
        put(14, 9, "K")
        for x in range(4, 14):
            put(x, 10, "K")


def grump_sprite(pose: str = "sneer", hat: bool = True, face: bool = True) -> np.ndarray:
    """The grump's head, 18 wide: 18 rows with the hat, 14 without. ``face = False``
    leaves only the eyes and brows (for peering out of the dark)."""
    hat_rows = [list(r) for r in GRUMP_HAT] if hat else []
    face_rows = [list(r if face else "." * GRUMP_W) for r in GRUMP_FACE]
    art = hat_rows + face_rows
    _grump_features(art, pose, len(hat_rows))
    if hat and face:                            # the brim sits on the forehead
        art[len(hat_rows)][2:16] = ["F"] * 14
    return sprite(["".join(r) for r in art], GRUMP_PALETTE)


def _border(frame: np.ndarray, c) -> np.ndarray:
    frame[:2, :] = frame[-2:, :] = color(c)
    frame[:, :2] = frame[:, -2:] = color(c)
    return frame


def grump(width, height, poses=("sneer", "grin"), hat=True, flakes=False, alarm=False):
    """The green grump's face, one pose per frame (sneer, grin, left, right, blink).
    ``alarm`` flashes a red border on every other frame."""
    frames = []
    for t, pose in enumerate(poses):
        f = blank(width, height)
        if flakes:
            snow(f, t, len(poses), style="night")
        spr = grump_sprite(pose, hat)
        blit(f, spr, (width - GRUMP_W) // 2, max(0, (height - spr.shape[0]) // 2))
        if alarm and t % 2:
            _border(f, "red")
        frames.append(f)
    return finish(frames)


def eyes(width, height, poses=("blink", "sneer", "left", "right", "sneer", "blink")):
    """Only the grump's eyes and brows, peering out of the dark (one pose per frame)."""
    frames = []
    for pose in poses:
        f = blank(width, height)
        spr = grump_sprite(pose, hat=False, face=False)
        blit(f, spr, (width - GRUMP_W) // 2, (height - spr.shape[0]) // 2)
        frames.append(f)
    return finish(frames)


# A scruffy dog with one antler tied on, 15x12, facing right: B fur, D dark, A antler,
# N nose, e eye, C collar; tail up (T) or down (t).
DOG = (
    "..........A.A..",
    "..........AAA..",
    "...........A...",
    "..........BBBB.",
    ".........DBBBBB",
    ".........DBeBBN",
    "..........BBBB.",
    ".T.......CCBB..",
    "..TBBBBBBBBBB..",
    "...BBBBBBBBBB..",
    "...BB.BB.BB.BB.",
    "...DD.DD.DD.DD.",
)
DOG_W = len(DOG[0])
DOG_PALETTE = {"B": (140, 90, 40), "D": (70, 40, 15), "A": (200, 170, 120),
               "N": (230, 230, 230), "e": (255, 255, 255), "C": (210, 20, 30),
               "T": (140, 90, 40), "t": (140, 90, 40)}


def dog_sprite(wag: int = 0) -> np.ndarray:
    art = [list(r) for r in DOG]
    if wag:                                     # tail down instead of up
        art[7][1] = "."
        art[9][1] = "t"
        art[8][2] = "t"
    return sprite(["".join(r) for r in art], DOG_PALETTE)


def dog(width, height, flakes=True):
    """The dog with one antler standing in the snow, wagging (2 frames)."""
    frames = []
    for t in range(2):
        f = road(sky(width, height, "night"), "night")
        if flakes:
            snow(f, t, 2, style="night")
        blit_outlined(f, dog_sprite(t), (width - DOG_W) // 2, on_ground(height, len(DOG)))
        frames.append(f)
    return finish(frames)


# A sled with a stuffed sack, 11x8: S sack, r rope, W wood, R runner.
SLED = (
    "...SSSS....",
    "..SSrSSS...",
    ".SSSSSSSS..",
    ".SSSSSSSS..",
    "WWWWWWWWWWW",
    ".W.......W.",
    "RRRRRRRRRRR",
    "..........R",
)
SLED_PALETTE = {"S": (190, 150, 90), "r": (210, 20, 30), "W": (120, 70, 30),
                "R": (210, 20, 30)}


def sled(width, height, cross=False, flakes=True):
    """The dog pulling a sled with a sack over rolling hills. Loops every ``width``
    frames in place; ``cross = True`` drives it once across the grid instead (pair
    with ``once = true``)."""
    st = "night"
    sled_spr = sprite(SLED, SLED_PALETTE)
    sw, gap = len(SLED[0]), 1
    team_w = sw + gap + DOG_W
    n = width + team_w if cross else width
    frames = []
    for t in range(n):
        f = hills(width, height, shift=t, style=st)
        if flakes:
            snow(f, t, n, style=st)
        x = t - team_w if cross else (width - team_w) // 2
        bob = 0 if cross else t % 2
        blit_outlined(f, sled_spr, x, on_ground(height, len(SLED)) - bob)
        harness = np.zeros((1, gap + 3, 4), dtype=np.int32)
        harness[..., :3], harness[..., 3] = COLORS["gold"], 1
        blit(f, harness, x + sw - 1, on_ground(height, len(SLED)) + 3 - bob)
        blit_outlined(f, dog_sprite((t // 2) % 2), x + sw + gap, on_ground(height, len(DOG)))
        frames.append(f)
    return finish(frames)


# A mug of coffee, 12x9: W mug, R band, C coffee, handle on the right.
MUG = (
    "WCCCCCCCW...",
    "WWWWWWWWW...",
    "WWWWWWWWWWW.",
    "RRRRRRRRR.W.",
    "RRRRRRRRR.W.",
    "WWWWWWWWWWW.",
    "WWWWWWWWW...",
    ".WWWWWWW....",
    "..WWWWW.....",
)
MUG_PALETTE = {"W": (230, 230, 230), "R": (0, 150, 50), "C": (110, 60, 20)}


def mug(width, height, n=4):
    """A steaming mug of coffee: three wisps rise and sway (``n`` frames, loops)."""
    spr = sprite(MUG, MUG_PALETTE)
    mx, my = (width - 12) // 2, height - len(MUG) - 1
    frames = []
    for t in range(n):
        f = blank(width, height)
        f[height - 1:] = COLORS["darkgrey"]
        blit(f, spr, mx, my)
        for i, x in enumerate((mx + 2, mx + 4, mx + 6)):
            for k in range(my):                 # a wavy column of steam above the mug
                if (k + t + 2 * i) % 4 == 3:
                    continue
                dx = int(round(math.sin(2 * math.pi * ((k + 2 * t) / 8 + i / 3))))
                y = my - 1 - k
                if 0 <= y < height and 0 <= x + dx < width:
                    f[y, x + dx] = COLORS["snow"] if k < my - 2 else COLORS["darkgrey"]
        frames.append(f)
    return finish(frames)


BIG_HEART = (
    "..RRR...RRR..",
    ".RLLRR.RRRRR.",
    "RRLRRRRRRRRRR",
    "RRRRRRRRRRRRR",
    "RRRRRRRRRRRRR",
    ".RRRRRRRRRRR.",
    "..RRRRRRRRR..",
    "...RRRRRRR...",
    "....RRRRR....",
    ".....RRR.....",
    "......R......",
)


def _heart(c="red") -> np.ndarray:
    rgb = color(c)
    light = tuple(min(255, v + 90) for v in rgb)
    return sprite(BIG_HEART, {"R": rgb, "L": light})


SMALL_HEART = (
    "..RR.RR..",
    ".RLRRRRR.",
    "RRLRRRRRR",
    "RRRRRRRRR",
    ".RRRRRRR.",
    "..RRRRR..",
    "...RRR...",
    "....R....",
)


def heart(width, height, c="red"):
    """A heart beating: big, then small (2 frames)."""
    rgb = color(c)
    small = sprite(SMALL_HEART, {"R": rgb, "L": tuple(min(255, v + 90) for v in rgb)})
    frames = []
    for s in (_heart(c), small):
        f = blank(width, height)
        h, w = s.shape[:2]
        blit(f, s, (width - w) // 2, (height - h) // 2)
        frames.append(f)
    return finish(frames)


def heartbreak(width, height, c="red"):
    """A heart that cracks down the middle and falls apart (5 frames, once)."""
    spr = _heart(c)
    h, w = spr.shape[:2]
    x0, y0 = (width - w) // 2, (height - h) // 2
    crack = [6 + (1 if y % 2 else 0) - (1 if y % 4 == 3 else 0) for y in range(h)]
    left = spr.copy()
    right = spr.copy()
    for y, cx in enumerate(crack):
        left[y, cx:, 3] = 0
        right[y, :cx + 1, 3] = 0
    frames = []
    for t, (gap, drop) in enumerate(((0, 0), (0, 0), (1, 0), (3, 2), (5, 5))):
        f = blank(width, height)
        if t == 0:
            blit(f, spr, x0, y0)
        else:
            blit(f, left, x0 - gap, y0 + drop)
            blit(f, right, x0 + gap, y0 + drop)
            if t == 1:                          # the crack shows dark first
                for y, cx in enumerate(crack):
                    if 0 <= y0 + y < height and 0 <= x0 + cx < width:
                        f[y0 + y, x0 + cx] = 0
        frames.append(f)
    return finish(frames)


LIGHT_COLORS = ("red", "gold", "blue", "pink", "white", "green")


def _tree_lights(width, height):
    """(x, y) of the lights on the tree, in the order they go out."""
    cx = width // 2
    spots = []
    for y in range(4, height - 3, 3):
        half = 1 + (y * (width // 2 - 3)) // height
        for x in range(cx - half + 1, cx + half, 3):
            spots.append((x + (y // 3) % 2, y))
    return spots


def _tree(width, height, lit=True) -> np.ndarray:
    f = blank(width, height)
    cx = width // 2
    green = color("green") if lit else (0, 45, 15)
    for y in range(2, height - 2):
        half = 1 + (y * (width // 2 - 3)) // height
        f[y, max(0, cx - half):min(width, cx + half + 1)] = green
    f[height - 2:, cx - 1:cx + 2] = COLORS["brown"]
    if lit:
        f[0:3, cx] = COLORS["gold"]
        f[1, cx - 1:cx + 2] = COLORS["gold"]
    return f


def tree(width, height, lights_out=False, n=4):
    """A Christmas tree with twinkling lights (``n`` frames, loops). With
    ``lights_out = True`` the lights go out a few at a time until the tree is dark
    (8 frames; pair with ``once = true``)."""
    spots = _tree_lights(width, height)
    frames = []
    if lights_out:
        steps = 8
        for t in range(steps):
            f = _tree(width, height, lit=t < steps - 1)
            keep = len(spots) - (len(spots) * t) // (steps - 1)
            for i, (x, y) in enumerate(spots[:keep]):
                f[y, x] = color(LIGHT_COLORS[i % len(LIGHT_COLORS)])
            frames.append(f)
        return finish(frames)
    for t in range(n):
        f = _tree(width, height)
        for i, (x, y) in enumerate(spots):
            if (i + t) % 4 != 0:                # a quarter of them blink off in turn
                f[y, x] = color(LIGHT_COLORS[(i + t) % len(LIGHT_COLORS)])
        frames.append(f)
    return finish(frames)


def _ban(frame: np.ndarray, c="red") -> np.ndarray:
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


def town(width, height, ban=False, n=4):
    """A snowy street of tall, crooked houses with lit windows that flicker
    (``n`` frames, loops). ``ban`` puts a red 'no' sign over it on every other frame."""
    rng = np.random.default_rng(11)
    houses, x = [], 0
    while x < width:
        w = int(rng.integers(5, 8))
        top = int(rng.integers(3, 9))
        houses.append((x, w, top, ("red", "blue", "purple", "green", "orange")[len(houses) % 5]))
        x += w + 1
    frames = []
    for t in range(n):
        f = blank(width, height)
        f[height - 1] = COLORS["snow"]
        for i, (hx, w, top, wall) in enumerate(houses):
            dark = tuple(v // 3 for v in color(wall))
            f[top + 2:height - 1, hx:min(width, hx + w)] = dark
            for k in range(3):                  # a pointy roof leaning over, snow on top
                y = top + k
                lean = 1 if i % 2 else -1
                a, b = hx + w // 2 - k + (lean if k == 0 else 0), hx + w // 2 + k + 1
                roof = tuple(v * 2 // 3 for v in color(wall))
                f[y, max(0, a):min(width, b)] = COLORS["white"] if k == 0 else roof
            for wy in range(top + 4, height - 2, 3):
                for wx in range(hx + 1, min(width, hx + w - 1), 3):
                    on = (wx * 7 + wy * 3 + t * (i + 1)) % 5 != 0
                    f[wy, wx:min(width, wx + 2)] = COLORS["gold"] if on else (40, 30, 0)
        snow(f, t, n, style="night")
        if ban and t % 2:
            _ban(f)
        frames.append(f)
    return finish(frames)


def nogift(width, height):
    """A wrapped present, then the same present under a red 'no' sign (2 frames)."""
    frames = []
    for t in range(2):
        f = blank(width, height)
        bw, bh = 12, 9
        x, y = (width - bw) // 2, height - bh - 2
        f[y:y + bh, x:x + bw] = COLORS["green"]
        f[y:y + bh, x + 5:x + 7] = COLORS["gold"]
        f[y + 3:y + 5, x:x + bw] = COLORS["gold"]
        for dx, dy in ((-2, -1), (-1, -2), (1, -2), (2, -1), (0, -1)):   # the bow
            f[y + dy, x + 5 + dx:x + 7 + dx] = COLORS["gold"]
        if t:
            _ban(f)
        frames.append(f)
    return finish(frames)


def padlock(width, height):
    """A door gets a chain pulled across it and a padlock snapped shut (6 frames, once)."""
    cy = height // 2
    frames = []
    for t in range(6):
        f = blank(width, height)
        f[:, :] = (60, 25, 5)                   # wooden door, darker planks
        f[:, ::5] = (35, 15, 0)
        f[cy - 2:cy - 1, width - 4:width - 2] = COLORS["gold"]   # knob
        reach = width if t >= 2 else (width * (t + 1)) // 3
        for x in range(0, reach):               # chain links: 2x2 rings, alternating
            if x % 4 in (0, 1):
                f[cy - 1:cy + 1, x] = COLORS["grey"]
            else:
                f[cy - 1, x] = f[cy + 1, x] = COLORS["grey"] if x % 4 == 2 else f[cy - 1, x]
                f[cy, x] = COLORS["grey"]
        if t >= 3:
            lx, ly = width // 2 - 4, cy + 1
            f[ly:ly + 6, lx:lx + 8] = COLORS["gold"]
            f[ly + 2:ly + 4, lx + 3:lx + 5] = 0
            up = 2 if t == 3 else 0             # the shackle drops shut
            f[ly - 4 - up:ly - up, lx + 1:lx + 3] = COLORS["white"]
            f[ly - 4 - up:ly - up, lx + 5:lx + 7] = COLORS["white"]
            f[ly - 5 - up, lx + 2:lx + 6] = COLORS["white"]
        if t == 4:                              # a click flash
            for dx, dy in ((-2, -1), (9, -1), (-2, 5), (9, 5)):
                x, y = width // 2 - 4 + dx, cy + 1 + dy
                if 0 <= x < width and 0 <= y < height:
                    f[y, x] = COLORS["white"]
        frames.append(f)
    return finish(frames)


def calendar(width, height, number="25", colors=("red", "darkgrey")):
    """A calendar page: red binding at the top, the ``number`` 2x big on a white page.
    The number's colour alternates each frame (2 frames)."""
    frames = []
    for t in range(2):
        f = blank(width, height)
        f[3:, 1:width - 1] = COLORS["white"]
        f[0:3, 1:width - 1] = COLORS["red"]
        for rx in (width // 4, 3 * width // 4):
            f[0:2, rx] = COLORS["grey"]
        spr = scaled(text_sprite(number, [colors[t % len(colors)]]), 2)
        if spr.shape[1] > width - 2 or spr.shape[0] > height - 4:
            spr = text_sprite(number, [colors[t % len(colors)]])
        blit(f, spr, (width - spr.shape[1]) // 2, 3 + (height - 3 - spr.shape[0]) // 2)
        frames.append(f)
    return finish(frames)


def sparkle(width, height, n=8, text="", colors=("white", (120, 200, 255))):
    """Ice: star glints that flare and fade around the grid (``n`` frames, loops),
    optionally round a word in ice blue."""
    rng = np.random.default_rng(5)
    stars = [(int(rng.integers(1, width - 1)), int(rng.integers(1, height - 1)), i % n)
             for i in range(max(6, width * height // 16))]
    core, arm = color(colors[0]), color(colors[-1])
    frames = []
    for t in range(n):
        f = blank(width, height)
        if text:
            spr = text_sprite(text, [arm])
            blit(f, spr, (width - spr.shape[1]) // 2, (height - spr.shape[0]) // 2)
        word = f.any(axis=2)                    # glints stay off the letters
        for x, y, phase in stars:
            age = (t - phase) % n
            if word[max(0, y - 2):y + 3, max(0, x - 2):x + 3].any() or age > 1:
                continue
            if age == 0:                        # a flare: a plus with a bright middle
                for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                    f[y + dy, x + dx] = arm
                f[y, x] = core
            else:
                f[y, x] = arm
        frames.append(f)
    return finish(frames)


def warning(width, height):
    """A hazard sign: a yellow triangle with a red '!' that swap colours (2 frames)."""
    th = min(height, (width - 1) // 2 + 2)
    top = (height - th) // 2
    cx = (width - 1) / 2
    frames = []
    for t in range(2):
        edge, mark = (("gold", "red"), ("red", "gold"))[t]
        f = blank(width, height)
        for k in range(th):
            half = k * (width - 2) / 2 / (th - 1)
            a, b = int(round(cx - half)), int(round(cx + half))
            y = top + k
            if k >= th - 2:
                f[y, a:b + 1] = color(edge)
            else:
                f[y, a:a + 2] = color(edge)
                f[y, max(a, b - 1):b + 1] = color(edge)
        mx = int(cx)
        f[top + 4:top + th - 6, mx:mx + 2] = color(mark)
        f[top + th - 5:top + th - 3, mx:mx + 2] = color(mark)
        frames.append(f)
    return finish(frames)


def siren(width, height, colors=("red",)):
    """A police light on a base, turning: the beam sweeps left, flashes straight out,
    sweeps right, then faces away (4 frames per turn). With several ``colors`` each turn
    takes the next one (e.g. red, blue)."""
    cx, cy = (width - 1) / 2, height - 7
    half = (2, 3, 4, 4, 4, 4)                   # the dome, row by row from the top
    top = height - 3 - len(half)
    yy, xx = np.mgrid[0:height, 0:width]
    frames = []
    for c in colors:
        rgb = np.array(color(c), dtype=float)
        for phase in ("left", "front", "right", "back"):
            f = blank(width, height)
            dx, dy = xx - cx, yy - cy
            if phase in ("left", "right", "front"):     # a cone of light, fading out
                sides = {"left": (dx < 0,), "right": (dx > 0,), "front": (dx < 0, dx > 0)}[phase]
                spread = 0.55 if phase != "front" else 0.3
                reach = width / 2 if phase != "front" else width / 3
                for side in sides:
                    cone = side & (np.abs(dy) <= np.abs(dx) * spread) & (np.abs(dx) > 4)
                    fade = np.clip(1 - (np.abs(dx) - 4) / reach, 0, 1)
                    on = cone & (fade > 0.15)
                    f[on] = (rgb * (0.35 + 0.65 * fade[on, None])).astype(np.int32)
            dome = rgb if phase != "back" else rgb * 0.35
            for k, h in enumerate(half):
                y = top + k
                f[y, int(cx) - h + 1:int(cx) + h + 1] = dome.astype(np.int32)
            if phase == "front":                # the lamp staring out at the street
                f[top + 2:top + 4, int(cx):int(cx) + 2] = COLORS["white"]
            elif phase in ("left", "right"):
                x = int(cx) - 2 if phase == "left" else int(cx) + 3
                f[top + 2:top + 4, x] = COLORS["white"]
            f[height - 3:, int(cx) - 5:int(cx) + 7] = COLORS["darkgrey"]
            f[height - 3, int(cx) - 5:int(cx) + 7] = COLORS["grey"]
            frames.append(f)
    return finish(frames)


# name -> (draw function, cue defaults for the storyboard)
SCENES: Dict[str, Tuple[Callable, dict]] = {
    "trot": (trot, {"step": "fps", "fps": 8}),
    "kick": (kick, {"step": "beat", "beats_per_frame": 1}),
    "dance": (dance, {"step": "beat", "beats_per_frame": 1}),
    "hearts": (hearts, {"step": "fps", "fps": 6}),
    "derby": (derby, {"step": "beat", "beats_per_frame": 1}),
    "sleigh": (sleigh, {"step": "fps", "fps": 10, "once": True}),
    "bells": (bells, {"step": "beat", "beats_per_frame": 0.5}),
    "bells_words": (bells_words, {"step": "beat", "beats_per_frame": 0.5}),
    "text": (text, {"step": "beat", "beats_per_frame": 1, "accent": 0.3}),
    "scroll": (scroll, {"step": "fps", "fps": 10, "once": True}),
    "flag": (flag, {"step": "fps", "fps": 10}),
    "pinwheel": (pinwheel, {"step": "fps", "fps": 12}),
    "presents": (presents, {"step": "beat", "beats_per_frame": 1}),
    "notes": (notes, {"step": "fps", "fps": 8}),
    "grump": (grump, {"step": "beat", "beats_per_frame": 1}),
    "eyes": (eyes, {"step": "beat", "beats_per_frame": 1}),
    "dog": (dog, {"step": "beat", "beats_per_frame": 1}),
    "sled": (sled, {"step": "fps", "fps": 10}),
    "mug": (mug, {"step": "fps", "fps": 6}),
    "heart": (heart, {"step": "beat", "beats_per_frame": 0.5}),
    "heartbreak": (heartbreak, {"step": "fps", "fps": 4, "once": True}),
    "tree": (tree, {"step": "fps", "fps": 4}),
    "town": (town, {"step": "beat", "beats_per_frame": 1}),
    "nogift": (nogift, {"step": "beat", "beats_per_frame": 1}),
    "padlock": (padlock, {"step": "fps", "fps": 4, "once": True}),
    "calendar": (calendar, {"step": "beat", "beats_per_frame": 1}),
    "sparkle": (sparkle, {"step": "beat", "beats_per_frame": 0.5}),
    "warning": (warning, {"step": "beat", "beats_per_frame": 1}),
    "siren": (siren, {"step": "beat", "beats_per_frame": 0.5}),
}
