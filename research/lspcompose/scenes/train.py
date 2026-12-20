"""
A bullet train in a blizzard: from the side, head-on, its lit windows whipping past, braking
in a shower of sparks, and the whole train crossing a viaduct under the northern lights.

These scenes step every quarter beat (``beats_per_frame = 0.25``), so the motion stays locked to
the music. Give ``n`` the section's length in quarter beats when a scene has a beginning and an
end (``enter``, ``leave``, ``sizes``); otherwise they loop.
"""

import math

import numpy as np

from .core import blank, blit, blit_outlined, color, finish, flip, scene, sprite

ICE = {"deep": (8, 24, 110), "blue": (25, 85, 230), "cyan": (80, 195, 255),
       "white": (225, 238, 255), "violet": (120, 45, 225)}
LAMP = (255, 190, 60)
SNOW_NEAR, SNOW_FAR = (85, 120, 200), (22, 38, 95)        # dimmer than the silver train

TRAIN_PALETTE = {
    "T": (215, 228, 255), "B": (150, 170, 210), "L": (95, 115, 165), "D": (18, 30, 85),
    "S": (0, 70, 255), "C": (60, 215, 255), "Y": (255, 190, 50), "W": (255, 250, 215),
    "R": (255, 25, 25), "K": (70, 85, 130),
}

# The front of a bullet train, 22 x 11: lit windows, a raked windscreen (C), a blue swoosh (S)
# running down the long nose to the headlight (W)
NOSE = (
    "TTTTTTTTTT............",
    "BBBBBBBBBBTTT.........",
    "BBBBBBBBBBBBCCC.......",
    "BYYYBYYYBBBBCCCCC.....",
    "BYYYBYYYBBBBBBCCCCC...",
    "BBBBBBBBBBBBBBBBBBTT..",
    "SSSSSSSSBBBBBBBBBBBBT.",
    "SSSSSSSSSSSSSBBBBBBBWW",
    "BBBBBBBBSSSSSSSSSSSSWW",
    "LLLLLLLLLLLLLLLLLLLLL.",
    "DDDDDDDDDDDDDDDDDDD...",
)
COACH = (
    "TTTTTTTTTTTTT.",
    "BBBBBBBBBBBBBD",
    "BBBBBBBBBBBBBD",
    "BYYYBYYYBYYYBD",
    "BYYYBYYYBYYYBD",
    "BBBBBBBBBBBBBD",
    "SSSSSSSSSSSSSD",
    "SSSSSSSSSSSSSD",
    "BBBBBBBBBBBBBD",
    "LLLLLLLLLLLLLD",
    "DDDDDDDDDDDDD.",
)
NOSE_W, TRAIN_H = len(NOSE[0]), len(NOSE)


def bullet_sprite(coaches: int = 1) -> np.ndarray:
    """The whole train heading right: a tail (the nose turned round, with a red lamp), the
    ``coaches`` and the nose."""
    tail = flip(sprite([row.replace("W", "R") for row in NOSE], TRAIN_PALETTE))
    return np.concatenate([tail] + [sprite(COACH, TRAIN_PALETTE)] * coaches
                          + [sprite(NOSE, TRAIN_PALETTE)], axis=1)


def blizzard(frame, t, n, count=None, laps=3, seed=3, colors=None, streak=3, over=False):
    """Snow driven right to left across what's still black (or ``over`` everything), at frame
    ``t`` of an ``n``-frame loop: near flakes are longer, brighter and faster (``laps`` grid
    widths a loop)."""
    h, w = frame.shape[:2]
    rng = np.random.default_rng(seed)
    near, far = (color(c) for c in (colors or (ICE["white"], (45, 75, 165))))
    for i in range(count or max(10, w * h // 26)):
        x0, y0 = rng.integers(0, w), rng.integers(0, h)
        close = i % 2 == 0
        k = laps + (i % 3 if close else -1)
        u = t * max(k, 1) / n
        x = int(x0 - u * w)
        y = int(y0 + (t * 2 * h) // n if close else y0 + (t * h) // n) % h
        for j in range(streak if close else max(1, streak - 1)):
            xx = (x + j) % w
            if over or not frame[y, xx].any():
                frame[y, xx] = near if close and j == 0 else (far if not close else
                                                              tuple(c // 2 for c in near))
    return frame


def _spray(frame, x, y, kick, t):
    """A wave of snow peeling up off the plough at (x, y) and back over the train (behind it),
    with a bank of snow in front of the nose."""
    h, w = frame.shape[:2]
    for lane in range(5):
        for k in range(40):
            u = k / 39
            px = int(round(x + 3 + 2.5 * math.sin(u * math.pi) - u * (8 + 4 * lane)))
            py = int(round(y + 1 - math.sin(u * math.pi * 0.62) * (9 + 1.6 * lane) * kick))
            if (k // 2 + t * 3 + lane * 2) % 5 and 0 <= px < w and 0 <= py < h - 1:
                if not frame[py, px].any():
                    frame[py, px] = np.array(ICE["white"] if lane % 2 == 0 else ICE["cyan"]
                                             ) * (1 - 0.6 * u)
    for px in range(x + 1, w):                              # the drift it's cutting into
        top = h - 2 - int(round(2.2 * min(1, (px - x) / 3) + 0.8 * math.sin(px + t)))
        frame[max(0, top):h - 1, px] = (170, 195, 235)
    return frame


def _guideway(frame, t, speed=3):
    """A raised concrete track along the bottom, its lights and piers rushing past."""
    h, w = frame.shape[:2]
    for x in range(w):
        u = x + t * speed
        frame[h - 2, x] = ICE["white"] if u % 8 < 2 else (75, 90, 140)
        if u % 16 < 4:
            frame[h - 1, x] = (45, 55, 95)
    return frame


@scene(step="beat", beats_per_frame=0.25)
def train(width, height, n=32, enter=False, leave=False, plow=False, storm=1.0):
    """A bullet train tearing right through a blizzard, steady while the snow and the track rush
    by, its headlight flaring on every beat and a glint running back along it. The snow is
    dimmer than the train and keeps clear of it, so the shape always reads. ``enter`` slams it
    in from the left over the first beat and ``leave`` whips the whole train off the right over
    the last two (``n`` = the section in quarter beats). ``plow`` drives it through a drift, the
    snow peeling away from the nose, higher on each beat."""
    spr = bullet_sprite()
    length = spr.shape[1]
    tip, y = width - (8 if plow else 5), height - 2 - TRAIN_H
    frames = []
    for t in range(n):
        f = blank(width, height)
        nose = tip                                          # where the nose ends
        if enter and t < 4:
            nose = (-2, 8, 16, tip - 1)[t]
        if leave and t >= n - 8:
            k = t - (n - 8) + 1
            nose = tip + int(round(k * k * (length + width - tip) / 60))
        _guideway(f, t)
        for dx in range(1, width):                          # the beam, widening and fading
            xx = nose + dx
            if 0 <= xx < width:
                half = dx // 3
                glow = np.array(LAMP) * max(0.12, 0.95 - dx * 0.07) * (1, 0.85, 0.65, 0.55)[t % 4]
                f[max(0, y + 7 - half):min(height - 2, y + 9 + half), xx] = glow.astype(np.int32)
        x0 = nose - length + 1
        blit_outlined(f, spr, x0, y)
        gleam = nose - 12 - (t * 4) % (width + 8)           # a glint along the roof and flank
        for dy, dx in ((0, 0), (1, 1), (2, 2), (5, 5), (6, 6)):
            for xx in (gleam - dx, gleam - dx + 1):
                if max(0, x0 + 12) <= xx < min(width, nose - 11):
                    f[y + dy, xx] = (255, 255, 255)
        if plow:
            _spray(f, nose, height - 3, (1.0, 0.85, 0.65, 0.5)[t % 4], t)
        laps = max(1, round(3 * n / 32))
        snow = blizzard(blank(width, height), t, n, count=int(width * height / 22 * storm),
                        laps=laps, colors=(SNOW_NEAR, SNOW_FAR))
        near = f.any(axis=2)                                # keep a dark edge round the train
        near = near | np.roll(near, 1, 0) | np.roll(near, -1, 0)
        f = np.where(near[..., None], f, snow)
        frames.append(f)
    return finish(frames)


# ---------------------------------------------------------------------------
# Head-on
# ---------------------------------------------------------------------------

def _front(frame, r, cx=None, lamp=1.0):
    """The bullet train head-on, ``r`` half its width: a low dome, a small windscreen high up,
    the long nose pointing at you and a slanted headlight either side. Under 2 only its light
    shows."""
    h, w = frame.shape[:2]
    cx = (w - 1) / 2 if cx is None else cx
    horizon = h * 0.42
    depth = min(1.0, r / 7.0)
    cy = horizon + (h * 0.5 - horizon) * depth
    yy, xx = np.mgrid[0:h, 0:w]
    dx, dy = np.abs(xx - cx), yy - cy
    lit = (np.array(TRAIN_PALETTE["W"]) * lamp).astype(np.int32)
    # a headlight runs from (0.42, 0.22) up and out to (0.82, -0.12), in units of r
    ax, ay, bx, by = 0.42 * r, 0.22 * r, 0.82 * r, -0.12 * r
    along = np.clip(((dx - ax) * (bx - ax) + (dy - ay) * (by - ay))
                    / ((bx - ax) ** 2 + (by - ay) ** 2 + 1e-9), 0, 1)
    near = np.hypot(dx - ax - along * (bx - ax), dy - ay - along * (by - ay))
    fade = np.clip(1 - near / (2.5 + r * 1.4), 0, 1)[..., None] ** 1.5
    frame[:] = np.maximum(frame, (np.array((200, 120, 30)) * fade * lamp).astype(np.int32))
    if r < 2:
        frame[np.hypot(dx, dy) <= 0.8 + 0.3 * r] = lit
        return frame
    pal = TRAIN_PALETTE
    top, foot = -1.15 * r, 0.95 * r
    drop = np.clip((dy - top) / (foot - top), 0, 1)
    wide = r * np.minimum(1.0, 1.18 * np.sqrt(np.clip(1 - (1 - drop) ** 2, 0, 1)))
    wide = np.where(drop > 0.85, wide * (1 - (drop - 0.85) * 1.2), wide)
    body = (dy >= top) & (dy <= foot) & (dx <= wide)
    frame[body] = pal["B"]
    frame[body & (dx > wide - max(1.0, r * 0.14))] = pal["T"]
    frame[body & (dy > 0.45 * r)] = pal["S"]                # the blue band round the bottom
    frame[body & (dy > 0.74 * r)] = pal["D"]
    nose = np.hypot(dx / 0.40, (dy - 0.34 * r) / 0.46) / r  # the tip, catching the light
    frame[nose <= 1.0] = pal["B"]
    frame[nose <= 0.72] = pal["T"]
    glass = (dy > -0.88 * r) & (dy < -0.28 * r) & (dx < 0.30 * r + (dy + 0.88 * r) * 0.42)
    frame[glass] = pal["C"]
    frame[glass & (dy > -0.62 * r)] = (0, 95, 170)
    frame[near <= max(0.7, r * 0.17)] = (np.array(LAMP) * lamp).astype(np.int32)
    frame[near <= max(0.6, r * 0.11)] = lit
    return frame


def _rails(frame, t, ties=True):
    h, w = frame.shape[:2]
    cx, horizon = (w - 1) / 2, h * 0.42
    for y in range(int(horizon) + 1, h):
        u = (y - horizon) / (h - horizon)
        half = 1 + u * w * 0.36
        z = 1 / max(u, 0.05)
        if ties and int(z * 2 + t) % 2 == 0:
            a, b = int(round(cx - half * 1.15 + .5)), int(round(cx + half * 1.15 + .5))
            frame[y, max(0, a):b] = (40, 35, 70)
        for side in (-1, 1):
            x = int(round(cx + side * half))
            if 0 <= x < w:
                frame[y, x] = (150, 170, 215)
    return frame


def _rush(frame, t, n, count=None, seed=9, laps=4):
    """Flakes flying out of the middle at you (loops every ``n`` frames)."""
    h, w = frame.shape[:2]
    cx, cy = (w - 1) / 2, h * 0.42
    rng = np.random.default_rng(seed)
    for i in range(count or max(16, w * h // 18)):
        a = rng.uniform(0, 2 * math.pi)
        u = (rng.uniform() + t * laps / n) % 1.0
        for back, dim in ((0, 1.0), (0.05, 0.45)):
            r = max(0, u - back) ** 1.8 * w * 0.75
            x, y = int(round(cx + r * math.cos(a))), int(round(cy + r * math.sin(a) * 0.8))
            if 0 <= x < w and 0 <= y < h and frame[y, x].max() < 110:
                c = np.array(ICE["white"] if i % 3 else ICE["cyan"])
                frame[y, x] = (c * dim * min(1, 0.25 + u)).astype(np.int32)
    return frame


@scene(step="beat", beats_per_frame=0.25)
def train_front(width, height, n=32, size=6.0, sizes=(), hold=4, rhythm="", dim=0.0):
    """The bullet train head-on, snow flying out past it. At one ``size`` it thunders towards you for
    ever, its lights flaring on each beat (``n`` frames, loops). With ``sizes`` it jumps closer each
    ``hold`` frames, as many frames as that takes. ``rhythm`` cuts it dead: one character a
    frame, ``x`` lit and ``-`` black, repeated (e.g. ``--xxxxxx`` for a stab with a stop in
    every two beats). ``dim`` (0-1) fades each size over its hold, so every jump is a hit."""
    if sizes:
        n = len(sizes) * hold
    frames = []
    for t in range(n):
        f = blank(width, height)
        if rhythm and rhythm[t % len(rhythm)] == "-":
            frames.append(f)
            continue
        if sizes:
            r, fresh = float(sizes[t // hold]), t % hold == 0
        else:
            r, fresh = size, t % 4 == 0
        _rails(f, t)
        _rush(f, t, max(n, 16), laps=max(2, n // 8))
        _front(f, r, lamp=(1.0 if fresh else 0.85) if sizes else (1.0, 0.85, 0.7, 0.6)[t % 4])
        if sizes and dim and t % hold < 2:                  # the hit lights up the storm
            flash = (np.array((95, 60, 150)) * (1.0, 0.45)[t % hold]).astype(np.int32)
            f = np.where(f.any(axis=2, keepdims=True) & (f.max(axis=2, keepdims=True) > 60),
                         f, np.maximum(f, flash))
        if sizes and dim:
            f = (f * (1 - dim * (t % hold) / hold)).astype(np.int32)
        frames.append(f)
    return finish(frames)


# ---------------------------------------------------------------------------
# Close up: windows whipping past; braking in a shower of sparks
# ---------------------------------------------------------------------------

PASSENGERS = {                                              # 6 wide, sitting in the windows
    "reader": ("..HH..", "..FF..", ".GGGG.", ".GTTG.", ".GTTG."),
    "wizard": ("...P..", "..PP..", "PPPPPP", "..FF..", ".PTTP."),
    "couple": (".H..N.", ".F..F.", "RR..BB", "RR..BB", "RR..BB"),
    "waving": ("....F.", ".NN.F.", ".FF.R.", "RRRRR.", "RRRR.."),
}
PASSENGER_PALETTE = {"H": (90, 35, 0), "N": (40, 15, 10), "F": (235, 130, 90), "P": (95, 20, 225),
                     "T": (225, 238, 255), "G": (0, 120, 60), "R": (200, 10, 40),
                     "B": (20, 50, 200)}


@scene(step="beat", beats_per_frame=0.25)
def train_windows(width, height, n=32, rhythm="",
                  riders=("reader", "wizard", "couple", "waving")):
    """The side of the bullet train close up: big lit windows rushing past with the ``riders``
    (reader, wizard, couple, waving) inside, snow streaking over. ``rhythm`` (``x`` moving, ``-``
    black) stops the train dead: it only moves on while it's lit."""
    unknown = [p for p in riders if p not in PASSENGERS]
    if unknown:
        raise ValueError(f"unknown rider {unknown[0]!r} (known: {', '.join(PASSENGERS)})")
    pitch = 10
    strip = pitch * len(riders)
    top = max(2, height // 2 - 6)
    flank = np.zeros((height, strip, 3), dtype=np.int32)
    flank[:] = TRAIN_PALETTE["B"]
    flank[:top - 1] = TRAIN_PALETTE["T"]
    flank[top + 9:top + 12] = TRAIN_PALETTE["S"]
    flank[top + 12:] = TRAIN_PALETTE["L"]
    flank[height - 1] = TRAIN_PALETTE["D"]
    for i, rider in enumerate(riders):
        x = i * pitch + 1
        flank[top:top + 7, x:x + 8] = TRAIN_PALETTE["D"]
        flank[top:top + 7, x + 1:x + 7] = (255, 185, 50)
        blit(flank, sprite(PASSENGERS[rider], PASSENGER_PALETTE), x + 1, top + 2)
    laps = max(1, round(n * 2 / strip))
    frames, moved = [], 0
    for t in range(n):
        if rhythm and rhythm[t % len(rhythm)] == "-":
            frames.append(blank(width, height))
            continue
        shift = int(round(moved * laps * strip / n))
        moved += 1
        f = np.array([flank[:, (x - shift) % strip] for x in range(width)]).transpose(1, 0, 2)
        blizzard(f, t, n, count=12, laps=4, seed=6, over=True)
        frames.append(f.copy())
    return finish(frames)


SPARK_COLORS = ((255, 255, 225), (255, 230, 110), (255, 170, 30), (255, 95, 0), (190, 35, 0),
                (95, 12, 0))


def _fountain(frame, x, y, age, rng, count, side):
    """One burst of sparks, ``age`` frames old, showering up and out from (x, y) towards
    ``side`` (-1 left): they spread apart as they arc, white hot at first and cooling to red."""
    h, w = frame.shape[:2]
    for i in range(count):
        out, up = rng.uniform(0.04, 1.0), rng.uniform(0.35, 1.0)
        if out + up > 1.55:
            up *= 0.7
        warm, speed = rng.uniform(-0.6, 0.9), rng.uniform(0.85, 1.15)
        for back in (0.0, 0.3):                             # a short streak, the tail dimmer
            u = (age + 1.15) * speed - back
            px = int(round(x + side * out * w * 0.125 * u))
            py = int(round(y - up * h * 0.62 * u * (1 - u / 5.4)))
            if 0 <= px < w and 0 <= py <= y:
                c = np.array(SPARK_COLORS[int(np.clip(u + warm + back, 0, len(SPARK_COLORS) - 1))])
                frame[py, px] = np.maximum(frame[py, px], c if back == 0 else c // 2)
    return frame


@scene(step="beat", beats_per_frame=0.25)
def train_sparks(width, height, n=32, rhythm="", every=4, seed=2):
    """The bullet train braking hard, head-on, sparks showering up off the rails either side of
    it: a burst every ``every`` frames. ``rhythm`` (``x`` lit, ``-`` black) cuts it dead in the
    stops."""
    r = height * 0.3
    foot = height - 2
    frames, lit = [], 0
    for t in range(n):
        f = blank(width, height)
        if rhythm and rhythm[t % len(rhythm)] == "-":
            frames.append(f)
            lit = 0
            continue
        s = lit if rhythm else t + 8 * every                # a loop starts with sparks in the air
        lit += 1
        _rails(f, t, ties=False)
        train = _front(blank(width, height), r, lamp=0.9)
        solid_train = ((train[..., 2] > train[..., 0] * 0.45)   # the train without its glow
                       | (train[..., 0] > 200))
        rows = np.where(solid_train.any(axis=1))[0]
        down = foot - rows.max()                            # standing on the track
        train, solid_train = np.roll(train, down, axis=0), np.roll(solid_train, down, axis=0)
        for burst in range(s // every + 1):
            age = s - burst * every
            if age > 5:
                continue
            for i, d in enumerate((-1, 1)):
                _fountain(f, (width - 1) / 2 + d * (r + 0.5), foot, age,
                          np.random.default_rng((seed, burst % 8, i)), 26, d)
        f[solid_train] = train[solid_train]
        if s % every == 0:                                  # white heat where the brakes bite
            for d in (-1, 1):
                x = int(round((width - 1) / 2 + d * (r + 0.5)))
                f[foot - 1:foot + 1, max(0, x - (d < 0)):x + 1 + (d > 0)] = (255, 255, 235)
        frames.append(f)
    return finish(frames)


# ---------------------------------------------------------------------------
# Far off: a lit bullet train on a viaduct, under the northern lights
# ---------------------------------------------------------------------------

CAR = (
    "TTTTTTTTT",
    "BYYBYYBYK",
    "BYYBYYBYK",
    "SSSSSSSSK",
    "LLLLLLLLL",
)
FAR_NOSE = (
    "TTTTTT......",
    "BYYBYBCC....",
    "BYYBYBBCCC..",
    "SSSSSSSBBBTW",
    "LLLLLLLLLLL.",
)


def aurora(frame, t, n, power=1.0, colors=((10, 220, 110), (20, 150, 200), (140, 40, 220))):
    """Curtains of light rippling across the top of the sky (loops every ``n`` frames)."""
    h, w = frame.shape[:2]
    base = h * (0.28 + 0.18 * power)
    u = 2 * math.pi * t / n
    rgb = np.array([color(c) for c in colors], dtype=float)
    for x in range(w):
        v = 2 * math.pi * x / w
        foot = base + 1.8 * math.sin(v * 1.5 + u) + 1.2 * math.sin(v * 3 - 2 * u)
        ray = 0.55 + 0.45 * math.sin(v * 5 + 2 * u + 1.5 * math.sin(v + u))
        for y in range(h):
            k = foot - y
            if k < 0:
                continue
            tall = h * 0.55 * power + 2
            level = max(0.0, 1 - k / tall) * ray * (0.6 + 0.4 * power)
            i = min(k / tall * (len(rgb) - 1) * 1.3, len(rgb) - 1.001)
            c = rgb[int(i)] * (1 - i % 1) + rgb[int(i) + 1] * (i % 1)
            if level > 0.1:
                frame[y, x] = (c * level).astype(np.int32)
    return frame


@scene(step="beat", beats_per_frame=0.25)
def viaduct(width, height, n=32, power=1.0, cross=False):
    """A bullet train with lit windows crossing a viaduct far below the northern lights, which
    ripple and, with more ``power``, hang lower and brighter. In place its coaches stream past
    for ever (``n`` frames, loops); ``cross = True`` brings the whole train over once."""
    deck = height - 5
    pitch = len(CAR[0])
    car, nose = sprite(CAR, TRAIN_PALETTE), sprite(FAR_NOSE, TRAIN_PALETTE)
    laps = max(1, round(n * 2 / pitch))                     # two pixels a frame
    coaches = 2
    tail = flip(sprite([row.replace("W", "R") for row in FAR_NOSE], TRAIN_PALETTE))
    whole = np.concatenate([tail] + [car] * coaches + [nose], axis=1)
    frames = []
    for t in range(n):
        f = blank(width, height)
        aurora(f, t, n, power)
        for x in range(width):                              # peaks behind, only their edge lit
            peak = deck - 1 - int(abs(((x + 3) % 18) - 9) * 0.45)
            f[min(peak + 2, deck):deck, x] = (6, 14, 50)
            f[min(peak + 1, deck - 1), x] = (70, 90, 150)
        for x in range(width):                              # round arches under the deck
            u = abs((x % 10) - 4.5)
            arch = deck + 2 + int(u * u / 7)
            f[deck + 1:min(height, arch), x] = (55, 70, 120)
            if u > 3.5:
                f[deck + 1:, x] = (55, 70, 120)
        y = deck - len(CAR)
        if cross:
            x0 = int(round(-whole.shape[1] + (width + whole.shape[1]) * t / max(1, n - 1)))
            blit_outlined(f, whole, x0, y)
        else:
            shift = int(t * laps * pitch / n)
            for x in range(-pitch + shift % pitch, width, pitch):
                blit(f, car, x, y)
        f[deck] = (130, 150, 205)
        frames.append(f)
    return finish(frames)


__all__ = ["ICE", "LAMP", "SNOW_NEAR", "SNOW_FAR",
           "TRAIN_PALETTE", "NOSE_W", "TRAIN_H", "PASSENGERS", "bullet_sprite",
           "blizzard", "aurora", "train", "train_front", "train_windows", "train_sparks", "viaduct"]
