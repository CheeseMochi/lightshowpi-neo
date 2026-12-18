"""
Reindeer: one standing in the snow, a close-up face, a row of heads, a nose that glows,
a team pulling a sleigh across the night sky, and a light shining through fog.

Every drawing takes ``nose`` (a colour name or RGB). The default is a dark nose; a bright
one with ``glow = true`` gets a halo drawn behind the sprite, so it shines on the sky.
"""

import math

import numpy as np

from .core import (
    blank, blit, blit_outlined, color, COLORS, finish, hills, no_sign, on_ground, outline, scene, snow,
    sprite, STYLE
)
from .donkey import SLEIGH_PALETTE


REINDEER_COLORS = {"B": (150, 90, 40), "D": (70, 40, 15), "A": (230, 200, 150),
                   "M": (210, 160, 110), "W": (200, 150, 100), "E": (110, 65, 25),
                   "T": COLORS["white"], "k": (0, 0, 0), "w": COLORS["white"],
                   "o": (0, 0, 0), "S": (190, 150, 90), "R": (210, 20, 30),
                   "Y": (255, 170, 0)}

DARK_NOSE = "darkgrey"


def _palette(nose) -> dict:
    pal = dict(REINDEER_COLORS)
    pal["N"] = color(nose)
    return pal


def _halo(frame: np.ndarray, cx: float, cy: float, radius: float, nose) -> np.ndarray:
    """Add a soft glow of the nose's colour round (cx, cy), fading to nothing at ``radius``.
    Drawn before the sprites, so it shows only on what's behind them."""
    h, w = frame.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w]
    fade = np.clip(1 - np.hypot(xx - cx, yy - cy) / max(radius, 1), 0, 1) ** 1.5
    rgb = np.array(color(nose), dtype=float)
    frame[:] = np.clip(frame + (fade[..., None] * rgb * 0.8).astype(np.int32), 0, 255)
    return frame


# ---------------------------------------------------------------------------
# Standing in the snow: 20x15, facing right, the head a separate piece so it can nod
# ---------------------------------------------------------------------------

REINDEER_W, REINDEER_H = 20, 15

HEAD = (                          # rows 0-7, drawn over the body
    "...........A.A.A....",
    "...........AAAA.A.A.",
    ".............AAAAA..",
    "..............AA....",
    ".............BBBBB..",
    "............EBBBkBB.",
    ".............BBBBBNN",
    ".............BBBMMNN",
)

BODY = (                          # rows 8-14
    "...BBBBBBBBBBBBB....",
    "..TBBBBBBBBBBBBB....",
    "..TBBBBBBBBBBBB.....",
    "...WWWWWWWWWWWW.....",
    "...BB..BB...BB..BB..",
    "...BB..BB...BB..BB..",
    "...DD..DD...DD..DD..",
)

HEAD_DROP = {"up": 0, "nod": 1, "down": 3}    # rows the head sinks (down: hanging it)


def reindeer_sprite(pose: str = "up", nose=DARK_NOSE) -> np.ndarray:
    """The standing reindeer, REINDEER_W wide, ``pose`` up, nod or down (head hung)."""
    if pose not in HEAD_DROP:
        raise ValueError(f"unknown pose {pose!r} (known: {', '.join(HEAD_DROP)})")
    drop = HEAD_DROP[pose]
    pal = _palette(nose)
    out = sprite(["." * REINDEER_W] * len(HEAD) + list(BODY), pal)
    head = sprite(HEAD, pal)
    if drop > 1:                       # hung over the chest: a dark edge keeps it apart
        head, x, y = outline(head), -1, drop - 1
    else:
        x, y = 0, drop
    sh, sw = head.shape[:2]
    for dy in range(sh):
        for dx in range(sw):
            if head[dy, dx, 3] and 0 <= x + dx < REINDEER_W and 0 <= y + dy < REINDEER_H:
                out[y + dy, x + dx] = head[dy, dx]
    return out


def _nose_at(pose: str):
    """(x, y) of the middle of the standing reindeer's nose, relative to the sprite."""
    return 18.5, 6.5 + HEAD_DROP[pose]


@scene(step="beat", beats_per_frame=1)
def reindeer(width, height, nose=DARK_NOSE, glow=False, poses=("up", "nod"), flakes=True,
             style=STYLE):
    """A reindeer standing in the snow on the hills, one frame per pose (up, nod, down).
    With ``glow`` its nose shines, the halo pulsing bigger and smaller frame by frame."""
    frames = []
    poses = list(poses) or ["up"]
    x = (width - REINDEER_W) // 2
    y = on_ground(height, REINDEER_H)
    for t, pose in enumerate(poses):
        f = hills(width, height, style=style)
        if flakes:
            snow(f, t, len(poses), style=style)
        if glow:
            nx, ny = _nose_at(pose)
            _halo(f, x + nx, y + ny, 9 if t % 2 == 0 else 6, nose)
        blit_outlined(f, reindeer_sprite(pose, nose), x, y)
        frames.append(f)
    return finish(frames)


# ---------------------------------------------------------------------------
# The face, close up: 20x18, antlers, ears, eyes, a big round nose
# ---------------------------------------------------------------------------

FACE = (
    ".AA..AA......AA..AA.",
    ".AA..AA......AA..AA.",
    "..AAAA........AAAA..",
    "...AA..........AA...",
    "...AAA........AAA...",
    "EEE.AAABBBBBBAAA.EEE",
    ".EEEBBBBBBBBBBBBEEE.",
    "....BBBBBBBBBBBB....",
    "....BBwwBBBBwwBB....",
    "....BBwkBBBBkwBB....",
    ".....BBBBBBBBBB.....",
    ".....BBBBBBBBBB.....",
    "......BMMMMMMB......",
    "......MMMNNMMM......",
    ".....MMMNNNNMMM.....",
    ".....MMMNNNNMMM.....",
    "......MMMNNMMM......",
    ".......MMMMMM.......",
)

FACE_W, FACE_H = len(FACE[0]), len(FACE)


def face_sprite(nose=DARK_NOSE, blink=False, shine=False) -> np.ndarray:
    art = [list(r) for r in FACE]
    if blink:
        for x in (6, 7, 12, 13):
            art[8][x] = "B"
            art[9][x] = "k"
    if shine:                                   # a white glint on the nose
        art[14][9] = "w"
    return sprite(["".join(r) for r in art], _palette(nose))


@scene(step="beat", beats_per_frame=1)
def reindeer_face(width, height, nose=DARK_NOSE, glow=False, blink=True):
    """The reindeer's face close up. Four frames: the nose shining (and with ``glow`` a halo
    swelling round it), and a blink on the last frame when ``blink``."""
    x = (width - FACE_W) // 2
    y = max(0, (height - FACE_H) // 2)
    nx, ny = x + 9.5, y + 14.5
    frames = []
    for t in range(4):
        f = blank(width, height)
        if glow:
            _halo(f, nx, ny, (8, 11, 14, 11)[t], nose)
        blit(f, face_sprite(nose, blink=blink and t == 3, shine=glow and t % 2 == 1), x, y)
        frames.append(f)
    return finish(frames)


# ---------------------------------------------------------------------------
# A row of heads: 8x10 each with a neck down to the bottom of the grid
# ---------------------------------------------------------------------------

HEAD_FRONT = (
    "A.A..A.A",
    "AAA..AAA",
    ".AA..AA.",
    "EBBBBBBE",
    ".BkBBkB.",
    ".BBBBBB.",
    "..MMMM..",
    ".MMNNMM.",
    ".MMNNMM.",
    "..MMMM..",
)

LAUGH = (".MooooM.", "..MMMM..")         # the bottom row swapped for an open mouth

HEAD_FRONT_W = len(HEAD_FRONT[0])


def head_sprite(nose=DARK_NOSE, laugh=False) -> np.ndarray:
    art = list(HEAD_FRONT)
    if laugh:
        art = art[:-1] + list(LAUGH)
    return sprite(art, _palette(nose))


@scene(step="beat", beats_per_frame=1)
def reindeer_row(width, height, nose=DARK_NOSE, laugh=False, ban=False, flakes=False):
    """Reindeer heads side by side (as many as fit), bobbing in turn: two frames.
    ``laugh`` opens their mouths on the second frame, ``ban`` puts a red 'no' sign over them
    on the second frame."""
    n = max(1, (width + 1) // (HEAD_FRONT_W + 1))
    gap = (width - n * HEAD_FRONT_W) // (n + 1)
    left = (width - n * HEAD_FRONT_W - (n - 1) * gap) // 2
    top = max(0, (height - len(HEAD_FRONT) - 4) // 2)
    neck = np.zeros((height, 4, 4), dtype=np.int32)
    neck[..., :3], neck[..., 3] = REINDEER_COLORS["B"], 1
    frames = []
    for t in range(2):
        f = blank(width, height)
        if flakes:
            snow(f, t, 2, style="night")
        for i in range(n):
            x = left + i * (HEAD_FRONT_W + gap)
            y = top + (1 if (i + t) % 2 else 0)
            blit(f, neck, x + 2, y + len(HEAD_FRONT) - 2)
            blit(f, head_sprite(nose, laugh=laugh and t == 1), x, y)
        if ban and t == 1:
            no_sign(f)
        frames.append(f)
    return finish(frames)


# ---------------------------------------------------------------------------
# The nose itself, glowing
# ---------------------------------------------------------------------------

@scene(step="beat", beats_per_frame=0.5)
def glow(width, height, nose="red", radius=5, rays=True):
    """A round nose in the middle of the grid, glowing: a halo and (with ``rays``) eight
    rays that grow and shrink over four frames. A small ``radius`` (1 or 2) with no rays is a
    light blinking in the dark."""
    cx, cy = (width - 1) / 2, (height - 1) / 2
    yy, xx = np.mgrid[0:height, 0:width]
    d = np.hypot(xx - cx, yy - cy)
    rgb = np.array(color(nose), dtype=float)
    bright = np.clip(rgb * 1.25 + 30, 0, 255)
    frames = []
    for t in range(4):
        f = blank(width, height)
        swell = (0, 1, 2, 1)[t]
        _halo(f, cx, cy, radius + 3 + 2 * swell, nose)
        if rays:
            reach = radius + 3 + 2 * swell
            for k in range(8):
                a = k * math.pi / 4 + (math.pi / 8 if t % 2 else 0)
                for r in np.arange(radius + 1.5, reach + 0.5, 0.5):
                    x, y = int(round(cx + r * math.cos(a))), int(round(cy + r * math.sin(a)))
                    if 0 <= x < width and 0 <= y < height:
                        f[y, x] = (rgb * (1 - 0.5 * (r - radius) / max(reach - radius, 1))
                                   ).astype(np.int32)
        disk = d <= radius + 0.3
        f[disk] = (rgb if t % 2 == 0 or radius > 2 else bright).astype(np.int32)
        if radius > 2:
            f[d <= radius * 0.6] = bright.astype(np.int32)
            hx, hy = int(round(cx - radius / 2)), int(round(cy - radius / 2))
            f[hy:hy + 2, hx:hx + 2] = COLORS["white"]
        frames.append(f)
    return finish(frames)


# ---------------------------------------------------------------------------
# The sleigh team across the night sky
# ---------------------------------------------------------------------------

FLYER_TOP = (                     # 13 wide: antlers, a 5x4 head, neck, a 4-row body, belly
    ".........A.A.",
    ".........AAA.",
    "..........A..",
    "........EBBB.",
    "........BBkBB",
    "........BBBNN",
    ".......BBBBNN",
    "......BBB....",
    "TBBBBBBBB....",
    ".BBBBBBBB....",
    ".BBBBBBBB....",
    "..WWWWWW.....",
)

FLYER_LEGS = {                    # 3 rows: stretched out mid-leap, or tucked under
    "out": (".BB.....BB...",
            "BB.......BB..",
            "D.........D.."),
    "in": ("..BB..BB.....",
           "...BB..BB....",
           "....D...D...."),
}

FLYER = {legs: FLYER_TOP + rows for legs, rows in FLYER_LEGS.items()}

FLYER_W, FLYER_H = len(FLYER_TOP[0]), len(FLYER["out"])

# 13x15: Santa (the Dominick show's 6x7 head, hat, fur brim, eyes, beard) sitting at the back
# of the sleigh with a present in front, the runner curling up at the front
SANTA_SLEIGH = (
    "..RRRRW......",
    ".RRRRRR......",
    ".WWWWWW......",
    ".SeSSeS......",
    ".WSSSSW......",
    ".WWWWWW.GGYGG",
    "..WWWW..YYYYY",
    "RRRRRRR.GGYGG",
    "RRRRRRRRRRRRR",
    "YYYYYYYYYYYYY",
    "RRRRRRRRRRRRR",
    ".RRRRRRRRRRR.",
    "..RRRRRRRRR..",
    "..Y.......Y.Y",
    "YYYYYYYYYYYY.",
)

SLEIGH_W = len(SANTA_SLEIGH[0])
REIN_ROW = 9                      # the rein runs from the sleigh's gold trim to the chest


def _stars(frame: np.ndarray, t: int, n: int, shift: int = 0, seed: int = 5) -> np.ndarray:
    """Twinkling stars on what's still black, repeating every ``width`` columns of ``shift``."""
    h, w = frame.shape[:2]
    rng = np.random.default_rng(seed)
    for i in range(max(8, w // 2)):
        x, y = (int(rng.integers(0, w)) - shift) % w, int(rng.integers(0, h - 3))
        if (i + t) % 3 == 0 and not frame[y, x].any():
            frame[y, x] = COLORS["white"] if i % 2 else COLORS["yellow"]
    return frame


@scene(step="fps", fps=10)
def flight(width, height, nose=DARK_NOSE, lead=None, cross=False, n=None):
    """Santa's sleigh pulled by reindeer flying over the stars. In place it bobs while the stars
    stream past (loops every ``width`` frames); ``cross = True`` flies it once across the
    grid on a wave (pair with ``once = true``). ``lead`` is the front reindeer's nose
    (default the same as the others). ``n`` reindeer, default as many as fit in place
    (two when crossing)."""
    lead = lead or nose
    pitch = FLYER_W + 1
    if n is None:
        n = 2 if cross else max(1, (width - SLEIGH_W - 1) // pitch)
    team_w = SLEIGH_W + 1 + n * pitch - 1
    frames_n = width + team_w + 1 if cross else width   # crossing: off the left to off the right
    sleigh = sprite(SANTA_SLEIGH, SLEIGH_PALETTE)
    base_y = (height - FLYER_H) // 2
    frames = []
    for t in range(frames_n):
        f = blank(width, height)
        _stars(f, t, frames_n, shift=0 if cross else t)
        if cross:
            x0 = t - team_w
            wave = int(round(math.sin(2 * math.pi * t / max(frames_n / 2, 1))))
        else:
            x0 = (width - team_w) // 2
            wave = int(round(math.sin(2 * math.pi * t / width * 2)))
        y = base_y + wave
        blit_outlined(f, sleigh, x0, y)
        gx, gy = x0 + t % SLEIGH_W, y + REIN_ROW     # a glint running along the gold trim
        if 0 <= gx < width and 0 <= gy < height:
            f[gy, gx] = (255, 255, 230)
        rein = np.zeros((1, 1 + (n - 1) * pitch + 3, 4), dtype=np.int32)   # ends in the lead's chest
        rein[..., :3], rein[..., 3] = COLORS["gold"], 1
        blit(f, rein, x0 + SLEIGH_W, y + REIN_ROW)
        for i in range(n):
            legs = "out" if (t // 2 + i) % 2 == 0 else "in"
            pal = _palette(lead if i == n - 1 else nose)
            fx = x0 + SLEIGH_W + 1 + i * pitch
            blit_outlined(f, sprite(FLYER[legs], pal), fx, y)
        frames.append(f)
    return finish(frames)


# ---------------------------------------------------------------------------
# Fog, with a light shining through it
# ---------------------------------------------------------------------------

@scene(step="fps", fps=8)
def fog(width, height, nose="red", n=None):
    """Grey fog drifting past in two layers, a glowing light in the middle shining through
    it. Loops every ``width`` frames (``n`` overrides)."""
    n = n or width
    cx, cy = (width - 1) / 2, (height - 1) / 2
    xs = np.arange(width)
    ys = np.arange(height)[:, None]
    frames = []
    for t in range(n):
        f = blank(width, height)
        pulse = 7 + 2 * math.sin(2 * math.pi * t / n * 4)
        _halo(f, cx, cy, pulse, nose)
        f[int(cy):int(cy) + 2, int(cx):int(cx) + 2] = np.clip(
            np.array(color(nose)) * 1.2 + 30, 0, 255).astype(np.int32)
        u = 2 * math.pi * (xs + t * width / n) / width
        v = 2 * math.pi * (xs - 2 * t * width / n) / width
        near = 0.5 + 0.5 * np.sin(u + 0.5 * np.sin(2 * u))              # (width,)
        far = 0.5 + 0.5 * np.sin(2 * v + 1.0)
        band = (0.55 * near[None, :] * (0.5 + 0.5 * np.sin(ys * 0.7 + u[None, :]))
                + 0.45 * far[None, :] * (0.5 + 0.5 * np.cos(ys * 0.45 - v[None, :])))
        density = np.clip(band, 0, 1)[..., None]
        grey = np.array((80, 85, 95), dtype=float)
        f[:] = (f * (1 - 0.7 * density) + grey * density).astype(np.int32)
        frames.append(f)
    return finish(frames)
