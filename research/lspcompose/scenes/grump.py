"""
A green grump (the Grinch show): his face in poses, his eyes in the dark, his dog with one
antler and the loot sled.
"""

from typing import List

import numpy as np

from .core import (
    blank, blit, blit_outlined, border, COLORS, finish, hills, on_ground, road, scene, sky,
    snow, sprite
)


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


@scene(step="beat", beats_per_frame=1)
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
            border(f, "red")
        frames.append(f)
    return finish(frames)


@scene(step="beat", beats_per_frame=1)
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


@scene(step="beat", beats_per_frame=1)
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


@scene(step="fps", fps=10)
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
