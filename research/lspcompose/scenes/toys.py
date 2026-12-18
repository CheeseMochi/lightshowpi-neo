"""
Toys: a tin horn blowing notes, a toy drum with its sticks, a curly-haired doll, and a parade
of an elephant, a sailboat and a kiddie car.
"""

from .core import blank, blit, blit_outlined, COLORS, finish, on_ground, road, scene, solid, sprite
from .effects import NOTE


HORN = (                          # 16x6: mouthpiece on the left, a 2-row tube, the bell opening right
    "............YYYY",
    "..........YYYYYY",
    "RRYYYYYYYYYYYYLY",
    "RRYYYYYYYYYYYYLY",
    "..........YYYYYY",
    "............YYYY",
)

HORN_PALETTE = {"Y": (255, 170, 0), "R": (210, 20, 30), "L": (255, 240, 160)}


@scene(step="beat", beats_per_frame=0.5)
def toy_horn(width, height, colors=("pink", "gold", "purple")):
    """A tin horn blowing: notes burst out of the bell and float up and away (four frames)."""
    horn = sprite(HORN, HORN_PALETTE)
    hw = len(HORN[0])
    hx, hy = max(0, (width - hw - 12) // 2), height - len(HORN) - 2
    bell_x = hx + hw
    rise = max(2, (hy - 3) // 4)
    frames = []
    for t in range(4):
        f = blank(width, height)
        blit(f, horn, hx, hy)
        for k in range(2):                        # two notes half a loop apart, flying up and out
            age = (t + 2 * k) % 4
            x = bell_x + age * 3
            y = hy - 3 - age * rise
            blit(f, solid(NOTE, colors[(t // 2 + k) % len(colors)]), x, y)
        if t % 2 == 0:                            # the bell flashes on the beat
            f[hy + 1:hy + 5, bell_x - 1] = (255, 255, 255)
        frames.append(f)
    return finish(frames)


def _drum(width, height):
    f = blank(width, height)
    dw = min(16, width - 8)
    x0 = (width - dw) // 2
    top = height - 11
    f[top, x0 + 1:x0 + dw - 1] = COLORS["white"]                      # the head
    f[top + 1, x0:x0 + dw] = COLORS["white"]
    f[top + 2:top + 9, x0:x0 + dw] = COLORS["red"]                    # the shell
    for i in range(dw):                                               # a gold zigzag cord
        f[top + 3 + (2 if (i // 2) % 2 else 0) + (i % 2) * (1 if (i // 2) % 2 == 0 else -1),
          x0 + i] = COLORS["gold"]
    f[top + 9, x0:x0 + dw] = COLORS["white"]                          # the bottom rim
    return f, x0, dw, top


@scene(step="beat", beats_per_frame=0.5)
def toy_drum(width, height):
    """A toy drum, its two sticks taking turns to hit the head (two frames), a flash where
    each lands."""
    frames = []
    for t in range(2):
        f, x0, dw, top = _drum(width, height)
        for side in (0, 1):
            hit = side == t
            tip_x = x0 + (3 if side == 0 else dw - 4)
            tip_y = top - 1 if hit else top - 4
            out = -1 if side == 0 else 1
            for k in range(6):                    # the stick, slanting up and out
                x = tip_x + out * (k + (0 if hit else 1))
                y = tip_y - k // 2 - (0 if hit else k // 3)
                if 0 <= x < width and 0 <= y < height:
                    f[y, x] = COLORS["brown"]
            f[max(0, tip_y), tip_x] = COLORS["white"]
            if hit:                               # a little star where it lands
                for dx, dy in ((-1, -1), (1, -1), (0, -2)):
                    x, y = tip_x + dx, tip_y + dy
                    if 0 <= x < width and 0 <= y < height:
                        f[y, x] = COLORS["yellow"]
        frames.append(f)
    return finish(frames)


DOLL = (                          # 12x16: curly yellow hair, a pink dress, black shoes
    "..YY.YY.YY..",
    ".YYYYYYYYYY.",
    "YY.SSSSSS.YY",
    "Y.SSSSSSSS.Y",
    "YYSkSSSSkSYY",
    "Y.SSSSSSSS.Y",
    "YYSSSRRSSSYY",
    "...SSSSSS...",
    "....PPPP....",
    ".SPPPPPPPPS.",
    "S.PPPPPPPP.S",
    "..PPWPPWPP..",
    ".PPPPPPPPPP.",
    "PPPPPPPPPPPP",
    "...SS..SS...",
    "...KK..KK...",
)

DOLL_PALETTE = {"Y": (255, 200, 40), "S": (235, 160, 120), "k": (0, 0, 0), "R": (210, 20, 30),
                "P": (255, 70, 130), "W": (230, 230, 230), "K": (40, 40, 40)}


@scene(step="beat", beats_per_frame=1)
def toy_doll(width, height):
    """A curly-haired doll swaying side to side and blinking (two frames)."""
    frames = []
    for t in range(2):
        art = [list(r) for r in DOLL]
        if t == 1:
            art[4][3] = art[4][8] = "S"           # a blink
        spr = sprite(["".join(r) for r in art], DOLL_PALETTE)
        f = blank(width, height)
        blit(f, spr, (width - len(DOLL[0])) // 2 + (1 if t else -1), max(0, (height - len(DOLL)) // 2))
        frames.append(f)
    return finish(frames)


ELEPHANT = (                      # 13x9, facing right, trunk curling down
    "...GGGGG.....",
    ".GGGGGEEGG...",
    "GGGGGGEEGGG..",
    "GGGGGGEEGGkG.",
    "GGGGGGGGGGGGG",
    "GGGGGGGGGGG.G",
    "GGGGGGGGGGG.G",
    ".GG.GG.GG.GG.",
    ".GG.GG.GG.GG.",
)

BOAT = (                          # 12x9, a sailboat
    ".....M......",
    ".....MW.....",
    ".....MWW....",
    ".....MWWW...",
    ".....MWWWW..",
    ".....MWWWWW.",
    "RRRRRRRRRRRR",
    ".RRRRRRRRRR.",
    "..RRRRRRRR..",
)

CAR = (                           # 12x7, a kiddie car with a little driver's seat
    "...BB.......",
    "...BBBBBB...",
    ".BBBBBBBBBB.",
    "BBBBBBBBBBBL",
    "BBBBBBBBBBBB",
    ".KK.....KK..",
    ".KK.....KK..",
)

TOY_PALETTE = {"G": (130, 130, 145), "E": (95, 95, 110), "k": (0, 0, 0), "M": (120, 70, 30),
               "W": (230, 230, 230), "R": (210, 20, 30), "B": (30, 90, 230),
               "L": (255, 220, 60), "K": (40, 40, 40)}


@scene(step="fps", fps=12, once=True)
def toy_parade(width, height):
    """An elephant, a sailboat and a kiddie car rolling across the grid in a line, each
    bobbing, from off the left to off the right. Pair with ``once = true``."""
    toys = [sprite(a, TOY_PALETTE) for a in (CAR, BOAT, ELEPHANT)]   # the elephant leads
    gap = 3
    total = sum(s.shape[1] for s in toys) + gap * (len(toys) - 1)
    frames = []
    for t in range(width + total + 1):
        f = road(blank(width, height), "night")
        x = t - total
        for i, spr in enumerate(toys):
            bob = (t // 2 + i) % 2
            blit_outlined(f, spr, x, on_ground(height, spr.shape[0]) - bob)
            x += spr.shape[1] + gap
        frames.append(f)
    return finish(frames)
