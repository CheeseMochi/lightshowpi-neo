"""Tests for the server's admin proxy to client Pi APIs (/api/clients) and the
per-client key lookup. The network is an httpx MockTransport."""

import json

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.core.auth import get_authenticated_user, get_current_user
from api.core.config import APIConfig
from api.core.database import Database
from api.routers import clients as clients_mod
from api.routers import devices as devices_mod
from api.services.devices import DeviceStore

ADMIN = {"username": "admin", "id": 1, "role": "admin"}
SHARED_KEY = "shared-key-123"


class FakeConfig:
    """The two APIConfig key methods, on a given shared key."""

    def __init__(self, client_key=""):
        self.client_key = client_key

    client_keys = APIConfig.client_keys
    client_key_for = APIConfig.client_key_for


@pytest.fixture(autouse=True)
def no_env_keys(monkeypatch):
    monkeypatch.delenv("LSP_CLIENT_KEYS", raising=False)


@pytest.fixture
def store(tmp_path):
    db = Database(str(tmp_path / "api.db"))
    db.initialize_schema()
    return DeviceStore(db)


@pytest.fixture
def seeded(store):
    """Rows as sync_from_config makes them: client Pis carry the SSH port."""
    ids = {}
    ids["self"] = store.create({"name": "pibench-server", "kind": "pi", "address": "pibench-server",
                                "role": "server"}, source="config", config_key="self")["id"]
    ids["piclient"] = store.create({"name": "Client piclient.local", "kind": "pi",
                                    "address": "piclient.local", "port": 22, "role": "client"},
                                   source="config", config_key="pi:piclient.local")["id"]
    ids["ip"] = store.create({"name": "Client 192.168.1.21", "kind": "pi",
                              "address": "192.168.1.21", "port": 22, "role": "sacn_client"},
                             source="config", config_key="pi:192.168.1.21")["id"]
    ids["nanoleaf"] = store.create({"name": "nanoleaf", "kind": "output",
                                    "address": "192.168.1.50", "port": 16021,
                                    "role": "nanoleaf"})["id"]
    return ids


class Upstream:
    """Records requests and answers with ``handler`` (default 200 {"ok": true})."""

    def __init__(self):
        self.requests = []
        self.timeouts = []
        self.handler = lambda request: httpx.Response(200, json={"ok": True})

    def __call__(self, request):
        self.requests.append(request)
        return self.handler(request)

    def factory(self, timeout_s):
        self.timeouts.append(timeout_s)
        return httpx.AsyncClient(transport=httpx.MockTransport(self), timeout=timeout_s)


@pytest.fixture
def upstream():
    up = Upstream()
    clients_mod.set_client_factory(up.factory)
    yield up
    clients_mod.set_client_factory(None)


def make_client(store, config, user=ADMIN):
    app = FastAPI()
    app.include_router(clients_mod.router)
    app.dependency_overrides[devices_mod.get_store] = lambda: store
    app.dependency_overrides[clients_mod.get_config] = lambda: config
    app.dependency_overrides[get_authenticated_user] = lambda: user
    if user is ADMIN:
        app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app)


@pytest.fixture
def api(store, seeded):
    return make_client(store, FakeConfig(SHARED_KEY))


# ---------------------------------------------------------------------------
# Key lookup (APIConfig.client_keys / client_key_for)
# ---------------------------------------------------------------------------

@pytest.mark.unit
class TestClientKeys:

    def test_parses_env_map(self, monkeypatch):
        monkeypatch.setenv("LSP_CLIENT_KEYS", " PiClient=abc , pibench-client=d=e,,bad,=x,y= ")
        assert FakeConfig().client_keys() == {"piclient": "abc", "pibench-client": "d=e"}

    def test_unset_is_empty(self):
        assert FakeConfig().client_keys() == {}

    def test_first_matching_name_wins_case_insensitive(self, monkeypatch):
        monkeypatch.setenv("LSP_CLIENT_KEYS", "piclient=one,192.168.1.21=two")
        config = FakeConfig(SHARED_KEY)
        assert config.client_key_for("Client x", "PICLIENT") == "one"
        assert config.client_key_for(None, "192.168.1.21") == "two"

    def test_falls_back_to_shared_key(self, monkeypatch):
        monkeypatch.setenv("LSP_CLIENT_KEYS", "piclient=one")
        assert FakeConfig(SHARED_KEY).client_key_for("other") == SHARED_KEY
        assert FakeConfig("").client_key_for("other") == ""

    def test_short_hostnames_match_both_ways(self, monkeypatch):
        # What Ansible writes on a server: inventory hostname + ansible_host
        monkeypatch.setenv("LSP_CLIENT_KEYS",
                           "piclient=one,piclient-neo.local=two,pibench-client=three")
        config = FakeConfig("")
        assert config.client_key_for("piclient-neo") == "two"
        assert config.client_key_for("Neighbor", "http://PiClient-Neo.local:8000/") == "two"
        assert config.client_key_for("pibench-client.local") == "three"
        assert config.client_key_for("piclient.lan") == "one"

    def test_exact_match_beats_short_hostname(self, monkeypatch):
        monkeypatch.setenv("LSP_CLIENT_KEYS", "box.local=short,box.lan=exact")
        assert FakeConfig("").client_key_for("box.lan") == "exact"

    def test_ips_and_display_names_never_match_loosely(self, monkeypatch):
        monkeypatch.setenv("LSP_CLIENT_KEYS", "192.168.1.21=ip,piclient=one")
        config = FakeConfig(SHARED_KEY)
        assert config.client_key_for("192.168.1.2") == SHARED_KEY
        assert config.client_key_for("192.168.1.21:8000") == "ip"
        assert config.client_key_for("Client piclient") == SHARED_KEY

    def test_ip_only_device_finds_its_key_through_the_monitors_hostname(self, monkeypatch):
        monkeypatch.setenv("LSP_CLIENT_KEYS", "piclient=one,piclient-neo.local=one")
        device = {"name": "Client 192.168.104.166", "address": "192.168.104.166",
                  "info": {"hostname": "piclient-neo.local"}}
        assert clients_mod.key_for(FakeConfig(""), device) == "one"
        assert clients_mod.key_for(FakeConfig(""), dict(device, info=None)) == ""

    def test_key_names_include_short_hostname_not_ip_prefix(self):
        assert clients_mod.key_names({"name": "Client piclient.local",
                                      "address": "piclient.local"}) == \
            ["Client piclient.local", "piclient.local", "piclient"]
        assert clients_mod.key_names({"name": "Client 10.0.0.5", "address": "10.0.0.5"}) == \
            ["Client 10.0.0.5", "10.0.0.5"]


# ---------------------------------------------------------------------------
# GET /api/clients
# ---------------------------------------------------------------------------

@pytest.mark.unit
class TestList:

    def test_lists_only_client_pis_without_keys(self, api, store, seeded, monkeypatch):
        monkeypatch.setenv("LSP_CLIENT_KEYS", "piclient=secret-per-client")
        store.record_status(seeded["piclient"], True, None, None)
        res = api.get("/api/clients")
        assert res.status_code == 200
        body = res.json()
        assert {c["id"] for c in body} == {seeded["piclient"], seeded["ip"]}
        text = res.text
        assert "secret-per-client" not in text and SHARED_KEY not in text
        assert all(c["has_key"] for c in body)
        assert all(c["port"] == 8000 for c in body)
        piclient = next(c for c in body if c["id"] == seeded["piclient"])
        assert piclient["reachable"] is True and piclient["last_checked"]

    def test_has_key_false_without_any_key(self, store, seeded):
        res = make_client(store, FakeConfig("")).get("/api/clients")
        assert res.status_code == 200
        assert [c["has_key"] for c in res.json()] == [False, False]

    def test_operators_manage_every_client_box(self, store, seeded):
        # Any neighbor with an operator login keeps any box running
        api = make_client(store, FakeConfig(SHARED_KEY),
                          user={"username": "elf", "id": 2, "role": "operator"})
        res = api.get("/api/clients")
        assert res.status_code == 200
        assert len(res.json()) == 2

    def test_users_without_a_role_are_forbidden(self, store, seeded):
        api = make_client(store, FakeConfig(SHARED_KEY),
                          user={"username": "ghost", "id": 3, "role": "viewer"})
        assert api.get("/api/clients").status_code == 403
        assert api.post(f"/api/clients/{seeded['piclient']}/reboot",
                        json={"confirm": True}).status_code == 403


# ---------------------------------------------------------------------------
# Proxy routes
# ---------------------------------------------------------------------------

@pytest.mark.unit
class TestProxy:

    def test_status_forwards_to_registry_host_on_api_port_with_key(
            self, api, seeded, upstream, monkeypatch):
        monkeypatch.setenv("LSP_CLIENT_KEYS", "piclient=per-client-key")
        upstream.handler = lambda r: httpx.Response(200, json={"show": "running"})
        res = api.get(f"/api/clients/{seeded['piclient']}/status",
                      headers={"Authorization": "Bearer caller-token"})
        assert res.status_code == 200 and res.json() == {"show": "running"}
        (req,) = upstream.requests
        assert req.method == "GET"
        assert str(req.url) == "http://piclient.local:8000/api/client/status"
        assert req.headers["X-LSP-Client-Key"] == "per-client-key"
        assert "authorization" not in req.headers
        assert upstream.timeouts == [3.0]

    @pytest.mark.parametrize("method,path", [
        ("GET", "doctor"), ("POST", "show/restart"), ("POST", "show/stop"),
        ("POST", "show/start"),
    ])
    def test_allowlisted_routes(self, api, seeded, upstream, method, path):
        res = api.request(method, f"/api/clients/{seeded['ip']}/{path}")
        assert res.status_code == 200
        (req,) = upstream.requests
        assert req.method == method
        assert str(req.url) == f"http://192.168.1.21:8000/api/client/{path}"
        assert req.headers["X-LSP-Client-Key"] == SHARED_KEY
        assert req.content == b""
        expected = (clients_mod.DOCTOR_TIMEOUT_S if path == "doctor"
                    else clients_mod.SHOW_ACTION_TIMEOUT_S)
        assert upstream.timeouts == [expected]

    def test_unlisted_path_is_404_and_not_forwarded(self, api, seeded, upstream):
        for path in ("show", "status/extra", "../devices", "config"):
            assert api.get(f"/api/clients/{seeded['piclient']}/{path}").status_code in (404, 405)
        assert api.get(f"/api/clients/{seeded['piclient']}/reboot").status_code == 405
        assert upstream.requests == []

    def test_reboot_passes_body_and_202(self, api, seeded, upstream):
        upstream.handler = lambda r: httpx.Response(202, json={"rebooting": True})
        res = api.post(f"/api/clients/{seeded['piclient']}/reboot", json={"confirm": True})
        assert res.status_code == 202 and res.json() == {"rebooting": True}
        assert json.loads(upstream.requests[0].content) == {"confirm": True}

    def test_relay_test_long_timeout_and_409_passthrough(self, api, seeded, upstream):
        upstream.handler = lambda r: httpx.Response(409, json={"detail": "Relay test running"})
        body = {"pattern": "chase", "seconds": 10}
        res = api.post(f"/api/clients/{seeded['piclient']}/relay-test", json=body)
        assert res.status_code == 409 and res.json() == {"detail": "Relay test running"}
        assert json.loads(upstream.requests[0].content) == body
        assert upstream.timeouts == [clients_mod.RELAY_TEST_TIMEOUT_S]

    def test_upstream_500_passes_through(self, api, seeded, upstream):
        upstream.handler = lambda r: httpx.Response(500, json={"detail": "boom"})
        res = api.get(f"/api/clients/{seeded['piclient']}/doctor")
        assert res.status_code == 500 and res.json() == {"detail": "boom"}

    def test_upstream_401_is_502_key_mismatch(self, api, seeded, upstream):
        upstream.handler = lambda r: httpx.Response(401, json={"detail": "bad key"})
        res = api.get(f"/api/clients/{seeded['piclient']}/status")
        assert res.status_code == 502 and "key mismatch" in res.json()["detail"]

    def test_non_json_upstream_is_502(self, api, seeded, upstream):
        upstream.handler = lambda r: httpx.Response(200, text="<html>nginx</html>")
        res = api.get(f"/api/clients/{seeded['piclient']}/status")
        assert res.status_code == 502

    @pytest.mark.parametrize("error", [httpx.ConnectTimeout, httpx.ReadTimeout,
                                       httpx.ConnectError])
    def test_no_answer_is_504(self, api, seeded, upstream, error):
        def fail(request):
            raise error("nope", request=request)
        upstream.handler = fail
        res = api.post(f"/api/clients/{seeded['piclient']}/show/restart")
        assert res.status_code == 504
        assert res.json()["detail"] == ("Client Client piclient.local didn't answer — it may be "
                                        "offline or on bad Wi-Fi")

    def test_unknown_or_non_client_id_is_404(self, api, seeded, upstream):
        for device_id in (9999, seeded["self"], seeded["nanoleaf"]):
            assert api.get(f"/api/clients/{device_id}/status").status_code == 404
        assert upstream.requests == []

    def test_missing_key_is_409(self, store, seeded, upstream):
        api = make_client(store, FakeConfig(""))
        res = api.get(f"/api/clients/{seeded['piclient']}/status")
        assert res.status_code == 409 and "LSP_CLIENT_KEYS" in res.json()["detail"]
        assert upstream.requests == []

    def test_body_limits(self, api, seeded, upstream):
        url = f"/api/clients/{seeded['piclient']}/relay-test"
        big = {"pattern": "x" * 5000, "seconds": 1}
        assert api.post(url, json=big).status_code == 413
        assert api.post(url, content=b"not json",
                        headers={"Content-Type": "application/json"}).status_code == 422
        assert api.post(url, json=[1, 2]).status_code == 422
        assert upstream.requests == []

    def test_empty_upstream_body_passes_status(self, api, seeded, upstream):
        upstream.handler = lambda r: httpx.Response(204)
        res = api.post(f"/api/clients/{seeded['piclient']}/show/stop")
        assert res.status_code == 204 and res.content == b""

    def test_default_client_connects_fast_even_for_relay_test(self):
        http = clients_mod._default_client(35.0)
        assert http.timeout.read == 35.0 and http.timeout.connect == 3.0
        assert clients_mod._default_client(3.0).timeout.connect == 3.0

    def test_post_without_body_forwards_no_body(self, api, seeded, upstream):
        res = api.post(f"/api/clients/{seeded['piclient']}/relay-test")
        assert res.status_code == 200
        assert upstream.requests[0].content == b""
