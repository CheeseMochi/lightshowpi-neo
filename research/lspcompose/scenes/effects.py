"""
Effects and signs: a waving flag, a pinwheel, bobbing notes, ice glints, a hazard sign and
a turning police light.
"""

import math

import numpy as np

from .core import (
    blank, blit, color, COLORS, finish, ITALIA, scene, solid, text_sprite
)


NOTE = (
    "..NN",
    "..N.",
    "..N.",
    "NNN.",
    "NNN.",
)


@scene(step="fps", fps=10)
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


@scene(step="fps", fps=12)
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


@scene(step="fps", fps=8)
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


@scene(step="beat", beats_per_frame=0.5)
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


@scene(step="beat", beats_per_frame=1)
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


@scene(step="beat", beats_per_frame=0.5)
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
