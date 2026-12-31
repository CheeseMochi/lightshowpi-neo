#!/usr/bin/env python
#
# Licensed under the BSD license.  See full license in LICENSE file.
# http://www.lightshowpi.org/
#
# Author: Tom Enos (tomslick.ca@gmail.com)
# Author: Ken B
"""
LED strips for LightShowPi: show channel levels drawn as pixel patterns.

``Led(led_config)`` returns the object that drives one LED config:

* ``led_connection = SACN`` with ``led_configuration = STRIP`` (the usual
  setup, e.g. an ESPixelStick) runs natively here: numpy pixel buffer,
  ``led_colors`` for colours and ``driver_sacn.SacnSender`` on the wire.
  No BiblioPixel needed.
* ``led_connection = SACN`` with ``led_configuration = MATRIX`` (a strip
  folded zigzag into rows) runs natively in ``led_matrix.py``.
* ``led_connection = NANOLEAF`` (STRIP or MATRIX) draws the same way and
  streams the pixels to Nanoleaf Essentials lights with
  ``driver_nanoleaf.NanoleafSender`` (settings in the LED file's
  ``[nanoleaf]`` section). ``make_sender`` picks the transport.
* SPI and SERIAL connections still use the BiblioPixel code in
  ``led_bibliopixel.py``. BiblioPixel is unmaintained and
  isn't installable on the Python versions Neo runs, so those configs raise
  ``ImportError`` with an explanation instead.

Pattern and colour behaviour matches the BiblioPixel version: same hue table,
same ``color_scale`` maths, same brightness scaling (``max_brightness`` as a
0-255 level applied as ``int(level * c)`` per channel), and colour order left
to the receiver, as before for sACN.
"""

import logging

import numpy

import led_colors as colors
import led_group
from driver_sacn import SacnSender
from led_color_maps import lspi_color_maps

log = logging.getLogger(__name__)

color_map = [list(colors.hue2rgb(c)) for c in range(256)]
scale = colors.color_scale
int_map = [colors.Green for _ in range(0, 80)] + \
          [colors.Yellow for _ in range(80, 160)] + \
          [colors.Red for _ in range(160, 256)]


# Connections drawn natively here: the pixel buffer is the same, only the
# transport built by make_sender() differs.
NATIVE_CONNECTIONS = ("SACN", "NANOLEAF")


def make_sender(led_config, fit="stretch"):
    """The transport for an LED config: ``send(rgb_bytes)`` and ``close()``.

    :param led_config: the ``cm.led`` section
    :param fit: how a Nanoleaf device maps the buffer onto its LEDs:
        ``stretch`` (strips) or ``exact`` (matrices); ignored by sACN
    """
    if led_config.led_connection == "NANOLEAF":
        import driver_nanoleaf
        return driver_nanoleaf.NanoleafSender.from_config(
            getattr(led_config, "nanoleaf", None), channel_order=led_config.channel_order,
            fit=fit)
    return SacnSender(led_config.sacn_address,
                      port=led_config.sacn_port,
                      universe=led_config.universe_start,
                      universe_boundary=led_config.universe_boundary,
                      broadcast=led_config.sacn_broadcast)


def release_sender(led):
    """Hand ``led``'s lights back to the device (``sender.release``), or turn
    them off when the transport has no scene of its own (sACN)."""
    release = getattr(led.sender, "release", None)
    if callable(release):
        release()
    else:
        led.all_leds_off()


def describe_sender(led_config, sender):
    """Where the pixels go, for the startup log."""
    describe = getattr(sender, "describe", None)
    if callable(describe):
        return "to " + describe()
    return (f"over sACN to {led_config.sacn_address}, "
            f"universe {led_config.universe_start}+")


def Led(led_config, sender=None):
    """Create the LED driver for ``led_config`` (see the module docstring).

    :param sender: where frames go (``send(rgb_bytes)``, ``close()``) instead
        of the config's own device. The pattern lab records frames with it;
        native connections only.
    """
    native = led_config.led_connection in NATIVE_CONNECTIONS
    if native and led_config.led_configuration == "STRIP":
        return SacnStripLed(led_config, sender=sender)
    if native and led_config.led_configuration == "MATRIX":
        import led_matrix
        return led_matrix.SacnMatrixLed(led_config, sender=sender)
    if led_config.led_connection == "NANOLEAF":
        raise ValueError("led_connection = NANOLEAF needs led_configuration = STRIP or MATRIX")
    try:
        import led_bibliopixel
    except ImportError as e:
        raise ImportError(
            f"LED config uses led_connection = {led_config.led_connection}, "
            f"led_configuration = {led_config.led_configuration}, which still needs "
            f"BiblioPixel ({e}). Only SACN (STRIP or MATRIX) runs without it.") from e
    return led_bibliopixel.Led(led_config)


class PixelStrip(object):
    """
    An RGB pixel buffer with the drawing calls the patterns use.

    Mirrors the BiblioPixel ``Strip`` calls ``led_module`` relied on:
    ``set``, ``fill`` (inclusive end; ``end < 0`` means the last pixel),
    ``all_off``, ``set_brightness`` and ``push_to_driver``.
    """

    def __init__(self, num, send):
        self.num = num
        self.colors = numpy.zeros((num, 3), dtype=numpy.int64)
        self.brightness = 255
        self._send = send

    def set(self, pixel, color):
        """Set one pixel; positions outside the strip are ignored."""
        if 0 <= pixel < self.num:
            self.colors[pixel] = color

    def fill(self, color, start=0, end=-1):
        """Set pixels ``start`` to ``end`` inclusive."""
        start = max(start, 0)
        if end < 0 or end >= self.num:
            end = self.num - 1
        if start <= end:
            self.colors[start:end + 1] = color

    def all_off(self):
        self.colors[:] = 0

    def set_brightness(self, brightness):
        """Overall brightness, 0-255."""
        self.brightness = brightness

    def frame(self):
        """The RGB bytes to send: each channel scaled by brightness, truncated."""
        level = self.brightness / 255.0
        scaled = (self.colors.clip(0, 255) * level).astype(numpy.uint8)
        return scaled.tobytes()

    def push_to_driver(self):
        self._send(self.frame())


class SacnStripLed(object):
    """A pixel strip on an sACN receiver, driven by show channel levels."""

    def __init__(self, led_config, sender=None):
        self.led_config = led_config
        self.write_all = self.write_full
        self.all_set_on = False
        self.test = False

        channels = self.led_config.led_count
        self.leds = numpy.zeros(channels)

        self.per_channel = self.led_config.per_channel
        self.pattern_color = self.led_config.pattern_color
        self.pattern_color_map = self.led_config.pattern_color_map

        self.color_map = [list(c) for c in color_map]
        self.last = channels - 1
        self.rgb = [self.color_map[int((float(x) / (self.last + 1)) * 255)]
                    for x in range(channels)]
        self.skip = self.led_config.update_throttle
        self.update_skip = self.skip
        self.max_brightness = self.led_config.max_brightness / 100.0

        if self.led_config.custom_per_channel:
            self.led_count = sum(self.led_config.custom_per_channel)
        else:
            self.led_count = channels * self.led_config.per_channel

        # pattern_type = GROUP: draw one group and repeat it along the strip.
        # Nanoleaf repeats it over the device's LEDs (fit "tile"); sACN draws
        # strip_pixels pixels.
        self.group = None
        fit = "stretch"
        if getattr(self.led_config, "pattern_type", "") == "GROUP":
            self.group = group_from_config(self.led_config)
            if self.led_config.led_connection == "NANOLEAF":
                fit = "tile"
                self.led_count = self.group.length
            else:
                self.led_count = _int_value(self.led_config, "strip_pixels", self.led_count,
                                            minimum=1)

        self.fit = fit
        self.sender = sender if sender is not None else make_sender(self.led_config, fit=fit)
        self.led = PixelStrip(self.led_count, self.sender.send)

        if self.pattern_color_map == 'MAP1A':
            self.color_map[255] = self.pattern_color
            self.pattern_color_map = 'MAP1'
        if self.pattern_color_map == 'MAP2A':
            self.color_map[0] = self.pattern_color
            self.pattern_color_map = 'MAP2'

        self.led.set_brightness(int(self.max_brightness * 255))
        log.info(f"LED strip: {self.led_count} pixels {describe_sender(self.led_config, self.sender)}")

    def exit_function(self):
        if not self.all_set_on:
            self.all_leds_off()

    def close(self):
        """Close the transport (sACN socket, Nanoleaf stream). Safe to repeat."""
        self.sender.close()

    def release(self):
        """Pre/postshow ``restore``: Nanoleaf puts back its own scene; other
        transports have none, so the strip goes dark."""
        release_sender(self)

    def all_leds_off(self):
        self.leds = numpy.zeros(self.led_config.led_count)
        self.led.all_off()
        self.led.push_to_driver()

    def all_leds_on(self):
        self.leds = numpy.ones(self.led_config.led_count)
        self.update_skip = 0
        if self.group is not None:
            # every member lit in its colour, whatever the mode
            self._push_group(self.group.all_on())
            return
        self.write_all(self.leds)

    def write_leds(self, pin, value):
        self.leds[pin] = value
        self.update_skip = 0
        self.write_all(self.leds)

    def write_now(self, pin_list):
        """Draw a frame now, ignoring ``update_throttle`` (pre/postshow
        ``mirror`` sends a frame only when a channel changes)."""
        self.update_skip = 0
        self.write_all(pin_list)

    def write(self, pin, color):
        self.led.set(pin, scale(self.color_map[color], color))
        self.led.push_to_driver()

    def channel_color(self, pin, level, brightness):
        """The RGB colour for one channel at ``level`` (0-1), per ``pattern_color_map``."""
        cmap = self.pattern_color_map
        if cmap == 'MONO':
            return (int(level * self.pattern_color[0]),
                    int(level * self.pattern_color[1]),
                    int(level * self.pattern_color[2]))
        if cmap == 'FREQ1':
            rgb = self.rgb[pin]
            return (int(rgb[0] * level), int(rgb[1] * level), int(rgb[2] * level))
        if cmap == 'FREQ1A':
            rgb = self.rgb[pin] if brightness < 255 else self.pattern_color
            return (int(rgb[0] * level), int(rgb[1] * level), int(rgb[2] * level))
        if cmap == 'MAP1':
            return scale(self.color_map[brightness], brightness)
        if cmap == 'MAP2':
            return scale(self.color_map[255 - brightness], brightness)
        if cmap in lspi_color_maps.map:
            return scale(lspi_color_maps.map[cmap][255 - brightness], brightness)
        return (brightness, brightness, brightness)

    def write_full(self, pin_list):
        """Draw one frame of channel levels (0-1) and send it."""
        if self.group is not None:
            # every frame reaches the beat detector, drawn or not
            self.group.observe(pin_list)
        if self.update_skip != 0:
            self.update_skip -= 1
            if self.update_skip >= 0:
                return

        if self.group is not None:
            self._push_group(self.group.frame(pin_list, observe=False))
            self.update_skip = self.skip
            return

        self.led.all_off()

        pin_list = numpy.clip(numpy.asarray(pin_list, dtype=float), 0.0, 1.0)
        brightnesses = (pin_list * 255).astype(int)
        half_channels = self.led_config.per_channel / 2
        midl = int(half_channels)
        custom = self.led_config.custom_per_channel
        pattern = self.led_config.pattern_type

        for pin, (level, brightness) in enumerate(zip(pin_list, brightnesses)):
            if custom:
                if pin >= len(custom):
                    break
                sled = sum(custom[0:pin])
                midl = int(custom[pin] / 2)
            else:
                sled = pin * self.per_channel

            rgb = self.channel_color(pin, level, brightness)

            if pattern == 'CBARS':
                mlvl = int(level * midl)
                self.led.fill(rgb, sled + midl - mlvl, sled + midl + mlvl)

            elif pattern == 'FULL':
                self.led.fill(rgb, sled, sled + self.led_config.per_channel - 1)

            elif pattern == 'LBARS':
                midl = int(half_channels) + sled
                for gled in range(0, int(half_channels * level)):
                    self.led.set(midl + gled, int_map[int((float(gled) / half_channels) * 255)])
                    self.led.set(midl - gled, int_map[int((float(gled) / half_channels) * 255)])

        self.led.push_to_driver()
        self.update_skip = self.skip

    def write_scene(self, scene, now):
        """Draw a wall-clock scene's strip picture, at ``max_brightness``.

        Sent past the pattern's pixel buffer: with GROUP that holds one short
        group, but the scene gets every LED of the device (known once a
        Nanoleaf has connected; until then its driver fits the picture).
        """
        count = getattr(self.sender, "leds", None) or self.led_count
        pixels = scene.strip(count, now) * (self.led.brightness / 255.0)
        self.sender.send(pixels.astype(numpy.uint8).tobytes())

    def _push_group(self, group_pixels):
        """Repeat one GROUP group along the strip and send it."""
        self.led.colors[:] = led_group.tile(group_pixels, self.led.num)
        self.led.push_to_driver()


def _int_value(led_config, key, default, minimum=0):
    """An integer GROUP setting; blank gives ``default``."""
    raw = str(getattr(led_config, key, "") or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ValueError("%s = %r is not a whole number" % (key, raw)) from None
    if value < minimum:
        raise ValueError("%s must be at least %d" % (key, minimum))
    return value


def group_from_config(led_config):
    """The ``led_group.GroupPattern`` for an LED config with pattern_type = GROUP.

    :raises ValueError: on a bad GROUP setting (the LED config doesn't start)
    """
    raw_step = str(getattr(led_config, "group_min_step", "") or "").strip()
    try:
        min_step = float(raw_step) if raw_step else 0.25
    except ValueError:
        raise ValueError("group_min_step = %r is not a number of seconds" % raw_step) from None
    return led_group.GroupPattern(
        size=_int_value(led_config, "group_size", 3, minimum=1),
        pixels=_int_value(led_config, "group_pixels", 1, minimum=1),
        mode=str(getattr(led_config, "group_mode", "") or "FREQ").strip() or "FREQ",
        colors=led_group.parse_colors(getattr(led_config, "group_colors", "")),
        min_step=min_step)
