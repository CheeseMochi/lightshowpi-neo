"""
Find running shows (``py/synchronized_lights.py``) that this process didn't start.

Shared by the server's :class:`~api.services.lightshow_manager.LightshowManager`
(to adopt a show cron started) and the client supervisor. Process listing goes
through an injected ``runner`` so tests need no processes.
"""

import logging
import os
import subprocess
from typing import Any, Callable, Iterable, List, Optional, Sequence

log = logging.getLogger(__name__)

SHOW_SCRIPT = "synchronized_lights.py"
# bin/start_new_year_show: a show too, so buttons and Start never launch
# another one next to it
NEW_YEAR_SCRIPT = "new_year_show.py"
BUTTON_SCRIPT = "buttonmanager.py"
# bin/start_music_and_lights (cron) writes its playlist loop's PID here
LOOP_PID_FILE = os.path.join("logs", "show_loop.pid")
# bin/stop_music_and_lights touches this before it kills any show
STOP_REQUEST_FILE = os.path.join("logs", "show_stop.request")


def default_runner(argv: Sequence[str], timeout: float = 60.0,
                   **kwargs: Any) -> subprocess.CompletedProcess:
    """Run argv, capture text output, never raise on a non-zero exit.

    Extra keyword arguments (env, cwd) go to :func:`subprocess.run`.
    """
    return subprocess.run(list(argv), capture_output=True, text=True, timeout=timeout,
                          **kwargs)


def find_show_pids(runner: Callable[..., Any] = default_runner,
                   exclude: Iterable[int] = (),
                   exclude_children_of: Optional[int] = None,
                   script: str = SHOW_SCRIPT,
                   raise_errors: bool = False) -> List[int]:
    """
    PIDs of running shows: python processes running synchronized_lights.py
    (or ``script``).

    Children of a matched process (same command line) are not counted
    separately, and shells or pgrep that merely mention the name are skipped.

    Args:
        runner: runs ``ps`` (injected in tests)
        exclude: PIDs to leave out (e.g. this process)
        exclude_children_of: leave out shows whose parent is this PID (shows
            this process started itself)
        script: script name to look for
        raise_errors: raise when ``ps`` fails instead of returning []

    Returns:
        sorted PIDs; [] when ``ps`` fails (discovery never raises)
    """
    skip = set(exclude)
    try:
        res = runner(["ps", "-eo", "pid=,ppid=,args="], timeout=10)
        if raise_errors and getattr(res, "returncode", 0) not in (0, None):
            raise RuntimeError(f"ps exited {res.returncode}")
    except Exception as e:  # noqa: BLE001 - discovery must never raise
        if raise_errors:
            raise
        log.warning("ps failed: %s", e)
        return []
    procs = {}
    for line in (getattr(res, "stdout", "") or "").splitlines():
        parts = line.split(None, 2)
        if len(parts) < 3:
            continue
        try:
            pid, ppid = int(parts[0]), int(parts[1])
        except ValueError:
            continue
        args = parts[2]
        if pid in skip or script not in args:
            continue
        exe = os.path.basename(args.split()[0])
        if not exe.startswith("python"):
            continue
        procs[pid] = ppid
    return sorted(pid for pid, ppid in procs.items()
                  if ppid not in procs and ppid != exclude_children_of)


def show_loop_pid(home: str, proc_dir: str = "/proc") -> Optional[int]:
    """
    The PID of cron's playlist loop (``bin/start_music_and_lights``), if alive.

    Between two songs no show process exists, but the loop does. The PID file
    can outlive the loop and the PID be reused, so the process's command line
    must still name a ``bin/start_`` script. None where there's no ``/proc``.
    """
    try:
        with open(os.path.join(home, LOOP_PID_FILE)) as f:
            pid = int(f.read().strip())
        with open(os.path.join(proc_dir, str(pid), "cmdline"), "rb") as f:
            cmdline = f.read().replace(b"\0", b" ").decode(errors="replace")
    except (OSError, ValueError):
        return None
    return pid if "bin/start_" in cmdline else None


def stop_requested_since(home: str, since: float) -> bool:
    """
    True if ``bin/stop_music_and_lights`` ran at or after ``since`` (epoch s).

    The stop script touches :data:`STOP_REQUEST_FILE` before killing shows, so
    a show this process started that ended after that was stopped from
    outside (cron's stop, or a start script taking over), not a song ending.
    """
    try:
        return os.path.getmtime(os.path.join(home, STOP_REQUEST_FILE)) >= since
    except OSError:
        return False


def find_button_manager_pids(runner: Callable[..., Any] = default_runner) -> List[int]:
    """PIDs of running button managers (``py/buttonmanager.py``), however started.

    Raises when ``ps`` fails, so callers can tell "none running" from "unknown".
    """
    return find_show_pids(runner, script=BUTTON_SCRIPT, raise_errors=True)
