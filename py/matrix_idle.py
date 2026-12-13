"""Idle screens for an LED grid: what the matrix shows between songs.

While a preshow or postshow runs, an LED grid with ``idle_screens`` set in its
LED config rotates through these screens instead of following the relays
(``prepostshow_leds``). Each screen shows for ``idle_dwell`` seconds.

* ``clock``: the time, AM/PM and the date
* ``countdown``: days and hours to ``idle_countdown_date`` (MM-DD, local
  time), from ``COUNTDOWN_DAYS`` days before. On that day it says MERRY +
  the label; once the day has passed the screen drops out of the rotation.

Every frame is a pure function of the wall-clock time (:meth:`IdleShow.frame_at`),
like matrix shows are of song time, so a late tick can't make it drift and
tests can pass any time they like.

Text uses the 6-row TINYFONT (``led_font``): capitals and digits are 5 rows
high and 3 columns wide plus a 1-column gap, so a 27x18 grid fits three lines
of up to 7 characters. Frames are drawn upright, (height, width, 3) uint8,
and sent through ``SacnMatrixLed.draw_grid`` (the wiring does the rest).

Imports only the standard library and numpy.
"""
import datetime
import logging
import time

import numpy

import led_font

log = logging.getLogger(__name__)

SCREENS = ("clock", "countdown")
DEFAULT_DWELL = 10.0
MIN_DWELL = 1.0
DEFAULT_COUNTDOWN_DATE = "12-25"
DEFAULT_COUNTDOWN_LABEL = "XMAS"
#: The countdown joins the rotation this many days before its date ("99 DAYS"
#: is the widest that fits 27 columns)
COUNTDOWN_DAYS = 99

#: Line tops for three lines of capitals on an 18-row grid (rows 1-5, 7-11, 13-17)
LINE_STEP = 6
GLYPH_WIDTH = 3

WHITE = (255, 200, 120)     # warm white
RED = (255, 0, 0)
GREEN = (0, 255, 0)
LINE_COLORS = (WHITE, RED, GREEN)

MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN",
          "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")


# --- text --------------------------------------------------------------------

def glyph(char):
    """The font columns for ``char`` (bit 0 = top row)."""
    code = ord(char)
    if 0 <= code < len(led_font.GLYPHS):
        return led_font.GLYPHS[code]
    return led_font.UNDEF


def text_width(text):
    """Pixels ``text`` takes, without the gap after the last character."""
    if not text:
        return 0
    return len(text) * (GLYPH_WIDTH + led_font.SEP) - led_font.SEP


def draw_text(grid, text, x, y, color):
    """Draw ``text`` upright on ``grid`` with its top-left corner at (x, y).

    Pixels that fall off the grid are dropped, so long text is cut, not wrapped.
    """
    height, width = grid.shape[:2]
    for char in text:
        for column in glyph(char):
            if 0 <= x < width:
                for row in range(led_font.HEIGHT):
                    if column & (1 << row) and 0 <= y + row < height:
                        grid[y + row, x] = color
            x += 1
        x += led_font.SEP


def draw_lines(width, height, lines, colors=LINE_COLORS):
    """A new grid with up to three lines of text, each centred across the grid.

    The block of lines is centred down the grid too, so one or two lines
    don't hug the top.
    """
    grid = numpy.zeros((height, width, 3), dtype=numpy.uint8)
    lines = [line for line in lines if line is not None]
    block = len(lines) * LINE_STEP - 1          # last line has no gap below
    top = max(0, (height - block + 1) // 2)
    for n, line in enumerate(lines):
        x = (width - text_width(line)) // 2
        draw_text(grid, line, x, top + n * LINE_STEP, colors[n % len(colors)])
    return grid


# --- screens -----------------------------------------------------------------

class ClockScreen(object):
    """The time (12-hour), AM/PM and the date."""

    name = "clock"

    def active(self, now):
        return True

    def lines(self, now):
        t = time.localtime(now)
        hour = t.tm_hour % 12 or 12
        return ["%d:%02d" % (hour, t.tm_min),
                "AM" if t.tm_hour < 12 else "PM",
                "%s %d" % (MONTHS[t.tm_mon - 1], t.tm_mday)]


class CountdownScreen(object):
    """Days and hours to a date (default Christmas), local time.

    :param month: target month, 1-12
    :param day: target day of the month
    :param label: short name for the day, e.g. XMAS (4 characters fit)
    """

    name = "countdown"

    def __init__(self, month=12, day=25, label=DEFAULT_COUNTDOWN_LABEL):
        self.month = month
        self.day = day
        self.label = label

    def _target(self, now):
        """Midnight at the start of this year's target day, local time."""
        year = time.localtime(now).tm_year
        return datetime.datetime(year, self.month, self.day)

    def active(self, now):
        """True from COUNTDOWN_DAYS before the date until the day is over."""
        here = datetime.datetime.fromtimestamp(now)
        target = self._target(now)
        return (target - datetime.timedelta(days=COUNTDOWN_DAYS) < here
                < target + datetime.timedelta(days=1))

    def lines(self, now):
        here = datetime.datetime.fromtimestamp(now)
        target = self._target(now)
        if here >= target:
            return ["MERRY", self.label]
        left = int((target - here).total_seconds())
        days, rest = divmod(left, 86400)
        hours, rest = divmod(rest, 3600)
        minutes = rest // 60
        if days:
            return ["%d DAY%s" % (days, "" if days == 1 else "S"),
                    "%dH %02dM" % (hours, minutes),
                    "TO " + self.label]
        return ["%dH %02dM" % (hours, minutes), "TO", self.label]


class IdleShow(object):
    """Rotate through screens, ``dwell`` seconds each, by wall-clock time.

    :meth:`frame_at` takes epoch seconds (``time.time()``). Screens that are
    not active (a countdown whose day has passed) are left out; with none
    active the grid is dark.
    """

    def __init__(self, width, height, screens, dwell=DEFAULT_DWELL):
        self.width = width
        self.height = height
        self.screens = list(screens)
        self.dwell = max(MIN_DWELL, float(dwell))

    def screen_at(self, now):
        """The screen showing at ``now``, or None."""
        screens = [s for s in self.screens if s.active(now)]
        if not screens:
            return None
        return screens[int(now // self.dwell) % len(screens)]

    def frame_at(self, now):
        """The (height, width, 3) uint8 picture for ``now``."""
        screen = self.screen_at(now)
        if screen is None:
            return numpy.zeros((self.height, self.width, 3), dtype=numpy.uint8)
        return draw_lines(self.width, self.height, screen.lines(now))


# --- config ------------------------------------------------------------------

def _countdown_date(value):
    """(month, day) from MM-DD, or the default with a warning."""
    text = (value or "").strip() or DEFAULT_COUNTDOWN_DATE
    try:
        month, day = (int(part) for part in text.split("-"))
        datetime.datetime(2001, month, day)     # not a leap year: 02-29 isn't every year
        return month, day
    except (ValueError, TypeError):
        log.warning("idle_countdown_date = %r is not MM-DD; using %s",
                    value, DEFAULT_COUNTDOWN_DATE)
        month, day = DEFAULT_COUNTDOWN_DATE.split("-")
        return int(month), int(day)


def _dwell(value):
    text = (value or "").strip()
    if not text:
        return DEFAULT_DWELL
    try:
        dwell = float(text)
    except ValueError:
        dwell = 0.0
    if dwell < MIN_DWELL:
        log.warning("idle_dwell = %r is not a number of seconds (>= %g); using %g",
                    value, MIN_DWELL, DEFAULT_DWELL)
        return DEFAULT_DWELL
    return dwell


def from_config(led_config, width, height):
    """The IdleShow an LED config asks for, or None when ``idle_screens`` is blank.

    Unknown screen names are logged and skipped.
    """
    names = [n.strip().lower() for n in
             str(getattr(led_config, "idle_screens", "") or "").split(",") if n.strip()]
    unknown = [n for n in names if n not in SCREENS]
    if unknown:
        log.warning("Unknown idle_screens %s ignored (known: %s)",
                    ",".join(unknown), ", ".join(SCREENS))
    screens = []
    for name in names:
        if name == "clock":
            screens.append(ClockScreen())
        elif name == "countdown":
            month, day = _countdown_date(getattr(led_config, "idle_countdown_date", ""))
            label = (str(getattr(led_config, "idle_countdown_label", "") or "").strip().upper()
                     or DEFAULT_COUNTDOWN_LABEL)
            screens.append(CountdownScreen(month, day, label))
    if not screens:
        return None
    return IdleShow(width, height, screens, _dwell(getattr(led_config, "idle_dwell", "")))


def ascii_art(frame):
    """A frame as text, '#' for lit pixels: for eyeballing screens in a terminal."""
    lit = frame.any(axis=-1)
    return "\n".join("".join("#" if p else "." for p in row) for row in lit)
