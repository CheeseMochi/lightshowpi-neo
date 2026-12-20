"""
Groove: a turning mirror ball, a stage of microphones under chasing spotlights, and a round
face that smiles, cries or pouts. Bright, beat-stepped and colourful, for soul and disco songs.
"""

import math

import numpy as np

from .core import blank, blit, color, COLORS, finish, no_sign, scene, sprite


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


# ---------------------------------------------------------------------------
# The singer: an afro and a mic, dancing. 14 wide, 17 tall, facing out; the parts are drawn
# separately so arms and legs can take poses.
# ---------------------------------------------------------------------------

PERFORMER_W, PERFORMER_H = 14, 17

HEAD = (                          # rows 0-6: afro, face with eyes, an open mouth, neck
    "....AAAAAA....",
    "...AAAAAAAAA..",
    "...AASSSSSAA..",
    "...AASkSkSAA..",
    "....ASSSSSA...",
    ".....SSRSS....",
    "......SSS.....",
)

HEAD_BACK = (                     # turned away mid-spin: all afro
    "....AAAAAA....",
    "...AAAAAAAAA..",
    "...AAAAAAAAA..",
    "...AAAAAAAAA..",
    "....AAAAAAA...",
    ".....AAAAA....",
    "......SSS.....",
)

TORSO = (                         # rows 7-10: vest, shirt, a gold belt
    ".....VPPPV....",
    ".....VPPPV....",
    ".....VPPPV....",
    ".....YYYYY....",
)

LEGS = {                          # rows 11-16: bell-bottoms
    "stand": (".....LL.LL....",
              ".....LL.LL....",
              ".....LL.LL....",
              "....LLL.LLL...",
              "....LLL.LLL...",
              "....KKK.KKK..."),
    "split": ("....LL...LL...",
              "...LL.....LL..",
              "...LL.....LL..",
              "..LLL.....LLL.",
              "..LLL.....LLL.",
              "..KKK.....KKK."),
    "cross": (".....LLLL.....",
              "......LL......",
              ".....LLLL.....",
              "....LLL.LL....",
              "....LLL.LLL...",
              "....KKK.KKK..."),
    "kick": (".....LL.LL....",
             ".....LL..LL...",
             ".....LL...LLL.",
             "....LLL....LLK",
             "....LLL.......",
             "....KKK......."),
}

# Arms: (x, y, part) pixels, P sleeve, S hand, M microphone
ARMS = {
    "sing": [(4, 8, "P"), (3, 9, "P"), (2, 10, "S"),                       # left arm down and out
             (10, 7, "P"), (11, 6, "P"), (11, 5, "S"), (10, 5, "M"), (10, 4, "M")],  # mic to mouth
    "point": [(4, 8, "P"), (4, 9, "P"), (3, 10, "S"), (2, 10, "M"), (2, 9, "M"),
              (10, 7, "P"), (11, 6, "P"), (12, 5, "P"), (12, 4, "S"), (13, 3, "S")],  # pointing up
    "spin": [(4, 7, "P"), (3, 7, "P"), (2, 7, "P"), (1, 7, "S"),
             (10, 7, "P"), (11, 7, "P"), (12, 7, "P"), (13, 7, "S"), (13, 6, "M")],  # arms out
    "kick": [(4, 7, "P"), (3, 6, "P"), (2, 5, "S"), (2, 4, "M"), (2, 3, "M"),   # mic held high
             (10, 8, "P"), (11, 9, "P"), (11, 10, "S")],
}

ARMS["turn"] = ARMS["spin"]

# pose: (legs, slide left/right, head turned away)
SINGER_POSES = {"sing": ("stand", 0, False), "point": ("split", -3, False),
                "spin": ("cross", 0, False), "turn": ("cross", 0, True),
                "kick": ("kick", 3, False)}

PERFORMER_PALETTE = {"A": (70, 40, 20), "S": (165, 100, 60), "k": (0, 0, 0), "R": (120, 20, 30),
                     "V": (150, 40, 200), "P": (255, 70, 130), "Y": (255, 170, 0),
                     "L": (230, 230, 230), "K": (255, 170, 0), "M": (170, 170, 185)}


def _performer(arms, legs, palette, bob=0, back=False) -> np.ndarray:
    art = [list(r) for r in (HEAD_BACK if back else HEAD) + TORSO + LEGS[legs]]
    for x, y, part in arms:
        if 0 <= y < len(art) and 0 <= x < PERFORMER_W:
            art[y][x] = part
    spr = sprite(["".join(r) for r in art], palette)
    if bob:
        spr = np.concatenate([np.zeros((bob, PERFORMER_W, 4), spr.dtype), spr[:-bob]])
    return spr


def _stage_floor(width, height, rgb, t):
    f = blank(width, height)
    cx = (width - 1) / 2
    for y in range(height - 1):                       # a soft spotlight cone from above
        half = 2 + 6 * y / height
        a, b = int(round(cx - half)), int(round(cx + half))
        f[y, max(0, a):min(width, b + 1)] = (rgb * (0.15 + 0.25 * y / height)).astype(np.int32)
    f[height - 1] = COLORS["darkgrey"]
    f[height - 1, max(0, int(cx) - 6):int(cx) + 8] = rgb.astype(np.int32) // 2
    return f


@scene(step="beat", beats_per_frame=1)
def dancer(width, height, poses=("sing", "point", "sing", "spin", "turn", "kick"),
           colors=GROOVE, palette=None):
    """A singer with an afro and a mic, dancing: one pose a frame (sing, point, spin, turn
    (facing away mid-spin), kick), sliding left and right
    under a spotlight that changes colour with each pose. ``palette`` overrides the outfit
    colours by letter (V vest, P shirt, L trousers, K shoes)."""
    pal = dict(PERFORMER_PALETTE)
    pal.update({k: color(v) for k, v in (palette or {}).items()})
    frames = []
    for t, pose in enumerate(poses or ["sing"]):
        if pose not in SINGER_POSES:
            raise ValueError(f"unknown pose {pose!r} (known: {', '.join(SINGER_POSES)})")
        rgb = np.array(color(colors[t % len(colors)]), dtype=float)
        f = _stage_floor(width, height, rgb, t)
        legs, slide, back = SINGER_POSES[pose]
        spr = _performer(ARMS[pose], legs, pal, back=back)
        blit(f, spr, (width - PERFORMER_W) // 2 + slide, max(0, height - 1 - PERFORMER_H))
        frames.append(f)
    return finish(frames)


# The bass player, waist up (27x18): closer in than the singer, so the bass is big enough to
# read. The neck is steel grey with dark frets and the hands stay where they are (only the
# fingers move): a skin-coloured neck with a hand sliding along it looks rude at this size.
BASSIST_W, BASSIST_H = 27, 18

BASSIST_HEAD = (                  # 15x9
    "....AAAAAAA....",
    "..AAAAAAAAAAA..",
    ".AAAAAAAAAAAAA.",
    ".AAASSSSSSSAAA.",
    "AAASSSSSSSSSAAA",
    "AAASkkSSSkkSAAA",
    ".AASSSSSSSSSAA.",
    "..ASSSWWWSSSA..",
    "....SSSSSSS....",
)

BASS_BODY = (                     # 11x7: two horns towards the neck, a pickup
    ".BBBB...BB.",
    "BBBBBBBBBB.",
    "BBBBWBBBB..",
    "BBBBWBBBBBB",
    "BBBBWBBBBBB",
    "BBBBBBBBBB.",
    ".BBBBB.BBB.",
)

BASS_HEADSTOCK = (                # 5x5: the body's colour, tuning pegs above and below
    ".W.W.",
    "BBBBB",
    "BBBBB",
    "BBBB.",
    "W.W..",
)

BASSIST_PALETTE = {"A": (95, 52, 22), "S": (190, 115, 70), "k": (0, 0, 0), "W": (230, 230, 230),
                   "B": (255, 90, 0), "V": (95, 25, 150), "P": (150, 60, 225),
                   "N": (120, 140, 165), "F": (35, 40, 55)}


def _bassist_frame(t) -> np.ndarray:
    pal = BASSIST_PALETTE
    spr = np.zeros((BASSIST_H, BASSIST_W, 4), dtype=np.int32)

    def box(x, y, w, h, part):
        spr[max(0, y):y + h, max(0, x):x + w] = (*pal[part], 1)

    def place(art, x, y, gap=True):                  # gap: a black edge, to lift it off the shirt
        pts = [(x + i, y + j, ch) for j, row in enumerate(art) for i, ch in enumerate(row)
               if ch != "."]
        for part in (("k", None) if gap else (None,)):
            for px, py, ch in pts:
                if part:
                    box(px - 1, py - 1, 3, 3, part)
                elif 0 <= px < BASSIST_W and 0 <= py < BASSIST_H:
                    box(px, py, 1, 1, ch)

    sway, nod = (0, 0, 1, 1)[t % 4], t % 2
    box(5, 10, 15, 8, "V")                           # the shirt, shoulders rising on the beat
    box(6 + sway, 9 + nod, 13, 2, "V")
    place(BASSIST_HEAD, 5 + sway, nod, gap=False)
    box(17, 14, 4, 3, "P")                           # the fretting arm, coming up from below
    neck = [(x, 13 - (x - 10) // 4) for x in range(10, 23)]
    for x, y in neck:
        box(x, y - 1, 1, 4, "k")
    place(BASS_BODY, 0, 11)
    for x, y in neck:
        box(x, y, 1, 2, "F" if x % 3 == 0 else "N")
    place(BASS_HEADSTOCK, 22, 8, gap=False)
    box(16, 14, 4, 1, "S")                           # fretting hand: fingers flat on the frets
    for x in (16, 18) if nod else (17, 19):
        box(x, 12, 1, 2, "S")
    box(4, 9 + nod, 4, 2, "P")                       # plucking arm from the shoulder, over the body
    box(2, 10 + nod, 4, 2, "P")
    box(3, 12, 4, 2, "S")
    box(4 if nod else 6, 14, 1, 1, "S")
    return spr


@scene(step="beat", beats_per_frame=0.5)
def bassist(width, height):
    """A bass player with an afro, from the waist up, nodding and swaying while the fingers
    pluck and fret a big orange bass (four frames)."""
    frames = []
    for t in range(4):
        f = blank(width, height)
        blit(f, _bassist_frame(t), (width - BASSIST_W) // 2, height - BASSIST_H)
        frames.append(f)
    return finish(frames)


@scene(step="beat", beats_per_frame=1)
def watching_eyes(width, height, looks=("left", "right", "up", "ahead", "blink"),
                  c=(60, 140, 255)):
    """Two big eyes glancing around (``looks``: left, right, up, ahead, blink), one a frame:
    watch out!"""
    cy = (height - 1) / 2
    ew = min(10, (width - 4) // 2)
    eh = min(10, height - 4)
    xs = (width // 2 - ew - 1, width // 2 + 1)
    yy, xx = np.mgrid[0:height, 0:width]
    frames = []
    for look in looks or ["ahead"]:
        f = blank(width, height)
        for x0 in xs:
            ecx = x0 + (ew - 1) / 2
            white = ((xx - ecx) / (ew / 2)) ** 2 + ((yy - cy) / (eh / 2)) ** 2 <= 1
            if look == "blink":
                f[int(cy), x0:x0 + ew] = COLORS["white"]
                continue
            f[white] = COLORS["white"]
            dx, dy = {"left": (-2, 0), "right": (2, 0), "up": (0, -2), "ahead": (0, 0)}[look]
            pcx, pcy = ecx + dx, cy + dy + (1 if look != "up" else 0)
            pupil = white & (np.hypot(xx - pcx, yy - pcy) <= 2.2)
            f[pupil] = color(c)
            f[white & (np.hypot(xx - pcx, yy - pcy) <= 1.0)] = (0, 0, 0)
            brow = int(cy - eh / 2) - 1
            if brow >= 0:
                f[brow, x0 + 1:x0 + ew - 1] = (120, 70, 30)
        frames.append(f)
    return finish(frames)
