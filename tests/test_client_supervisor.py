"""ClientSupervisor: discovery, restart paths, watchdog backoff. No real processes."""
import asyncio
import json
from types import SimpleNamespace

import pytest

from api.services import client_supervisor as cs
from api.services.client_supervisor import ClientSupervisor, UNIT

pytestmark = pytest.mark.unit

PY = "/home/pi/miniforge3/envs/lightshowpi-neo/bin/python"
API_PID = 999


class FakeSystem:
    """Fake ps/systemctl/scripts. Records every argv."""

    def __init__(self, procs=None, load="loaded", active="inactive", main_pid=0, rc=0):
        # procs: list of (pid, ppid, args)
        self.procs = list(procs or [])
        self.load, self.active, self.main_pid, self.rc = load, active, main_pid, rc
        self.calls = []
        self.spawned = []

    def runner(self, argv, timeout=60.0):
        self.calls.append(argv)
        if argv[0] == "ps":
            out = "\n".join(f"{p} {pp} {a}" for p, pp, a in self.procs)
            return SimpleNamespace(returncode=0, stdout=out, stderr="")
        if argv[:2] == ["systemctl", "show"]:
            if self.load is None:
                raise FileNotFoundError("systemctl")
            out = f"LoadState={self.load}\nActiveState={self.active}\nMainPID={self.main_pid}\n"
            return SimpleNamespace(returncode=0, stdout=out, stderr="")
        return SimpleNamespace(returncode=self.rc, stdout="", stderr="")

    def spawner(self, argv, log_path=None):
        self.spawned.append(argv)

    def verbs(self):
        """Non-discovery calls, shortened."""
        out = []
        for a in self.calls:
            if a[0] == "ps" or a[:2] == ["systemctl", "show"]:
                continue
            out.append(" ".join(x.rsplit("/", 1)[-1] for x in a))
        return out


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


def show(pid, ppid=1):
    return (pid, ppid, f"{PY} py/synchronized_lights.py")


def make(fake, clock=None, boot="boot-a", **kw):
    kw.setdefault("supervise", True)
    kw.setdefault("startup_grace_s", 0.0)
    return ClientSupervisor(repo_dir="/repo", runner=fake.runner, spawner=fake.spawner,
                            clock=clock or Clock(), wall_clock=lambda: 0.0,
                            boot_id=lambda: boot, own_pid=API_PID, **kw)


# --- discovery -----------------------------------------------------------

@pytest.mark.parametrize("procs,load,active,main_pid,state", [
    ([], "loaded", "inactive", 0, "stopped"),
    ([show(100)], "loaded", "active", 100, "managed"),
    ([show(100)], "loaded", "inactive", 0, "adopted"),
    ([show(100)], "not-found", "inactive", 0, "adopted"),
    ([show(100)], None, "", 0, "adopted"),            # no systemctl at all
    ([show(100), show(200)], "loaded", "active", 100, "duplicate"),
    ([show(100), show(200)], "not-found", "inactive", 0, "duplicate"),
])
def test_discovery_matrix(procs, load, active, main_pid, state):
    d = make(FakeSystem(procs, load, active, main_pid)).discover()
    assert d["state"] == state
    assert d["unit_installed"] == (load == "loaded")


def test_discovery_ignores_non_python_own_pid_and_children():
    procs = [
        show(100),
        (101, 100, f"{PY} py/synchronized_lights.py"),          # child of the show
        (300, 1, "pgrep -f synchronized_lights.py"),
        (301, 1, "bash -c python py/synchronized_lights.py"),
        (API_PID, 1, f"{PY} -m uvicorn api.main:app synchronized_lights.py"),
        (302, 1, f"{PY} -m uvicorn api.main:app"),
    ]
    d = make(FakeSystem(procs, "not-found")).discover()
    assert d["state"] == "adopted"
    assert d["pids"] == [100]


# --- restart path selection -----------------------------------------------

def test_restart_uses_systemctl_when_unit_installed():
    fake = FakeSystem([show(100)], "loaded", "active", 100)
    entry = make(fake).restart()
    assert fake.verbs() == [f"systemctl --no-ask-password restart {UNIT}"]
    assert entry["ok"] and not fake.spawned


def test_restart_stops_cron_show_before_unit_restart():
    """An adopted (cron) show goes first, or the unit starts a second one."""
    fake = FakeSystem([show(100)], "loaded", "inactive", 0)
    make(fake).restart()
    assert fake.verbs() == ["stop_lightshow_client",
                            f"systemctl --no-ask-password restart {UNIT}"]


def test_restart_without_unit_uses_scripts_in_new_session():
    fake = FakeSystem([show(100)], "not-found")
    entry = make(fake).restart()
    assert fake.verbs() == ["stop_lightshow_client"]
    assert fake.spawned == [["/repo/bin/start_lightshow_client"]]
    assert entry["action"] == "restart"


def test_default_spawner_starts_new_session(monkeypatch, tmp_path):
    seen = {}

    def fake_popen(argv, **kw):
        seen.update(kw, argv=argv)

    monkeypatch.setattr(cs.subprocess, "Popen", fake_popen)
    cs.default_spawner(["x"], log_path=str(tmp_path / "s.log"))
    assert seen["start_new_session"] is True


def test_start_never_starts_a_second_instance():
    fake = FakeSystem([show(100)], "loaded", "inactive", 0)
    entry = make(fake).start()
    assert fake.verbs() == [] and not fake.spawned
    assert "already running" in entry["detail"]


def test_start_and_stop_with_unit():
    fake = FakeSystem([], "loaded", "inactive", 0)
    sup = make(fake)
    sup.start()
    fake.active, fake.main_pid, fake.procs = "active", 100, [show(100)]
    sup.stop()
    assert fake.verbs() == [f"systemctl --no-ask-password start {UNIT}",
                            f"systemctl --no-ask-password stop {UNIT}"]
    assert sup.wanted is False


def test_stop_without_unit_uses_script():
    fake = FakeSystem([show(100)], "not-found")
    make(fake).stop()
    assert fake.verbs() == ["stop_lightshow_client"]


def test_reboot_command():
    fake = FakeSystem()
    entry = make(fake).reboot()
    assert fake.verbs() == ["systemctl --no-ask-password reboot"]
    assert entry["action"] == "reboot" and entry["ok"]


def test_failed_systemctl_is_reported():
    fake = FakeSystem([show(100)], "loaded", "active", 100, rc=1)
    entry = make(fake).restart()
    assert entry["ok"] is False
    assert make(fake).actions is not None


# --- watchdog --------------------------------------------------------------

def test_tick_disabled_does_nothing():
    fake = FakeSystem([], "loaded")
    assert make(fake, supervise=False).tick(None)["action"] == "disabled"
    assert fake.calls == []


def test_tick_restarts_stopped_show():
    fake = FakeSystem([], "loaded", "inactive")
    r = make(fake).tick(None)
    assert r["action"] == "restart"
    assert fake.verbs() == [f"systemctl --no-ask-password restart {UNIT}"]


def test_tick_leaves_explicitly_stopped_show_alone():
    fake = FakeSystem([show(100)], "not-found")
    clock = Clock()
    sup = make(fake, clock=clock)
    sup.stop()
    fake.procs = []
    clock.t += 100
    assert sup.tick(None)["action"] == "none"
    assert not fake.spawned


def test_tick_waits_while_unit_is_activating():
    fake = FakeSystem([], "loaded", "activating")
    assert make(fake).tick(None)["action"] == "grace"
    assert fake.verbs() == []


def test_tick_restarts_hung_show_on_stale_status():
    fake = FakeSystem([show(100)], "loaded", "active", 100)
    clock = Clock(1000.0)
    status = {"written_mono": 960.0, "boot_id": "boot-a", "pid": 100}
    r = make(fake, clock=clock).tick(status)
    assert r["action"] == "restart" and "stale" in r["reason"]


def test_tick_fresh_status_is_healthy():
    fake = FakeSystem([show(100)], "loaded", "active", 100)
    status = {"written_mono": 995.0, "boot_id": "boot-a", "pid": 100}
    assert make(fake).tick(status)["action"] == "none"
    assert fake.verbs() == []


def test_tick_ignores_status_from_another_boot():
    fake = FakeSystem([show(100)], "loaded", "active", 100)
    status = {"written_mono": 1.0, "boot_id": "old-boot", "pid": 100}
    assert make(fake, boot="boot-b").tick(status)["action"] == "none"


def test_tick_ignores_status_from_a_dead_process():
    fake = FakeSystem([show(200)], "loaded", "active", 200)
    status = {"written_mono": 1.0, "boot_id": "boot-a", "pid": 100}
    assert make(fake).tick(status)["action"] == "none"


def test_tick_adopted_hang_stops_before_starting():
    """An adopted (cron) show that hangs is stopped first: never two shows."""
    fake = FakeSystem([show(100)], "not-found")
    status = {"written_mono": 900.0, "boot_id": "boot-a", "pid": 100}
    assert make(fake).tick(status)["action"] == "restart"
    assert fake.verbs() == ["stop_lightshow_client"]
    assert len(fake.spawned) == 1


def test_tick_duplicate_reports_only():
    fake = FakeSystem([show(100), show(200)], "loaded", "active", 100)
    r = make(fake).tick({"written_mono": 1.0, "boot_id": "boot-a"})
    assert r["action"] == "report"
    assert fake.verbs() == [] and not fake.spawned


def test_tick_backoff_gives_up_after_three_restarts_in_window():
    fake = FakeSystem([], "loaded", "inactive")
    clock = Clock(1000.0)
    sup = make(fake, clock=clock)
    actions = []
    for _ in range(5):
        actions.append(sup.tick(None)["action"])
        clock.t += 60  # past the grace period, inside the 600 s window
    assert actions == ["restart", "restart", "restart", "gave_up", "gave_up"]
    assert sup.gave_up
    assert [a["action"] for a in sup.actions].count("gave_up") == 1
    restarts = [v for v in fake.verbs() if "restart" in v]
    assert len(restarts) == 3


def test_restarts_spread_over_window_never_give_up():
    fake = FakeSystem([], "loaded", "inactive")
    clock = Clock(1000.0)
    sup = make(fake, clock=clock)
    for _ in range(6):
        assert sup.tick(None)["action"] == "restart"
        clock.t += 301  # only two restarts ever fall inside 600 s
    assert not sup.gave_up


def test_manual_restart_clears_gave_up():
    fake = FakeSystem([], "loaded", "inactive")
    clock = Clock(1000.0)
    sup = make(fake, clock=clock)
    for _ in range(4):
        sup.tick(None)
        clock.t += 60
    assert sup.gave_up
    sup.restart()
    assert not sup.gave_up
    clock.t += 60
    assert sup.tick(None)["action"] == "restart"


def test_grace_after_action():
    fake = FakeSystem([], "loaded", "inactive")
    clock = Clock(1000.0)
    sup = make(fake, clock=clock)
    assert sup.tick(None)["action"] == "restart"
    clock.t += 5
    assert sup.tick(None)["action"] == "grace"


def test_on_action_hook_and_snapshot():
    fake = FakeSystem([], "loaded", "inactive")
    seen = []
    sup = make(fake, on_action=seen.append)
    sup.tick(None)
    assert seen and seen[0]["action"] == "restart"
    snap = sup.snapshot()
    assert snap["supervise"] is True and snap["actions"][0]["reason"].startswith("watchdog")


def test_run_loop_reads_status_file(tmp_path):
    path = tmp_path / "client_status.json"
    path.write_text(json.dumps({"written_mono": 960.0, "boot_id": "boot-a", "pid": 100}))
    fake = FakeSystem([show(100)], "loaded", "active", 100)
    sup = make(fake)
    seen = []
    orig = sup.tick
    sup.tick = lambda status: seen.append(status) or orig(status)

    async def go():
        task = asyncio.create_task(sup.run(interval=0.01, status_file=str(path)))
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(go())
    assert seen and seen[0]["pid"] == 100


def test_read_status_file_missing_or_bad(tmp_path):
    assert cs.read_status_file(str(tmp_path / "nope.json")) is None
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    assert cs.read_status_file(str(bad)) is None


# --- APIConfig getters ------------------------------------------------------

@pytest.fixture
def lsp_home(tmp_path, monkeypatch):
    """A throwaway SYNCHRONIZED_LIGHTS_HOME with the real defaults.cfg."""
    import shutil
    from pathlib import Path
    repo = Path(__file__).resolve().parent.parent
    (tmp_path / "config").mkdir()
    (tmp_path / "logs").mkdir()
    shutil.copy(repo / "config" / "defaults.cfg", tmp_path / "config" / "defaults.cfg")
    monkeypatch.setenv("SYNCHRONIZED_LIGHTS_HOME", str(tmp_path))
    return tmp_path


def test_api_config_client_getters(monkeypatch, lsp_home):
    from api.core.config import APIConfig
    monkeypatch.setenv("LSP_CLIENT_KEY", "from-env")
    cfg = APIConfig()
    assert cfg.client_key == "from-env"
    assert cfg.client_supervise is False
    assert cfg.client_status_file == "/dev/shm/lightshowpi/client_status.json"
    monkeypatch.delenv("LSP_CLIENT_KEY")
    assert APIConfig().client_key == ""


def test_api_config_client_settings_from_file(monkeypatch, lsp_home):
    from api.core.config import APIConfig
    monkeypatch.delenv("LSP_CLIENT_KEY", raising=False)
    override = lsp_home / "config" / "client.cfg"
    override.write_text("[client]\nsupervise = true\nstatus_file = /tmp/s.json\n"
                        "client_key = from-file\n")
    cfg = APIConfig(str(override))
    assert cfg.client_supervise is True
    assert cfg.client_status_file == "/tmp/s.json"
    assert cfg.client_key == "from-file"


# --- startup grace (cron @reboot starts the show ~30 s after boot) ---------

def test_startup_grace_waits_for_boot_start():
    fake = FakeSystem()
    clock = Clock()
    sup = make(fake, clock=clock, startup_grace_s=120.0)
    assert sup.tick()["action"] == "grace"
    clock.t += 121
    assert sup.tick()["action"] == "restart"


def test_startup_grace_not_applied_after_an_action():
    fake = FakeSystem()
    clock = Clock()
    sup = make(fake, clock=clock, startup_grace_s=120.0, grace_s=5.0)
    sup.stop("manual")
    sup.start("manual")
    clock.t += 6
    assert sup.tick()["action"] == "restart"
