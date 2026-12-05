"""Client Pi status: a JSON status file and optional Prometheus textfile metrics.

A client Pi blocks in ``Hardware.receive_and_process()`` waiting for the
server's packets. The data socket never times out, so the status can't be
written from the receive path: it would stop exactly when packets stop.
Instead:

- ``ClientStats`` holds lock-protected counters. The receive path only bumps
  them (O(1), no I/O).
- ``StatusWriter`` is a daemon thread that, every ``interval`` seconds, reads
  the counters plus the ``Channel`` objects' last output and writes
  ``status_file`` (JSON) and, when ``metrics_textfile_dir`` is set,
  ``lightshow_client.prom`` for node_exporter's textfile collector. Both are
  written atomically (temp file in the same directory + ``os.replace``) with
  mode 0644, so other users (the API, node_exporter) can read them.
- ``SilenceBlackout`` turns the relays off once after N seconds without a
  valid frame (``[client] silence_blackout_s``; 0 = off).

Channel indexes in the JSON and the metrics are 0-based client pin indexes
(positions in ``[hardware] gpio_pins``), the same as ``Hardware.channels``.
Override lists (``always_on`` etc.) are 1-based, as in the config and the
control-plane messages.

Nothing here is used unless ``[client] status_enabled`` (or
``silence_blackout_s``) is set; the show runs exactly as before otherwise.
"""

import json
import logging
import math
import os
import threading
import time

log = logging.getLogger(__name__)

SCHEMA_VERSION = 1
PROM_FILENAME = "lightshow_client.prom"
BOOT_ID_PATH = "/proc/sys/kernel/random/boot_id"


def read_boot_id(path=BOOT_ID_PATH):
    """Return the kernel boot id (changes on every reboot), or None."""
    try:
        with open(path) as handle:
            return handle.read().strip() or None
    except OSError:
        return None


def atomic_write(path, text, mode=0o644):
    """Write ``text`` to ``path`` atomically.

    The data goes to a fixed temp name in the same directory (not ending in
    ``.prom``, so node_exporter never reads a half-written file) and is then
    renamed over ``path``. On any error the temp file is removed and the old
    ``path`` is left untouched; the error is re-raised.
    """
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    tmp = os.path.join(directory, ".%s.tmp" % os.path.basename(path))
    try:
        with open(tmp, "w") as handle:
            handle.write(text)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class ClientStats(object):
    """Thread-safe counters for a client show process.

    The receive path calls ``record_packet``/``record_bad``/``record_control``;
    the writer thread calls ``snapshot``.

    :param mode: networking mode (e.g. ``sacn_client``)
    :param clock: monotonic clock, injectable for tests
    :param wall: wall clock, injectable for tests
    """

    def __init__(self, mode="", clock=time.monotonic, wall=time.time):
        self._lock = threading.Lock()
        self._clock = clock
        self._wall = wall
        self.pid = os.getpid()
        self.mode = mode
        self.started_at = wall()
        self.packets_total = 0
        self.packets_bad = 0
        self.last_packet_mono = None
        self.last_packet_wall = None
        self.last_control_msg = None
        self.last_control_type = None
        self.blackouts = 0
        self.blacked_out = False

    def record_packet(self):
        """Count one valid frame/message from the server."""
        now_mono = self._clock()
        now_wall = self._wall()
        with self._lock:
            self.packets_total += 1
            self.last_packet_mono = now_mono
            self.last_packet_wall = now_wall
            self.blacked_out = False

    def record_bad(self):
        """Count one invalid, out-of-order or foreign packet."""
        with self._lock:
            self.packets_bad += 1

    def record_control(self, msg_type=None):
        """Note a control-plane message (e.g. overrides)."""
        now_wall = self._wall()
        with self._lock:
            self.last_control_msg = now_wall
            self.last_control_type = msg_type

    def record_blackout(self):
        """Note that the silence blackout turned the relays off."""
        with self._lock:
            self.blackouts += 1
            self.blacked_out = True

    def snapshot(self):
        """Return the counters as a plain dict (JSON-safe)."""
        with self._lock:
            snap = {
                "pid": self.pid,
                "mode": self.mode,
                "started_at": self.started_at,
                "packets_total": self.packets_total,
                "packets_bad": self.packets_bad,
                "last_packet_mono": self.last_packet_mono,
                "last_packet_wall": self.last_packet_wall,
                "last_control_msg": self.last_control_msg,
                "last_control_type": self.last_control_type,
                "blackouts": self.blackouts,
                "blacked_out": self.blacked_out,
            }
        now = self._clock()
        last = snap["last_packet_mono"]
        snap["last_packet_age_s"] = None if last is None else round(now - last, 3)
        return snap


def channel_state(channels):
    """Read the expected state of each ``Channel`` (0-based pin index).

    Returns a dict of per-channel lists:

    - ``levels``: logical brightness 0.0-1.0 after overrides (None if the
      channel hasn't been written yet)
    - ``expected``: logical on/off (light on = True)
    - ``expected_pin``: the GPIO level the show last drove (0/1), for
      comparing with the raw readback
    - ``active_low``: the channel's active-low setting
    - ``overrides``: 1-based ``always_on``/``always_off``/``inverted`` lists
    """
    levels, expected, expected_pin, active_lows = [], [], [], []
    overrides = {"always_on": [], "always_off": [], "inverted": []}
    for index, channel in enumerate(channels):
        output = getattr(channel, "last_output", None)
        active_low = bool(getattr(channel, "active_low_mode", False))
        active_lows.append(active_low)
        if output is None:
            levels.append(None)
            expected.append(None)
            expected_pin.append(None)
        else:
            output = float(output)
            level = 1.0 - output if active_low else output
            levels.append(round(level, 3))
            pin = int(output > 0.5)
            expected_pin.append(pin)
            expected.append(bool(pin) != active_low)
        for key, attr in (("always_on", "always_on"), ("always_off", "always_off"),
                          ("inverted", "inverted")):
            if getattr(channel, attr, False) is True:
                overrides[key].append(index + 1)
    return {"levels": levels, "expected": expected, "expected_pin": expected_pin,
            "active_low": active_lows, "overrides": overrides}


def relay_mismatches(expected_pin, readback):
    """Count channels whose readback differs from the expected pin level.

    Channels with no readback (None) or no expected state are skipped.
    """
    if readback is None:
        return None
    count = 0
    for want, got in zip(expected_pin, readback):
        if want is None or got is None:
            continue
        if int(want) != int(got):
            count += 1
    return count


def build_status(stats, channels=(), readback=None, running=True,
                 clock=time.monotonic, wall=time.time, boot_id=None):
    """Build the status dict (schema 1) written to the JSON file.

    ``readback`` is a callable returning a list of 0/1/None per channel, or
    None when readback isn't available. Expected state is sampled before and
    after the GPIO read; channels that changed in between are left out of the
    comparison (readback None), so a running show doesn't count as mismatches.
    """
    snap = stats.snapshot()
    before = channel_state(channels)
    pins = None
    if readback is not None:
        try:
            pins = readback()
        except Exception:
            log.debug("relay readback failed", exc_info=True)
            pins = None
    state = channel_state(channels) if pins is not None else before
    logical = None
    if pins is not None:
        pins = [None if (p is None or b != a) else int(p)
                for p, b, a in zip(pins, before["expected_pin"], state["expected_pin"])]
        # Same domain as "expected" (1 = light on), allowing for active-low relays
        logical = [None if p is None else int(bool(p) != low)
                   for p, low in zip(pins, state["active_low"])]

    status = {
        "schema": SCHEMA_VERSION,
        "running": bool(running),
        "pid": snap["pid"],
        "mode": snap["mode"],
        "boot_id": boot_id,
        "started_at": snap["started_at"],
        "written_mono": clock(),
        "written_wall": wall(),
        "packets_total": snap["packets_total"],
        "packets_bad": snap["packets_bad"],
        "last_packet_mono": snap["last_packet_mono"],
        "last_packet_wall": snap["last_packet_wall"],
        "last_packet_age_s": snap["last_packet_age_s"],
        "last_control_msg": snap["last_control_msg"],
        "last_control_type": snap["last_control_type"],
        "blackouts": snap["blackouts"],
        "blacked_out": snap["blacked_out"],
        "channel_levels": state["levels"],
        "expected": state["expected"],
        "expected_pin": state["expected_pin"],
        "overrides": state["overrides"],
        "relay_readback": logical,
        "relay_readback_pin": pins,
        "relay_mismatch": relay_mismatches(state["expected_pin"], pins),
    }
    return status


def _prom_value(value):
    if value is None:
        return "NaN"
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, float):
        if math.isnan(value):
            return "NaN"
        return repr(value)
    return str(int(value))


def render_prometheus(status):
    """Render a status dict in the Prometheus text exposition format."""
    lines = []

    def metric(name, kind, help_text, samples):
        lines.append("# HELP %s %s" % (name, help_text))
        lines.append("# TYPE %s %s" % (name, kind))
        for labels, value in samples:
            if labels:
                label_text = ",".join('%s="%s"' % (k, v) for k, v in labels)
                lines.append("%s{%s} %s" % (name, label_text, _prom_value(value)))
            else:
                lines.append("%s %s" % (name, _prom_value(value)))

    metric("lightshow_client_up", "gauge",
           "1 while the client show process is running (stale after a crash: "
           "check node_textfile_mtime_seconds).",
           [((), 1 if status.get("running") else 0)])
    metric("lightshow_client_start_time_seconds", "gauge",
           "Unix time the client show process started.",
           [((), float(status["started_at"]))])
    metric("lightshow_client_packets_total", "counter",
           "Valid frames/messages received from the server.",
           [((), status["packets_total"])])
    metric("lightshow_client_packets_bad_total", "counter",
           "Invalid, out-of-order or foreign packets dropped.",
           [((), status["packets_bad"])])
    age = status.get("last_packet_age_s")
    metric("lightshow_client_last_packet_age_seconds", "gauge",
           "Seconds since the last valid frame (NaN if none yet).",
           [((), float(age) if age is not None else None)])
    metric("lightshow_client_silence_blackouts_total", "counter",
           "Times the silence blackout turned the relays off.",
           [((), status.get("blackouts", 0))])
    metric("lightshow_client_channel_expected", "gauge",
           "Expected logical state per channel (1 = light on); "
           "channel is the 0-based client pin index.",
           [((("channel", i),), v) for i, v in enumerate(status["expected"])
            if v is not None])
    metric("lightshow_client_channel_level", "gauge",
           "Last logical brightness per channel (0-1).",
           [((("channel", i),), float(v)) for i, v in enumerate(status["channel_levels"])
            if v is not None])
    readback = status.get("relay_readback")
    if readback is not None:
        metric("lightshow_client_channel_readback", "gauge",
               "Light state read back from each relay pin (1 = on, active-low "
               "allowed for); compare with lightshow_client_channel_expected.",
               [((("channel", i),), v) for i, v in enumerate(readback) if v is not None])
        metric("lightshow_client_relay_mismatch", "gauge",
               "Channels whose GPIO readback differs from the level the show drove.",
               [((), status.get("relay_mismatch") or 0)])
    return "\n".join(lines) + "\n"


class StatusWriter(threading.Thread):
    """Daemon thread writing the status JSON (and .prom) every ``interval`` s.

    Write errors are logged (once per change of error) and never raised: the
    show must keep running even if ``/dev/shm`` or the textfile dir is gone.

    :param stats: ClientStats
    :param channels: list of Channel objects (read-only use)
    :param status_file: JSON path
    :param interval: seconds between writes
    :param metrics_textfile_dir: directory for ``lightshow_client.prom``, or
        empty/None for no metrics
    :param metrics_interval: minimum seconds between ``.prom`` rewrites.
        Prometheus scrapes every 15 s, so writing it every second only wears
        the disk the textfile directory sits on.
    :param readback: optional callable returning per-channel GPIO levels
    """

    def __init__(self, stats, channels, status_file, interval=1.0,
                 metrics_textfile_dir=None, readback=None,
                 clock=time.monotonic, wall=time.time, metrics_interval=15.0):
        super(StatusWriter, self).__init__(name="client-status", daemon=True)
        self.stats = stats
        self.channels = channels
        self.status_file = status_file
        self.interval = max(0.1, float(interval))
        self.metrics_textfile_dir = metrics_textfile_dir or None
        self.metrics_interval = max(0.0, float(metrics_interval))
        self._last_prom_mono = None
        self.readback = readback
        self.clock = clock
        self.wall = wall
        self.boot_id = read_boot_id()
        self._stop_event = threading.Event()
        self._last_error = None
        self.writes = 0

    @property
    def prom_path(self):
        if not self.metrics_textfile_dir:
            return None
        return os.path.join(self.metrics_textfile_dir, PROM_FILENAME)

    def write_once(self, running=True):
        """Build and write the status (and metrics). Returns True on success."""
        try:
            status = build_status(self.stats, self.channels,
                                  readback=self.readback if running else None,
                                  running=running, clock=self.clock,
                                  wall=self.wall, boot_id=self.boot_id)
            atomic_write(self.status_file, json.dumps(status, sort_keys=True) + "\n")
            if self.prom_path and self._prom_due(running):
                atomic_write(self.prom_path, render_prometheus(status))
                self._last_prom_mono = self.clock()
        except Exception as err:
            message = "%s: %s" % (type(err).__name__, err)
            if message != self._last_error:
                log.error("client status write failed: %s", message)
                self._last_error = message
            return False
        if self._last_error is not None:
            log.info("client status writes recovered")
            self._last_error = None
        self.writes += 1
        return True

    def _prom_due(self, running):
        """True when the .prom file should be rewritten (always on the final write)."""
        if not running or self._last_prom_mono is None:
            return True
        return self.clock() - self._last_prom_mono >= self.metrics_interval

    def run(self):
        while not self._stop_event.is_set():
            self.write_once()
            self._stop_event.wait(self.interval)

    def stop(self, timeout=2.0):
        """Stop the thread and write a final ``running: false`` status."""
        self._stop_event.set()
        if self.is_alive():
            self.join(timeout)
        self.write_once(running=False)


class SilenceBlackout(object):
    """Decide when to turn the relays off after a silent network.

    Armed by the first valid frame; ``check()`` returns True exactly once
    when ``timeout_s`` seconds pass without another valid frame, and re-arms
    when frames return.
    """

    def __init__(self, timeout_s, clock=time.monotonic):
        self.timeout_s = float(timeout_s)
        self.clock = clock
        self.last_frame = None
        self.fired = False

    def frame(self):
        """A valid frame arrived."""
        self.last_frame = self.clock()
        self.fired = False

    def check(self):
        """Return True once when the silence has lasted ``timeout_s``."""
        if self.fired or self.last_frame is None:
            return False
        if self.clock() - self.last_frame >= self.timeout_s:
            self.fired = True
            return True
        return False
