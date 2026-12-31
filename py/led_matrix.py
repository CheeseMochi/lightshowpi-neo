#!/usr/bin/env python
#
# Licensed under the BSD license.  See full license in LICENSE file.
# http://www.lightshowpi.org/
"""
LED matrices over sACN, natively (no BiblioPixel).

A MATRIX config is a pixel strip folded into ``matrix_height`` rows of
``matrix_width`` pixels (zigzag/serpentine), e.g. 83 x 6 on an ESPixelStick.
``SacnMatrixLed`` draws the matrix patterns (SBARS, MBARS, CBARS, PINWHEEL,
CIRCLES, BANNER, IMAGE) and sends the frame with ``led_module.make_sender``
(``driver_sacn.SacnSender`` for SACN, ``driver_nanoleaf.NanoleafSender`` for
NANOLEAF).

Output matches the BiblioPixel version pixel for pixel
(``tests/test_led_matrix.py`` checks frames recorded from the legacy code):

* Same layout as legacy LightShowPi, which always built the matrix with
  ``serpentine=True, rotation=90, vert_flip=True`` (BANNER: rotation 270).
  Rotation 90 swaps the axes, so drawing coordinates are ``(row, column)``:
  x runs over ``matrix_height`` and y over ``matrix_width``.
* Same pixel addressing: ``coord_map[y][x]``, positions past the end are
  ignored and negative ones wrap like Python indexing, as BiblioPixel did.
* Same Bresenham line and Adafruit circle algorithms, same 6x4 font.

Differences: levels are clipped to 0-1, and inputs that crashed the legacy
code (more channels than images, colours or rows) are skipped instead.

Patterns always draw for the legacy wiring: first pixel top left, along the
row, zigzag. ``Wiring`` moves the finished frame to where the pixels really
are (``matrix_start`` and friends) just before it is sent.
"""

import logging

import numpy

import led_colors as colors
import led_font
import matrix_idle
from led_module import (PixelStrip, color_map, describe_sender, make_sender,
                        release_sender, scale)

log = logging.getLogger(__name__)

PATTERNS = ("SBARS", "MBARS", "IMAGE", "PINWHEEL", "CBARS", "CIRCLES", "BANNER")

# Legacy LightShowPi layout (led_bibliopixel.Led defaults)
SERPENTINE = True
ROTATION = 90
VERT_FLIP = True


def rotate_and_flip(coord_map, rotation, flip):
    """Rotate a coordinate map by ``rotation`` degrees, then optionally flip rows."""
    for _ in range((-rotation % 360) // 90):
        coord_map = list(zip(*coord_map[::-1]))
    if flip:
        coord_map = coord_map[::-1]
    return coord_map


def make_matrix_coord_map(dx, dy, serpentine=True, rotation=0, y_flip=False):
    """``coord_map[y][x]`` -> strip index, as BiblioPixel's helper of the same name."""
    result = []
    for y in range(dy):
        if not serpentine or y % 2 == 0:
            result.append([(dx * y) + x for x in range(dx)])
        else:
            result.append([dx * (y + 1) - 1 - x for x in range(dx)])
    return rotate_and_flip(result, rotation, y_flip)


START_CORNERS = ("top_left", "top_right", "bottom_left", "bottom_right")
DIRECTIONS = ("rows", "columns")
_BOOLEANS = {"1": True, "true": True, "yes": True, "on": True,
             "0": False, "false": False, "no": False, "off": False}


class Wiring(object):
    """Where each grid position sits on the pixel string, seen from the front.

    :param width: pixels across
    :param height: pixels down
    :param start: corner of the first grid pixel (``START_CORNERS``)
    :param direction: the string runs along ``rows`` or ``columns``
    :param zigzag: every second line runs back the other way
    :param skip: unused pixels on the string before the grid
    :param total: pixels on the whole string; None = up to the grid's last one.
        Pixels outside the grid are sent black.
    :raises ValueError: on settings that can't describe a string
    """

    def __init__(self, width, height, start="top_left", direction="rows", zigzag=True,
                 skip=0, total=None):
        if width < 1 or height < 1:
            raise ValueError("matrix_width and matrix_height must be at least 1")
        if start not in START_CORNERS:
            raise ValueError("matrix_start must be one of %s" % ", ".join(START_CORNERS))
        if direction not in DIRECTIONS:
            raise ValueError("matrix_direction must be one of %s" % ", ".join(DIRECTIONS))
        if skip < 0:
            raise ValueError("matrix_skip_pixels must be at least 0")
        needed = skip + width * height
        if total is None:
            total = needed
        if total < needed:
            raise ValueError("matrix_total_pixels = %d, but the %dx%d grid needs %d"
                             % (total, width, height, needed))
        self.width, self.height, self.total = width, height, total

        #: positions[row, column] -> index on the string
        self.positions = skip + self._lines(start, direction, zigzag)
        #: drawn[row, column] -> index in the buffer the patterns draw into
        self.drawn = self._lines("top_left", "rows", True)
        # Where each drawn pixel goes on the string
        self._target = numpy.empty(width * height, dtype=numpy.int64)
        self._target[self.drawn.ravel()] = self.positions.ravel()
        self.identity = (total == width * height
                         and bool((self._target == numpy.arange(total)).all()))

    def _lines(self, start, direction, zigzag):
        row, column = numpy.mgrid[0:self.height, 0:self.width]
        if start.startswith("bottom"):
            row = self.height - 1 - row
        if start.endswith("right"):
            column = self.width - 1 - column
        line, along, length = ((row, column, self.width) if direction == "rows"
                               else (column, row, self.height))
        if zigzag:
            along = numpy.where(line % 2 == 1, length - 1 - along, along)
        return line * length + along

    @classmethod
    def from_config(cls, led_config):
        """Build from the ``[led]`` values ``set_led`` collected; blank = legacy."""
        def text(key):
            return str(getattr(led_config, key, "") or "").strip()

        def whole(key, default):
            raw = text(key)
            try:
                return int(raw) if raw else default
            except ValueError:
                raise ValueError("%s = %r is not a whole number" % (key, raw)) from None

        zigzag = text("matrix_zigzag").lower()
        if zigzag and zigzag not in _BOOLEANS:
            raise ValueError("matrix_zigzag = %r is not True or False" % zigzag)
        return cls(led_config.matrix_width, led_config.matrix_height,
                   start=text("matrix_start").lower() or "top_left",
                   direction=text("matrix_direction").lower() or "rows",
                   zigzag=_BOOLEANS.get(zigzag, True),
                   skip=whole("matrix_skip_pixels", 0),
                   total=whole("matrix_total_pixels", None))

    def to_string(self, frame):
        """A drawn frame (RGB bytes) -> the bytes for the whole string."""
        if self.identity:
            return frame
        out = numpy.zeros((self.total, 3), dtype=numpy.uint8)
        out[self._target] = numpy.frombuffer(frame, dtype=numpy.uint8).reshape(-1, 3)
        return out.tobytes()

    def to_grid(self, data):
        """Bytes sent to the string -> (height, width, 3), as seen from the front."""
        return numpy.frombuffer(data, dtype=numpy.uint8).reshape(-1, 3)[self.positions]


class PixelMatrix(object):
    """A ``PixelStrip`` addressed as a matrix, with the drawing calls the patterns use."""

    def __init__(self, width, height, send, serpentine=SERPENTINE,
                 rotation=ROTATION, vert_flip=VERT_FLIP):
        self.matrix_width = width
        self.matrix_height = height
        self.serpentine = serpentine
        self.vert_flip = vert_flip
        self.strip = PixelStrip(width * height, send)
        self.set_rotation(rotation, serpentine)
        # Drawing space: rotation 90/270 swaps the axes (fixed at construction,
        # as BiblioPixel did, even when a later map uses another rotation)
        if rotation in (90, 270):
            self.width, self.height = height, width
        else:
            self.width, self.height = width, height

    def set_rotation(self, rotation, serpentine=True):
        """Rebuild the coordinate map (the legacy ``mmcm``)."""
        self.coord_map = make_matrix_coord_map(self.matrix_width, self.matrix_height,
                                               serpentine=serpentine, rotation=rotation,
                                               y_flip=self.vert_flip)

    def set(self, x, y, color=None):
        """Set pixel (x, y). Out of range is ignored; negatives wrap (BiblioPixel)."""
        try:
            pixel = self.coord_map[y][x]
        except IndexError:
            return
        self.strip.colors[pixel] = color or (0, 0, 0)

    def all_off(self):
        self.strip.all_off()

    def set_brightness(self, brightness):
        self.strip.set_brightness(brightness)

    def push_to_driver(self):
        self.strip.push_to_driver()

    def draw_line(self, x0, y0, x1, y1, color):
        """Bresenham line, endpoints included."""
        steep = abs(y1 - y0) > abs(x1 - x0)
        if steep:
            x0, y0 = y0, x0
            x1, y1 = y1, x1
        if x0 > x1:
            x0, x1 = x1, x0
            y0, y1 = y1, y0
        dx = x1 - x0
        dy = abs(y1 - y0)
        err = dx / 2
        ystep = 1 if y0 < y1 else -1
        for x in range(x0, x1 + 1):
            if steep:
                self.set(y0, x, color)
            else:
                self.set(x, y0, color)
            err -= dy
            if err < 0:
                y0 += ystep
                err += dx

    def draw_circle(self, x0, y0, r, color):
        """Circle outline (midpoint algorithm, as Adafruit GFX)."""
        f = 1 - r
        ddf_x = 1
        ddf_y = -2 * r
        x = 0
        y = r
        self.set(x0, y0 + r, color)
        self.set(x0, y0 - r, color)
        self.set(x0 + r, y0, color)
        self.set(x0 - r, y0, color)
        while x < y:
            if f >= 0:
                y -= 1
                ddf_y += 2
                f += ddf_y
            x += 1
            ddf_x += 2
            f += ddf_x
            for px, py in ((x0 + x, y0 + y), (x0 - x, y0 + y), (x0 + x, y0 - y),
                           (x0 - x, y0 - y), (x0 + y, y0 + x), (x0 - y, y0 + x),
                           (x0 + y, y0 - x), (x0 - y, y0 - x)):
                self.set(px, py, color)

    def draw_char(self, x, y, char, color, bg):
        """Draw one 6x4 glyph at (x, y); returns the columns used."""
        code = ord(char)
        glyph = led_font.GLYPHS[code] if code < len(led_font.GLYPHS) else led_font.UNDEF
        fw = len(glyph)
        for i in range(fw + led_font.SEP):
            x_pos = x + i
            if max(0, 1 - fw) <= x_pos < self.width:
                line = glyph[i] if i < fw else 0
                for j in range(led_font.HEIGHT):
                    y_pos = y + j
                    if y_pos < self.height and y_pos + led_font.HEIGHT - 1 >= 0:
                        if line & 0x1:
                            self.set(x_pos, y_pos, color)
                        elif bg is not None and tuple(bg) != tuple(color):
                            self.set(x_pos, y_pos, bg)
                    line >>= 1
        return fw + led_font.SEP

    def draw_text(self, text, x, y, color, bg=colors.Off):
        """Draw a line of text from (x, y), stopping at the right edge."""
        for char in text:
            if char == '\n':
                y += led_font.HEIGHT
                x = 0
            elif char != '\r':
                x += self.draw_char(x, y, char, color, bg)
                if x >= self.width:
                    break

    def show_image(self, img):
        """Draw a PIL RGBA image at (0, 0), alpha scaling each pixel."""
        self.all_off()
        w = min(self.width, img.size[0])
        h = min(self.height, img.size[1])
        for x in range(w):
            for y in range(h):
                rgba = img.getpixel((x, y))
                r, g, b = rgba[:3]
                a = rgba[3] if len(rgba) == 4 else 255
                self.set(x, y, colors.Off if a == 0 else scale((r, g, b), a))


class SacnMatrixLed(object):
    """A pixel matrix on an sACN receiver, driven by show channel levels."""

    def __init__(self, led_config, sender=None):
        self.led_config = led_config
        self.write_all = self.write_matrix
        self.all_set_on = False
        self.test = False

        channels = self.led_config.led_count
        self.leds = numpy.zeros(channels)
        self.pattern_color = self.led_config.pattern_color
        self.color_map = [list(c) for c in color_map]
        self.rgb = [self.color_map[int((float(x) / channels) * 255)] for x in range(channels)]
        self.skip = self.led_config.update_throttle
        self.update_skip = self.skip
        self.max_brightness = self.led_config.max_brightness / 100.0

        self.w = self.led_config.matrix_width
        self.h = self.led_config.matrix_height
        self.led_count = self.w * self.h
        self.patterns = self._check_patterns(list(self.led_config.matrix_pattern_type))

        # Matrices map 1:1 onto a Nanoleaf strip: stretching would put pixels
        # in the wrong rows.
        self.fit = "exact"
        self.wiring = Wiring.from_config(self.led_config)
        self.sender = sender if sender is not None else make_sender(self.led_config, fit=self.fit)
        self.led = PixelMatrix(self.w, self.h, self._send)

        # Matrix show files (matrix_show.py): with matrix_show on, frames that
        # carry a song position draw the song's animation where it has one.
        self.wants_position = _BOOLEANS.get(
            str(getattr(self.led_config, "matrix_show", "") or "").strip().lower(), False)
        self._show = None       # the last MatrixShow checked
        self._show_ok = False   # whether its grid size matches this one

        # Screens between songs (matrix_idle.py): with idle_screens set, the
        # pre/postshow draws them here (write_idle) instead of the relays.
        # Its own flag: idle screens must not turn song matrix shows on.
        self.idle_show = matrix_idle.from_config(self.led_config, self.w, self.h)
        self.wants_idle = self.idle_show is not None
        # Idle text lights few pixels, so it may run brighter than the
        # patterns (idle_brightness); None = max_brightness
        self.idle_level = matrix_idle.brightness_from_config(self.led_config)

        # pattern state (legacy matrix_setup)
        self.p_num = 0
        self.p_type = None
        self.last_type = ""
        self.beats = 0
        self.drops = [[0] * self.h for _ in range(self.w)]
        self._len = (self.w * 2) + (self.h * 2) - 2
        self._step = 1
        self._bstep = 0
        self.midxa, self.midxb = self._centre(self.h)
        self.midya, self.midyb = self._centre(self.w)
        self.images = []
        if "IMAGE" in self.patterns:
            self._load_images()

        cmap = self.led_config.pattern_color_map
        if cmap == 'MAP1A':
            self.color_map[255] = self.pattern_color
        if cmap == 'MAP2A':
            self.color_map[0] = self.pattern_color

        self.led.set_brightness(int(self.max_brightness * 255))
        log.info(f"LED matrix: {self.w}x{self.h} ({self.led_count} pixels) "
                 f"{describe_sender(self.led_config, self.sender)}, "
                 f"patterns {','.join(self.patterns)}"
                 + (f", idle screens {','.join(s.name for s in self.idle_show.screens)}"
                    if self.idle_show else ""))

    def _send(self, frame):
        self.sender.send(self.wiring.to_string(frame))

    @staticmethod
    def _centre(n):
        """The centre pixel(s) of n: (a, b), equal when n is odd."""
        mid = int(n / 2)
        return (mid, mid - 1) if n % 2 == 0 else (mid, mid)

    @staticmethod
    def _check_patterns(names):
        names = [n.strip() for n in names if n.strip()]
        unknown = [n for n in names if n not in PATTERNS]
        if unknown:
            log.warning(f"Unknown matrix_pattern_type {','.join(unknown)} ignored "
                        f"(known: {', '.join(PATTERNS)})")
        names = [n for n in names if n in PATTERNS]
        return names or ["SBARS"]

    def _load_images(self):
        """Load image_path's frames for IMAGE; on failure, drop IMAGE and carry on."""
        try:
            from PIL import Image, ImageSequence
            for frame in ImageSequence.Iterator(Image.open(self.led_config.image_path)):
                rgba = Image.new("RGBA", frame.size)
                rgba.paste(frame)
                self.images.append(rgba)
            self.base_image = Image.new("RGBA", self.images[0].size)
        except Exception as e:  # missing Pillow, bad path, bad image
            log.error(f"IMAGE matrix pattern disabled: can't load "
                      f"{self.led_config.image_path!r} ({e})")
            self.images = []
            self.patterns = [p for p in self.patterns if p != "IMAGE"] or ["SBARS"]

    def exit_function(self):
        if not self.all_set_on:
            self.all_leds_off()

    def close(self):
        """Close the transport (sACN socket, Nanoleaf stream). Safe to repeat."""
        self.sender.close()

    def release(self):
        """Pre/postshow ``restore``: see ``led_module.release_sender``."""
        release_sender(self)

    def all_leds_off(self):
        self.leds = numpy.zeros(self.led_config.led_count)
        self.led.all_off()
        self.led.push_to_driver()

    def all_leds_on(self):
        self.leds = numpy.ones(self.led_config.led_count)
        self.update_skip = 0
        self.write_all(self.leds)

    def write_leds(self, pin, value):
        self.leds[pin] = value
        self.update_skip = 0
        self.write_all(self.leds)


    def write_now(self, pin_list):
        """Draw a frame now, ignoring ``update_throttle`` (see led_module)."""
        self.update_skip = 0
        self.write_all(pin_list)
    def write(self, pin, color):
        """Set strip pixel ``pin`` to hue ``color`` (0-255) and send."""
        self.led.strip.set(pin, scale(self.color_map[color], color))
        self.led.push_to_driver()

    def draw_grid(self, grid):
        """Show a (matrix_height, matrix_width, 3) RGB picture, upright."""
        self.led.strip.colors[self.wiring.drawn] = grid
        self.led.push_to_driver()

    def set_next_song(self, title):
        """Name the song the ``next`` idle screen shows (None hides it)."""
        if self.idle_show is not None:
            self.idle_show.set_next_song(title)

    def write_idle(self, now):
        """Draw the idle screen for wall-clock time ``now`` (epoch seconds).

        Ignores ``update_throttle``: the pre/postshow ticks at its own rate.
        Drawn at ``idle_brightness`` when set; the grid is back at
        ``max_brightness`` as soon as the frame is sent.
        """
        if self.idle_show is None:
            return
        self._draw_at(self.idle_show.frame_at(now), self.idle_level)

    def _draw_at(self, frame, level):
        """Draw ``frame`` at brightness ``level`` (0-255; None = as it is)."""
        if level is None:
            self.draw_grid(frame)
            return
        normal = self.led.strip.brightness
        self.led.set_brightness(level)
        try:
            self.draw_grid(frame)
        finally:
            self.led.set_brightness(normal)

    def write_scene(self, scene, now):
        """Draw a wall-clock scene's grid picture: its text at
        ``idle_brightness`` when set, the rest at ``max_brightness``."""
        level = self.idle_level if scene.is_text(now) else None
        self._draw_at(scene.grid(self.w, self.h, now), level)

    def _select_pattern(self, pin_list):
        """Pick this frame's pattern; several patterns rotate on bass "beats"."""
        if len(self.patterns) == 1:
            return self.patterns[0]
        n = len(pin_list)
        for pin in range(n):
            self.beats += pin_list[pin] * (n / (pin + 1)) * 0.002
        if self.beats > self.led_config.beats and self._bstep == 0:
            self.beats = 0
            self.p_num = (self.p_num + 1) % len(self.patterns)
        return self.patterns[self.p_num]

    def _set_map(self, p_type):
        """BANNER draws on a map rotated 180 degrees from the others (legacy mmcm)."""
        if self.last_type == p_type:
            return
        self.last_type = p_type
        if p_type == 'BANNER':
            self.led.set_rotation((ROTATION + 180) % 360, SERPENTINE)
        else:
            self.led.set_rotation(ROTATION, True)

    def _show_frame(self, position):
        """The matrix show's picture for ``position``, or None for the pattern."""
        if position is None or not self.wants_position:
            return None
        show = getattr(position, "show", None)
        if show is None:
            return None
        if show is not self._show:
            self._show = show
            self._show_ok = (show.width, show.height) == (self.w, self.h)
            if not self._show_ok:
                log.warning(f"Matrix show is {show.width}x{show.height} but this grid is "
                            f"{self.w}x{self.h}: playing the normal patterns instead")
        if not self._show_ok:
            return None
        return show.frame_at(position.seconds)

    def write_matrix(self, pin_list, position=None):
        """Draw one frame of channel levels (0-1) and send it.

        :param position: optional ``matrix_show.SongPosition``; while its show
            has a cue, the show's picture is drawn instead of the pattern
        """
        if self.update_skip != 0:
            self.update_skip -= 1
            if self.update_skip >= 0:
                return

        grid = self._show_frame(position)
        if grid is not None:
            self.draw_grid(grid)
            self.update_skip = self.skip
            return

        pin_list = numpy.clip(numpy.asarray(pin_list, dtype=float), 0.0, 1.0)
        self.p_type = self._select_pattern(pin_list)
        self._set_map(self.p_type)
        self.led.all_off()
        if len(pin_list):
            getattr(self, "_draw_" + self.p_type.lower())(pin_list)
        self.led.push_to_driver()
        self.update_skip = self.skip

    # --- patterns (ported from led_bibliopixel.Led.write_matrix) -------------

    def _draw_sbars(self, pin_list):
        """Spectrum bars: one row per channel, length = level, hue along the bar."""
        h, w = self.h, self.w
        for y in range(h):
            y_ind = int((float(len(pin_list)) / h) * y)
            for x_cord in range(int(pin_list[y_ind] * float(w))):
                rgb = self.color_map[int(255.0 * float(x_cord) / float(w))]
                self.led.set(y_ind, x_cord, rgb)

    def _draw_mbars(self, pin_list):
        """Waterfall: each frame's levels scroll along the matrix width."""
        h, w = self.h, self.w
        self.drops.append([int(x * 255) for x in pin_list])
        for y_cord in range(w):
            row = self.drops[y_cord]
            for x in range(h):
                x_ind = int((float(len(pin_list)) / h) * x)
                level = row[x_ind] if x_ind < len(row) else 0
                if level > 64:
                    rgb = scale(self.color_map[255 - level], int(level * 0.5))
                    self.led.set(x, w - 1 - y_cord, rgb)
        del self.drops[0]

    def _draw_image(self, pin_list):
        """Blend the image's frames, one per channel, for channels above 0.55."""
        from PIL import ImageChops, ImageEnhance
        complete_image = self.base_image
        for pin in range(min(len(pin_list), len(self.images))):
            if pin_list[pin] > 0.55:
                complete_image = ImageChops.add_modulo(
                    complete_image,
                    ImageEnhance.Brightness(self.images[pin]).enhance(pin_list[pin]))
        self.led.show_image(ImageEnhance.Brightness(complete_image)
                            .enhance(self.max_brightness * 0.5))

    def _draw_pinwheel(self, pin_list):
        """Rainbow spokes from the centre, spinning faster with more bass."""
        h, w = self.h, self.w
        amt = 0
        for pin in range(len(pin_list)):
            amt += pin_list[pin] * (len(pin_list) / (pin + 1)) * 0.25
        amt = int(amt)

        pos = 0
        spokes = ([(self.midxa, self.midya, x, 0) for x in range(h)]
                  + [(self.midxb, self.midyb, h - 1, y) for y in range(w)]
                  + [(self.midxb, self.midyb, x, w - 1) for x in range(h - 1, -1, -1)]
                  + [(self.midxa, self.midya, 0, y) for y in range(w - 1, -1, -1)])
        for x0, y0, x1, y1 in spokes:
            self.led.draw_line(x0, y0, x1, y1, colors.hue_helper(pos, self._len, self._step))
            pos += 1

        self._step += amt
        if self._step >= 255:
            self._step = 0

    def _draw_cbars(self, pin_list):
        """Bars across the rows, growing from the middle, one channel per column band."""
        w = self.w
        channels = self.led_config.led_channel_count
        for y in range(w):
            index = int((y / float(w)) * float(channels))
            if index >= len(pin_list):
                continue
            level = pin_list[index]
            brightness = int(255 * level)
            rgb = scale(self.color_map[brightness], brightness)
            mlvl = int(level * self.midxa)
            self.led.draw_line(self.midxa - mlvl, y, self.midxb + mlvl, y, rgb)

    def _draw_circles(self, pin_list):
        """Concentric rings, one per channel, brightness = level."""
        w = self.w
        channels = self.led_config.led_channel_count
        for pin in range(min(channels, len(pin_list), len(self.rgb))):
            c = scale(self.rgb[pin], int(pin_list[pin] * 255))
            self.led.draw_circle(self.midxa, self.midyb, int(pin * ((w / 2) / channels)), c)

    def _draw_banner(self, pin_list):
        """Scroll banner_text, coloured by the loudest channel."""
        loudest = int(numpy.argmax(pin_list))
        rgb = self.rgb[min(loudest, len(self.rgb) - 1)]
        text = self.led_config.banner_text[int(self._bstep):int(self._bstep) + 4]
        self.led.draw_text(text, 1, 1, rgb, colors.Off)
        self._bstep += 0.1
        if self._bstep >= len(self.led_config.banner_text):
            self._bstep = 0
