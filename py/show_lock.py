"""One show per Pi: an exclusive lock held while synchronized_lights.py runs.

Cron (``bin/start_music_and_lights``), the API's playlist loop, the buttons
and hand-run commands each start the show their own way. When two of them
overlap, two shows play at once: both songs come out of the speakers and the
relays and LEDs flip between them every frame. The show takes this lock before
it touches audio or GPIO, so a second one waits briefly (a stopped show may
still be turning its lights off) and then exits with :data:`EXIT_SHOW_RUNNING`.

The lock is a ``flock`` on ``logs/show.lock``: the kernel drops it when the
process exits, however it exits, so a crash or kill -9 never leaves it stuck.
The file holds the holder's PID, for messages only.
"""

import errno
import fcntl
import logging
import os
import time

log = logging.getLogger(__name__)

LOCK_NAME = "show.lock"

# EX_TEMPFAIL: another show holds the lock. Launch loops (the API's playlist
# loop, bin/start_music_and_lights) stop on it instead of retrying.
EXIT_SHOW_RUNNING = 75

# A show stopped just before this one starts may still be cleaning up
DEFAULT_WAIT_S = 10.0


class ShowLock(object):
    """Exclusive, process-lifetime lock on a file.

    :param path: the lock file (created if missing)
    """

    def __init__(self, path):
        self.path = path
        self._fd = None

    def acquire(self, wait=DEFAULT_WAIT_S, poll=0.1, clock=time.monotonic, sleep=time.sleep):
        """Take the lock, waiting up to ``wait`` seconds for another show.

        A lock file that can't be opened or locked for any other reason
        (permissions left by an old root run, a filesystem without flock) is
        logged and treated as acquired: the lock must never stop a show on its own.

        :returns: True when this process may run the show, False when another
            show held the lock for the whole wait
        """
        try:
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            # os.open fds are not inherited by children (PEP 446), so audio
            # decoders or mpg123 can't keep the lock after the show exits
            fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o664)
        except PermissionError:
            # Left root-owned by an old root run: flock works on a read-only
            # fd too (only the PID can't be written)
            try:
                fd = os.open(self.path, os.O_RDONLY)
            except OSError as e:
                log.warning("could not open show lock %s (%s); running without it", self.path, e)
                return True
        except OSError as e:
            log.warning("could not open show lock %s (%s); running without it", self.path, e)
            return True

        deadline = clock() + max(0.0, wait)
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as e:
                if e.errno not in (errno.EAGAIN, errno.EWOULDBLOCK, errno.EACCES):
                    log.warning("could not lock %s (%s); running without it", self.path, e)
                    os.close(fd)
                    return True
            if clock() >= deadline:
                os.close(fd)
                return False
            sleep(poll)

        self._fd = fd
        try:
            os.ftruncate(fd, 0)
            os.write(fd, ("%d\n" % os.getpid()).encode())
        except OSError:
            pass  # the PID is only for messages
        return True

    def holder(self):
        """PID written by the show holding the lock, or None if unknown."""
        try:
            with open(self.path) as f:
                return int(f.read().strip())
        except (OSError, ValueError):
            return None

    def release(self):
        """Give the lock up (also happens on its own when the process exits)."""
        if self._fd is not None:
            try:
                os.close(self._fd)
            finally:
                self._fd = None

    @property
    def held(self):
        """True while this object holds the lock."""
        return self._fd is not None
