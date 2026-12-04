"""
The lightshow doctor: plain-English health checks for a client Pi.

Each check is a pure function over a ``Probe`` (everything that touches the
system: the status file, node_exporter's ``/metrics``, ``/proc`` files,
subprocesses, the clock and the server's ``/api/health``), so tests feed
fixture inputs and nothing here needs a Pi.

Every check returns the same keys::

    {"id", "title", "status": "ok"|"warn"|"fail"|"skip", "summary", "hint"}

``summary`` and ``hint`` are written for the neighbor who hosts the client,
not for an engineer. A check never raises: an exception becomes ``skip`` with
the summary "check failed". ``run_doctor`` returns the worst status as
``overall`` (``skip`` counts as ``ok``).

node_exporter (localhost:9100) is preferred where it has the number, so the
doctor and Prometheus agree; each check falls back to ``/proc``, ``/sys`` or a
command when node_exporter isn't installed.
"""

import json
import logging
import math
import os
import re
import shutil
import socket
import subprocess
import time
import urllib.request
from collections import deque
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

log = logging.getLogger(__name__)

NODE_METRICS_URL = "http://localhost:9100/metrics"
WIFI_DEVICE = "wlan0"

OK, WARN, FAIL, SKIP = "ok", "warn", "fail", "skip"
_RANK = {OK: 0, SKIP: 0, WARN: 1, FAIL: 2}

# Thresholds
STATUS_STALE_S = 5.0
PACKET_STALE_S = 10.0
WIFI_WARN_DBM = -70.0
WIFI_FAIL_DBM = -80.0
CARRIER_WINDOW_S = 3600.0
CARRIER_WARN_CHANGES = 3
TEMP_WARN_C = 75.0
TEMP_FAIL_C = 82.0
DISK_WARN_FRACTION = 0.10
DISK_FAIL_FRACTION = 0.03
MEMORY_WARN_BYTES = 50 * 1024 * 1024
RECENT_BOOT_S = 600.0
# Server show states in which it should be sending frames to the clients
SERVER_SENDING_STATES = ("playing", "starting")

TELL_STEVE = "If it keeps happening, tell Steve."


# ---------------------------------------------------------------------------
# Prometheus text format
# ---------------------------------------------------------------------------

Metrics = Dict[str, List[Tuple[Dict[str, str], float]]]

_LABEL_RE = re.compile(r'([a-zA-Z_][a-zA-Z0-9_]*)\s*=\s*"((?:[^"\\]|\\.)*)"')


def _unescape(value: str) -> str:
    return value.replace('\\"', '"').replace("\\n", "\n").replace("\\\\", "\\")


def parse_prometheus(text: str) -> Metrics:
    """Parse Prometheus text exposition into ``{name: [(labels, value), ...]}``.

    Comments, blank lines and unparseable lines are skipped. Values may be
    ``NaN``/``+Inf``/exponents; a trailing timestamp is ignored.
    """
    metrics: Metrics = {}
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        # Label values may hold spaces or '}' inside quotes, so take the
        # labels up to the last '}' before the value
        name_end = line.find("{")
        if name_end != -1:
            close = line.rfind("}")
            if close < name_end:
                continue
            name = line[:name_end].strip()
            label_text = line[name_end + 1:close]
            rest = line[close + 1:].split()
        else:
            parts = line.split()
            name, label_text, rest = parts[0], "", parts[1:]
        if not rest or not re.match(r"^[a-zA-Z_:][a-zA-Z0-9_:]*$", name):
            continue
        try:
            value = float(rest[0])
        except ValueError:
            continue
        labels = {k: _unescape(v) for k, v in _LABEL_RE.findall(label_text)}
        metrics.setdefault(name, []).append((labels, value))
    return metrics


def metric_values(metrics: Optional[Metrics], name: str, **labels: str) -> List[float]:
    """All values of ``name`` whose labels include ``labels``."""
    if not metrics:
        return []
    return [value for lbls, value in metrics.get(name, [])
            if all(lbls.get(k) == v for k, v in labels.items())]


def metric_value(metrics: Optional[Metrics], name: str, **labels: str) -> Optional[float]:
    """The first value of ``name`` matching ``labels`` (NaN skipped), or None."""
    for value in metric_values(metrics, name, **labels):
        if not math.isnan(value):
            return value
    return None


# ---------------------------------------------------------------------------
# Probe: everything that touches the system
# ---------------------------------------------------------------------------

class Probe:
    """Reads the system for the checks. Tests pass a fake with the same methods."""

    def __init__(self,
                 status_file: str = "/dev/shm/lightshowpi/client_status.json",
                 status_enabled: bool = False,
                 server_url: Optional[str] = None,
                 repo_dir: Optional[str] = None,
                 supervisor: Any = None,
                 metrics_url: str = NODE_METRICS_URL):
        self.status_file = status_file
        self._status_enabled = status_enabled
        self.server_url = server_url
        self.repo_dir = (repo_dir or os.environ.get("SYNCHRONIZED_LIGHTS_HOME")
                         or os.getcwd())
        self.supervisor = supervisor
        self.metrics_url = metrics_url

    def status_enabled(self) -> bool:
        """``[client] status_enabled``: the show writes the status file."""
        return self._status_enabled

    def read_status_file(self) -> Optional[Dict[str, Any]]:
        try:
            with open(self.status_file) as f:
                data = json.load(f)
            return data if isinstance(data, dict) else None
        except (OSError, ValueError):
            return None

    def node_metrics(self) -> Optional[Metrics]:
        """node_exporter's metrics, parsed, or None if it isn't running."""
        try:
            with urllib.request.urlopen(self.metrics_url, timeout=1.0) as res:
                return parse_prometheus(res.read().decode("utf-8", "replace"))
        except Exception as e:  # noqa: BLE001 - not installed / not running
            log.debug("node_exporter unavailable: %s", e)
            return None

    def read_file(self, path: str) -> Optional[str]:
        try:
            with open(path) as f:
                return f.read()
        except OSError:
            return None

    def run(self, argv: Sequence[str], timeout: float = 3.0) -> Optional[Tuple[int, str]]:
        """(returncode, stdout) or None if the command is missing or times out."""
        try:
            res = subprocess.run(list(argv), capture_output=True, text=True, timeout=timeout)
            return res.returncode, res.stdout or ""
        except (OSError, subprocess.SubprocessError):
            return None

    def now(self) -> float:
        return time.time()

    def mono(self) -> float:
        return time.monotonic()

    def boot_id(self) -> Optional[str]:
        text = self.read_file("/proc/sys/kernel/random/boot_id")
        return text.strip() if text else None

    def disk_usage(self) -> Any:
        return shutil.disk_usage(self.repo_dir)

    def server_configured(self) -> bool:
        return bool(self.server_url)

    def server_health(self) -> Optional[Dict[str, Any]]:
        """The server's ``/api/health`` (no login needed), or None."""
        if not self.server_url:
            return None
        try:
            with urllib.request.urlopen(self.server_url, timeout=2.0) as res:
                data = json.loads(res.read().decode("utf-8", "replace"))
            return data if isinstance(data, dict) else None
        except Exception as e:  # noqa: BLE001 - unreachable, refused, bad JSON
            log.debug("server health unavailable: %s", e)
            return None

    def show_process(self) -> Optional[Dict[str, Any]]:
        """The supervisor's discover() plus its gave_up flag, or None."""
        if self.supervisor is None:
            return None
        d = dict(self.supervisor.discover())
        d["gave_up"] = bool(getattr(self.supervisor, "gave_up", False))
        return d


class CachedProbe:
    """Wraps a probe so each zero-argument read happens once per doctor run."""

    _CACHED = ("read_status_file", "node_metrics", "server_health", "show_process",
               "boot_id", "status_enabled", "server_configured", "disk_usage")

    def __init__(self, probe: Any):
        self._probe = probe
        self._cache: Dict[str, Any] = {}

    def __getattr__(self, name: str) -> Any:
        attr = getattr(self._probe, name)
        if name not in self._CACHED:
            return attr

        def cached():
            if name not in self._cache:
                self._cache[name] = attr()
            return self._cache[name]
        return cached


def server_health_url(host: str, port: int) -> Optional[str]:
    """``http://host:port/api/health``, or None without a host."""
    host = (host or "").strip()
    if not host:
        return None
    if ":" in host and not host.startswith("["):  # bare IPv6
        host = f"[{host}]"
    return f"http://{host}:{int(port)}/api/health"


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------

def result(check_id: str, title: str, status: str, summary: str, hint: str = "") -> Dict[str, Any]:
    return {"id": check_id, "title": title, "status": status, "summary": summary, "hint": hint}


def _status_age(probe: Any, status: Dict[str, Any]) -> Optional[float]:
    """Seconds since the show wrote ``status``; None if from another boot."""
    written = status.get("written_mono")
    if written is None:
        return None
    current, theirs = probe.boot_id(), status.get("boot_id")
    if current and theirs and current != theirs:
        return None
    return max(0.0, probe.mono() - float(written))


def check_show_process(probe: Any) -> Dict[str, Any]:
    title = "Lights program"
    d = probe.show_process()
    if d is None:
        return result("show_process", title, SKIP, "Can't check the lights program here.")
    if d.get("gave_up"):
        return result("show_process", title, FAIL,
                      "The lights program kept crashing, so automatic restarts stopped.",
                      "Press Restart show. " + TELL_STEVE)
    state = d.get("state")
    if state == "stopped":
        return result("show_process", title, FAIL, "The lights program isn't running.",
                      "Press Restart show. " + TELL_STEVE)
    if state == "duplicate":
        return result("show_process", title, FAIL,
                      "Two copies of the lights program are running.",
                      "Press Restart show to clear it up. " + TELL_STEVE)
    return result("show_process", title, OK, "The lights program is running.")


def check_status_fresh(probe: Any) -> Dict[str, Any]:
    title = "Lights program responding"
    status = probe.read_status_file()
    if status is None:
        if not probe.status_enabled():
            return result("status_fresh", title, SKIP, "Status reporting is turned off.")
        return result("status_fresh", title, WARN,
                      "The lights program hasn't reported in yet.",
                      "Wait a minute. If this stays, press Restart show.")
    if status.get("written_mono") is None:
        return result("status_fresh", title, WARN,
                      "The lights program's report is incomplete.",
                      "Press Restart show if the lights act up. " + TELL_STEVE)
    age = _status_age(probe, status)
    if age is None:
        return result("status_fresh", title, WARN,
                      "The last report is from before the box restarted.",
                      "Press Restart show if the lights stay off.")
    if age > STATUS_STALE_S:
        return result("status_fresh", title, FAIL,
                      f"The lights program looks frozen (no report for {age:.0f} seconds).",
                      "Press Restart show. " + TELL_STEVE)
    return result("status_fresh", title, OK, "The lights program is responding.")


def _server_state(health: Optional[Dict[str, Any]]) -> str:
    return str((health or {}).get("lightshow_state") or "unknown").lower()


def check_packets(probe: Any) -> Dict[str, Any]:
    title = "Signal from the main show"
    status = probe.read_status_file()
    if status is None:
        return result("packets", title, SKIP, "No status from the lights program.")
    # The age in the file was measured when it was written; add the time since
    status_age = _status_age(probe, status)
    age: Optional[float] = None
    if status.get("last_packet_age_s") is not None and status_age is not None:
        age = float(status["last_packet_age_s"]) + status_age
    elif status.get("last_packet_mono") is not None and status_age is not None:
        age = max(0.0, probe.mono() - float(status["last_packet_mono"]))
    if age is not None and age <= PACKET_STALE_S:
        return result("packets", title, OK, "Getting light signals from the main show.")
    if not probe.server_configured():
        return result("packets", title, WARN,
                      "No light signals right now. This is normal when the show is off.",
                      "If the show should be playing, press Restart show.")
    health = probe.server_health()
    if health is None:
        return result("packets", title, WARN,
                      "No light signals, and the main show box can't be reached.",
                      "Check this box's Wi-Fi. " + TELL_STEVE)
    if _server_state(health) in SERVER_SENDING_STATES:
        quiet = "ever" if age is None else f"for {age:.0f} seconds"
        return result("packets", title, FAIL,
                      f"The main show is playing but no light signals arrived {quiet}.",
                      "Press Restart show. If that doesn't help, check the Wi-Fi. "
                      + TELL_STEVE)
    return result("packets", title, OK, "The main show is idle, so no signals are expected.")


def check_server_reachable(probe: Any) -> Dict[str, Any]:
    title = "Main show box"
    if not probe.server_configured():
        return result("server_reachable", title, SKIP, "No main show box address is set.")
    health = probe.server_health()
    if health is None:
        return result("server_reachable", title, WARN,
                      "Can't reach the main show box.",
                      "Check this box's Wi-Fi. The main box may also be off. " + TELL_STEVE)
    return result("server_reachable", title, OK,
                  f"The main show box answers (show is {_server_state(health)}).")


# Previous carrier-change samples (mono, count), for changes in the last hour
_carrier_samples: deque = deque()


def reset_state() -> None:
    """Forget the Wi-Fi carrier history (for tests)."""
    _carrier_samples.clear()


def _wifi_signal(probe: Any, metrics: Optional[Metrics]) -> Tuple[bool, Optional[float]]:
    """(wifi present, signal dBm or None)."""
    values = metric_values(metrics, "node_wifi_station_signal_dbm", device=WIFI_DEVICE)
    if values:
        return True, max(values)
    text = probe.read_file("/proc/net/wireless")
    if text:
        for line in text.splitlines():
            if ":" not in line:
                continue
            name, _, rest = line.partition(":")
            if name.strip() != WIFI_DEVICE:
                continue
            fields = rest.split()
            if len(fields) >= 3:
                try:
                    return True, float(fields[2].rstrip("."))
                except ValueError:
                    return True, None
            return True, None
    present = bool(metric_values(metrics, "node_network_up", device=WIFI_DEVICE))
    return present, None


def _carrier_changes(probe: Any, metrics: Optional[Metrics]) -> Optional[int]:
    """Wi-Fi drops in the last hour, or None until there are two samples."""
    count = metric_value(metrics, "node_network_carrier_changes_total", device=WIFI_DEVICE)
    if count is None:
        return None
    now = probe.mono()
    _carrier_samples.append((now, count))
    while len(_carrier_samples) > 1 and now - _carrier_samples[0][0] > CARRIER_WINDOW_S:
        _carrier_samples.popleft()
    if len(_carrier_samples) < 2:
        return None
    # A counter reset (reboot, driver reload) makes the delta negative
    return int(max(0.0, count - _carrier_samples[0][1]))


def check_wifi(probe: Any) -> Dict[str, Any]:
    title = "Wi-Fi"
    metrics = probe.node_metrics()
    present, signal = _wifi_signal(probe, metrics)
    if not present:
        return result("wifi", title, SKIP, "This box isn't using Wi-Fi.")
    problems: List[Tuple[str, str]] = []  # (status, text)
    if signal is not None and signal < WIFI_FAIL_DBM:
        problems.append((FAIL, f"The Wi-Fi signal is very weak ({signal:.0f} dBm)."))
    elif signal is not None and signal < WIFI_WARN_DBM:
        problems.append((WARN, f"The Wi-Fi signal is weak ({signal:.0f} dBm)."))
    drops = _carrier_changes(probe, metrics)
    if drops is not None and drops >= CARRIER_WARN_CHANGES:
        problems.append((WARN, f"The Wi-Fi dropped {drops} times in the last hour."))
    res = probe.run(["iw", "dev", WIFI_DEVICE, "get", "power_save"])
    if res and res[0] == 0 and "power save: on" in res[1].lower():
        problems.append((WARN, "Wi-Fi power saving is on, which can drop the signal."))
    if not problems:
        strength = f" ({signal:.0f} dBm)" if signal is not None else ""
        return result("wifi", title, OK, f"The Wi-Fi connection looks fine{strength}.")
    status = FAIL if any(s == FAIL for s, _ in problems) else WARN
    return result("wifi", title, status, " ".join(t for _, t in problems),
                  "Move the Wi-Fi router or this box closer together if you can. "
                  + TELL_STEVE)


# vcgencmd get_throttled bits
UNDERVOLT_NOW, THROTTLED_NOW = 1 << 0, 1 << 2
UNDERVOLT_OCCURRED, THROTTLED_OCCURRED = 1 << 16, 1 << 18


def parse_throttled(text: str) -> Optional[int]:
    """``throttled=0x50005`` -> 0x50005, or None."""
    m = re.search(r"throttled=(0x[0-9a-fA-F]+|\d+)", text or "")
    if not m:
        return None
    return int(m.group(1), 0)


def _throttle_flags(probe: Any) -> Optional[Dict[str, bool]]:
    metrics = probe.node_metrics()
    bits = metric_value(metrics, "rpi_throttled")
    if bits is not None:
        bits = int(bits)
    else:
        named = {k: metric_value(metrics, f"rpi_{k}") for k in
                 ("undervoltage_now", "undervoltage_occurred",
                  "throttled_now", "throttled_occurred")}
        if any(v is not None for v in named.values()):
            return {k: bool(v) for k, v in named.items()}
        res = probe.run(["vcgencmd", "get_throttled"])
        if not res or res[0] != 0:
            return None
        bits = parse_throttled(res[1])
        if bits is None:
            return None
    return {"undervoltage_now": bool(bits & UNDERVOLT_NOW),
            "undervoltage_occurred": bool(bits & UNDERVOLT_OCCURRED),
            "throttled_now": bool(bits & THROTTLED_NOW),
            "throttled_occurred": bool(bits & THROTTLED_OCCURRED)}


def check_throttle(probe: Any) -> Dict[str, Any]:
    title = "Power supply"
    flags = _throttle_flags(probe)
    if flags is None:
        return result("throttle", title, SKIP, "Can't read the power status on this box.")
    hint = ("Use the official Raspberry Pi power supply and a short, thick cable. "
            + TELL_STEVE)
    if flags["undervoltage_now"]:
        return result("throttle", title, FAIL, "The power supply is too weak right now.", hint)
    if flags["throttled_now"]:
        return result("throttle", title, FAIL,
                      "The box is slowing itself down (power or heat).", hint)
    if flags["undervoltage_occurred"] or flags["throttled_occurred"]:
        return result("throttle", title, WARN,
                      "The power supply was too weak at some point since the box started.",
                      hint)
    return result("throttle", title, OK, "The power supply is fine.")


def _cpu_temp(probe: Any) -> Optional[float]:
    metrics = probe.node_metrics()
    values = [v for v in metric_values(metrics, "node_thermal_zone_temp") if not math.isnan(v)]
    if values:
        return max(values)
    text = probe.read_file("/sys/class/thermal/thermal_zone0/temp")
    if text and text.strip():
        return float(text.strip()) / 1000.0
    return None


def check_cpu_temp(probe: Any) -> Dict[str, Any]:
    title = "Temperature"
    temp = _cpu_temp(probe)
    if temp is None:
        return result("cpu_temp", title, SKIP, "Can't read the temperature on this box.")
    hint = "Make sure the box has some air around it and isn't in direct sun. " + TELL_STEVE
    if temp > TEMP_FAIL_C:
        return result("cpu_temp", title, FAIL, f"The box is too hot ({temp:.0f} °C).", hint)
    if temp > TEMP_WARN_C:
        return result("cpu_temp", title, WARN, f"The box is running hot ({temp:.0f} °C).", hint)
    return result("cpu_temp", title, OK, f"The temperature is fine ({temp:.0f} °C).")


def check_disk(probe: Any) -> Dict[str, Any]:
    title = "Storage"
    usage = probe.disk_usage()
    if usage is None or not usage.total:
        return result("disk", title, SKIP, "Can't read the storage on this box.")
    free = usage.free / usage.total
    pct = f"{free * 100:.0f}% free"
    if free < DISK_FAIL_FRACTION:
        return result("disk", title, FAIL, f"The memory card is almost full ({pct}).",
                      "Tell Steve: old logs need clearing.")
    if free < DISK_WARN_FRACTION:
        return result("disk", title, WARN, f"The memory card is getting full ({pct}).",
                      "Tell Steve when convenient.")
    return result("disk", title, OK, f"Plenty of storage ({pct}).")


def check_clock(probe: Any) -> Dict[str, Any]:
    title = "Clock"
    synced = metric_value(probe.node_metrics(), "node_timex_sync_status")
    if synced is None:
        res = probe.run(["timedatectl", "show", "-p", "NTPSynchronized", "--value"])
        if not res or res[0] != 0 or not res[1].strip():
            return result("clock", title, SKIP, "Can't check the clock on this box.")
        synced = 1.0 if res[1].strip().lower() == "yes" else 0.0
    if synced >= 1:
        return result("clock", title, OK, "The clock is set correctly.")
    return result("clock", title, WARN, "The clock may be wrong (not synced to the internet).",
                  "Check that this box has internet access. " + TELL_STEVE)


RELAY_HINT = ("Software can't see a stuck relay whose contacts are welded shut. "
              "If a light is on but should be off, unplug that outlet and plug it back in. "
              + TELL_STEVE)


def check_relays(probe: Any) -> Dict[str, Any]:
    title = "Light switches (relays)"
    status = probe.read_status_file()
    if status is None or status.get("relay_readback") is None:
        return result("relays", title, SKIP, "Can't read the light switches on this box.",
                      RELAY_HINT)
    expected = status.get("expected") or []
    readback = status.get("relay_readback") or []
    bad = [i + 1 for i, (want, got) in enumerate(zip(expected, readback))
           if want is not None and got is not None and bool(want) != bool(got)]
    mismatch = status.get("relay_mismatch") or 0
    if bad or mismatch > 0:
        if len(bad) == 1:
            summary = f"Light {bad[0]} isn't doing what the show asked."
        elif bad:
            summary = f"Lights {', '.join(str(n) for n in bad)} aren't doing what the show asked."
        else:
            summary = "Some lights aren't doing what the show asked."
        return result("relays", title, FAIL, summary, "Press Restart show. " + RELAY_HINT)
    return result("relays", title, OK, "Every light switch matches the show.", RELAY_HINT)


def _mem_available(probe: Any) -> Optional[float]:
    value = metric_value(probe.node_metrics(), "node_memory_MemAvailable_bytes")
    if value is not None:
        return value
    text = probe.read_file("/proc/meminfo")
    for line in (text or "").splitlines():
        if line.startswith("MemAvailable:"):
            return float(line.split()[1]) * 1024
    return None


def check_memory(probe: Any) -> Dict[str, Any]:
    title = "Memory"
    available = _mem_available(probe)
    if available is None:
        return result("memory", title, SKIP, "Can't read the memory on this box.")
    mb = available / (1024 * 1024)
    if available < MEMORY_WARN_BYTES:
        return result("memory", title, WARN, f"The box is low on memory ({mb:.0f} MB free).",
                      "Press Reboot if the lights act up. " + TELL_STEVE)
    return result("memory", title, OK, f"Memory is fine ({mb:.0f} MB free).")


def _uptime(probe: Any) -> Optional[float]:
    metrics = probe.node_metrics()
    boot = metric_value(metrics, "node_boot_time_seconds")
    now = metric_value(metrics, "node_time_seconds")
    if boot is not None:
        return max(0.0, (now if now is not None else probe.now()) - boot)
    text = probe.read_file("/proc/uptime")
    if text and text.split():
        return float(text.split()[0])
    return None


def _duration(seconds: float) -> str:
    if seconds < 3600:
        return f"{seconds / 60:.0f} minutes"
    if seconds < 2 * 86400:
        return f"{seconds / 3600:.0f} hours"
    return f"{seconds / 86400:.0f} days"


def check_uptime(probe: Any) -> Dict[str, Any]:
    title = "Time since restart"
    up = _uptime(probe)
    if up is None:
        return result("uptime", title, SKIP, "Can't tell when this box last started.")
    if up < RECENT_BOOT_S:
        return result("uptime", title, WARN,
                      f"The box restarted recently ({_duration(up)} ago).",
                      "Nothing to do if you restarted it. If it restarts by itself, tell Steve.")
    return result("uptime", title, OK, f"Running for {_duration(up)}.")


CHECKS: List[Callable[[Any], Dict[str, Any]]] = [
    check_show_process, check_status_fresh, check_packets, check_server_reachable,
    check_relays, check_wifi, check_throttle, check_cpu_temp, check_disk, check_clock,
    check_memory, check_uptime,
]
_CHECK_IDS = {
    check_show_process: ("show_process", "Lights program"),
    check_status_fresh: ("status_fresh", "Lights program responding"),
    check_packets: ("packets", "Signal from the main show"),
    check_server_reachable: ("server_reachable", "Main show box"),
    check_relays: ("relays", "Light switches (relays)"),
    check_wifi: ("wifi", "Wi-Fi"),
    check_throttle: ("throttle", "Power supply"),
    check_cpu_temp: ("cpu_temp", "Temperature"),
    check_disk: ("disk", "Storage"),
    check_clock: ("clock", "Clock"),
    check_memory: ("memory", "Memory"),
    check_uptime: ("uptime", "Time since restart"),
}


def safe_check(check: Callable[[Any], Dict[str, Any]], probe: Any) -> Dict[str, Any]:
    """Run one check; an exception becomes ``skip`` ("check failed")."""
    try:
        return check(probe)
    except Exception as e:  # noqa: BLE001 - the doctor must never fail
        check_id, title = _CHECK_IDS.get(check, (getattr(check, "__name__", "check"), "Check"))
        log.warning("doctor check %s failed: %s", check_id, e, exc_info=True)
        return result(check_id, title, SKIP, "check failed",
                      "This check couldn't run. " + TELL_STEVE)


def overall_status(checks: List[Dict[str, Any]]) -> str:
    """The worst status: fail > warn > ok (skip counts as ok)."""
    worst = OK
    for c in checks:
        if _RANK.get(c.get("status"), 0) > _RANK[worst]:
            worst = c["status"]
    return worst


def run_doctor(probe: Any, checks: Optional[List[Callable[[Any], Dict[str, Any]]]] = None
               ) -> Dict[str, Any]:
    """Run every check: ``{overall, checks, generated_at}``."""
    cached = CachedProbe(probe)
    results = [safe_check(c, cached) for c in (checks or CHECKS)]
    try:
        generated = float(probe.now())
    except Exception:  # noqa: BLE001
        generated = time.time()
    return {"overall": overall_status(results), "checks": results, "generated_at": generated}


def host_info(probe: Any = None) -> Dict[str, Any]:
    """``{hostname, uptime_s}`` for the status route."""
    probe = probe or Probe()
    up = None
    try:
        text = probe.read_file("/proc/uptime")
        if text and text.split():
            up = float(text.split()[0])
    except Exception:  # noqa: BLE001
        up = None
    return {"hostname": socket.gethostname(), "uptime_s": up}
