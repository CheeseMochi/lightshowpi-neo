"""
Simple starter animations for matrix shows, drawn with Pillow.

    python -m lspcompose.starters [folder] [width] [height]

writes snow.gif, rings.gif, candy.gif and twinkle.gif (27x18 by default) to
``research/animations/starters``. They are small on purpose: something to
assign while trying the Matrix tab, before you draw your own.
"""

import math
import os
import sys

import numpy as np

from .matrixshow import ANIMATIONS_DIR

STARTERS_DIR = os.path.join(ANIMATIONS_DIR, "starters")


def _save(frames, path, ms=120):
    from PIL import Image
    images = [Image.fromarray(f.astype(np.uint8), "RGB") for f in frames]
    images[0].save(path, save_all=True, append_images=images[1:], duration=ms, loop=0,
                   optimize=False, disposal=1)


def snow(w, h, n=12):
    """White flakes falling at two speeds."""
    rng = np.random.default_rng(7)
    flakes = [(int(x), int(y), 1 + (i % 2)) for i, (x, y) in
              enumerate(zip(rng.integers(0, w, w), rng.integers(0, h * 2, w)))]
    frames = []
    for t in range(n):
        f = np.zeros((h, w, 3))
        for x, y, speed in flakes:
            row = (y + t * speed * h // n) % (h * 2) - h // 2
            if 0 <= row < h:
                f[row, x] = (255, 255, 255) if speed == 2 else (140, 160, 200)
        frames.append(f)
    return frames


def rings(w, h, n=8):
    """Rings spreading from the centre, red and green."""
    yy, xx = np.mgrid[0:h, 0:w]
    r = np.hypot(xx - (w - 1) / 2, (yy - (h - 1) / 2) * 1.2)
    frames = []
    for t in range(n):
        phase = (r / 3.0 - t / n * 2) % 2
        f = np.zeros((h, w, 3))
        f[phase < 0.5] = (255, 0, 0)
        f[(phase >= 1) & (phase < 1.5)] = (0, 200, 0)
        frames.append(f)
    return frames


def candy(w, h, n=8):
    """Red and white diagonal stripes moving sideways."""
    yy, xx = np.mgrid[0:h, 0:w]
    frames = []
    for t in range(n):
        band = ((xx + yy + t) // 4) % 2
        f = np.where(band[..., None] == 0, (255, 0, 0), (255, 255, 255))
        frames.append(f)
    return frames


def twinkle(w, h, n=10):
    """Warm white stars fading in and out."""
    rng = np.random.default_rng(3)
    count = max(4, w * h // 12)
    xs, ys = rng.integers(0, w, count), rng.integers(0, h, count)
    phase = rng.random(count)
    frames = []
    for t in range(n):
        f = np.zeros((h, w, 3))
        level = 0.5 + 0.5 * np.sin(2 * math.pi * (phase + t / n))
        for x, y, v in zip(xs, ys, level):
            f[y, x] = np.maximum(f[y, x], np.array((255, 190, 90)) * v)
        frames.append(f)
    return frames


STARTERS = {"snow": snow, "rings": rings, "candy": candy, "twinkle": twinkle}


def write_all(folder=STARTERS_DIR, width=27, height=18):
    os.makedirs(folder, exist_ok=True)
    paths = []
    for name, draw in STARTERS.items():
        path = os.path.join(folder, name + ".gif")
        _save(draw(width, height), path)
        paths.append(path)
    return paths


if __name__ == "__main__":
    args = sys.argv[1:]
    for p in write_all(args[0] if args else STARTERS_DIR,
                       int(args[1]) if len(args) > 1 else 27, int(args[2]) if len(args) > 2 else 18):
        print(p)
