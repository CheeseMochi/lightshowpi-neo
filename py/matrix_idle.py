"""Idle screens for an LED grid: what the matrix shows between songs.

While a preshow or postshow runs, an LED grid with ``idle_screens`` set in its
LED config rotates through these screens instead of following the relays
(``prepostshow_leds``). Each screen shows for ``idle_dwell`` seconds.

* ``clock``: the time over AM/PM
* ``countdown``: days, hours and minutes to the start of
  ``idle_countdown_date`` (MM-DD, local time), from ``COUNTDOWN_DAYS`` days
  before. Pages "XMAS / IN", "1D / 14H", "AND / 30M"; on the last day
  "XMAS / IN", "14H / 30M". On the day it says MERRY + the label; once the
  day has passed the screen drops out of the rotation. A 01-01 date counts
  down to New Year: the label defaults to the new year's number ("2027 / IN")
  and the day itself says HAPPY 2027.
* ``next``: "UP / NEXT", then the next song's name sliding under NEXT. It
  stays until the whole name has been seen, longer than ``idle_dwell`` if
  need be. Left out while the next song isn't known (:meth:`IdleShow.set_next_song`).

Every frame is a function of the wall-clock time (:meth:`IdleShow.frame_at`)
and the next song's name, like matrix shows are of song time, so a late tick can't make it drift and
tests can pass any time they like.

Text uses the bold 7-row font (``led_bigfont``: 2-pixel strokes, readable on
a grid of bulbs), so a screen holds two lines. A line with a character the
bold font lacks uses the 3x5 TINYFONT (``led_font``) instead. A line wider
than the grid holds at its start, then slides left until its end shows.
Frames are drawn upright, (height, width, 3) uint8, and sent through
``SacnMatrixLed.draw_grid`` (the wiring does the rest).

Imports only the standard library and numpy.
"""
import datetime
import logging
import time
import unicodedata

import numpy

import led_bigfont
import led_font

log = logging.getLogger(__name__)

SCREENS = ("clock", "countdown", "next")
DEFAULT_DWELL = 10.0
MIN_DWELL = 1.0
DEFAULT_COUNTDOWN_DATE = "12-25"
DEFAULT_COUNTDOWN_LABEL = "XMAS"
#: The countdown joins the rotation this many days before its date (two digits)
COUNTDOWN_DAYS = 99

GLYPH_WIDTH = 3
#: Rows a line of capitals takes in the small font (the 6th row is descenders)
SMALL_HEIGHT = 5

#: A line too wide for the grid: seconds it holds at its start, then pixels a
#: second it slides left until its end shows (10 = a pixel per idle tick)
SCROLL_HOLD = 1.0
SCROLL_SPEED = 10.0
#: The "next" screen: seconds for its UP / NEXT page, and seconds the end of a
#: long song name stays before the next screen
NEXT_INTRO = 2.0
NEXT_END_HOLD = 1.5

WHITE = (255, 200, 120)     # warm white
RED = (255, 0, 0)
GREEN = (0, 255, 0)
LINE_COLORS = (WHITE, RED, GREEN)


# --- text --------------------------------------------------------------------

def glyph(char):
    """The small font's columns for ``char`` (bit 0 = top row)."""
    code = ord(char)
    if 0 <= code < len(led_font.GLYPHS):
        return led_font.GLYPHS[code]
    return led_font.UNDEF


def text_width(text):
    """Pixels ``text`` takes in the small font, without the trailing gap."""
    if not text:
        return 0
    return len(text) * (GLYPH_WIDTH + led_font.SEP) - led_font.SEP


def draw_text(grid, text, x, y, color):
    """Draw ``text`` in the small font with its top-left corner at (x, y).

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


def draw_bold_text(grid, text, x, y, color):
    """Draw ``text`` in the bold font with its top-left corner at (x, y)."""
    height, width = grid.shape[:2]
    for char in text:
        rows = led_bigfont.GLYPHS[char]
        for dy, row in enumerate(rows):
            for dx, pixel in enumerate(row):
                if pixel == "#" and 0 <= y + dy < height and 0 <= x + dx < width:
                    grid[y + dy, x + dx] = color
        x += len(rows[0]) + led_bigfont.SEP


def is_bold(line):
    """True when ``line`` is drawn in the bold font (it has every character)."""
    return led_bigfont.covers(line)


def bold_text(text):
    """``text`` in characters the bold font has: capitals, no accents, spaces
    for anything else (one missing glyph would put the line in the small font)."""
    text = (text or "").replace("\u2019", "'").replace("\u2018", "'").replace("&", " and ")
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c)).upper()
    return " ".join("".join(c if led_bigfont.covers(c) else " " for c in text).split())


def line_width(line):
    return led_bigfont.width(line) if is_bold(line) else text_width(line)


def line_height(line):
    return led_bigfont.HEIGHT if is_bold(line) else SMALL_HEIGHT


def line_x(line, width, t=0.0):
    """Left edge of ``line``: centred when it fits, else sliding by ``t``.

    :param t: seconds since the line came on screen
    """
    extra = line_width(line) - width
    if extra <= 0:
        return -extra // 2
    moved = int(max(0.0, t - SCROLL_HOLD) * SCROLL_SPEED)
    return -min(moved, extra)


def draw_lines(width, height, lines, colors=LINE_COLORS, t=0.0):
    """A new grid with lines of text, each centred across the grid.

    Lines are 1 row apart where the grid has room. Short of rows, the gaps
    between two lines of small text come first (small letters that touch
    run together). The block is centred down the grid.

    :param t: seconds the page has been showing (slides lines too wide to fit)
    """
    grid = numpy.zeros((height, width, 3), dtype=numpy.uint8)
    lines = [line for line in lines if line]
    if not lines:
        return grid
    heights = [line_height(line) for line in lines]
    spare = max(0, height - sum(heights))
    joins = range(len(lines) - 1)
    order = sorted(joins, key=lambda i: is_bold(lines[i]) or is_bold(lines[i + 1]))
    gaps = [0] * len(joins)
    for i in order[:spare]:
        gaps[i] = 1
    y = max(0, (height - sum(heights) - sum(gaps) + 1) // 2)
    for n, line in enumerate(lines):
        x = line_x(line, width, t)
        color = colors[n % len(colors)]
        if is_bold(line):
            draw_bold_text(grid, line, x, y, color)
        else:
            draw_text(grid, line, x, y, color)
        y += heights[n] + (gaps[n] if n < len(gaps) else 0)
    return grid


# --- screens -----------------------------------------------------------------
#
# A screen has ``name``, ``active(now)`` and ``pages(now)``: a list of pages,
# each a list of lines (two fit in bold). The screen's time (``dwell``) is
# shared out evenly between its pages, unless it has ``page_times(pages,
# width, dwell)``: the seconds for each page.

class ClockScreen(object):
    """The time (12-hour) over AM/PM."""

    name = "clock"

    def active(self, now):
        return True

    def pages(self, now):
        t = time.localtime(now)
        hour = t.tm_hour % 12 or 12
        return [["%d:%02d" % (hour, t.tm_min), "AM" if t.tm_hour < 12 else "PM"]]


class CountdownScreen(object):
    """Days, hours and minutes to a date, default Christmas, local time.

    Days never show without the hours: "1 DAY" alone reads as wrong on the
    evening of the 23rd, with a day and a few hours to go.

    :param month: target month, 1-12
    :param day: target day of the month
    :param label: short name for the day, e.g. XMAS (up to about 5 letters
        fit without sliding); None = the year the target day falls in
    """

    name = "countdown"

    def __init__(self, month=12, day=25, label=DEFAULT_COUNTDOWN_LABEL):
        self.month = month
        self.day = day
        self.label = label

    @property
    def _new_year(self):
        return (self.month, self.day) == (1, 1)

    def _target(self, now):
        """Midnight at the start of the target day, local time: this year's
        until that day is over, then next year's."""
        here = datetime.datetime.fromtimestamp(now)
        target = datetime.datetime(here.year, self.month, self.day)
        if here >= target + datetime.timedelta(days=1):
            target = target.replace(year=here.year + 1)
        return target

    def active(self, now):
        """True from COUNTDOWN_DAYS before the date until the day is over."""
        here = datetime.datetime.fromtimestamp(now)
        target = self._target(now)
        return (target - datetime.timedelta(days=COUNTDOWN_DAYS) < here
                < target + datetime.timedelta(days=1))

    def pages(self, now):
        here = datetime.datetime.fromtimestamp(now)
        target = self._target(now)
        label = self.label or str(target.year)
        if here >= target:
            return [["HAPPY" if self._new_year else "MERRY", label]]
        left = int((target - here).total_seconds())
        days, rest = divmod(left, 86400)
        hours, rest = divmod(rest, 3600)
        minutes = rest // 60
        # The label leads and the minutes come after AND: "30 MINS / TO XMAS"
        # would read as half an hour to go
        lead = [label, "IN"]
        if days:
            return [lead, ["%dD" % days, "%dH" % hours], ["AND", "%dM" % minutes]]
        if hours:
            return [lead, ["%dH" % hours, "%dM" % minutes]]
        minutes = max(1, minutes)
        return [lead, [str(minutes), "MIN" if minutes == 1 else "MINS"]]


class UpNextScreen(object):
    """The next song's name. ``title`` None (not known) leaves it out."""

    name = "next"

    def __init__(self, title=None):
        self.title = title

    def active(self, now):
        return bool(self.title)

    def pages(self, now):
        return [["UP", "NEXT"], ["NEXT", self.title]]

    def page_times(self, pages, width, dwell):
        """Long enough for the whole name to slide past, at least ``dwell``."""
        extra = max(0, line_width(pages[1][1] or "") - width)
        slide = SCROLL_HOLD + extra / SCROLL_SPEED + NEXT_END_HOLD
        intro = min(NEXT_INTRO, dwell / 2)
        return [intro, max(dwell - intro, slide)]


class IdleShow(object):
    """Rotate through screens, ``dwell`` seconds each (a long song name takes
    longer), by wall-clock time.

    :meth:`frame_at` takes epoch seconds (``time.time()``). Screens that are
    not active (a countdown whose day has passed) are left out; with none
    active the grid is dark. A screen with several pages shows each for an
    equal share of its time, unless it has its own ``page_times``.
    """

    def __init__(self, width, height, screens, dwell=DEFAULT_DWELL):
        self.width = width
        self.height = height
        self.screens = list(screens)
        self.dwell = max(MIN_DWELL, float(dwell))

    def set_next_song(self, title):
        """Name the song the ``next`` screen shows; None or blank hides it."""
        title = bold_text(title) or None
        for screen in self.screens:
            if isinstance(screen, UpNextScreen):
                screen.title = title

    def _showing(self, now):
        """(screen, lines, seconds the page has been showing), or None."""
        slots = []
        for screen in self.screens:
            if not screen.active(now):
                continue
            pages = screen.pages(now)
            if hasattr(screen, "page_times"):
                times = screen.page_times(pages, self.width, self.dwell)
            else:
                times = [self.dwell / len(pages)] * len(pages)
            slots += [(screen, lines, seconds) for lines, seconds in zip(pages, times)]
        if not slots:
            return None
        into = now % sum(seconds for _, _, seconds in slots)
        for screen, lines, seconds in slots[:-1]:
            if into < seconds:
                return screen, lines, into
            into -= seconds
        return slots[-1][0], slots[-1][1], into

    def screen_at(self, now):
        """The screen showing at ``now``, or None."""
        showing = self._showing(now)
        return showing and showing[0]

    def page_at(self, now):
        """(lines, seconds the page has been showing) at ``now``, or None."""
        showing = self._showing(now)
        return showing and showing[1:]

    def frame_at(self, now):
        """The (height, width, 3) uint8 picture for ``now``."""
        page = self.page_at(now)
        if page is None:
            return numpy.zeros((self.height, self.width, 3), dtype=numpy.uint8)
        lines, t = page
        return draw_lines(self.width, self.height, lines, t=t)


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


def brightness_from_config(led_config):
    """``idle_brightness`` (1-100 %) as a 0-255 level, or None for max_brightness."""
    value = getattr(led_config, "idle_brightness", "")
    text = str(value or "").strip()
    if not text:
        return None
    try:
        percent = float(text)
    except ValueError:
        percent = -1.0
    if not 0 < percent <= 100:
        log.warning("idle_brightness = %r is not 1-100; using max_brightness", value)
        return None
    return int(percent / 100.0 * 255)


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
            if (month, day) == (1, 1) and label == DEFAULT_COUNTDOWN_LABEL:
                label = None    # the date changed but the Christmas label stayed
            screens.append(CountdownScreen(month, day, label))
        elif name == "next":
            screens.append(UpNextScreen())
    if not screens:
        return None
    return IdleShow(width, height, screens, _dwell(getattr(led_config, "idle_dwell", "")))


def ascii_art(frame):
    """A frame as text, '#' for lit pixels: for eyeballing screens in a terminal."""
    lit = frame.any(axis=-1)
    return "\n".join("".join("#" if p else "." for p in row) for row in lit)
