"""
Christmas things: bells, presents, a tree (twinkling or going dark), hearts, a snowy town,
a present or door you can't have, a calendar page, a mug of coffee, Santa's list being
checked, and night (a moon and Z's) or day (a sun).
"""

import math

import numpy as np

from .core import (
    blank, blit, color, COLORS, finish, no_sign, scaled, scene, shear, snow, solid, sprite,
    text_sprite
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


@scene(step="beat", beats_per_frame=0.5)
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


@scene(step="beat", beats_per_frame=0.5)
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


@scene(step="beat", beats_per_frame=1)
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


@scene(step="fps", fps=6)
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


@scene(step="beat", beats_per_frame=0.5)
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


@scene(step="fps", fps=4, once=True)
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


@scene(step="fps", fps=4)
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


@scene(step="beat", beats_per_frame=1)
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
            no_sign(f)
        frames.append(f)
    return finish(frames)


@scene(step="beat", beats_per_frame=1)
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
            no_sign(f)
        frames.append(f)
    return finish(frames)


@scene(step="fps", fps=4, once=True)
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


@scene(step="beat", beats_per_frame=1)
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


CHECK = (                         # 4x3
    "...C",
    "C.C.",
    ".C..",
)


@scene(step="beat", beats_per_frame=1)
def checklist(width, height, lines=4):
    """Santa's list: a page of lines, ticked green one a frame, then checked again in gold
    (``2 * lines`` frames)."""
    lines = max(1, int(lines))
    pw = min(18, width - 4)
    px = (width - pw) // 2
    gap = max(3, (height - 3) // lines)
    top = max(1, (height - gap * lines) // 2 + 1)
    paper, ink = (200, 190, 150), (70, 60, 50)
    frames = []
    for t in range(2 * lines):
        f = blank(width, height)
        f[top - 1:top + gap * lines, px:px + pw] = paper
        for i in range(lines):
            y = top + i * gap
            f[y:y + 2, px + 1:px + 3] = ink                     # the box
            f[y + 1, px + 7:px + pw - 2] = ink                  # the line of writing
            done = t >= i if t < lines else True
            again = t >= lines and t - lines >= i
            if done:
                mark = solid(CHECK, "gold" if again else "green")
                blit(f, mark, px + 2, y - 1)
        frames.append(f)
    return finish(frames)


ZED = (
    "ZZZZ",
    "..Z.",
    ".Z..",
    "ZZZZ",
)


@scene(step="beat", beats_per_frame=1)
def sleeping(width, height, awake=False, n=4):
    """Night: a crescent moon with Z's drifting up from it (``n`` frames, loops). With
    ``awake`` it's day: a sun with its rays turning."""
    cx, cy = width / 3, height / 2
    yy, xx = np.mgrid[0:height, 0:width]
    frames = []
    for t in range(n):
        f = blank(width, height)
        if awake:
            sx, sy = (width - 1) / 2, (height - 1) / 2
            d = np.hypot(xx - sx, yy - sy)
            ang = np.arctan2(yy - sy, xx - sx)
            rays = (np.cos(8 * ang + 2 * math.pi * t / n) > 0.4) & (d > 6) & (d < min(width, height) / 2 + 3)
            f[rays] = COLORS["orange"]
            f[d <= 5.3] = COLORS["yellow"]
        else:
            moon = (np.hypot(xx - cx, yy - cy) <= 5) & (np.hypot(xx - cx - 2.5, yy - cy + 1.5) > 4.2)
            f[moon] = COLORS["gold"]
            for k in range(3):
                age = (t + k * n / 3) % n / n                     # 0..1 along the drift
                x = int(round(cx + 4 + age * (width - cx - 8)))
                y = int(round(cy - 2 - age * (height / 2 - 1)))
                blit(f, solid(ZED, (120, 170, 255) if k % 2 else "white"), x, y)
        frames.append(f)
    return finish(frames)
