"""
Groove: a turning mirror ball, a stage of microphones under chasing spotlights, and a round
face that smiles, cries or pouts. Bright, beat-stepped and colourful, for soul and disco songs.
"""

import math

import numpy as np

from .core import blank, color, COLORS, finish, no_sign, scene


GROOVE = ("pink", "gold", "purple", (0, 200, 255))


@scene(step="beat", beats_per_frame=0.5)
def disco_ball(width, height, n=8, colors=GROOVE):
    """A mirror ball hanging from the top, its facets glinting as it turns, throwing coloured
    spots that circle the grid (``n`` frames, loops)."""
    cols = [np.array(color(c)) for c in colors]
    r = max(3, min(width, height) // 4)
    cx, cy = (width - 1) / 2, r + 1.5
    yy, xx = np.mgrid[0:height, 0:width]
    d = np.hypot(xx - cx, yy - cy)
    ball = d <= r + 0.3
    reach = max(width, height)
    frames = []
    for t in range(n):
        f = blank(width, height)
        for j in range(14):                      # the spots, turning with the ball
            a = 2 * math.pi * (j / 14 + t / n)
            dist = r + 3 + (j * 7) % max(1, reach // 2 - r)
            x = int(round(cx + dist * math.cos(a)))
            y = int(round(cy + 0.75 * dist * math.sin(a)))
            if 0 <= x < width - 1 and 0 <= y < height - 1:
                f[y:y + 2, x:x + 2] = cols[j % len(cols)]
        f[:max(0, int(cy - r)), int(cx)] = COLORS["grey"]
        shade = ((xx // 2 + yy // 2 + t) % 4)
        silver = np.array([(90, 90, 105), (140, 140, 155), (190, 190, 205), (120, 120, 135)])
        f[ball] = silver[shade[ball]]
        glint = ball & (((xx * 3 + yy * 5 + t) % 8) == 0)
        f[glint] = (255, 255, 255)
        frames.append(f)
    return finish(frames)


@scene(step="beat", beats_per_frame=1)
def stage(width, height, mics=5, colors=GROOVE):
    """A row of microphones on stands on a stage, lit from above by coloured cones that chase:
    all on, every other one, the others, all on (four frames, a new colour each)."""
    mics = max(1, int(mics))
    xs = [int(round((i + 0.5) * width / mics)) for i in range(mics)]
    floor = height - 2
    head = max(2, height - 12)
    frames = []
    for t, pattern in enumerate(("all", "even", "odd", "all")):
        rgb = np.array(color(colors[t % len(colors)]), dtype=float)
        f = blank(width, height)
        f[floor:] = COLORS["darkgrey"]
        f[floor] = COLORS["grey"]
        for i, x in enumerate(xs):
            lit = pattern == "all" or (pattern == "even") == (i % 2 == 0)
            if not lit:
                continue
            for y in range(floor):                   # a cone widening towards the floor
                half = 0.5 + 2.6 * y / max(1, floor)
                a, b = int(round(x - half)), int(round(x + half))
                glow = 0.25 + 0.35 * y / max(1, floor)
                f[y, max(0, a):min(width, b + 1)] = (rgb * glow).astype(np.int32)
            f[floor, max(0, x - 3):min(width, x + 4)] = rgb.astype(np.int32)
        for x in xs:                                   # the stands, over the light
            f[head + 2:floor, x] = COLORS["grey"]
            f[floor - 1, max(0, x - 1):min(width, x + 2)] = COLORS["grey"]
            f[head:head + 2, max(0, x - 1):min(width, x + 1)] = (230, 230, 230)
            if head + 1 < height:
                f[head + 1, max(0, x - 1)] = (90, 90, 90)
        frames.append(f)
    return finish(frames)


MOODS = ("smile", "cry", "pout")


@scene(step="beat", beats_per_frame=1)
def smiley(width, height, mood="smile", ban=False, c="yellow"):
    """A round face: ``smile``, ``cry`` (tears running) or ``pout``. Two frames (a blink or the
    tears moving); ``ban`` puts a red 'no' sign over it on the second frame."""
    if mood not in MOODS:
        raise ValueError(f"unknown mood {mood!r} (known: {', '.join(MOODS)})")
    cx, cy = (width - 1) / 2, (height - 1) / 2
    r = min(7, (min(width, height) - 2) / 2)
    yy, xx = np.mgrid[0:height, 0:width]
    face = np.hypot(xx - cx, yy - cy) <= r
    ix, iy = int(round(cx)), int(round(cy))
    dark = (40, 20, 0)
    frames = []
    for t in range(2):
        f = blank(width, height)
        f[face] = color(c)
        ey = iy - 2
        for ex in (ix - 3, ix + 2):                    # eyes: 2x2, a blink on the smile's 2nd frame
            if mood == "smile" and t == 1:
                f[ey + 1, ex:ex + 2] = dark
            else:
                f[ey:ey + 2, ex:ex + 2] = dark
        if mood == "smile":
            f[iy + 3, ix - 2:ix + 3] = dark
            f[iy + 2, ix - 3] = f[iy + 2, ix + 3] = dark
        else:
            f[iy + 3, ix - 2:ix + 3] = dark            # a frown
            f[iy + 4, ix - 3] = f[iy + 4, ix + 3] = dark
            if mood == "pout":
                f[iy + 2:iy + 4, ix - 1:ix + 2] = COLORS["pink"]     # pushed-out lips
                f[ey - 2, ix - 4:ix - 2] = dark                     # cross eyebrows
                f[ey - 1, ix - 2] = dark
                f[ey - 2, ix + 3:ix + 5] = dark
                f[ey - 1, ix + 2] = dark
            else:
                for ex in (ix - 3, ix + 3):            # tears running down
                    ty = ey + 2 + 2 * t
                    f[ty:ty + 2, ex] = (60, 140, 255)
        if ban and t == 1:
            no_sign(f)
        frames.append(f)
    return finish(frames)
