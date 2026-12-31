"""New Year's Eve countdown, drawn from the wall clock (played by new_year_show.py).

:class:`NewYearShow` turns the time into pictures for each kind of light:

* :meth:`~NewYearShow.grid`: an LED grid. The new year over the minutes and
  seconds left; in the last minute a ball sliding down a pole next to the
  seconds; big digits from 9; then HAPPY 2027 and fireworks.
* :meth:`~NewYearShow.strip`: an LED strip or Nanoleaf set. A gold shimmer, a
  gold bar that fills up over the last minute and beats each second from 10,
  then flashes in each firework's colour where it goes off.
* :meth:`~NewYearShow.levels`: the relay channels. On, blinking off on each of
  the last 10 seconds, then a few channels per firework.

Everything depends only on the time and the seed, never on earlier frames, so
zero is midnight however late the show started or how many frames were
dropped, and the grid, strips and relays always show the same fireworks.

The fireworks are sparse on purpose: a grid may run from a power supply that
can't feed every bulb at white.

Imports only the standard library and numpy.
"""
import math

import numpy

import led_bigfont
import matrix_idle

GOLD = (255, 150, 0)
WHITE = (255, 200, 120)     # warm white, as the idle screens
RED = (255, 0, 0)
COLORS = ((255, 30, 20), (255, 150, 0), (30, 255, 60), (40, 110, 255),
          (190, 50, 255), (255, 60, 140), (60, 230, 230), (255, 210, 150))

#: Seconds before midnight the ball starts down, and the beats start
BALL_DROP = 60
FINAL = 10
#: HAPPY 2027: seconds it shows at midnight, and how often it comes back
GREETING = 6.0
GREETING_EVERY = 45.0
#: Seconds a rocket climbs before it bursts, and the finale's length
RISE = 0.7
FINALE = 20.0
#: Each spark drags a streak: (seconds behind it, brightness), so a burst reads
#: from the street instead of as single bulbs
STREAK = ((0.30, 0.2), (0.22, 0.35), (0.15, 0.5), (0.07, 0.75), (0.0, 1.0))
#: Seconds a relay blinks off on a beat, and stays on for a firework. At
#: least 0.35 s apart, so nothing strobes faster than 3 flashes a second.
BEAT_OFF = 0.3
RELAY_ON = 0.45
MIN_GAP = 0.35


class Burst(object):
    """One firework: when it bursts (seconds after midnight), where and how."""

    __slots__ = ("at", "x", "y", "size", "life", "color", "tip", "angles", "speeds",
                 "gravity", "channels")

    def __init__(self, rng, at):
        self.at = at
        self.x = rng.uniform(0.15, 0.85)            # share of the width
        self.y = rng.uniform(0.25, 0.5)             # share of the height
        self.size = rng.uniform(0.3, 0.5)           # radius, share of the height
        self.color, self.tip = (COLORS[i] for i in rng.choice(len(COLORS), 2, replace=False))
        kind = rng.integers(3)
        count = int(rng.integers(14, 21))
        self.angles = 2 * math.pi * (numpy.arange(count) + rng.uniform()) / count
        self.life, self.gravity = 1.7, 0.10
        if kind == 0:                               # a clean ring
            self.speeds = numpy.ones(count)
        elif kind == 1:                             # a full ball
            self.speeds = rng.uniform(0.35, 1.0, count)
        else:                                       # a gold willow that droops
            self.speeds = rng.uniform(0.6, 1.0, count)
            self.color, self.tip = GOLD, WHITE
            self.life, self.gravity = 2.3, 0.22
        self.channels = rng.uniform(size=64)        # which relays join in


class NewYearShow(object):
    """The show around one midnight.

    :param midnight: epoch seconds of zero
    :param year: the new year, shown on the grid
    :param length: seconds of fireworks after midnight
    :param seed: same seed, same fireworks
    """

    def __init__(self, midnight, year, length=300.0, seed=2027):
        self.midnight = float(midnight)
        self.year = str(year)
        self.length = float(length)
        rng = numpy.random.default_rng(seed)
        self._twinkle = rng.uniform(size=(4096, 2))
        self.bursts = []
        at = 1.0
        # The last burst leaves room to fade out before the end
        while at < self.length - 2.5:
            self.bursts.append(Burst(rng, at))
            finale = at > self.length - FINALE
            at += rng.uniform(MIN_GAP, 0.6) if finale else rng.uniform(0.5, 1.1)

    def time_left(self, now):
        """Seconds to midnight, negative after it."""
        return self.midnight - now

    def is_text(self, now):
        """True while the grid shows only the countdown: few lit pixels, so it
        may run at ``idle_brightness`` like the idle screens."""
        return self.time_left(now) > 0

    def done(self, now):
        return now >= self.midnight + self.length

    def _live(self, t, before=0.0):
        """(burst, seconds since it burst) for the ones showing at ``t``;
        ``before`` includes those due within that many seconds."""
        return [(b, t - b.at) for b in self.bursts if -before <= t - b.at < b.life]

    # --- LED grid ------------------------------------------------------------

    def grid(self, width, height, now):
        """The (height, width, 3) uint8 picture for a grid."""
        left = self.time_left(now)
        if left > BALL_DROP:
            whole = math.ceil(left)
            if whole >= 3600:
                hours, minutes = divmod(math.ceil(left / 60), 60)
                clock = "%dH%02d" % (hours, minutes)
            else:
                clock = "%d:%02d" % divmod(whole, 60)
            return matrix_idle.draw_lines(width, height, [self.year, clock], colors=(GOLD, WHITE))
        if left > 0:
            return self._ball_drop(width, height, left)
        if self.done(now):
            return numpy.zeros((height, width, 3), dtype=numpy.uint8)
        t = -left
        frame = self._fireworks(width, height, t)
        if t % GREETING_EVERY < GREETING and self.length - t > FINALE:
            # the words on top of dimmed fireworks
            frame *= 0.35
            self._greeting(frame)
        return frame.clip(0, 255).astype(numpy.uint8)

    def _ball_drop(self, width, height, left):
        frame = numpy.zeros((height, width, 3))
        radius = 3
        cx = max(radius, width // 5)
        frame[:, cx] = (60, 45, 25)                             # the pole
        cy = radius + (height - 1 - 2 * radius) * (1 - left / BALL_DROP)
        yy, xx = numpy.mgrid[0:height, 0:width]
        ball = numpy.hypot(yy - cy, xx - cx) <= radius + 0.4
        # facets that glitter: each pixel flips between gold and white
        tick = int(left * 6)
        glitter = (xx * 7 + yy * 13 + tick * 5) % 4 == 0
        frame[ball] = GOLD
        frame[ball & glitter] = (255, 235, 200)

        seconds = math.ceil(left)
        text = str(seconds)
        scale = 2 if seconds < FINAL else 1
        color = RED if seconds <= FINAL else WHITE
        x0 = cx + radius + 1
        text_width = led_bigfont.width(text) * scale
        x = x0 + max(0, (width - x0 - text_width) // 2)
        y = max(0, (height - led_bigfont.HEIGHT * scale) // 2)
        self._text(frame, text, x, y, [color], scale)
        return frame.astype(numpy.uint8)

    @staticmethod
    def _text(frame, text, x, y, colors, scale=1, gap=led_bigfont.SEP):
        """Bold text, each letter the next colour, ``scale`` times bigger."""
        height, width = frame.shape[:2]
        for i, char in enumerate(text):
            rows = led_bigfont.GLYPHS[char]
            for dy in range(len(rows) * scale):
                for dx in range(len(rows[0]) * scale):
                    if rows[dy // scale][dx // scale] == "#" \
                            and 0 <= y + dy < height and 0 <= x + dx < width:
                        frame[y + dy, x + dx] = colors[i % len(colors)]
            x += len(rows[0]) * scale + gap

    def _greeting(self, frame):
        """HAPPY over the year. HAPPY is 30 pixels with gaps between letters;
        in two alternating colours it reads without them (26 pixels)."""
        height, width = frame.shape[:2]
        y = max(0, (height - 2 * led_bigfont.HEIGHT - 1) // 2)
        for text, colors, top in (("HAPPY", (GOLD, RED), y),
                                  (self.year, (WHITE,), y + led_bigfont.HEIGHT + 1)):
            gap = led_bigfont.SEP
            size = led_bigfont.width(text)
            if size > width:
                size, gap = size - gap * (len(text) - 1), 0
            self._text(frame, text, (width - size) // 2, top, colors, gap=gap)

    def _fireworks(self, width, height, t):
        """Every live firework, added up (floats, may pass 255)."""
        frame = numpy.zeros((height, width, 3))
        for burst, age in self._live(t, before=RISE):
            cx, cy = burst.x * (width - 1), burst.y * (height - 1)
            if age < 0:                                         # the rocket
                y = cy + (height - 1 - cy) * (-age / RISE) ** 1.5
                self._add(frame, [cx], [y], WHITE, 0.9)
                self._add(frame, [cx], [y + 1], GOLD, 0.35)
                continue
            for back, share in STREAK:
                u = age - back
                if u < 0:
                    continue
                reach = burst.size * height * (1 - math.exp(-3.5 * u)) * burst.speeds
                x = cx + reach * numpy.cos(burst.angles)
                y = cy + reach * numpy.sin(burst.angles) + burst.gravity * height * u * u / 2
                fade = max(0.0, 1 - age / burst.life) ** 0.8 * share
                self._add(frame, x, y, burst.tip if age < 0.2 else burst.color, fade)
        return frame

    @staticmethod
    def _add(frame, x, y, color, level):
        """Light the pixels nearest (x, y); overlaps keep the brighter value."""
        height, width = frame.shape[:2]
        x = numpy.rint(numpy.asarray(x, dtype=float)).astype(int)
        y = numpy.rint(numpy.asarray(y, dtype=float)).astype(int)
        on = (x >= 0) & (x < width) & (y >= 0) & (y < height)
        rgb = numpy.asarray(color, dtype=float) * level
        frame[y[on], x[on]] = numpy.maximum(frame[y[on], x[on]], rgb)

    # --- LED strips and Nanoleaf ---------------------------------------------

    def strip(self, count, now):
        """(count, 3) uint8 pixels for a strip of ``count`` LEDs."""
        left = self.time_left(now)
        gold = numpy.array(GOLD, dtype=float)
        phase, speed = self._twinkle[numpy.arange(count) % len(self._twinkle)].T
        if left > 0:
            shimmer = 0.5 + 0.5 * numpy.sin(2 * math.pi * (phase + (0.15 + 0.35 * speed) * now))
            level = 0.12 + 0.28 * shimmer
            if left <= BALL_DROP:       # fill from both ends to the middle
                place = numpy.abs(numpy.linspace(-1, 1, count)) if count > 1 else numpy.ones(1)
                full = place >= left / BALL_DROP
                bar = 0.75
                if left <= FINAL:       # beat on each second
                    bar = 0.35 + 0.65 * math.exp(-3.0 * (math.ceil(left) - left))
                level = numpy.where(full, bar, level)
            return (gold * level[:, None]).clip(0, 255).astype(numpy.uint8)

        frame = numpy.zeros((count, 3))
        if self.done(now):
            return frame.astype(numpy.uint8)
        t = -left
        frame += numpy.array(WHITE) * math.exp(-1.5 * t)        # midnight: one long flash
        place = numpy.linspace(0, 1, count) if count > 1 else numpy.zeros(1)
        # sparks change every tenth of a second, as fast as Nanoleaf streams
        sparks = numpy.random.default_rng(int(t * 10)).uniform(size=count)
        for burst, age in self._live(t):
            fade = max(0.0, 1 - age / burst.life)
            spread = 0.08 + 0.30 * (1 - math.exp(-3 * age))
            near = numpy.clip(1 - numpy.abs(place - burst.x) / spread, 0, 1)
            glow = near * fade ** 2
            frame = numpy.maximum(frame, numpy.array(burst.color) * glow[:, None])
            lit = (sparks < 0.25 * fade) & (near > 0)
            frame[lit] = numpy.array(WHITE) * fade
        return frame.clip(0, 255).astype(numpy.uint8)

    # --- relays --------------------------------------------------------------

    def levels(self, count, now):
        """0/1 levels for ``count`` relay channels."""
        left = self.time_left(now)
        if left > 0:
            beat = left <= FINAL and math.ceil(left) - left < BEAT_OFF
            return numpy.zeros(count) if beat else numpy.ones(count)
        out = numpy.zeros(count)
        if self.done(now):
            return out
        t = -left
        if t < 1.0:                     # all on for midnight itself
            return numpy.ones(count)
        for burst, age in self._live(t):
            if age < RELAY_ON:
                share = burst.channels[numpy.arange(count) % len(burst.channels)]
                # at least one channel, about half of them
                out[(share < 0.5) | (share == share.min())] = 1.0
        return out
