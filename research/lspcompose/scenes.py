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

DONKEY_PALETTE = {"B": (150, 112, 80), "D": (70, 45, 25), "W": (225, 225, 225),
                  "P": (240, 110, 150), "e": (0, 0, 0), "M": (70, 45, 25)}

# 20x15, facing right: long ears, white muzzle, dark mane, 2-pixel legs.
# Legs are added per frame (see _donkey).
DONKEY_W, DONKEY_H = 20, 15
DONKEY_TOP = (
    "..............BB.BB.",
    "..............BP.BP.",
    "..............BP.BP.",
    ".............MBBBBB.",
    "............MBBBeBBB",
    "...........MBBBBBWWW",
    "..........MBBBBBWWWW",
    ".........MBBBB..WWW.",
    ".BBBBBBBBBBBBB......",
    "DBBBBBBBBBBBBB......",
    "DBBBBBBBBBBBBB......",
    "..BBBBBBBBBBBB......",
)
LEGS = {
    "stand": ("..BB.BB....BB.BB....",
              "..BB.BB....BB.BB....",
              "..DD.DD....DD.DD...."),
    "stride": ("..BB.BB....BB.BB....",
               ".BB...BB..BB...BB...",
               ".DD...DD..DD...DD..."),
}
# Rump up, head down, hind legs thrown back (the whole sprite)
DONKEY_KICK = (
    "....................",
    "....................",
    "D...................",
    "DBB...........BB.BB.",
    ".BBBB.........BP.BP.",
    "..BBBBBBB.....BP.BP.",
    "...BBBBBBBBBMBBBBB..",
    "...BBBBBBBBBMBBBeBBB",
    "BB.BBBBBBBBBMBBBBWWW",
    "DBBBBBBBBBBBBBB.WWWW",
    "D...BBBBBBBBBB...WW.",
    "...........BB.BB....",
    "...........BB.BB....",
    "...........BB.BB....",
    "...........DD.DD....",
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

GROUND = 2   # rows of snowy road at the bottom; sprites stand on the row above it
HILL_SNOW = (90, 100, 125)   # dimmer than the flakes, so sprites stand out against it


def hills(width: int, height: int, shift: int = 0, top: int = None) -> np.ndarray:
    """Snow-capped green hills behind a flat snowy road (the bottom GROUND rows).
    The hills repeat every ``width`` columns, so ``shift`` can roll them past."""
    frame = blank(width, height)
    top = height - 7 if top is None else top
    for x in range(width):
        u = 2 * math.pi * (x + shift) / width
        ridge = int(round(top + 1.6 * math.sin(u) + 1.0 * math.sin(2 * u + 1.3)))
        ridge = min(max(ridge, 0), height - 1)
        frame[ridge:, x] = (0, 45, 12)
        frame[ridge, x] = HILL_SNOW
    frame[height - GROUND:] = (0, 90, 25)
    frame[height - GROUND] = COLORS["snow"]
    return frame


def on_ground(height: int, sprite_height: int = 15) -> int:
    """The y that stands a sprite on the road."""
    return height - GROUND - sprite_height


def snow(frame: np.ndarray, t: int, n: int, count: int = None, seed: int = 7) -> np.ndarray:
    """Falling flakes at frame ``t`` of an ``n``-frame loop."""
    h, w = frame.shape[:2]
    rng = np.random.default_rng(seed)
    count = count or max(4, w // 3)
    for i in range(count):
        x0, y0 = int(rng.integers(0, w)), int(rng.integers(0, 2 * h))
        speed = 1 + (i % 2)                      # loops: speed * 2h rows over n frames
        y = (y0 + (t * speed * 2 * h) // n) % (2 * h) - h // 2
        x = (x0 + (t * speed) // max(1, n // 4)) % w if i % 3 == 0 else x0
        if 0 <= y < h and not frame[y, x].any():
            frame[y, x] = COLORS["white"] if speed == 2 else COLORS["snow"]
    return frame


# ---------------------------------------------------------------------------
# The donkey
# ---------------------------------------------------------------------------

def _donkey(legs: str = "stand") -> np.ndarray:
    """The donkey, DONKEY_W x DONKEY_H, facing right. ``legs``: stand, stride or kick."""
    art = DONKEY_KICK if legs == "kick" else list(DONKEY_TOP) + list(LEGS[legs])
    return sprite([r.ljust(DONKEY_W, ".") for r in art], DONKEY_PALETTE)


def donkey(legs: str = "stand", facing: str = "right") -> np.ndarray:
    spr = _donkey(legs)
    return spr if facing == "right" else flip(spr)


# ---------------------------------------------------------------------------
# Scenes
# ---------------------------------------------------------------------------

def _donkey_x(width: int) -> int:
    return (width - DONKEY_W) // 2


def trot(width, height, flakes=True):
    """The donkey trotting over snowy hills that roll past; loops every ``width`` frames."""
    n = width
    frames = []
    d = [donkey("stand"), donkey("stride")]
    for t in range(n):
        f = hills(width, height, shift=t)
        if flakes:
            snow(f, t, n)
        bob = t % 2
        blit_outlined(f, d[(t // 2) % 2], _donkey_x(width), on_ground(height) - bob)
        frames.append(f)
    return finish(frames)


def kick(width, height):
    """The donkey kicking up its hind legs, one pose per frame (4 frames)."""
    frames = []
    x, y = _donkey_x(width), on_ground(height)
    for pose in ("stand", "kick", "stand", "kick"):
        f = hills(width, height)
        blit_outlined(f, donkey(pose), x, y)
        if pose == "kick":                   # a spark where the hooves fly
            for dx, dy in ((-1, 0), (-2, -1), (-2, 1), (-3, 0)):
                sx, sy = x + dx, y + 9 + dy
                if 0 <= sx < width and 0 <= sy < height:
                    f[sy, sx] = COLORS["yellow"]
        frames.append(f)
    return finish(frames)


def dance(width, height):
    """The donkey hopping and turning round on the beat (4 frames)."""
    frames = []
    for facing, up, legs in (("right", 0, "stand"), ("right", 1, "stride"),
                             ("left", 0, "stand"), ("left", 1, "stride")):
        f = blank(width, height)
        f[height - GROUND:] = (0, 70, 20)
        for i, x in enumerate(range(1, width, 6)):      # stage lights in flag colours
            f[0, x:x + 3] = COLORS[ITALIA[(i + (facing == "left")) % 3]]
        blit_outlined(f, donkey(legs, facing), _donkey_x(width), on_ground(height) - up)
        frames.append(f)
    return finish(frames)


def hearts(width, height):
    """The donkey standing still while hearts float up around him (8 frames)."""
    n = 8
    heart = sprite(HEART, {"R": COLORS["pink"]})
    spots = [(0, 0), (width - 5, 3), (1, 5), (width - 6, 7)]
    frames = []
    for t in range(n):
        f = hills(width, height)
        blit_outlined(f, donkey("stand"), _donkey_x(width), on_ground(height))
        for i, (x, phase) in enumerate(spots):
            y = height - GROUND - 5 - ((t * 2 + phase * 2) % (height + 2))
            blit_outlined(f, heart, x, y)
        frames.append(f)
    return finish(frames)


def derby(width, height):
    """The donkey wearing a derby hat, which hops on every beat (2 frames)."""
    hat = sprite(DERBY, DERBY_PALETTE)
    x, y = _donkey_x(width), on_ground(height)
    frames = []
    for up in (0, 1):
        f = hills(width, height)
        blit_outlined(f, donkey("stand"), x, y)
        blit_outlined(f, hat, x + 12, y - up)
        frames.append(f)
    return finish(frames)


def sleigh(width, height, flakes=True):
    """The donkey pulling Santa's sleigh right across the grid, once."""
    sleigh_spr = outline(sprite(SLEIGH, SLEIGH_PALETTE))
    legs = [outline(donkey("stand")), outline(donkey("stride"))]
    sw = len(SLEIGH[0])
    gap = 2
    team_w = sw + gap + DONKEY_W
    n = width + team_w
    frames = []
    for t in range(n):
        f = hills(width, height, shift=t // 2)
        if flakes:
            snow(f, t, n)
        x, y = t - team_w, on_ground(height)
        blit(f, sleigh_spr, x - 1, y - 1)
        harness = np.zeros((1, gap + 4, 4), dtype=np.int32)   # behind the donkey
        harness[..., :3], harness[..., 3] = COLORS["gold"], 1
        blit(f, harness, x + sw, y + 9)
        blit(f, legs[(t // 2) % 2], x + sw + gap - 1, y - 1)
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


def jing_hee_haw(width, height, words=("HEE", "HAW"), colors=("green", "red")):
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


def text(width, height, text="HELLO", colors=ITALIA, background="none", flakes=False,
         pulse=2):
    """Words held still in the middle: ``pulse`` frames, the colours rotating each one.
    ``background`` = none or hills."""
    frames = []
    cols = list(colors)
    for t in range(max(1, pulse)):
        f = hills(width, height) if background == "hills" else blank(width, height)
        if flakes:
            snow(f, t, pulse)
        spr = text_sprite(text, cols[t % len(cols):] + cols[:t % len(cols)])
        y = (height - spr.shape[0]) // 2 - (3 if background == "hills" else 0)
        blit(f, spr, (width - spr.shape[1]) // 2, max(0, y))
        frames.append(f)
    return finish(frames)


def scroll(width, height, text="HELLO", colors=ITALIA, flakes=False, background="none"):
    """Words sliding right to left, one pixel a frame, from off the right edge until
    they're gone. Pair with ``once = true`` so it fits the section exactly."""
    spr = text_sprite(text, colors)
    n = width + spr.shape[1]
    frames = []
    for t in range(n):
        f = hills(width, height) if background == "hills" else blank(width, height)
        if flakes:
            snow(f, t, n)
        y = (height - spr.shape[0]) // 2 - (3 if background == "hills" else 0)
        blit(f, spr, width - t, max(0, y))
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


# name -> (draw function, cue defaults for the storyboard)
SCENES: Dict[str, Tuple[Callable, dict]] = {
    "trot": (trot, {"step": "fps", "fps": 8}),
    "kick": (kick, {"step": "beat", "beats_per_frame": 1}),
    "dance": (dance, {"step": "beat", "beats_per_frame": 1}),
    "hearts": (hearts, {"step": "fps", "fps": 6}),
    "derby": (derby, {"step": "beat", "beats_per_frame": 1}),
    "sleigh": (sleigh, {"step": "fps", "fps": 10, "once": True}),
    "bells": (bells, {"step": "beat", "beats_per_frame": 0.5}),
    "jing_hee_haw": (jing_hee_haw, {"step": "beat", "beats_per_frame": 0.5}),
    "text": (text, {"step": "beat", "beats_per_frame": 1, "accent": 0.3}),
    "scroll": (scroll, {"step": "fps", "fps": 10, "once": True}),
    "flag": (flag, {"step": "fps", "fps": 10}),
    "pinwheel": (pinwheel, {"step": "fps", "fps": 12}),
    "presents": (presents, {"step": "beat", "beats_per_frame": 1}),
    "notes": (notes, {"step": "fps", "fps": 8}),
}
