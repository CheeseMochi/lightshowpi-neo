"""LedOutput: wraps a led_module.Led (or its multiprocess proxy) as an Output."""
from outputs.base import Output


class LedOutput(Output):
    """Drive one LED config from show frames.

    Which slice of the show's channels the LEDs follow depends on the LED
    config's ``led_channel_configuration``:

    * ``EXTEND``: the config's own block of columns, ``[start, end)``.
      ``set_led`` records it per config (``channel_start``/``channel_end``),
      so several EXTEND configs each see only their own channels and never
      the virtual channels that follow. Without an explicit range it falls
      back to ``physical_gpio_len`` to the end of the frame (v0.9.x).
    * anything else (``MIRROR``, ``LEDONLY``): the first ``gpio_len`` channels

    Network clients receive the server's whole array and pass it through
    unsliced (``slice_levels=False``), matching v0.9.x behaviour.
    """

    def __init__(self, led, channel_configuration, physical_gpio_len, gpio_len,
                 slice_levels=True, name="led", start=None, end=None):
        self.led = led
        self.channel_configuration = (channel_configuration or "").upper()
        self.physical_gpio_len = physical_gpio_len
        self.gpio_len = gpio_len
        self.slice_levels = slice_levels
        self.name = name
        # Not "start": that would shadow Output.start(), which
        # ThreadedOutput and Hardware.start_outputs call.
        self.channel_start = physical_gpio_len if start is None else start
        self.channel_end = end
        # A matrix with matrix_show on draws the song's animation from the
        # song position. "is True": a multiprocess proxy (or a mock) has no
        # such attribute, and those must keep the one-argument calls.
        self.wants_position = getattr(led, "wants_position", False) is True
        # A matrix with idle_screens draws them between songs (same "is True")
        self.wants_idle = getattr(led, "wants_idle", False) is True

    def select(self, levels):
        """Return the part of a show frame this LED config displays."""
        if not self.slice_levels:
            return levels
        if self.channel_configuration == "EXTEND":
            return levels[self.channel_start:self.channel_end]
        return levels[:self.gpio_len]

    def write_frame(self, levels, position=None):
        if position is not None and self.wants_position:
            self.led.write_all(self.select(levels), position)
        else:
            self.led.write_all(self.select(levels))

    def write_frame_now(self, levels):
        """Like write_frame, but past the LED config's ``update_throttle``."""
        write_now = getattr(self.led, "write_now", None)
        if callable(write_now):
            write_now(self.select(levels))
        else:
            self.write_frame(levels)

    def write_idle(self, now):
        if self.wants_idle:
            self.led.write_idle(now)

    def write_scene(self, scene, now):
        write_scene = getattr(self.led, "write_scene", None)
        if callable(write_scene):
            write_scene(scene, now)

    def set_next_song(self, title):
        if self.wants_idle:
            self.led.set_next_song(title)

    def all_on(self):
        self.led.all_set_on = True
        self.led.all_leds_on()

    def all_off(self):
        self.led.all_set_on = False
        self.led.all_leds_off()

    def release(self):
        """Nanoleaf puts back its own scene; LEDs without one turn off."""
        self.led.all_set_on = False
        release = getattr(self.led, "release", None)
        if callable(release):
            release()
        else:
            self.led.all_leds_off()

    def close(self):
        """Close the LED driver's connection when it has one (e.g. Nanoleaf)."""
        close = getattr(self.led, "close", None)
        if callable(close):
            close()
