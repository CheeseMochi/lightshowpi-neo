"""Base class for show outputs."""


class Output(object):
    """One destination for show frames.

    Subclasses implement :meth:`write_frame`; the rest have safe defaults.

    :ivar name: short label for logs
    :ivar latency_s: how far behind the frame the output physically lags
    :ivar max_fps: highest useful frame rate, or None for unlimited
    :ivar wants_position: whether :meth:`write_frame` takes ``position`` too
    """

    name = "output"
    latency_s = 0.0
    max_fps = None
    #: True when write_frame also takes a song position (matrix_show.SongPosition)
    wants_position = False
    #: True when the output draws idle screens between songs (write_idle)
    wants_idle = False

    def start(self):
        """Open connections or threads. Called once before the first frame."""

    def write_frame(self, levels):
        """Show one frame.

        :param levels: per-channel levels, 0.0 to 1.0
        :type levels: numpy.ndarray
        """
        raise NotImplementedError

    def write_frame_now(self, levels):
        """Show one frame that must not be skipped (pre/postshow ``mirror``
        sends a frame only when a channel changes). Default: write_frame."""
        self.write_frame(levels)

    def write_idle(self, now):
        """Draw the idle screen for wall-clock time ``now`` (pre/postshow,
        outputs with ``wants_idle`` only). Default: nothing."""

    def set_next_song(self, title):
        """Name the song the idle screens announce, None when unknown (outputs
        with ``wants_idle`` only). Default: nothing."""

    def write_scene(self, scene, now):
        """Draw a wall-clock scene (new_year.NewYearShow) for time ``now``:
        ``scene.grid`` on a grid, ``scene.strip`` on a strip. Default: nothing."""

    def all_on(self):
        """Turn the whole output on (used by --state on and test patterns)."""

    def all_off(self):
        """Turn the whole output off."""

    def release(self):
        """Hand the lights back to the device for the pre/postshow
        (``prepostshow_leds = restore``). Default: turn the output off."""
        self.all_off()

    def close(self):
        """Release resources. Safe to call more than once."""

    def __repr__(self):
        return "<%s %s>" % (type(self).__name__, self.name)
