"""
Supervises the network client show (``py/synchronized_lights.py``) on a client Pi.

The client show can be started two ways:

- **systemd**: ``lightshowpi-client.service`` (installed by Ansible, see
  ``deploy/ansible/roles/lightshowpi/templates/lightshowpi-client.service.j2``).
  The API (running as the show user) may start/stop/restart only that unit,
  through a polkit rule; no sudo.
- **cron/scripts**: the ``@reboot`` cron entry runs ``bin/start_lightshow_client``,
  which backgrounds the show. The supervisor *adopts* such a show: it watches
  it, and when it has to restart it, it stops it with
  ``bin/stop_lightshow_client`` first. It never starts a second instance.

``discover()`` reports one of these states:

- ``managed``: exactly one show, and it is the unit's main process
- ``adopted``: exactly one show, not started by the unit (cron, by hand)
- ``duplicate``: more than one show (GPIO busy, shared sACN port). Report only.
- ``stopped``: no show running

The optional watchdog (``[client] supervise``) calls ``tick(status)`` with the
parsed status file the show writes (``written_mono``, ``boot_id``, ``pid``).
It restarts the show when it should be running but is stopped, or when it is
alive but the status file is stale (a hung loop). At most ``max_restarts``
restarts per ``window_s``; after that it gives up until a manual
start/restart.

Every subprocess call goes through the injected ``runner`` (and ``spawner`` for
the background script start), and time comes from the injected ``clock``, so
tests need no processes.
"""

import asyncio
import json
import logging
import os
import subprocess
import time
from collections import deque
from typing import Any, Callable, Dict, List, Optional, Sequence

log = logging.getLogger(__name__)

UNIT = "lightshowpi-client.service"
SHOW_SCRIPT = "synchronized_lights.py"
DEFAULT_STATUS_FILE = "/dev/shm/lightshowpi/client_status.json"
BOOT_ID_FILE = "/proc/sys/kernel/random/boot_id"

# Unit states in which systemd itself is (re)starting or stopping the show
UNIT_TRANSITIONAL = ("activating", "deactivating", "reloading")


def default_runner(argv: Sequence[str], timeout: float = 60.0) -> subprocess.CompletedProcess:
    """Run argv, capture text output, never raise on a non-zero exit."""
    return subprocess.run(list(argv), capture_output=True, text=True, timeout=timeout)


def default_spawner(argv: Sequence[str], log_path: Optional[str] = None) -> Any:
    """Start argv in its own session so it outlives the API (best effort)."""
    out = subprocess.DEVNULL
    if log_path:
        try:
            out = open(log_path, "ab")
        except OSError:
            out = subprocess.DEVNULL
    try:
        return subprocess.Popen(list(argv), stdin=subprocess.DEVNULL, stdout=out,
                                stderr=subprocess.STDOUT, start_new_session=True)
    finally:
        if out is not subprocess.DEVNULL:
            out.close()


def read_boot_id(path: str = BOOT_ID_FILE) -> Optional[str]:
    """This boot's id (Linux), or None where there is none."""
    try:
        with open(path) as f:
            return f.read().strip() or None
    except OSError:
        return None


def read_status_file(path: str) -> Optional[Dict[str, Any]]:
    """The client status JSON, or None if missing or unreadable."""
    try:
        with open(path) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


class ClientSupervisor:
    """Discover, start, stop and restart the client show; optional watchdog."""

    def __init__(self,
                 repo_dir: Optional[str] = None,
                 runner: Callable[..., Any] = default_runner,
                 spawner: Callable[..., Any] = default_spawner,
                 clock: Callable[[], float] = time.monotonic,
                 wall_clock: Callable[[], float] = time.time,
                 boot_id: Callable[[], Optional[str]] = read_boot_id,
                 own_pid: Optional[int] = None,
                 supervise: bool = False,
                 stale_after_s: float = 30.0,
                 max_restarts: int = 3,
                 window_s: float = 600.0,
                 grace_s: Optional[float] = None,
                 startup_grace_s: float = 120.0,
                 on_action: Optional[Callable[[Dict[str, Any]], None]] = None,
                 history: int = 50):
        self.repo_dir = repo_dir or os.environ.get("SYNCHRONIZED_LIGHTS_HOME") or os.getcwd()
        self.runner = runner
        self.spawner = spawner
        self.clock = clock
        self.wall_clock = wall_clock
        self.boot_id = boot_id
        self.own_pid = os.getpid() if own_pid is None else own_pid
        self.supervise = supervise
        self.stale_after_s = stale_after_s
        self.max_restarts = max_restarts
        self.window_s = window_s
        # After any action, give the show this long to come up before judging it
        self.grace_s = stale_after_s if grace_s is None else grace_s
        # Right after the API starts (e.g. at boot), a stopped show may simply not
        # have been started yet: cron's "@reboot sleep 30; start_lightshow_client"
        # would then start a second show beside the watchdog's (GPIO busy).
        self.startup_grace_s = startup_grace_s
        self._started_mono = clock()
        self.on_action = on_action
        self.actions: deque = deque(maxlen=history)
        self.gave_up = False
        # False after an explicit stop(): the watchdog leaves a stopped show alone
        self.wanted = True
        self._restart_times: deque = deque()
        self._last_action_mono: Optional[float] = None

    # --- discovery ------------------------------------------------------

    def _run(self, argv: Sequence[str], timeout: float = 60.0) -> Any:
        return self.runner(list(argv), timeout=timeout)

    def _show_pids(self) -> List[int]:
        """PIDs of running shows: python processes running synchronized_lights.py.

        Children of a matched process (same command line) are not counted
        separately, and shells or pgrep that merely mention the name are skipped.
        """
        try:
            res = self._run(["ps", "-eo", "pid=,ppid=,args="], timeout=10)
        except Exception as e:  # noqa: BLE001 - discovery must never raise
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
            if pid == self.own_pid or SHOW_SCRIPT not in args:
                continue
            exe = os.path.basename(args.split()[0])
            if not exe.startswith("python"):
                continue
            procs[pid] = ppid
        return sorted(pid for pid, ppid in procs.items() if ppid not in procs)

    def _unit_info(self) -> Dict[str, Any]:
        info = {"unit_installed": False, "unit_active": False,
                "unit_state": "unknown", "main_pid": 0}
        try:
            res = self._run(["systemctl", "show", "-p", "LoadState,ActiveState,MainPID",
                             UNIT], timeout=10)
        except Exception as e:  # noqa: BLE001 - no systemd (Mac, containers)
            log.debug("systemctl show failed: %s", e)
            return info
        if getattr(res, "returncode", 1) != 0:
            return info
        props = {}
        for line in (res.stdout or "").splitlines():
            key, _, value = line.partition("=")
            props[key.strip()] = value.strip()
        info["unit_installed"] = props.get("LoadState") == "loaded"
        info["unit_state"] = props.get("ActiveState", "unknown") or "unknown"
        info["unit_active"] = info["unit_state"] == "active"
        try:
            info["main_pid"] = int(props.get("MainPID", "0") or 0)
        except ValueError:
            info["main_pid"] = 0
        return info

    def discover(self) -> Dict[str, Any]:
        """Report how the show is running: managed, adopted, duplicate or stopped."""
        pids = self._show_pids()
        info = self._unit_info()
        if not pids:
            state = "stopped"
        elif len(pids) > 1:
            state = "duplicate"
        elif info["unit_active"] and info["main_pid"] in pids:
            state = "managed"
        else:
            state = "adopted"
        return {"state": state, "pids": pids, **info}

    # --- actions --------------------------------------------------------

    def _script(self, name: str) -> str:
        return os.path.join(self.repo_dir, "bin", name)

    def _record(self, action: str, ok: bool, reason: str = "", detail: str = "") -> Dict[str, Any]:
        entry = {"time": self.wall_clock(), "action": action, "ok": ok,
                 "reason": reason, "detail": detail}
        self.actions.append(entry)
        level = logging.INFO if ok else logging.WARNING
        log.log(level, "client supervisor: %s ok=%s reason=%s %s", action, ok, reason, detail)
        if self.on_action:
            try:
                self.on_action(entry)
            except Exception:  # noqa: BLE001 - a hook must never break supervision
                log.exception("on_action hook failed")
        return entry

    def _systemctl(self, verb: str) -> Any:
        # --no-ask-password: fail at once if polkit doesn't allow it
        return self._run(["systemctl", "--no-ask-password", verb, UNIT], timeout=30)

    @staticmethod
    def _ok(res: Any) -> bool:
        return getattr(res, "returncode", 1) == 0

    @staticmethod
    def _detail(res: Any) -> str:
        text = ((getattr(res, "stderr", "") or "") + (getattr(res, "stdout", "") or "")).strip()
        return text[-300:]

    def _stop_scripts(self) -> Any:
        return self._run([self._script("stop_lightshow_client")], timeout=60)

    def _start_scripts(self) -> bool:
        try:
            self.spawner([self._script("start_lightshow_client")],
                         log_path=os.path.join(self.repo_dir, "logs", "client_supervisor.log"))
            return True
        except Exception as e:  # noqa: BLE001 - best effort, reported in the log
            log.warning("start_lightshow_client failed: %s", e)
            return False

    def _do_restart(self, reason: str, d: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        d = d or self.discover()
        self._last_action_mono = self.clock()
        if d["unit_installed"]:
            # A show the unit doesn't own (cron, by hand) must go first, or the
            # unit would start a second one next to it
            foreign = [p for p in d["pids"] if p != d["main_pid"] or not d["unit_active"]]
            if foreign:
                self._stop_scripts()
            res = self._systemctl("restart")
            return self._record("restart", self._ok(res), reason,
                                "systemctl restart " + self._detail(res))
        self._stop_scripts()
        ok = self._start_scripts()
        return self._record("restart", ok, reason, "stop/start scripts (best effort)")

    def restart(self, reason: str = "manual") -> Dict[str, Any]:
        """Restart the show (systemctl when the unit is installed, else the scripts)."""
        self.wanted = True
        self.gave_up = False
        self._restart_times.clear()
        return self._do_restart(reason)

    def start(self, reason: str = "manual") -> Dict[str, Any]:
        """Start the show unless one is already running (never a second instance)."""
        self.wanted = True
        self.gave_up = False
        self._restart_times.clear()
        d = self.discover()
        if d["state"] != "stopped":
            return self._record("start", True, reason, f"already running ({d['state']})")
        self._last_action_mono = self.clock()
        if d["unit_installed"]:
            res = self._systemctl("start")
            return self._record("start", self._ok(res), reason,
                                "systemctl start " + self._detail(res))
        ok = self._start_scripts()
        return self._record("start", ok, reason, "start script (best effort)")

    def stop(self, reason: str = "manual") -> Dict[str, Any]:
        """Stop the show; the watchdog then leaves it stopped until start/restart."""
        self.wanted = False
        d = self.discover()
        self._last_action_mono = self.clock()
        if d["unit_installed"] and d["unit_state"] != "inactive":
            res = self._systemctl("stop")
            ok = self._ok(res)
            detail = "systemctl stop " + self._detail(res)
            # Anything the unit didn't own (cron, by hand) still has to go
            if any(p != d["main_pid"] for p in d["pids"]):
                self._stop_scripts()
            return self._record("stop", ok, reason, detail)
        res = self._stop_scripts()
        return self._record("stop", self._ok(res), reason, "stop script " + self._detail(res))

    def reboot(self, reason: str = "manual") -> Dict[str, Any]:
        """Reboot the Pi (polkit allows the API user login1.reboot)."""
        res = self._run(["systemctl", "--no-ask-password", "reboot"], timeout=30)
        return self._record("reboot", self._ok(res), reason, self._detail(res))

    # --- watchdog -------------------------------------------------------

    def _status_age(self, status: Optional[Dict[str, Any]], pids: List[int]) -> Optional[float]:
        """Seconds since the show last wrote its status, or None if unknown.

        Unknown when there is no status, it is from another boot (monotonic
        clocks don't compare across boots) or from a process that is gone.
        """
        if not status:
            return None
        try:
            written = float(status["written_mono"])
        except (KeyError, TypeError, ValueError):
            return None
        current_boot = self.boot_id()
        if status.get("boot_id") and current_boot and status.get("boot_id") != current_boot:
            return None
        pid = status.get("pid")
        if pid is not None and pids and pid not in pids:
            return None
        return self.clock() - written

    def tick(self, status: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """One watchdog pass. Returns {action, reason, discovery}.

        ``action`` is one of: disabled, none, report, grace, gave_up, restart.
        """
        if not self.supervise:
            return {"action": "disabled", "reason": "", "discovery": None}
        d = self.discover()
        result = {"action": "none", "reason": "", "discovery": d}

        if d["state"] == "duplicate":
            result.update(action="report", reason=f"duplicate shows {d['pids']}")
            return result
        if d["unit_state"] in UNIT_TRANSITIONAL:
            result.update(action="grace", reason=f"unit {d['unit_state']}")
            return result
        now = self.clock()
        if self._last_action_mono is not None and now - self._last_action_mono < self.grace_s:
            result.update(action="grace", reason="recent action")
            return result

        reason = ""
        if d["state"] == "stopped":
            if not self.wanted:
                return result
            if (self._last_action_mono is None
                    and now - self._started_mono < self.startup_grace_s):
                result.update(action="grace", reason="waiting for the boot start")
                return result
            reason = "show not running"
        else:
            age = self._status_age(status, d["pids"])
            if age is not None and age > self.stale_after_s:
                reason = f"status stale for {age:.0f} s (hung)"
        if not reason:
            return result

        if self.gave_up:
            result.update(action="gave_up", reason=reason)
            return result
        while self._restart_times and now - self._restart_times[0] > self.window_s:
            self._restart_times.popleft()
        if len(self._restart_times) >= self.max_restarts:
            self.gave_up = True
            self._record("gave_up", False, reason,
                         f"{self.max_restarts} restarts in {self.window_s:.0f} s")
            result.update(action="gave_up", reason=reason)
            return result
        self._restart_times.append(now)
        self._do_restart("watchdog: " + reason, d)
        result.update(action="restart", reason=reason)
        return result

    def snapshot(self) -> Dict[str, Any]:
        """Watchdog settings, state and recent actions, for the UI."""
        return {"supervise": self.supervise, "gave_up": self.gave_up, "wanted": self.wanted,
                "stale_after_s": self.stale_after_s, "max_restarts": self.max_restarts,
                "window_s": self.window_s, "actions": list(self.actions)}

    async def run(self, interval: float = 5.0,
                  status_file: str = DEFAULT_STATUS_FILE) -> None:
        """Watchdog loop: read the status file and tick every ``interval`` s.

        Subprocess calls run in a worker thread so the event loop never blocks.
        Cancel the task to stop it.
        """
        while True:
            try:
                status = await asyncio.to_thread(read_status_file, status_file)
                await asyncio.to_thread(self.tick, status)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - keep supervising
                log.exception("client supervisor tick failed")
            await asyncio.sleep(interval)
