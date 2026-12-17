"""Nanoleaf transport for LED configs (``led_connection = NANOLEAF``).

``NanoleafSender`` has the same ``send(frame)``/``close()`` shape as
``driver_sacn.SacnSender``, so the LED strip and matrix classes draw their
patterns exactly as they do for sACN and only the wire changes. ``frame`` is
the RGB bytes of the pixel buffer (3 bytes per pixel).

It streams per-LED colours with extControl v2 (Essentials, e.g. NL73K3
Permanent Outdoor Lights). Behaviour carried over from
``outputs.nanoleaf.NanoleafOutput``:

* No network in ``__init__``. The first ``send`` reads the LED count, turns
  the device on, sets brightness and enables stream mode. Hardware always
  runs NANOLEAF configs on a ThreadedOutput, so this happens off the audio
  loop.
* Stream mode is re-enabled every ``reassert_s`` seconds, so lights that were
  power-cycled or dropped off Wi-Fi rejoin the show by themselves.
* Errors raise; ThreadedOutput logs them and retries with back-off.
* ``close`` blacks the strip out and, with ``restore``, puts back the scene
  that was showing before the show.

Fitting the pixel buffer onto the device's LEDs (``fit``):

* ``stretch`` (strips): nearest-neighbour resample of the N buffer pixels to
  the device's LED count, so each show channel still covers an equal share of
  the strip whatever ``per_channel`` is. 1:1 when the counts match.
* ``exact`` (matrices): pixel i goes to LED i, because resampling a folded
  matrix would put pixels in the wrong rows. LEDs past the buffer stay dark;
  buffer pixels past the device are dropped (logged once).
* ``tile`` (``pattern_type = GROUP``): the buffer is one group, repeated
  end to end over all the device's LEDs; the last copy may be cut short.

Protocol details and sources: py/nanoleaf_protocol.py.
"""
import logging
import time

import numpy

import nanoleaf_protocol as nl

log = logging.getLogger(__name__)

COLOR_ORDERS = ("RGB", "RBG", "GRB", "GBR", "BRG", "BGR")
FITS = ("stretch", "exact", "tile")


def parse_bool(value, default=False):
    """Config text -> bool ('' or None -> default)."""
    if value is None or str(value).strip() == "":
        return default
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def fit_pixels(pixels, n_leds, fit):
    """Map an (N, 3) pixel array onto ``n_leds`` device LEDs.

    :param pixels: uint8 array of shape (N, 3)
    :param n_leds: LEDs on the device
    :param fit: ``stretch``, ``exact`` or ``tile`` (see the module docstring)
    :return: uint8 array of shape (n_leds, 3)
    """
    n = len(pixels)
    if n == n_leds:
        return pixels
    if n == 0:
        return numpy.zeros((n_leds, 3), dtype=numpy.uint8)
    if fit == "stretch":
        return pixels[numpy.arange(n_leds) * n // n_leds]
    if fit == "tile":
        return pixels[numpy.arange(n_leds) % n]
    out = numpy.zeros((n_leds, 3), dtype=numpy.uint8)
    keep = min(n, n_leds)
    out[:keep] = pixels[:keep]
    return out


class NanoleafSender(object):
    """Stream RGB pixel frames to one Nanoleaf device."""

    def __init__(self, host, token, port=nl.DEFAULT_HTTP_PORT,
                 stream_port=nl.DEFAULT_STREAM_PORT, leds=None, brightness=None,
                 reverse=False, channel_order="RGB", transition=0, restore=False,
                 fit="stretch", reassert_s=30.0, http_timeout=2.0, name="nanoleaf",
                 client_factory=None, sender_factory=None, clock=time.monotonic):
        # Factories resolved at call time so tests can patch nanoleaf_protocol
        client_factory = client_factory or nl.NanoleafClient
        sender_factory = sender_factory or nl.StreamSender
        if not host:
            raise ValueError("NANOLEAF LED config needs [nanoleaf] host")
        if not token:
            raise ValueError("NANOLEAF LED config needs [nanoleaf] token, or a saved token "
                             "(pair with tools/nanoleaf_probe.py --pair --host %s)" % host)
        channel_order = (channel_order or "RGB").upper()
        if channel_order not in COLOR_ORDERS:
            raise ValueError("channel_order must be one of %s" % ", ".join(COLOR_ORDERS))
        if fit not in FITS:
            raise ValueError("fit must be one of %s" % ", ".join(FITS))
        self.name = name
        self.host = host
        self.leds = int(leds) if leds else None
        self.brightness = brightness
        self.reverse = reverse
        self.channel_order = channel_order
        self._order = ["RGB".index(c) for c in channel_order]
        self.transition = int(transition)
        self.restore = restore
        self.fit = fit
        self.reassert_s = reassert_s
        self.stream_port = stream_port
        self._client = client_factory(host, port, token, http_timeout)
        self._sender_factory = sender_factory
        self._sender = None
        self._clock = clock
        self._layout = nl.LAYOUTS["v2"]
        self._streaming_since = None
        self._snapshot = None
        self._warned_fit = False
        self._closed = False

    @classmethod
    def from_config(cls, section, channel_order="RGB", fit="stretch", name=None,
                    **kwargs):
        """Build from the ``[nanoleaf]`` values ``set_led`` collected (raw strings).

        A blank token is looked up in the saved token file
        (``tools/nanoleaf_probe.py --pair`` writes it).
        """
        section = dict(section or {})
        host = section.get("host", "")
        token = section.get("token", "")
        if not token and host:
            _, entry = nl.lookup_device(host, section.get("token_file") or None)
            token = (entry or {}).get("auth_token")
        brightness = section.get("brightness", "")
        return cls(
            host=host,
            token=token,
            port=int(section.get("port") or nl.DEFAULT_HTTP_PORT),
            leds=section.get("leds") or None,
            brightness=int(brightness) if brightness else None,
            reverse=parse_bool(section.get("reverse"), False),
            channel_order=channel_order,
            transition=int(section.get("transition") or 0),
            restore=parse_bool(section.get("restore"), False),
            fit=fit,
            name=name or "nanoleaf:%s" % host,
            **kwargs)

    def describe(self):
        """One line for the startup log."""
        return "Nanoleaf %s (%s)" % (self.host, self.fit)

    # -- transport interface (called on the ThreadedOutput worker) ------------

    def send(self, data):
        """Show one frame of RGB bytes (3 per pixel).

        After ``close`` an all-black frame is ignored: shutdown code turns the
        lights off again after the outputs are closed, and reconnecting just
        to send black would undo ``restore``. Any other frame reconnects.
        """
        pixels = numpy.frombuffer(bytes(data), dtype=numpy.uint8)
        if self._closed and not pixels.any():
            return
        self._closed = False
        self._ensure_streaming()
        pixels = pixels[:len(pixels) // 3 * 3].reshape(-1, 3)
        self._send_pixels(pixels)

    def release(self):
        """Hand the lights back: stop streaming and put back the scene that was
        showing before the show (pre/postshow with ``prepostshow_leds =
        restore``). Without a saved scene the strip is blacked out instead.

        The next ``send`` takes the lights over again. Never raises.
        """
        if self._streaming_since is None:
            return
        try:
            if self._snapshot is not None:
                self._check_all(nl.restore_state(self._client, self._snapshot),
                                "restore scene")
                log.info("%s: handed back to the previous scene", self.name)
            else:
                self._send_pixels(numpy.zeros((self.leds, 3), dtype=numpy.uint8))
        except Exception as err:
            log.warning("%s: release failed: %s", self.name, err)
        self._streaming_since = None

    @classmethod
    def _check_all(cls, responses, what):
        for response in responses:
            cls._check(response, what)

    def close(self):
        """Black out, optionally restore the previous scene, close the socket.

        Safe to call more than once and never raises.
        """
        try:
            if self._streaming_since is not None:
                self._send_pixels(numpy.zeros((self.leds, 3), dtype=numpy.uint8))
        except Exception as err:
            log.warning("%s: blackout on close failed: %s", self.name, err)
        if self.restore and self._snapshot is not None:
            try:
                nl.restore_state(self._client, self._snapshot)
            except Exception as err:
                log.warning("%s: restoring previous state failed: %s", self.name, err)
        self._streaming_since = None
        self._closed = True
        if self._sender is not None:
            try:
                self._sender.close()
            finally:
                self._sender = None

    # -- internals -------------------------------------------------------------

    def _ensure_streaming(self):
        """(Re)enable stream control on first use and every reassert_s."""
        if self._sender is None:
            self._sender = self._sender_factory(self.host, self.stream_port)
        now = self._clock()
        if self._streaming_since is not None and now - self._streaming_since < self.reassert_s:
            return
        first = self._streaming_since is None
        if first:
            if self._snapshot is None:
                # Kept for restore and for release() (prepostshow_leds =
                # restore). Only a configured restore makes a failure fatal.
                try:
                    self._snapshot = nl.capture_state(self._client)
                except Exception as err:
                    if self.restore:
                        raise
                    log.warning("%s: could not read the current scene: %s", self.name, err)
            if self.leds is None:
                self.leds = self._client.length()
                if not self.leds:
                    raise nl.NanoleafError("could not read LED count (GET /length)")
            self._check(self._client.set_state(on=True), "turn on")
            if self.brightness is not None:
                self._check(self._client.set_state(brightness=self.brightness), "set brightness")
        self._check(self._client.enable_ext_control("v2"), "enable stream control")
        if first:
            log.info("%s: streaming to %s, %d LEDs", self.name, self.host, self.leds)
        self._streaming_since = now

    @staticmethod
    def _check(response, what):
        if not (200 <= response.status < 300):
            raise nl.NanoleafError(f"{what} failed: HTTP {response.status} {response.raw[:80]!r}")

    def _send_pixels(self, pixels):
        if len(pixels) != self.leds and not self._warned_fit:
            self._warned_fit = True
            if self.fit == "stretch":
                log.info("%s: stretching %d pixels onto %d LEDs", self.name, len(pixels),
                         self.leds)
            elif self.fit == "tile":
                log.info("%s: repeating a %d-pixel group over %d LEDs", self.name,
                         len(pixels), self.leds)
            elif len(pixels) > self.leds:
                log.warning("%s: %d pixels but the device has %d LEDs; the rest are dropped",
                            self.name, len(pixels), self.leds)
        pixels = fit_pixels(pixels, self.leds, self.fit)[:, self._order]
        if self.reverse:
            pixels = pixels[::-1]
        records = [(i, int(r), int(g), int(b)) for i, (r, g, b) in enumerate(pixels)]
        packets = nl.encode_packets(self._layout, records, self.transition,
                                    max_payload=nl.SAFE_UDP_PAYLOAD)
        self._sender.send(packets)
