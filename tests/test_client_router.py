"""The client Pi control routes (api/routers/client.py), with a fake supervisor."""

import asyncio
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import main
from api.core.auth import AuthManager
from api.core.database import Database
from api.routers import client as client_routes

GOOD_PASSWORD = "jingle-bells-42"
CLIENT_KEY = "a-long-shared-client-key-for-tests"


class FakeSupervisor:
    """Records actions; ``state`` is what discover() reports."""

    def __init__(self, state="managed", stop_works=True):
        self.state = state
        self.stop_works = stop_works
        self.calls = []
        self.gave_up = False

    def discover(self):
        return {"state": self.state, "pids": [] if self.state == "stopped" else [1234],
                "unit_installed": True, "unit_active": self.state == "managed",
                "unit_state": "active" if self.state == "managed" else "inactive",
                "main_pid": 1234 if self.state == "managed" else 0}

    def snapshot(self):
        return {"supervise": False, "gave_up": False, "wanted": True, "stale_after_s": 30.0,
                "max_restarts": 3, "window_s": 600.0, "actions": []}

    def _act(self, action, reason):
        self.calls.append((action, reason))
        return {"time": 1.0, "action": action, "ok": True, "reason": reason, "detail": ""}

    def restart(self, reason="manual"):
        self.state = "managed"
        return self._act("restart", reason)

    def start(self, reason="manual"):
        self.state = "managed"
        return self._act("start", reason)

    def stop(self, reason="manual"):
        if self.stop_works:
            self.state = "stopped"
        return self._act("stop", reason)

    def reboot(self, reason="manual"):
        return self._act("reboot", reason)


@pytest.fixture
def database(tmp_path):
    db = Database(str(tmp_path / "api.db"))
    db.initialize_schema()
    auth = AuthManager(db)
    auth.create_user("admin", GOOD_PASSWORD)
    auth.create_user("elf", GOOD_PASSWORD, role="operator")
    return db


@pytest.fixture
def supervisor():
    return FakeSupervisor()


@pytest.fixture
def runs():
    return []


@pytest.fixture
def events(monkeypatch):
    recorded = []
    monkeypatch.setattr(client_routes.event_log, "record",
                        lambda *a, **k: recorded.append((a, k)) or True)
    return recorded


@pytest.fixture
def client(monkeypatch, tmp_path, database, supervisor, runs, events):
    monkeypatch.setattr(main, "db", database)
    for name in ("_config", "_supervisor", "_probe_factory", "_relay_runner"):
        monkeypatch.setattr(client_routes, name, getattr(client_routes, name))
    monkeypatch.setattr(client_routes, "REBOOT_DELAY_S", 0)
    monkeypatch.setattr(client_routes, "STOP_WAIT_S", 0)
    monkeypatch.setattr(client_routes, "_relay_lock", asyncio.Lock())
    status_file = tmp_path / "client_status.json"
    status_file.write_text('{"schema": 1, "running": true, "pid": 1234}')
    config = SimpleNamespace(client_key=CLIENT_KEY, client_status_file=str(status_file),
                             client_status_enabled=True, server_health_url=lambda: "")

    class Probe:
        def __getattr__(self, name):
            raise RuntimeError("no system access in tests")

        def now(self):
            return 1700000000.0

    client_routes.configure(config, supervisor, probe_factory=Probe,
                            relay_runner=lambda pattern, seconds: runs.append((pattern, seconds)))
    app = FastAPI()
    main.mount_routers(app, client=True)
    return TestClient(app)


def token(username):
    return {"Authorization": f"Bearer {AuthManager.create_access_token({'sub': username})}"}


def hdr(who):
    """Auth headers for "admin", "elf" (operator) or "key" (per test: the JWT key may change)."""
    return {"X-LSP-Client-Key": CLIENT_KEY} if who == "key" else token(who)


@pytest.mark.integration
class TestAuth:

    @pytest.mark.parametrize("who", ["admin", "elf", "key"])
    def test_allowed(self, client, who):
        assert client.get("/api/client/status", headers=hdr(who)).status_code == 200
        assert client.post("/api/client/show/restart", headers=hdr(who)).status_code == 200

    def test_bad_key_is_401_even_with_a_token(self, client):
        assert client.get("/api/client/status",
                          headers={"X-LSP-Client-Key": "wrong"}).status_code == 401
        assert client.get("/api/client/status",
                          headers={**hdr("admin"), "X-LSP-Client-Key": "wrong"}).status_code == 401

    def test_no_auth_is_401(self, client):
        res = client.get("/api/client/doctor")
        assert res.status_code == 401
        assert client.post("/api/client/show/restart").status_code == 401

    def test_key_auth_off_without_a_configured_key(self, client):
        client_routes._config.client_key = ""
        assert client.get("/api/client/status",
                          headers={"X-LSP-Client-Key": CLIENT_KEY}).status_code == 401
        assert client.get("/api/client/status",
                          headers={"X-LSP-Client-Key": ""}).status_code == 401
        assert client.get("/api/client/status", headers=hdr("elf")).status_code == 200

    def test_unknown_role_is_403(self, client, database):
        with database.get_connection() as conn:
            conn.execute("UPDATE users SET role = 'guest' WHERE username = 'elf'")
        assert client.get("/api/client/status", headers=hdr("elf")).status_code == 403

    def test_operator_cannot_touch_config(self, client):
        assert client.get("/api/config/files", headers=hdr("elf")).status_code == 403

    def test_actions_are_audited(self, client, events):
        client.post("/api/client/show/stop", headers=hdr("key"))
        audits = [k for a, k in events if a == ("api_action",)]
        assert audits and audits[-1]["user"] == "client-key"
        assert audits[-1]["route"] == "/api/client/show/stop"

    def test_503_before_the_lifespan(self, client):
        client_routes.configure(None, None)
        assert client.get("/api/client/status", headers=hdr("admin")).status_code == 503


@pytest.mark.integration
class TestRoutes:

    def test_status_shape(self, client):
        data = client.get("/api/client/status", headers=hdr("elf")).json()
        assert set(data) == {"supervisor", "status", "host"}
        assert data["supervisor"]["state"] == "managed"
        assert data["supervisor"]["supervise"] is False
        assert data["status"] == {"schema": 1, "running": True, "pid": 1234}
        assert set(data["host"]) == {"hostname", "uptime_s"}

    def test_status_without_a_status_file(self, client, tmp_path):
        client_routes._config.client_status_file = str(tmp_path / "missing.json")
        assert client.get("/api/client/status", headers=hdr("elf")).json()["status"] is None

    def test_doctor_never_fails(self, client):
        data = client.get("/api/client/doctor", headers=hdr("elf")).json()
        assert set(data) == {"overall", "checks", "generated_at"}
        assert data["generated_at"] == 1700000000.0
        # Every probe call raises in this fixture: every check is a skip
        assert {c["status"] for c in data["checks"]} == {"skip"}
        assert data["overall"] == "ok"

    @pytest.mark.parametrize("verb", ["restart", "stop", "start"])
    def test_show_actions(self, client, supervisor, verb):
        res = client.post(f"/api/client/show/{verb}", headers=hdr("elf"))
        assert res.status_code == 200
        assert res.json()["action"] == verb
        assert supervisor.calls == [(verb, "api: elf")]

    def test_reboot_needs_confirm(self, client, supervisor):
        assert client.post("/api/client/reboot", headers=hdr("elf")).status_code == 400
        assert client.post("/api/client/reboot", headers=hdr("elf"),
                           json={"confirm": False}).status_code == 400
        assert supervisor.calls == []

    def test_reboot(self, client, supervisor):
        res = client.post("/api/client/reboot", headers=hdr("elf"), json={"confirm": True})
        assert res.status_code == 202
        assert res.json() == {"scheduled": True, "delay_s": 0}
        # TestClient runs background tasks before returning
        assert supervisor.calls == [("reboot", "api: elf")]


@pytest.mark.integration
class TestRelayTest:

    def test_runs_and_restarts(self, client, supervisor, runs, events):
        res = client.post("/api/client/relay-test", headers=hdr("elf"),
                          json={"pattern": "step", "seconds": 5})
        assert res.status_code == 200
        data = res.json()
        assert data["ok"] is True and data["error"] is None
        assert runs == [("step", 5)]
        assert [c[0] for c in supervisor.calls] == ["stop", "start"]
        assert data["stop"]["action"] == "stop" and data["start"]["action"] == "start"
        relay = [k for a, k in events if a == ("client_action",)]
        assert relay[-1]["action"] == "relay_test" and relay[-1]["ok"] is True

    @pytest.mark.parametrize("body", [{"pattern": "disco"}, {"seconds": 31}, {"seconds": 0}])
    def test_validation(self, client, supervisor, body):
        assert client.post("/api/client/relay-test", headers=hdr("elf"),
                           json=body).status_code == 422
        assert supervisor.calls == []

    def test_restarts_even_when_the_test_fails(self, client, supervisor):
        def boom(pattern, seconds):
            raise RuntimeError("GPIO busy")
        client_routes._relay_runner = boom
        data = client.post("/api/client/relay-test", headers=hdr("elf"), json={}).json()
        assert data["ok"] is False and data["error"] == "GPIO busy"
        assert [c[0] for c in supervisor.calls] == ["stop", "start"]

    def test_skips_the_test_if_the_show_wont_stop(self, client, supervisor, runs):
        supervisor.stop_works = False
        data = client.post("/api/client/relay-test", headers=hdr("elf"), json={}).json()
        assert data["ok"] is False and "didn't stop" in data["error"]
        assert runs == []
        assert [c[0] for c in supervisor.calls] == ["stop", "start"]

    def test_waits_for_a_slow_stop(self, client, supervisor, runs, monkeypatch):
        supervisor.stop_works = False
        seen = []
        real_discover = supervisor.discover

        def discover():
            seen.append(1)
            if len(seen) >= 3:  # gone on the third look
                supervisor.state = "stopped"
            return real_discover()
        supervisor.discover = discover
        monkeypatch.setattr(client_routes, "STOP_WAIT_S", 60)
        monkeypatch.setattr(client_routes.time, "sleep", lambda s: None)
        data = client.post("/api/client/relay-test", headers=hdr("elf"), json={}).json()
        assert data["ok"] is True and runs == [("flash", 10)]

    def test_restart_failure_is_reported(self, client, supervisor):
        def bad_start(reason="manual"):
            raise OSError("systemctl missing")
        supervisor.start = bad_start
        data = client.post("/api/client/relay-test", headers=hdr("elf"), json={}).json()
        assert data["ok"] is True
        assert data["start"]["ok"] is False and "systemctl missing" in data["start"]["detail"]

    def test_busy_is_409(self, client, supervisor):
        lock = client_routes._relay_lock
        asyncio.run(lock.acquire())  # uncontended: not bound to that loop
        try:
            res = client.post("/api/client/relay-test", headers=hdr("elf"), json={})
            assert res.status_code == 409
        finally:
            lock.release()
        assert supervisor.calls == []
        assert client.post("/api/client/relay-test", headers=hdr("elf"),
                           json={}).status_code == 200


class FakeTestMode:
    instances = []

    def __init__(self, timeout_minutes=10.0, fail_pattern=False, fail_exit=False):
        self.calls = []
        self.fail_pattern = fail_pattern
        self.fail_exit = fail_exit
        FakeTestMode.instances.append(self)

    def enter(self, by=None):
        self.calls.append("enter")

    def set_all(self, on):
        self.calls.append(("all", on))

    def run_pattern(self, name):
        self.calls.append(("pattern", name))
        if self.fail_pattern:
            raise RuntimeError("pattern failed")

    def exit(self, reason=""):
        self.calls.append("exit")
        if self.fail_exit:
            raise RuntimeError("exit failed")

    def shutdown(self):
        self.calls.append("shutdown")


@pytest.mark.unit
class TestDefaultRelayRunner:

    def setup_method(self):
        FakeTestMode.instances = []

    def test_all_on_holds_then_exits(self):
        slept = []
        client_routes.default_relay_runner("all_on", 7, manager_factory=FakeTestMode,
                                           sleep=slept.append)
        assert FakeTestMode.instances[0].calls == ["enter", ("all", True), "exit"]
        assert slept == [7]

    def test_real_manager_watchdog_is_stopped(self, monkeypatch):
        """exit() alone leaves TestModeManager's watchdog thread looping."""
        from api.services.test_mode_manager import TestModeManager
        made = []

        def factory(**kw):
            m = TestModeManager(**kw)
            monkeypatch.setattr(m, "enter", lambda by=None: m._start_watchdog())
            monkeypatch.setattr(m, "set_all", lambda on: None)
            made.append(m)
            return m
        client_routes.default_relay_runner("all_off", 1, manager_factory=factory,
                                           sleep=lambda s: None)
        m = made[0]
        m._watchdog.join(timeout=5)
        assert not m._watchdog.is_alive()

    def test_pattern_repeats_until_time_is_up(self):
        ticks = iter([0.0, 3.0, 6.0, 11.0])
        client_routes.default_relay_runner("flash", 10, manager_factory=FakeTestMode,
                                           clock=lambda: next(ticks))
        assert FakeTestMode.instances[0].calls == ["enter"] + [("pattern", "flash")] * 3 + ["exit"]

    def test_exit_even_when_the_pattern_fails(self):
        def factory(**kw):
            return FakeTestMode(fail_pattern=True, **kw)
        with pytest.raises(RuntimeError):
            client_routes.default_relay_runner("step", 5, manager_factory=factory)
        assert FakeTestMode.instances[0].calls[-1] == "exit"

    def test_shutdown_when_exit_fails(self):
        def factory(**kw):
            return FakeTestMode(fail_exit=True, **kw)
        client_routes.default_relay_runner("all_off", 1, manager_factory=factory,
                                           sleep=lambda s: None)
        assert FakeTestMode.instances[0].calls[-2:] == ["exit", "shutdown"]
