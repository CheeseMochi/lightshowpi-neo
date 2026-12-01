"""GROUP pattern for LED strips: a short group of lights repeated along the strip.

``pattern_type = GROUP`` (STRIP only, SACN or NANOLEAF) draws one *group* of
``group_size`` members, each ``group_pixels`` LEDs wide and lit in its own
colour from ``group_colors``. The group is then repeated end to end along the
whole strip; when the strip length is not a multiple of the group, the last
copy is cut short. Every stretch of the strip so shows the whole pattern.

Two modes (``group_mode``):

* ``FREQ``: the show channels (FFT bands) are shared out across the members,
  lowest frequencies first, and each member's brightness follows its share
  (the loudest channel in it). The group size need not match the channel
  count: with more members than channels, neighbours share a channel.
* ``CHASE``: one member is lit and moves one place on each beat, bouncing
  back and forth along the group, at the overall loudness. Beats are bass onsets detected live from the
  lowest channels (``BeatDetector``).

Brightness follows the music in both modes: a member's colour is scaled by
its level (0-1), as the MONO colour map does.
"""

import math
import time

import numpy

import led_colors

MODES = ("FREQ", "CHASE")

# Red, white, green: used when group_colors is blank.
DEFAULT_COLORS = [(255, 0, 0), (255, 255, 255), (0, 255, 0)]

# led_colors names, lower-cased, for "red / white / green" style colour lists.
NAMED_COLORS = {name.lower(): value for name, value in vars(led_colors).items()
                if isinstance(value, tuple) and len(value) == 3 and not name.startswith("_")}


def parse_colors(text):
    """Parse ``group_colors``: entries split by ``/`` or ``;``.

    Each entry is ``r,g,b`` (0-255) or a colour name from ``led_colors``
    (``red``, ``white``, ``green``, ``gold``, ...). Blank gives
    ``DEFAULT_COLORS``.

    :raises ValueError: on an entry that is neither
    """
    text = (text or "").strip()
    if not text:
        return list(DEFAULT_COLORS)
    colors = []
    for entry in text.replace(";", "/").split("/"):
        entry = entry.strip()
        if not entry:
            continue
        if entry.lower() in NAMED_COLORS:
            colors.append(NAMED_COLORS[entry.lower()])
            continue
        parts = [p.strip() for p in entry.split(",")]
        try:
            rgb = tuple(int(p) for p in parts)
        except ValueError:
            rgb = ()
        if len(rgb) != 3 or not all(0 <= c <= 255 for c in rgb):
            raise ValueError("group_colors entry %r is not r,g,b (0-255) or a colour name"
                             % entry)
        colors.append(rgb)
    return colors or list(DEFAULT_COLORS)


def member_levels(levels, size):
    """Share ``len(levels)`` channel levels out over ``size`` members.

    Member ``i`` covers channels ``[i*N//size, (i+1)*N//size)`` and takes the
    loudest of them; when there are more members than channels, the range is
    empty and the member uses channel ``i*N//size``, so neighbours share it.
    """
    levels = numpy.asarray(levels, dtype=float)
    n = len(levels)
    out = numpy.zeros(size)
    if n == 0:
        return out
    for i in range(size):
        lo = i * n // size
        hi = max(lo + 1, (i + 1) * n // size)
        out[i] = levels[lo:hi].max()
    return out


def bounce_position(step, size):
    """Member lit at chase ``step``: 0, 1, .., size-1, size-2, .., 1, 0, 1, ..

    Bounces back and forth along the group, as the lab's chase does
    (``research/lspcompose/strategies.chase_positions`` with bounce).
    """
    if size <= 1:
        return 0
    period = 2 * (size - 1)
    i = step % period
    return i if i < size else period - i


class BeatDetector(object):
    """Bass onsets from live channel levels, for the CHASE mode.

    A beat is the bass level (loudest of the lowest quarter of the channels,
    at least one) jumping above its recent average by ``rise``, at least
    ``min_step`` seconds after the previous beat. After a beat the bass must
    fall back near its average before the next one counts, so a held bass
    note is one beat, not several. The average decays with a time constant
    of ``window`` seconds, so frame rate (``max_fps``, skipped frames)
    changes little.
    """

    def __init__(self, min_step=0.25, rise=0.15, window=0.5, clock=time.monotonic):
        self.min_step = min_step
        self.rise = rise
        self.window = window
        self.clock = clock
        self.average = 0.0
        self.last_time = None
        self.last_beat = None
        self.armed = True

    def update(self, levels):
        """Feed one frame of levels; True when this frame starts a beat."""
        levels = numpy.asarray(levels, dtype=float)
        if len(levels) == 0:
            return False
        bass = float(levels[:max(1, len(levels) // 4)].max())
        now = self.clock()
        dt = 0.0 if self.last_time is None else max(0.0, now - self.last_time)
        self.last_time = now

        beat = (self.armed and bass >= self.average + self.rise
                and (self.last_beat is None or now - self.last_beat >= self.min_step))
        if beat:
            self.last_beat = now
            self.armed = False
        elif bass < self.average + self.rise / 2:
            self.armed = True
        alpha = 1.0 - math.exp(-dt / self.window) if self.window > 0 else 1.0
        self.average += (bass - self.average) * alpha
        return beat


class GroupPattern(object):
    """Draws one group of the GROUP pattern (see the module docstring)."""

    def __init__(self, size, pixels=1, mode="FREQ", colors=None, min_step=0.25,
                 clock=time.monotonic):
        if size < 1:
            raise ValueError("group_size must be at least 1")
        if pixels < 1:
            raise ValueError("group_pixels must be at least 1")
        mode = (mode or "FREQ").upper()
        if mode not in MODES:
            raise ValueError("group_mode must be one of %s" % ", ".join(MODES))
        self.size = size
        self.pixels = pixels
        self.mode = mode
        colors = list(colors or DEFAULT_COLORS)
        self.colors = numpy.array([colors[i % len(colors)] for i in range(size)], dtype=float)
        self.beats = BeatDetector(min_step=min_step, clock=clock)
        self.step = 0
        self.position = 0

    @property
    def length(self):
        """Pixels in one group."""
        return self.size * self.pixels

    def observe(self, levels):
        """Feed one frame to the CHASE beat detector; a beat steps the lit member.

        Call it for every show frame, including frames that are not drawn
        (``update_throttle``), so short bass hits are not missed.
        """
        if self.mode == "CHASE" and self.beats.update(numpy.clip(
                numpy.asarray(levels, dtype=float), 0.0, 1.0)):
            self.step += 1
            self.position = bounce_position(self.step, self.size)

    def levels(self, levels):
        """Each member's level (0-1) for this frame of channel levels."""
        levels = numpy.clip(numpy.asarray(levels, dtype=float), 0.0, 1.0)
        if self.mode == "FREQ":
            return member_levels(levels, self.size)
        out = numpy.zeros(self.size)
        out[self.position] = levels.max() if len(levels) else 0.0
        return out

    def draw(self, member_levels_):
        """(length, 3) RGB array: each member's colour scaled by its level."""
        rgb = self.colors * numpy.asarray(member_levels_, dtype=float)[:, None]
        return numpy.repeat(rgb, self.pixels, axis=0).astype(numpy.int64)

    def frame(self, levels, observe=True):
        """One group of pixels for a frame of channel levels.

        :param observe: also feed the frame to ``observe`` (pass False when
            the caller already did)
        """
        if observe:
            self.observe(levels)
        return self.draw(self.levels(levels))

    def all_on(self):
        """One group with every member at full brightness (``--state on``)."""
        return self.draw(numpy.ones(self.size))


def tile(group, count):
    """Repeat ``group`` (N, 3) to ``count`` pixels; the last copy may be partial."""
    if count <= 0 or len(group) == 0:
        return numpy.zeros((max(count, 0), 3), dtype=numpy.int64)
    return group[numpy.arange(count) % len(group)]
