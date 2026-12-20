"""
Winter magic for loud, dynamic songs: ice crystals that climb with a scale run, lightning and
bursting snowflakes for hits, an avalanche, falling icicles, flakes settling one a note, a
whirlwind, a snow globe with a skater, and a wizard.

Like ``train``, these step every quarter beat. Scenes for hits and runs are written to end in
black, so a stop in the music is a stop on the grid: give ``n`` the section's length in quarter
beats.
"""

import math

import numpy as np

from .core import blank, blit, blit_outlined, color, finish, scene, sprite
from .train import aurora, blizzard, ICE

RUN_COLORS = (ICE["deep"], ICE["blue"], ICE["cyan"], ICE["white"])


def _mix(colors, u):
    """The colour a share ``u`` (0-1) of the way along ``colors``."""
    rgb = np.array([color(c) for c in colors], dtype=float)
    i = min(max(u, 0), 1) * (len(rgb) - 1)
    k = min(int(i), len(rgb) - 2) if len(rgb) > 1 else 0
    return rgb[0] if len(rgb) == 1 else rgb[k] + (rgb[k + 1] - rgb[k]) * (i - k)


# ---------------------------------------------------------------------------
# Scale runs
# ---------------------------------------------------------------------------

@scene(step="beat", beats_per_frame=0.25)
def climb(width, height, notes=6, rest=1, hold=2, tail=0, shape="up", mirror=False, both=False,
          colors=RUN_COLORS):
    """Ice crystals shooting up one a note, sweeping from end to end: each taller than the last
    (``shape`` up), shorter (down), or up and back down (arc). ``rest`` black notes come first
    and ``tail`` black frames last; a note is ``hold`` frames. ``mirror`` sweeps right to left,
    ``both`` from the edges in to the middle."""
    if shape not in ("up", "down", "arc"):
        raise ValueError(f"climb shape must be up, down or arc, not {shape!r}")
    span = (width + 1) // 2 if both else width
    edges = np.round(np.linspace(0, span, notes + 1)).astype(int)
    levels = [(i + 1) / notes for i in range(notes)]
    if shape == "down":
        levels = levels[::-1]
    elif shape == "arc":
        top = (notes - 1) // 2
        levels = [1 - abs(i - top) / (notes * 0.75) for i in range(notes)]
    frames = [blank(width, height) for _ in range(int(rest * hold))]
    for k in range(notes):
        for s in range(hold):
            f = blank(width, height)
            for i in range(k + 1):
                a, b = edges[i], edges[i + 1]
                mid, half = (a + b - 1) / 2, (b - a) / 2
                tall = max(3, int(round(levels[i] * height)))
                fresh = i == k
                for x in range(a, b):
                    point = int(round(abs(x - mid) * (1.5 if half > 1 else 0)))
                    y0 = height - tall + point
                    for y in range(max(0, y0), height):
                        u = (height - y) / height
                        c = _mix(colors, u) * (1.0 if fresh else 0.6)
                        if x == a and b - a > 2:
                            c = c * 0.45                     # a facet's dark side
                        if fresh and (y <= y0 + 1 or (s == 0 and x == int(mid))):
                            c = np.array(ICE["white"])
                        f[y, x] = c.astype(np.int32)
            if both:
                f[:, width - span:] = np.where(f[:, width - span:].any(axis=2, keepdims=True),
                                               f[:, width - span:], f[:, :span][:, ::-1])
            elif mirror:
                f = f[:, ::-1].copy()
            frames.append(f)
    return finish(frames + [blank(width, height) for _ in range(tail)])


# ---------------------------------------------------------------------------
# Hits
# ---------------------------------------------------------------------------

def _bolt(frame, x, rng, c, thick=2, top=0, bottom=None, forks=2):
    """Jagged lightning from the top to the ground, with forks."""
    h, w = frame.shape[:2]
    bottom = h if bottom is None else bottom
    y, branch = top, []
    while y < bottom:
        step = int(rng.integers(2, 5))
        nx = x + int(rng.choice((-3, -2, 2, 3)))
        nx = min(max(nx, 2), w - 4)
        for j in range(step):
            if y + j < bottom:
                px = int(round(x + (nx - x) * j / step))
                frame[y + j, max(0, px):max(0, px) + thick] = c
        branch.append((x, y))
        x, y = nx, y + step
    for bx, by in branch[1:1 + forks]:
        side = int(rng.choice((-1, 1)))
        for j in range(5):
            px, py = bx + side * (j + 1), by + j
            if 0 <= px < w and py < bottom:
                frame[py, px] = np.array(c) * 0.7
    return frame


def flake_mask(width, height, radius, turn=0.0, cx=None, cy=None, thick=0.75):
    """A six-armed snowflake of ``radius``, turned by ``turn`` (1 = one arm on): (arms, d)."""
    cx = (width - 1) / 2 if cx is None else cx
    cy = (height - 1) / 2 if cy is None else cy
    yy, xx = np.mgrid[0:height, 0:width]
    dx, dy = xx - cx, yy - cy
    d = np.hypot(dx, dy)
    sector = math.pi / 3
    a = (np.arctan2(dy, dx) - turn * sector + sector / 2) % sector - sector / 2
    along, off = d * np.cos(a), np.abs(d * np.sin(a))
    mask = off <= thick
    for frac in (0.45, 0.75):                               # side branches, pointing outward
        start = radius * frac
        reach = radius * (0.27 if frac < 0.6 else 0.2)
        mask |= (np.abs(along - start - off) <= thick) & (off <= reach)
    return mask & (d <= radius), d


def _peaks(frame, c):
    h, w = frame.shape[:2]
    for x in range(w):
        y = h - 2 - int(3.5 * abs(math.sin(x * 0.31 + 0.6))) - (x * 7 % 3 == 0)
        frame[y:, x] = c
    return frame


@scene(step="beat", beats_per_frame=0.25)
def strike(width, height, kind="bolt", n=6, double=False, seed=1, where=0.5, lit=4):
    """One hit, then black: ``bolt`` (lightning over the peaks), ``flake`` (a snowflake bursting
    out of the middle and flying apart) or ``ring`` (an icy shock wave). It's brightest on the
    first frame and gone after ``lit`` frames of the ``n``. ``double`` adds a lighter echo half a
    beat later (a drum after the full band). ``where`` puts a bolt across the grid (0-1)."""
    if kind not in ("bolt", "flake", "ring"):
        raise ValueError(f"strike kind must be bolt, flake or ring, not {kind!r}")
    hits = (0, 2) if double else (0,)
    frames = []
    for t in range(n):
        f = blank(width, height)
        at = max(h for h in hits if h <= t)
        age, big = t - at, at == 0
        if age >= lit:
            frames.append(f)
            continue
        stage = min(3, int(age * 4 / lit))
        fade = (1.0, 0.75, 0.4, 0.18)[stage] * (1.0 if big else 0.7)
        if kind == "bolt":
            f[:] = (np.array((30, 35, 130)) * (fade if stage < 2 else fade * 0.5)).astype(np.int32)
            _peaks(f, (0, 0, 0))
            c = np.array(ICE["white"] if age == 0 else (170, 130, 255)) * fade
            for m in ((0,) if big else (1,)):               # the echo strikes elsewhere
                rng = np.random.default_rng(seed + m)
                x = int(((where + 0.42 * m) % 1.0) * (width - 8)) + 3
                _bolt(f, x, rng, c, thick=2 + (age == 0 and big), bottom=height - 2)
        else:
            top = max(width, height) / 2
            full = height * (0.62 if big else 0.42)
            if kind == "flake":
                if stage < 3:
                    mask, d = flake_mask(width, height, full, turn=0.5, thick=0.9)
                    f[mask] = (np.array(ICE["white"] if age == 0 else ICE["cyan"]) * fade
                               ).astype(np.int32)
                    f[d <= 2] = (np.array(ICE["white"]) * fade).astype(np.int32)
                rng = np.random.default_rng(seed)
                for i in range(70 if age else 0):           # the pieces
                    a, v = rng.uniform(0, 2 * math.pi), rng.uniform(0.5, 1.2)
                    r = full * 0.35 + age * v * top * 0.24
                    x = int(round((width - 1) / 2 + r * math.cos(a)))
                    y = int(round((height - 1) / 2 + r * math.sin(a) + 0.3 * age * age))
                    if 0 <= x < width and 0 <= y < height:
                        f[y, x] = (np.array(ICE["white"] if i % 2 else ICE["cyan"]) * fade
                                   ).astype(np.int32)
            else:
                yy, xx = np.mgrid[0:height, 0:width]
                d = np.hypot(xx - (width - 1) / 2, yy - (height - 1) / 2)
                r = (age * 0.7 + 1.5) * top * (0.45 if big else 0.36)
                f[d <= r * 0.8] = (np.array(ICE["deep"]) * fade).astype(np.int32)
                f[np.abs(d - r) <= 1.6] = (np.array(ICE["white"]) * fade).astype(np.int32)
                f[np.abs(d - r * 0.65) <= 1.0] = (np.array(ICE["violet"]) * fade).astype(np.int32)
                if age == 0:
                    f[d <= r * 0.45] = (np.array(ICE["white"]) * fade).astype(np.int32)
        frames.append(f)
    return finish(frames)


@scene(step="beat", beats_per_frame=0.25)
def avalanche(width, height, n=12, drops=3):
    """Snow crashing down a mountainside in ``drops`` jolts (one a beat with ``n`` = 4 x drops),
    tumbling boulders at its front, until the grid is buried on the last frames."""
    frames = []
    for t in range(n):
        f = blank(width, height)
        k = t // max(1, n // drops)
        s = (t % max(1, n // drops)) / max(1, n // drops)
        front = ((k + min(1.0, 0.7 + s)) / drops) ** 0.75     # share of the slope covered
        slope = [int(2 + x * (height - 5) / width) for x in range(width)]
        for x in range(width):
            f[slope[x]:, x] = (10, 20, 75)
            f[slope[x], x] = (90, 120, 200)
        edge = front * (width + 8)
        for x in range(width):
            deep = edge - x
            if deep <= 0:
                continue
            thick = min(deep * 0.9, 3 + front * height)
            wob = 1.3 * math.sin(x * 1.1 + t * 2.1)
            y0 = int(max(0, slope[x] - thick * front - wob))
            y1 = height if front > 0.6 else min(height, slope[x] + 1 + int(thick))
            for y in range(y0, y1):
                lump = math.sin(x * 0.9 - t * 1.7) + math.sin(y * 1.1 + x * 0.45 - t * 1.2)
                f[y, x] = ((200, 212, 238) if lump > 0.3 else (120, 158, 228) if lump > -0.8
                           else (50, 85, 190))
        rng = np.random.default_rng(t)
        for i in range(12):                                 # spray ahead of the front
            x = int(edge + rng.uniform(-4, 6))
            if 0 <= x < width:
                y = slope[x] - int(rng.uniform(0, 7))
                if 0 <= y < height:
                    f[y, x] = ICE["white"]
        frames.append(f)
    return finish(frames)


# ---------------------------------------------------------------------------
# Single notes
# ---------------------------------------------------------------------------

@scene(step="beat", beats_per_frame=0.25)
def icicles(width, height, notes=7, hold=4, n=None):
    """A row of icicles along the top. On each note the next one flashes, drops and shatters on
    the ground (``hold`` frames a note), until the row is bare."""
    n = n or notes * hold
    edges = np.round(np.linspace(0, width, notes + 1)).astype(int)
    lengths = [height * (0.62 - 0.36 * i / max(1, notes - 1)) for i in range(notes)]

    def icicle(f, i, drop, c, tip):
        a, b = edges[i], edges[i + 1] - 1
        mid, half = (a + b - 1) / 2, max(1.0, (b - a) / 2)
        tall = int(lengths[i])
        for y in range(tall):
            wide = half * (1 - y / tall)
            for x in range(a, b):
                if abs(x - mid) <= max(0.5, wide) and 0 <= y + drop < height - 1:
                    f[y + drop, x] = tip if y > tall * 0.55 or x == int(mid) else c
    frames = []
    for t in range(n):
        f = blank(width, height)
        k, s = t // hold, t % hold
        f[height - 1] = (40, 60, 130)
        for i in range(k + 1, notes):
            icicle(f, i, 0, (18, 55, 150), (50, 125, 215))
        if k < notes:
            mid = (edges[k] + edges[k + 1] - 2) / 2
            if s == 0:
                icicle(f, k, 0, ICE["cyan"], ICE["white"])
            elif s < hold - 2 or hold < 4 and s < hold - 1:
                icicle(f, k, int((height - lengths[k]) * 0.6), ICE["cyan"], ICE["white"])
            else:
                spread = (s - (hold - 3)) * 1.6
                for j in range(-3, 4):
                    x = int(round(mid + j * spread * 0.7))
                    y = height - 2 - int(abs(math.sin(j * 1.7)) * 4 * (1.3 if s == hold - 2 else .7))
                    if 0 <= x < width:
                        f[y, x] = ICE["white"] if s == hold - 2 else ICE["cyan"]
        frames.append(f)
    return finish(frames)


SETTLE = (
    "X..X..X",
    ".X.X.X.",
    "..XXX..",
    "XXXWXXX",
    "..XXX..",
    ".X.X.X.",
    "X..X..X",
)


@scene(step="beat", beats_per_frame=0.25)
def settle(width, height, notes=8, hold=4, n=None, falling=True):
    """Big snowflakes lighting up one a note, stepping down the grid as the melody falls (or up
    with ``falling = false``); each stays and dims as the next one lands."""
    n = n or notes * hold
    frames = []
    for t in range(n):
        f = blank(width, height)
        now = min(t // hold, notes - 1)
        for i in range(now + 1):
            u = i / max(1, notes - 1)
            x = int(round(u * (width - 7)))
            y = int(round((u if falling else 1 - u) * (height - 7)))
            age = t - i * hold
            level = max(0.12, (1.0, 0.8, 0.62, 0.5)[min(age, 3)] - max(0, age - 3) * 0.045)
            spr = sprite(SETTLE, {"X": tuple(np.array(ICE["cyan"]) * level),
                                  "W": tuple(np.array(ICE["white"]) * level)})
            blit(f, spr, x, y)
        frames.append(f)
    return finish(frames)


# ---------------------------------------------------------------------------
# Full-power and crescendo
# ---------------------------------------------------------------------------

@scene(step="beat", beats_per_frame=0.25)
def big_flake(width, height, n=32, turns=1, colors=("cyan", "violet", "blue"), grow=False):
    """One huge snowflake turning and punching outward on every beat, rings of colour running
    out along its arms. It turns ``turns`` arms in ``n`` frames, which loops. ``grow`` swells
    it from half size to past the edges over the ``n`` frames, landing with a flash, for a held note."""
    rgb = [np.array(ICE[c] if c in ICE else color(c), dtype=float) for c in colors]
    base = height * 0.56
    frames = []
    for t in range(n):
        f = blank(width, height)
        punch = (1.0, 0.55, 0.2, 0.0)[t % 4]
        r = base * (0.45 + 1.1 * (t / max(1, n - 1)) ** 1.2) if grow else base + 2.5 * punch
        mask, d = flake_mask(width, height, r, turn=turns * t / n, thick=min(0.85, 0.35 + r / 14))
        if grow and t < 6:                                  # it lands with a flash of light
            shine = np.clip(1.25 - d / (width * 0.6), 0, 1)[..., None] * (1 - t / 6)
            f[:] = (np.array(ICE["cyan"]) * shine).astype(np.int32)
        band = ((d / 3.5 - t * 0.5) % len(rgb)).astype(int) % len(rgb)
        f[mask] = np.array(rgb)[band][mask].astype(np.int32)
        f[mask & (d > r - 2.2)] = ICE["white"]
        f[d <= 1.6 + 1.2 * punch] = ICE["white"]
        blizzard(f, t, n, count=12, laps=1, colors=((120, 150, 220), (25, 40, 110)), streak=1)
        frames.append(f)
    return finish(frames)


@scene(step="beat", beats_per_frame=0.25)
def whirlwind(width, height, n=32, hits=(), seed=4):
    """A snow tornado swaying across the grid, its bands racing round. On each frame number in
    ``hits`` lightning strikes beside it."""
    frames = []
    for t in range(n):
        f = blank(width, height)
        since = min([t - h for h in hits if h <= t] or [99])
        if since < 3:
            flash = (1.0, 0.55, 0.25)[since]
            f[:] = (np.array((45, 25, 130)) * flash).astype(np.int32)
        sway = math.sin(2 * math.pi * t / 16) * width * 0.16
        for y in range(height - 1):
            u = y / (height - 1)
            half = 1.2 + (1 - u) ** 1.3 * width * 0.36
            cx = (width - 1) / 2 + sway * (1 - 0.4 * u) + 1.2 * math.sin(u * 7 + t * 0.8)
            for x in range(max(0, int(cx - half)), min(width, int(cx + half) + 2)):
                v = (x - cx) / half
                if abs(v) > 1:
                    continue
                turn = math.asin(v) / math.pi
                band = (turn * 2.2 + y * 0.31 - t * 0.28) % 1.0
                c = (ICE["white"] if band < 0.22 else ICE["cyan"] if band < 0.4
                     else ICE["blue"] if band < 0.65 else (10, 22, 80))
                f[y, x] = (np.array(c) * (1.0 - 0.35 * abs(v))).astype(np.int32)
        rng = np.random.default_rng(seed)
        for i in range(18):                                 # snow thrown round the foot
            a = rng.uniform(0, 2 * math.pi) + t * 0.5
            r = rng.uniform(4, width * 0.55)
            x = int(round((width - 1) / 2 + sway * 0.6 + r * math.cos(a)))
            y = int(round(height - 2 - abs(math.sin(a * 0.5)) * 6 * rng.uniform(0.2, 1)))
            if 0 <= x < width and not f[y, x].any():
                f[y, x] = ICE["cyan"] if i % 2 else ICE["white"]
        f[height - 1] = (60, 85, 170)
        if since < 2:
            rng = np.random.default_rng(seed + t - since)
            x = 3 if (hits.index(t - since) % 2 == 0) else width - 6
            _bolt(f, x, rng, ICE["white"] if since == 0 else (170, 130, 255), thick=2,
                  bottom=height - 1, forks=1)
        frames.append(f)
    return finish(frames)


# ---------------------------------------------------------------------------
# The calm: a snow globe with a skater
# ---------------------------------------------------------------------------

SKATER = {
    "wide": ("...HH...", "...SS...", "SRRRRRRS", "...RR...", "..RRRR..", ".RRRRRR.", "...S.S..",
             "...S..W."),
    "side": ("...HH...", "...SS...", "..RRRS..", "..SRR...", "..RRRR..", "..RRRRR.", "...SSSSW",
             "...W...."),
    "thin": ("..S..S..", "...HH...", "...SS...", "...RR...", "...RR...", "..RRRR..", "...SS...",
             "...WW..."),
    "back": ("...HH...", "...HH...", "SRRRRRRS", "...RR...", "..RRRR..", ".RRRRRR.", "..S.S...",
             ".W..S..."),
}
SKATER_PALETTE = {"H": (150, 80, 25), "S": (240, 165, 125), "R": (235, 25, 90),
                  "W": (225, 238, 255)}


@scene(step="beat", beats_per_frame=0.25)
def snowglobe(width, height, n=32, shake=0, poses=("wide", "side", "thin", "back")):
    """A snow globe with a skater twirling in it, a new pose each half beat, snow drifting down
    inside. For the last ``shake`` frames someone shakes it: it rattles and the snow flies."""
    unknown = [p for p in poses if p not in SKATER]
    if unknown:
        raise ValueError(f"unknown pose {unknown[0]!r} (known: {', '.join(SKATER)})")
    r = (height - 3) / 2
    yy, xx = np.mgrid[0:height, 0:width]
    frames = []
    for t in range(n):
        f = blank(width, height)
        wild = t >= n - shake
        jolt = (-2, 2)[t % 2] if wild else 0
        cx, cy = width // 2 - 0.5 + jolt, r
        d = np.hypot(xx - cx, yy - cy)
        inside = d <= r - 0.6
        f[inside] = (8, 18, 75)
        ice = int(cy + r * 0.62)
        f[inside & (yy >= ice)] = (70, 130, 215)
        f[(d > r - 0.7) & (d <= r + 0.4)] = (120, 190, 255)
        rng = np.random.default_rng(2)
        for i in range(34 if wild else 14):
            x0, y0 = rng.uniform(-r, r), rng.uniform(0, 2 * r)
            if wild:
                a = rng.uniform(0, 6.28) + t * 1.7
                px, py = cx + abs(x0) * math.cos(a), cy + abs(x0) * math.sin(a)
            else:
                px, py = cx + x0, (y0 + t * 2 * r * (1 + i % 2) / n) % (2 * r)
            x, y = int(round(px)), int(round(py))
            if 0 <= x < width and 0 <= y < ice and inside[y, x]:
                f[y, x] = ICE["white"]
        glide = int(round(1.6 * math.sin(2 * math.pi * t / 32)))
        spr = sprite(SKATER[poses[(t // 2) % len(poses)]], SKATER_PALETTE)
        blit(f, spr, int(cx - 3.5) + glide, ice - 7)
        f[int(cy - r * 0.6), int(cx - r * 0.55):int(cx - r * 0.55) + 2] = ICE["white"]   # a glint
        for k, half in enumerate((6, 7)):                   # the stand
            a, b = int(cx - half + 1), int(cx + half + 1)
            f[height - 2 + k, max(0, a):b] = (150, 75, 25) if k else (255, 165, 0)
        frames.append(f)
    return finish(frames)


# ---------------------------------------------------------------------------
# The wizard
# ---------------------------------------------------------------------------

WIZARD = (
    ".....PP......",
    "....PPP......",
    "....PGPP.....",
    "...PPPPP.....",
    "..PPPPPPP....",
    "GGGGGGGGGGG..",
    "..WSeSeSW....",
    "..WWSSSWW....",
    "..WWWWWWW....",
    ".PPWWWWWPPSS.",
    "PPPWWWWWPPSS.",
    "PPPPWWWPPP...",
    "PPGPWWWPGP...",
    ".PPPPWPPPP...",
    ".PPPPPPPPP...",
    ".PPGPPPGPPP..",
    "PPPPPPPPPPP..",
)
WIZARD_PALETTE = {"P": (95, 30, 215), "G": (255, 175, 0), "W": (215, 228, 255),
                  "S": (235, 155, 115), "e": (0, 60, 160)}
WIZARD_W, WIZARD_H = len(WIZARD[0]), len(WIZARD)


def _wizard(frame, x, y, orb=1.6, orb_color=(80, 195, 255)):
    """The wizard with his staff on the right; returns the orb's centre."""
    h, w = frame.shape[:2]
    blit_outlined(frame, sprite(WIZARD, WIZARD_PALETTE), x, y)
    sx = x + 11
    for yy in range(max(0, y + 4), min(h, y + WIZARD_H)):
        if 0 <= sx < w:
            frame[yy, sx] = (165, 95, 35)
    blit(frame, sprite(("SS", "SS"), WIZARD_PALETTE), sx - 1, y + 9)
    ox, oy = sx, y + 2
    gy, gx = np.mgrid[0:h, 0:w]
    d = np.hypot(gx - ox, gy - oy)
    frame[d <= orb + 0.6] = orb_color
    frame[d <= max(0.6, orb * 0.55)] = ICE["white"]
    return ox, oy


@scene(step="beat", beats_per_frame=0.25)
def wizard(width, height, n=32, spell="bolt", power=0.6):
    """A wizard in a pointed hat casting from his staff on every beat: ``bolt`` (lightning across
    the grid), ``snow`` (a spiral of snowflakes blowing out) or ``aurora`` (he raises the
    northern lights, hanging lower with more ``power``)."""
    if spell not in ("bolt", "snow", "aurora"):
        raise ValueError(f"wizard spell must be bolt, snow or aurora, not {spell!r}")
    x, y = 0, height - WIZARD_H
    frames = []
    for t in range(n):
        f = blank(width, height)
        beat, s = t // 4, t % 4
        ox, oy = x + 11, y + 2
        if spell == "aurora":
            aurora(f, t, n, power)
            f[:, :WIZARD_W - 2][f[:, :WIZARD_W - 2].any(axis=2)] //= 3
        elif spell == "snow":
            for i in range(44):                             # flakes spiralling out of the orb
                u = ((i / 44) + t / 16) % 1.0
                a = i * 2.4 + u * 4
                px = ox + u * (width - ox) * 1.15
                py = oy + 2 + u * 5 + math.sin(a) * u * height * 0.5
                xx, yy = int(round(px)), int(round(py))
                if ox < xx < width and 0 <= yy < height:
                    f[yy, xx] = ICE["white"] if i % 3 else ICE["cyan"]
        else:
            blizzard(f, t, n, count=14, laps=1, colors=((90, 110, 190), (25, 40, 110)), streak=1)
        _wizard(f, x, y - (s == 0), orb=(2.4, 1.9, 1.4, 1.6)[s],
                orb_color=((190, 150, 255), ICE["cyan"], ICE["blue"], ICE["blue"])[s])
        if spell == "bolt" and s < 3:
            rng = np.random.default_rng(beat)
            c = np.array(((225, 238, 255), (170, 130, 255), (70, 50, 190))[s])
            for b in range(2 if beat % 2 else 1):
                py, px = oy, ox + 2
                aim = rng.uniform(-0.2, 1.0) if b == 0 else rng.uniform(0.6, 1.4)
                while px < width:
                    step = int(rng.integers(2, 4))
                    ny = py + aim * step + rng.choice((-2.0, 2.0))
                    for j in range(step):
                        yy = int(round(py + (ny - py) * j / step))
                        if px + j < width:
                            f[max(0, yy):max(0, min(height, yy + 2)), px + j] = c
                    py, px = min(max(ny, 0), height - 2), px + step
        frames.append(f)
    return finish(frames)


@scene(step="beat", beats_per_frame=0.25)
def charge(width, height, n=48, dark=2):
    """A held note: the wizard's orb swells in the middle of the grid, pulling in snow and
    throbbing on the beat, until its light swallows everything; black for the last ``dark``
    frames."""
    cx, cy = (width - 1) / 2, (height - 1) / 2
    yy, xx = np.mgrid[0:height, 0:width]
    d = np.hypot(xx - cx, yy - cy)
    angle = np.arctan2(yy - cy, xx - cx)
    top = math.hypot(cx, cy) + 1
    frames = []
    live = max(1, n - dark)
    for t in range(n):
        f = blank(width, height)
        if t >= live:
            frames.append(f)
            continue
        u = t / max(1, live - 1)
        r = 1.5 + (top - 1.5) * u ** 1.6 + (1.2, 0.6, 0.0, 0.3)[t % 4]
        arms = np.sin(angle * 4 + d * 0.55 + t * 0.9)       # snow and light spiralling in
        pull = (arms > 0.72 - 0.35 * u) & (d > r)
        f[pull] = (np.array(ICE["blue"]) * (0.35 + 0.65 * u)).astype(np.int32)
        f[pull & (arms > 0.93)] = ICE["cyan"]
        ball = d <= r
        shade = np.clip(1 - d / max(r, 1), 0, 1)[..., None]
        swirl = (0.5 + 0.5 * np.sin(angle * 3 - d * 0.7 + t * 1.1))[..., None]
        body = (np.array(ICE["violet"]) * (1 - swirl) + np.array(ICE["cyan"]) * swirl)
        glow = body * (0.55 + 0.45 * u) + (np.array(ICE["white"]) - body) * shade ** 1.2
        f[ball] = glow[ball].astype(np.int32)
        f[(d <= r) & (d > r - 1)] = ICE["white"]
        frames.append(f)
    return finish(frames)


__all__ = ["RUN_COLORS", "SKATER", "WIZARD_W", "WIZARD_H", "flake_mask", "climb", "strike",
           "avalanche", "icicles", "settle", "big_flake", "whirlwind", "snowglobe", "wizard",
           "charge"]
