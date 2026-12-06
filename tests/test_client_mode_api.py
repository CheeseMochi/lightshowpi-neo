"""The API on a client Pi ([network] networking = client / sacn_client).

On a client the show runs outside the API (cron or a systemd unit), so the API
must never start a scheduler or a show, nor stop the show on shutdown, and it
mounts only the routers that make sense there.
"""

import asyncio
import time
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import main
from api.core.config import APIConfig
from api.core.database import Database
from api.routers import (
    buttons, clients, config_files, devices, lightshow, public, schedules, songs,
)
from api.routers import client as client_routes
from api.services import lightshow_manager as lightshow_manager_module
from api.services import test_mode_manager as test_mode_module

SERVICES = ("LightshowManager", "ButtonManagerService", "TestModeManager",
            "SchedulerService", "DeviceMonitor", "start_cloud_publisher")

SHOW_PATHS = ["/api/lightshow/status", "/api/schedules", "/api/songs",
              "/api/buttons/status", "/api/test/status", "/api/public/now-playing",
              "/api/layout"]
CLIENT_PATHS = ["/api/config/files", "/api/devices", "/api/events",
                "/api/client/status", "/api/client/doctor"]


def api_config(tmp_path, networking):
    """A real APIConfig with ``[network] networking`` from an override file."""
    override = tmp_path / f"{networking}.cfg"
    override.write_text(f"[network]\nnetworking = {networking}\n")
    return APIConfig(str(override))


@pytest.fixture
def isolated(monkeypatch, tmp_path):
    """Run the lifespan without side effects; restore every global it sets."""
    for name in ("db", "auth_manager", "api_config", "lightshow_manager",
                 "scheduler_service", "button_manager", "test_mode_manager",
                 "device_monitor", "cloud_publisher", "client_supervisor",
                 "client_supervisor_task"):
        monkeypatch.setattr(main, name, getattr(main, name))
    for module, name in ((config_files, "_config_dir"), (devices, "_store"),
                         (devices, "_monitor"), (lightshow, "_database"),
                         (clients, "_config"),
                         (public, "_api_config"), (songs, "_config"),
                         (buttons, "_button_manager"),
                         (schedules, "_scheduler_service"),
                         (lightshow_manager_module, "_lightshow_manager"),
                         (test_mode_module, "_test_mode_manager"),
                         (client_routes, "_config"), (client_routes, "_supervisor"),
                         (client_routes, "_probe_factory"), (client_routes, "_relay_runner")):
        monkeypatch.setattr(module, name, getattr(module, name))

    monkeypatch.setattr(main, "configure_secret_key", lambda: None)
    monkeypatch.setattr(main.event_log, "configure", lambda *a, **k: None)
    database = Database(str(tmp_path / "api.db"))
    database.initialize_schema()
    monkeypatch.setattr(main, "init_database", lambda *a, **k: database)
    monkeypatch.setattr(main, "ensure_admin_user", lambda *a, **k: "exists")

    fakes = {name: Mock(name=name) for name in SERVICES}
    for name, fake in fakes.items():
        monkeypatch.setattr(main, name, fake)
    return fakes


def run_lifespan(monkeypatch, config, during=None):
    """Start and stop the API lifespan with ``config``."""
    monkeypatch.setattr(main, "get_api_config", lambda: config)

    async def cycle():
        async with main.lifespan(FastAPI()):
            if during:
                during()

    asyncio.run(cycle())


@pytest.mark.integration
class TestClientLifespan:

    def test_client_starts_no_show_services(self, monkeypatch, tmp_path, isolated, caplog):
        caplog.set_level("INFO", logger="api.main")
        run_lifespan(monkeypatch, api_config(tmp_path, "sacn_client"))
        for name, fake in isolated.items():
            assert not fake.called, f"{name} was started on a client"
        assert main.lightshow_manager is None
        assert main.scheduler_service is None
        assert "API running in client mode: scheduler/show manager disabled" in caplog.text

    def test_client_keeps_config_and_device_registry(self, monkeypatch, tmp_path, isolated):
        seen = {}

        def during():
            seen["store"] = devices._store
            seen["monitor"] = devices._monitor
            seen["config_dir"] = config_files._config_dir

        run_lifespan(monkeypatch, api_config(tmp_path, "client"), during)
        assert seen["store"] is not None
        assert seen["monitor"] is None
        assert seen["config_dir"]

    def test_client_shutdown_never_stops_the_show(self, monkeypatch, tmp_path, isolated):
        stray = Mock()  # a manager left over from anywhere must not be stopped
        monkeypatch.setattr(main, "lightshow_manager", stray)
        run_lifespan(monkeypatch, api_config(tmp_path, "sacn_client"))
        stray.stop.assert_not_called()

    def fake_supervisor(self, monkeypatch):
        """Replace ClientSupervisor; record its constructor args and watchdog runs."""
        seen = {"instances": [], "runs": 0, "cancelled": 0}

        class FakeSupervisor:
            def __init__(self, supervise=False, on_action=None, **kwargs):
                self.supervise = supervise
                self.on_action = on_action
                seen["instances"].append(self)

            async def run(self, interval=5.0, status_file=None):
                seen["runs"] += 1
                seen["status_file"] = status_file
                try:
                    await asyncio.Event().wait()
                except asyncio.CancelledError:
                    seen["cancelled"] += 1
                    raise

        monkeypatch.setattr(main, "ClientSupervisor", FakeSupervisor)
        return seen

    def client_config(self, tmp_path, supervise):
        override = tmp_path / "client.cfg"
        override.write_text("[network]\nnetworking = sacn_client\n"
                            f"[client]\nsupervise = {supervise}\n"
                            "status_file = /dev/shm/test-status.json\n")
        return APIConfig(str(override))

    @pytest.mark.parametrize("supervise", [True, False])
    def test_client_supervisor_and_watchdog(self, monkeypatch, tmp_path, isolated, supervise):
        seen = self.fake_supervisor(monkeypatch)
        during = {}

        def check():
            # let the watchdog task start
            during["supervisor"] = client_routes._supervisor
            during["task"] = main.client_supervisor_task

        async def cycle():
            async with main.lifespan(FastAPI()):
                check()
                await asyncio.sleep(0)

        monkeypatch.setattr(main, "get_api_config", lambda: self.client_config(tmp_path, supervise))
        asyncio.run(cycle())
        assert len(seen["instances"]) == 1
        sup = seen["instances"][0]
        assert sup.supervise is supervise
        assert sup.on_action is main.record_client_action
        assert during["supervisor"] is sup
        assert (during["task"] is not None) is supervise
        assert seen["runs"] == (1 if supervise else 0)
        assert seen["cancelled"] == (1 if supervise else 0)
        if supervise:
            assert seen["status_file"] == "/dev/shm/test-status.json"
        # Shutdown unsets the routes and the task
        assert client_routes._supervisor is None
        assert main.client_supervisor_task is None

    def test_server_has_no_client_supervisor(self, monkeypatch, tmp_path, isolated):
        seen = self.fake_supervisor(monkeypatch)
        monkeypatch.setattr(main, "DeviceStore", Mock())
        run_lifespan(monkeypatch, api_config(tmp_path, "sacn_server"))
        assert seen["instances"] == []
        assert client_routes._supervisor is None

    def test_record_client_action(self, monkeypatch):
        calls = []
        monkeypatch.setattr(main.event_log, "record", lambda *a, **k: calls.append((a, k)))
        main.record_client_action({"action": "restart", "ok": True,
                                   "reason": "watchdog: show not running", "detail": "x"})
        main.record_client_action({"action": "stop", "ok": False, "reason": "api: elf",
                                   "detail": ""})
        assert calls[0] == (("client_action",), {"source": "watchdog", "action": "restart",
                                                 "ok": True, "reason": "watchdog: show not running",
                                                 "detail": "x"})
        assert calls[1][1]["source"] == "api"

    def test_server_starts_and_stops_everything(self, monkeypatch, tmp_path, isolated):
        monkeypatch.setattr(main, "DeviceStore", Mock())
        run_lifespan(monkeypatch, api_config(tmp_path, "sacn_server"))
        for name, fake in isolated.items():
            assert fake.called, f"{name} was not started on a server"
        isolated["SchedulerService"].return_value.start.assert_called_once()
        isolated["DeviceMonitor"].return_value.start.assert_called_once()
        isolated["SchedulerService"].return_value.stop.assert_called_once()
        isolated["LightshowManager"].return_value.stop.assert_called_once_with(
            graceful=True, include_adopted=False)  # never a cron-started show


@pytest.mark.unit
class TestRouterMounting:

    def client_app(self):
        app = FastAPI()
        main.mount_routers(app, client=True)
        return app

    def test_server_routers_unchanged(self):
        from api.routers import clients, events, layout, test_mode
        assert main.routers_for(False) == [lightshow, schedules, buttons, test_mode,
                                           public, songs, config_files, devices,
                                           layout, events, clients]

    def test_client_has_no_show_routers(self):
        client = main.routers_for(True)
        assert client == main.CLIENT_ROUTERS
        for module in (config_files, devices):
            assert module in client
        for module in (lightshow, schedules, songs, buttons, public, clients):
            assert module not in client

    def test_devices_work_without_a_monitor(self, monkeypatch, tmp_path):
        """The client lifespan sets a device store but no monitor."""
        from api.core.auth import get_current_user, require_admin
        from api.services.devices import DeviceStore
        database = Database(str(tmp_path / "api.db"))
        database.initialize_schema()
        monkeypatch.setattr(devices, "_store", DeviceStore(database))
        monkeypatch.setattr(devices, "_monitor", None)
        app = self.client_app()
        admin = {"username": "admin", "id": 1, "role": "admin"}
        app.dependency_overrides[require_admin] = lambda: admin
        app.dependency_overrides[get_current_user] = lambda: admin
        client = TestClient(app)
        res = client.get("/api/devices/status")
        assert res.status_code == 200
        assert res.json()["monitor"]["running"] is False
        assert client.post("/api/devices/probe").status_code == 503

    @pytest.mark.parametrize("path", SHOW_PATHS)
    def test_show_routes_are_not_mounted_on_a_client(self, path):
        assert TestClient(self.client_app()).get(path).status_code == 404

    @pytest.mark.parametrize("path", CLIENT_PATHS)
    def test_kept_routes_are_mounted(self, path):
        # 401 without a token, or 503 when a dependency (the device store)
        # isn't set because no lifespan ran; either way, not 404
        res = TestClient(self.client_app()).get(path)
        assert res.status_code in (401, 503)

    def test_every_client_route_requires_auth(self):
        ops = [(m, p, op) for p, methods in self.client_app().openapi()["paths"].items()
               for m, op in methods.items()]
        assert {p for _, p, _ in ops} >= set(CLIENT_PATHS)
        assert [f"{m} {p}" for m, p, op in ops if not op.get("security")] == []

    def test_load_client_mode(self, monkeypatch, tmp_path):
        config = api_config(tmp_path, "sacn_client")
        monkeypatch.setattr(main, "APIConfig", lambda: config)
        assert main.load_client_mode() is True

    def test_load_client_mode_falls_back_to_server(self, monkeypatch):
        def broken():
            raise OSError("unreadable")
        monkeypatch.setattr(main, "APIConfig", broken)
        assert main.load_client_mode() is False


@pytest.mark.unit
class TestRole:

    @pytest.mark.parametrize("networking,role", [
        ("off", "standalone"), ("server", "server"), ("serverjson", "server"),
        ("sacn_server", "server"), ("client", "client"), ("sacn_client", "client"),
    ])
    def test_role_from_networking(self, tmp_path, networking, role):
        config = api_config(tmp_path, networking)
        assert config.networking_mode() == networking
        assert config.role() == role
        assert config.is_client() == (role == "client")

    @pytest.mark.parametrize("networking,role", [
        ("sacn_client", "client"), ("sacn_server", "server"), ("off", "standalone"),
    ])
    def test_health_reports_role(self, monkeypatch, tmp_path, networking, role):
        monkeypatch.setattr(main, "api_config", api_config(tmp_path, networking))
        monkeypatch.setattr(main, "lightshow_manager", None)
        monkeypatch.setattr(main, "db", None)
        monkeypatch.setattr(main.app.state, "start_time", time.time(), raising=False)
        data = TestClient(main.app).get("/api/health").json()
        assert data["role"] == role
        assert data["networking"] == networking
        assert data["lightshow_state"] == "idle"
        assert "api_version" in data and "clients_online" in data
