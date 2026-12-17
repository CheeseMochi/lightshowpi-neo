"""
The real LED grid, driven from the pattern lab over sACN.

The lab's previews (the Compare tab's LED panel, the Matrix tab's preview) are
already the frames the show would send, upright and at the tried brightness.
In ``mirror`` mode the page posts each frame it draws and this sends it to the
grid through the grid's own wiring, so the lights follow the preview's player:
play, pause and scrubbing included. ``check`` draws the wiring check
(py/matrix_check.py) and ``idle`` the idle screens, as the pre/postshow does.

Only one thing should drive a grid: stop the Pi's show first if it does too.
"""

import logging
import threading
import time
from typing import Callable, Optional

import numpy as np

log = logging.getLogger(__name__)

MODES = ("off", "mirror", "check", "idle")
#: Resend the last frame after this long without one: receivers drop to dark
#: after about 2.5 s without data (E1.31 data loss timeout)
KEEPALIVE_S = 1.0
IDLE_FPS = 10
CHECK_HOLD_S = 3.0


class GridError(ValueError):
    """Something the page should show."""


class _Stopped(Exception):
    pass


class GridLink:
    """One grid at a time: its driver, what it is doing and the worker thread.

    ``connect`` takes a built ``SacnMatrixLed`` (the server builds it from the
    lab's config folder and tried settings). Methods are safe to call from
    FastAPI's worker threads.
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic,
                 wall: Callable[[], float] = time.time, check_hold: float = CHECK_HOLD_S):
        self._lock = threading.RLock()
        self._clock = clock
        self._wall = wall
        self._check_hold = check_hold
        self.led = None
        self.target = None              # (file, overrides json, ip) the driver was built for
        self.info = {}
        self.mode = "off"
        self.step = ""
        self._stop: Optional[threading.Event] = None
        self._thread: Optional[threading.Thread] = None
        self._last: Optional[np.ndarray] = None
        self._last_at = 0.0

    # -- state --------------------------------------------------------------
    def status(self) -> dict:
        with self._lock:
            return {"connected": self.led is not None, "mode": self.mode, "step": self.step,
                    **self.info}

    def connect(self, led, target, info: dict) -> None:
        """Use ``led`` from now on, off (the old one is turned off and closed)."""
        self._halt()
        with self._lock:
            self._close()
            self.led, self.target, self.info = led, target, dict(info)

    def disconnect(self) -> None:
        self._halt()
        with self._lock:
            self._close()
            self.target, self.info = None, {}

    def _close(self):
        if self.led is not None:
            try:
                self.led.all_leds_off()
            finally:
                self.led.close()
        self.led, self._last = None, None
        self.mode, self.step = "off", ""

    # -- modes --------------------------------------------------------------
    def set_mode(self, mode: str) -> None:
        if mode not in MODES:
            raise GridError(f"mode must be one of {', '.join(MODES)}")
        if mode != "off" and self.led is None:
            raise GridError("pick the grid's LED config first")
        self._halt()
        with self._lock:
            self.mode, self.step = mode, ""
            if self.led is None:
                return
            self.led.all_leds_off()
            self._last = None
            if mode == "off":
                return
            stop = threading.Event()
            work = {"mirror": self._keepalive, "check": self._check, "idle": self._idle}[mode]
            self._stop = stop
            self._thread = threading.Thread(target=work, args=(self.led, stop),
                                            name=f"lab-grid-{mode}", daemon=True)
            self._thread.start()

    def _halt(self):
        """Stop the worker and wait for it, without holding the lock it may want."""
        with self._lock:
            stop, thread = self._stop, self._thread
            self._stop = self._thread = None
            if stop is not None:
                stop.set()
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2.0)

    # -- mirror ---------------------------------------------------------------
    def frame(self, rgb: bytes) -> bool:
        """Send one upright frame (height x width x 3 bytes). False when not mirroring."""
        with self._lock:
            if self.mode != "mirror" or self.led is None:
                return False
            size = self.led.h * self.led.w * 3
            if len(rgb) != size:
                raise GridError(f"a frame for this {self.led.w}x{self.led.h} grid has {size} "
                                f"bytes, not {len(rgb)}: draw the preview again")
            grid = np.frombuffer(rgb, dtype=np.uint8).reshape(self.led.h, self.led.w, 3)
            self._send(grid)
            return True

    def _send(self, grid):
        """As sent: the preview's frames already carry the tried brightness."""
        led = self.led
        drawn = np.zeros((led.h * led.w, 3), dtype=np.uint8)
        drawn[led.wiring.drawn] = grid          # the driver's buffer order, as draw_grid does
        led.sender.send(led.wiring.to_string(drawn.tobytes()))
        self._last, self._last_at = grid, self._clock()

    def _keepalive(self, led, stop):
        while not stop.wait(KEEPALIVE_S / 4):
            with self._lock:
                if self.led is not led or stop.is_set():
                    return
                if self._clock() - self._last_at >= KEEPALIVE_S:
                    grid = self._last if self._last is not None else \
                        np.zeros((led.h, led.w, 3), dtype=np.uint8)
                    self._send(grid)

    # -- check and idle -------------------------------------------------------
    def _check(self, led, stop):
        import matrix_check

        def sleep(seconds):
            if stop.wait(seconds):
                raise _Stopped()

        def say(text):
            self.step = text

        try:
            matrix_check.run_check(led, led.led_config.led_count, self._check_hold,
                                   sleep=sleep, say=say)
        except _Stopped:
            return
        except Exception as e:          # a worker thread has nobody else to tell
            log.exception("grid check failed")
            self.step = f"failed: {e}"
            return
        with self._lock:
            if self.led is led and not stop.is_set():
                self.mode, self.step = "off", "check done"

    def _idle(self, led, stop):
        import matrix_check
        show = matrix_check.idle_show(led, say=lambda text: None)
        self.step = f"{','.join(s.name for s in show.screens)}, {show.dwell:g} s each"
        while not stop.is_set():
            with self._lock:
                if self.led is not led:
                    return
                led.write_idle(self._wall())
            stop.wait(1.0 / IDLE_FPS)
