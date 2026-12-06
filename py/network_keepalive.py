"""
Resend the server's last light frame while the show isn't sending any.

The server only sends when lights change, so during a static stretch (a
postshow pattern held for minutes, a pause) clients hear nothing. That looks
the same as a dead server: the client can't safely black out on silence, its
status shows a stale packet age, and sACN receivers that follow E1.31 drop the
source after 2.5 s. ``Keepalive`` fixes that inside the sending process: when
``interval`` seconds pass without a send, it calls ``resend`` (which sends the
last frame again, unchanged).

The network class calls :meth:`Keepalive.sent` after every light send, with
:attr:`Keepalive.lock` held around both, so a resend can never slip in after a
newer frame (say the final lights-off) and repeat an older one.

The thread starts on the first send, so clients and code that never sends
don't get one. It covers only the life of this process: between songs (one
process per song), after a stop or after a one-shot ``--state`` there is no
process left to resend.
"""

import logging as log
import threading
import time
from typing import Callable, Optional

# How often the thread checks whether a resend is due
POLL_S = 0.25


class Keepalive(object):
    """Calls ``resend`` when ``interval`` seconds pass without :meth:`sent`."""

    def __init__(self, interval: float, resend: Callable[[], None],
                 clock: Callable[[], float] = time.monotonic, poll: float = POLL_S):
        self.interval = max(0.0, float(interval or 0.0))
        self.resend = resend
        self.clock = clock
        self.poll = poll
        # Held by the network class around a send + sent(), and here around a resend
        self.lock = threading.RLock()
        self._last: Optional[float] = None
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    @property
    def enabled(self) -> bool:
        return self.interval > 0

    def sent(self) -> None:
        """Note a light send (call with :attr:`lock` held). Starts the thread."""
        if not self.enabled:
            return
        self._last = self.clock()
        if self._thread is None and not self._stop.is_set():
            self._thread = threading.Thread(target=self._run, name="network-keepalive",
                                            daemon=True)
            self._thread.start()

    def tick(self) -> bool:
        """Resend if due. Returns True when it resent."""
        with self.lock:
            if self._stop.is_set() or self._last is None:
                return False
            if self.clock() - self._last < self.interval:
                return False
            try:
                self.resend()
            except Exception as e:  # a send error must not kill the keepalive
                log.debug("Keepalive resend failed: %s", e)
            self._last = self.clock()
            return True

    def _run(self) -> None:
        while not self._stop.wait(self.poll):
            self.tick()

    def stop(self) -> None:
        """Stop resending (before the socket closes)."""
        with self.lock:
            self._stop.set()
            self._last = None
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout=1.0)
