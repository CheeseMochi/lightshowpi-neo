"""
The donkey (Dominick): trotting, kicking, dancing, in a derby, pulling Santa's sleigh.
"""

import numpy as np

from .core import (
    blit, blit_outlined, COLORS, finish, flip, GROUND, hills, ITALIA, on_ground, outline, road,
    scene, sky, snow, sprite, STYLE, style_of
)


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


DERBY = (
    "..KKK..",
    "..YYY..",
    "KKKKKKK",
)


DERBY_PALETTE = {"K": (110, 60, 20), "Y": (255, 170, 0)}


def _donkey(legs: str = "stand", style: str = STYLE) -> np.ndarray:
    """The donkey, DONKEY_W x DONKEY_H, facing right. ``legs``: stand, stride or kick."""
    art = DONKEY_KICK if legs == "kick" else list(DONKEY_TOP) + list(LEGS[legs])
    return sprite([r.ljust(DONKEY_W, ".") for r in art], style_of(style)["donkey"])


def donkey(legs: str = "stand", facing: str = "right", style: str = STYLE) -> np.ndarray:
    spr = _donkey(legs, style)
    return spr if facing == "right" else flip(spr)


def _put_donkey(frame, spr, x, y, style):
    return blit(frame, outline(spr, style_of(style)["outline"]), x - 1, y - 1)


def _donkey_x(width: int) -> int:
    return (width - DONKEY_W) // 2


@scene(step="fps", fps=8)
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
        _put_donkey(f, d[(t // 2) % 2], _donkey_x(width), on_ground(height, DONKEY_H) - bob, style)
        frames.append(f)
    return finish(frames)


@scene(step="beat", beats_per_frame=1)
def kick(width, height, style=STYLE):
    """The donkey kicking up its hind legs, one pose per frame (4 frames)."""
    frames = []
    x, y = _donkey_x(width), on_ground(height, DONKEY_H)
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


@scene(step="beat", beats_per_frame=1)
def dance(width, height, style=STYLE):
    """The donkey prancing and turning round on the beat (4 frames)."""
    frames = []
    for facing, legs in (("right", "stand"), ("right", "stride"),
                         ("left", "stand"), ("left", "stride")):
        f = road(sky(width, height, style), style)
        for i, x in enumerate(range(1, width, 6)):      # stage lights in flag colours
            f[0, x:x + 3] = COLORS[ITALIA[(i + (facing == "left")) % 3]]
        _put_donkey(f, donkey(legs, facing, style), _donkey_x(width), on_ground(height, DONKEY_H), style)
        frames.append(f)
    return finish(frames)


@scene(step="fps", fps=6)
def hearts(width, height, style=STYLE):
    """The donkey standing still while hearts float up around him (8 frames)."""
    n = 8
    heart = sprite(HEART, {"R": COLORS["pink"]})
    spots = [(0, 0), (width - 5, 3), (1, 5), (width - 6, 7)]
    frames = []
    for t in range(n):
        f = hills(width, height, style=style)
        _put_donkey(f, donkey("stand", style=style), _donkey_x(width), on_ground(height, DONKEY_H), style)
        for i, (x, phase) in enumerate(spots):
            y = height - GROUND - 5 - ((t * 2 + phase * 2) % (height + 2))
            blit_outlined(f, heart, x, y)
        frames.append(f)
    return finish(frames)


@scene(step="beat", beats_per_frame=1)
def derby(width, height, style=STYLE):
    """The donkey wearing a derby hat over his ears, tipping it on every beat (2 frames)."""
    hat = sprite(DERBY, DERBY_PALETTE)
    x, y = _donkey_x(width), on_ground(height, DONKEY_H)
    frames = []
    for tip in (0, 1):
        f = hills(width, height, style=style)
        _put_donkey(f, donkey("stand", style=style), x, y, style)
        blit_outlined(f, hat, x + 14 - tip, y + 1 - tip)
        frames.append(f)
    return finish(frames)


@scene(step="fps", fps=10, once=True)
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
        blit(f, legs[(t // 2) % 2], x + sw + gap - 1, on_ground(height, DONKEY_H) - 1)
        frames.append(f)
    return finish(frames)
