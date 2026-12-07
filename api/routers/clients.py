"""
Clients router: the server's admin view of its client Pis' APIs.

Admin only, mounted on a server or standalone Pi. ``GET /api/clients`` lists
the client Pis in the devices registry; a fixed allowlist of routes proxies to
each client's ``/api/client/*`` API with the ``X-LSP-Client-Key`` header:

    GET  /api/clients/{id}/status       -> GET  /api/client/status
    GET  /api/clients/{id}/doctor       -> GET  /api/client/doctor
    POST /api/clients/{id}/show/restart -> POST /api/client/show/restart
    POST /api/clients/{id}/show/stop    -> POST /api/client/show/stop
    POST /api/clients/{id}/show/start   -> POST /api/client/show/start
    POST /api/clients/{id}/reboot       -> POST /api/client/reboot
    POST /api/clients/{id}/relay-test   -> POST /api/client/relay-test

The host comes only from the registry, never from the request, and the
caller's Authorization header is never forwarded. Keys come from
``LSP_CLIENT_KEYS`` (per client) or the shared ``client_key`` and are never
returned or logged. Response bodies pass through as opaque JSON.
"""

import ipaddress
import json
import logging
from dataclasses import dataclass
from typing import Any, Callable, List, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

from api.core.auth import require_operator
from api.core.config import CLIENT_MODES, APIConfig
from api.routers.devices import get_store
from api.services.devices import DeviceNotFound, DeviceStore

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/clients", tags=["Clients"])

# Port of a client Pi's API. The registry's port for a Pi is its SSH probe
# port (22), not the API's, so it isn't used here.
CLIENT_API_PORT = 8000
# The header the client API checks (api/routers/client.py on a client Pi)
CLIENT_KEY_HEADER = "X-LSP-Client-Key"
# POST bodies are tiny ({"confirm": true}, {"pattern", "seconds"})
MAX_BODY_BYTES = 4096
DEFAULT_TIMEOUT_S = 3.0
# The doctor runs vcgencmd/iw and asks the server's /api/health (2 s timeout)
DOCTOR_TIMEOUT_S = 8.0
# systemctl stop waits up to TimeoutStopSec=10 in lightshowpi-client.service
SHOW_ACTION_TIMEOUT_S = 25.0
# A relay test waits up to 10 s for the show to stop, runs up to 30 s, finishes
# its pattern cycle, then starts the show again before the client answers
RELAY_TEST_TIMEOUT_S = 60.0


@dataclass(frozen=True)
class ClientRoute:
    """One allowlisted proxy route: /api/clients/{id}/<path> -> /api/client/<path>."""
    method: str
    path: str
    timeout_s: float = DEFAULT_TIMEOUT_S
    body: bool = False


ROUTES: List[ClientRoute] = [
    ClientRoute("GET", "status"),
    ClientRoute("GET", "doctor", timeout_s=DOCTOR_TIMEOUT_S),
    ClientRoute("POST", "show/restart", timeout_s=SHOW_ACTION_TIMEOUT_S),
    ClientRoute("POST", "show/stop", timeout_s=SHOW_ACTION_TIMEOUT_S),
    ClientRoute("POST", "show/start", timeout_s=SHOW_ACTION_TIMEOUT_S),
    ClientRoute("POST", "reboot", body=True),
    ClientRoute("POST", "relay-test", timeout_s=RELAY_TEST_TIMEOUT_S, body=True),
]

_config: Optional[APIConfig] = None
# Builds the httpx client for one call; tests swap in a MockTransport
_client_factory: Optional[Callable[[float], httpx.AsyncClient]] = None


def set_config(config: Optional[APIConfig]) -> None:
    global _config
    _config = config


def set_client_factory(factory: Optional[Callable[[float], httpx.AsyncClient]]) -> None:
    """Use ``factory(timeout_s)`` to build HTTP clients (None restores the default)."""
    global _client_factory
    _client_factory = factory


def _default_client(timeout_s: float) -> httpx.AsyncClient:
    # trust_env=False: LAN calls must not go through an HTTP(S)_PROXY. An
    # offline client fails on connect in DEFAULT_TIMEOUT_S even for a relay test.
    timeout = httpx.Timeout(timeout_s, connect=min(timeout_s, DEFAULT_TIMEOUT_S))
    return httpx.AsyncClient(timeout=timeout, trust_env=False, follow_redirects=False)


def get_config() -> APIConfig:
    """Dependency: the API config (503 until the API has started)."""
    if _config is None:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail="Clients not initialized")
    return _config


class ClientPi(BaseModel):
    id: int
    name: str
    address: Optional[str] = None
    hostname: Optional[str] = None
    port: int = CLIENT_API_PORT
    role: Optional[str] = None
    enabled: bool = True
    reachable: Optional[bool] = None
    last_seen: Optional[str] = None
    last_checked: Optional[str] = None
    last_error: Optional[str] = None
    has_key: bool = False


def is_client_pi(device: dict) -> bool:
    """A Pi in the registry that plays another Pi's show."""
    return (device.get("kind") == "pi" and device.get("config_key") != "self"
            and (device.get("role") or "").lower() in CLIENT_MODES)


def key_names(device: dict) -> List[str]:
    """Names a client's key may be listed under: name, the hostname the device
    monitor found for it, address and short hostname."""
    names = [device.get("name") or ""]
    hostname = ((device.get("info") or {}).get("hostname") or "").strip()
    if hostname:
        names.append(hostname)
    address = (device.get("address") or "").strip()
    if address:
        names.append(address)
        try:
            ipaddress.ip_address(address)
        except ValueError:
            names.append(address.split(".")[0])
    return [n for n in names if n]


def key_for(config: APIConfig, device: dict) -> str:
    return config.client_key_for(*key_names(device))


def _summary(config: APIConfig, device: dict) -> ClientPi:
    return ClientPi(
        id=device["id"], name=device["name"], address=device.get("address"),
        hostname=(device.get("info") or {}).get("hostname"),
        role=device.get("role"), enabled=bool(device.get("enabled", True)),
        reachable=device.get("last_ok"), last_seen=device.get("last_seen"),
        last_checked=device.get("last_checked"), last_error=device.get("last_error"),
        has_key=bool(key_for(config, device)),
    )


@router.get("", response_model=List[ClientPi])
async def list_clients(
    current_user: dict = Depends(require_operator),
    store: DeviceStore = Depends(get_store),
    config: APIConfig = Depends(get_config),
):
    """Client Pis from the devices registry, with last probe status. Never keys."""
    return [_summary(config, d) for d in store.list(kind="pi") if is_client_pi(d)]


def _client_device(store: DeviceStore, device_id: int) -> dict:
    try:
        device = store.get(device_id)
    except DeviceNotFound:
        device = None
    if device is None or not is_client_pi(device):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail=f"No client Pi with id {device_id}")
    if not (device.get("address") or "").strip():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail=f"Client {device['name']} has no address in Devices")
    return device


async def _read_body(request: Request) -> Optional[Any]:
    """The caller's JSON body (None if empty); small JSON objects only."""
    raw = await request.body()
    if len(raw) > MAX_BODY_BYTES:
        raise HTTPException(status_code=413,
                            detail=f"Body over {MAX_BODY_BYTES} bytes")
    if not raw.strip():
        return None
    try:
        payload = json.loads(raw)
    except ValueError:
        raise HTTPException(status_code=422,
                            detail="Body must be JSON")
    if not isinstance(payload, dict):
        raise HTTPException(status_code=422,
                            detail="Body must be a JSON object")
    return payload


async def proxy(route: ClientRoute, device: dict, key: str,
                payload: Optional[Any] = None) -> Response:
    """Forward one allowlisted call to a client Pi's API and pass its answer back."""
    name = device["name"]
    url = httpx.URL(scheme="http", host=device["address"].strip(), port=CLIENT_API_PORT,
                    path=f"/api/client/{route.path}")
    factory = _client_factory or _default_client
    try:
        async with factory(route.timeout_s) as http:
            res = await http.request(route.method, url, headers={CLIENT_KEY_HEADER: key},
                                     json=payload if route.body else None)
    except httpx.TransportError as e:
        log.info("Client %s didn't answer %s %s: %s", name, route.method, route.path,
                 type(e).__name__)
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail=f"Client {name} didn't answer — it may be offline or on bad Wi-Fi")

    if res.status_code == status.HTTP_401_UNAUTHORIZED:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY,
                            detail=f"Client {name} refused the key (key mismatch)")
    if not res.content:
        return Response(status_code=res.status_code)
    try:
        body = res.json()
    except ValueError:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY,
                            detail=f"Client {name} sent a non-JSON answer "
                                   f"(HTTP {res.status_code})")
    return JSONResponse(status_code=res.status_code, content=body)


def _make_endpoint(route: ClientRoute):
    async def endpoint(
        device_id: int,
        request: Request,
        current_user: dict = Depends(require_operator),
        store: DeviceStore = Depends(get_store),
        config: APIConfig = Depends(get_config),
    ):
        device = _client_device(store, device_id)
        key = key_for(config, device)
        if not key:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"No key for client {device['name']}: set LSP_CLIENT_KEYS "
                       "(name=key) or LSP_CLIENT_KEY in the server's api.env")
        payload = await _read_body(request) if route.body else None
        return await proxy(route, device, key, payload)

    endpoint.__name__ = "client_" + route.path.replace("/", "_").replace("-", "_")
    endpoint.__doc__ = f"Proxy to the client Pi's {route.method} /api/client/{route.path}."
    return endpoint


for _route in ROUTES:
    router.add_api_route(f"/{{device_id}}/{_route.path}", _make_endpoint(_route),
                         methods=[_route.method])
