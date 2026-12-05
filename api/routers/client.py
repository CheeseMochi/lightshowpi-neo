"""
Client Pi control router (mounted only on client Pis).

The neighbor who hosts a client Pi (an ``operator`` account), an admin, or
the main show Pi (with the shared ``X-LSP-Client-Key``) can see how the client
show is doing, run the lightshow doctor, restart/stop/start the show, test
the relays and reboot the Pi.

Routes (prefix ``/api/client``):

- ``GET  /status``: supervisor discovery + watchdog state, the status file, host
- ``GET  /doctor``: plain-English health checks (api/services/doctor.py)
- ``POST /show/restart``, ``/show/stop``, ``/show/start``: supervisor actions
- ``POST /reboot`` ``{"confirm": true}``: reboot in ~2 s (202)
- ``POST /relay-test`` ``{"pattern", "seconds"}``: stop the show, run a test
  pattern, then always start the show again
"""

import asyncio
import hmac
import logging
import time
from typing import Any, Callable, Dict, Literal, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Security, status
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials
from pydantic import BaseModel, Field

import event_log
from api.core.auth import (
    ROLE_ADMIN, ROLE_OPERATOR, get_authenticated_user, record_api_action, security,
)
from api.services import doctor
from api.services.client_supervisor import ClientSupervisor, read_status_file
from api.services.test_mode_manager import TestModeManager

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/client", tags=["Client"])

CLIENT_KEY_HEADER = "X-LSP-Client-Key"
client_key_header = APIKeyHeader(name=CLIENT_KEY_HEADER, auto_error=False)

# Seconds between the reboot request's response and the reboot
REBOOT_DELAY_S = 2.0
RELAY_TEST_MAX_S = 30
# Seconds to wait for the show to exit before a relay test
STOP_WAIT_S = 10.0

_config: Any = None
_supervisor: Optional[ClientSupervisor] = None
_probe_factory: Optional[Callable[[], Any]] = None
_relay_runner: Optional[Callable[[str, float], None]] = None
_relay_lock = asyncio.Lock()


def configure(config: Any, supervisor: Optional[ClientSupervisor],
              probe_factory: Optional[Callable[[], Any]] = None,
              relay_runner: Optional[Callable[[str, float], None]] = None) -> None:
    """Set the config, supervisor, doctor probe and relay-test runner (lifespan/tests).

    ``configure(None, None)`` resets everything.
    """
    global _config, _supervisor, _probe_factory, _relay_runner
    _config = config
    _supervisor = supervisor
    _probe_factory = probe_factory
    _relay_runner = relay_runner


def default_probe_factory(config: Any, supervisor: Optional[ClientSupervisor]) -> Callable[[], Any]:
    """A factory for real probes built from the API config."""
    def make() -> doctor.Probe:
        return doctor.Probe(
            status_file=config.client_status_file,
            status_enabled=config.client_status_enabled,
            server_url=config.server_health_url() or None,
            supervisor=supervisor,
        )
    return make


# ---------------------------------------------------------------------------
# Auth: operator/admin token, or the shared client key
# ---------------------------------------------------------------------------

CLIENT_KEY_USER = {"username": "client-key", "id": None, "role": "client_key"}


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=detail,
                         headers={"WWW-Authenticate": "Bearer"})


def _key_matches(provided: str) -> bool:
    configured = (getattr(_config, "client_key", "") or "").strip()
    # compare_digest("", "") is True: an unset key must never match
    if not configured or not provided:
        return False
    return hmac.compare_digest(provided.encode("utf-8"), configured.encode("utf-8"))


def require_operator_or_client_key(
    request: Request,
    key: Optional[str] = Security(client_key_header),
    credentials: Optional[HTTPAuthorizationCredentials] = Security(security),
) -> dict:
    """
    Dependency: an admin or operator token, or a valid ``X-LSP-Client-Key``.

    A key header that is present but wrong is a 401 even with a valid token.
    With no ``[client] client_key`` / ``LSP_CLIENT_KEY`` configured, key
    auth is off. Changes are recorded as ``api_action`` events.
    """
    if key:
        if not _key_matches(key):
            raise _unauthorized("Invalid client key")
        record_api_action(request, CLIENT_KEY_USER)
        return dict(CLIENT_KEY_USER)
    user = get_authenticated_user(credentials)
    if user.get("role") not in (ROLE_ADMIN, ROLE_OPERATOR):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Your account's role doesn't allow this")
    record_api_action(request, user)
    return user


def get_supervisor() -> ClientSupervisor:
    """Dependency: the client supervisor (503 until the client lifespan runs)."""
    if _supervisor is None:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail="Client supervisor not initialized")
    return _supervisor


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------

class RebootRequest(BaseModel):
    confirm: bool = False


class RelayTestRequest(BaseModel):
    pattern: Literal["flash", "step", "all_on", "all_off"] = "flash"
    seconds: float = Field(10, ge=1, le=RELAY_TEST_MAX_S)


# ---------------------------------------------------------------------------
# Reads
# ---------------------------------------------------------------------------

@router.get("/status")
def client_status(user: dict = Depends(require_operator_or_client_key),
                  supervisor: ClientSupervisor = Depends(get_supervisor)):
    """How the show runs (supervisor), what it reports (status file), and the host."""
    status_file = getattr(_config, "client_status_file", None)
    return {
        "supervisor": {**supervisor.discover(), **supervisor.snapshot()},
        "status": read_status_file(status_file) if status_file else None,
        "host": doctor.host_info(),
    }


@router.get("/doctor")
def client_doctor(user: dict = Depends(require_operator_or_client_key),
                  supervisor: ClientSupervisor = Depends(get_supervisor)):
    """Run the lightshow doctor: ``{overall, checks, generated_at}``."""
    factory = _probe_factory or default_probe_factory(_config, supervisor)
    return doctor.run_doctor(factory())


# ---------------------------------------------------------------------------
# Show actions
# ---------------------------------------------------------------------------

def _who(user: dict) -> str:
    return user.get("username") or "unknown"


@router.post("/show/restart")
def restart_show(user: dict = Depends(require_operator_or_client_key),
                 supervisor: ClientSupervisor = Depends(get_supervisor)):
    """Restart the client show."""
    return supervisor.restart(reason=f"api: {_who(user)}")


@router.post("/show/stop")
def stop_show(user: dict = Depends(require_operator_or_client_key),
              supervisor: ClientSupervisor = Depends(get_supervisor)):
    """Stop the client show (the watchdog leaves it stopped until start/restart)."""
    return supervisor.stop(reason=f"api: {_who(user)}")


@router.post("/show/start")
def start_show(user: dict = Depends(require_operator_or_client_key),
               supervisor: ClientSupervisor = Depends(get_supervisor)):
    """Start the client show (never a second copy)."""
    return supervisor.start(reason=f"api: {_who(user)}")


def _reboot_later(supervisor: ClientSupervisor, reason: str) -> None:
    time.sleep(REBOOT_DELAY_S)
    try:
        supervisor.reboot(reason=reason)
    except Exception:  # noqa: BLE001 - nobody is waiting for the answer
        log.exception("Reboot failed")


@router.post("/reboot", status_code=status.HTTP_202_ACCEPTED)
def reboot(background: BackgroundTasks,
           body: Optional[RebootRequest] = None,
           user: dict = Depends(require_operator_or_client_key),
           supervisor: ClientSupervisor = Depends(get_supervisor)):
    """Reboot the Pi about 2 s after answering. Needs ``{"confirm": true}`` (400 otherwise)."""
    if body is None or not body.confirm:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail='Send {"confirm": true} to reboot')
    background.add_task(_reboot_later, supervisor, f"api: {_who(user)}")
    return {"scheduled": True, "delay_s": REBOOT_DELAY_S}


# ---------------------------------------------------------------------------
# Relay test
# ---------------------------------------------------------------------------

def default_relay_runner(pattern: str, seconds: float,
                         manager_factory: Callable[..., Any] = TestModeManager,
                         sleep: Callable[[float], None] = time.sleep,
                         clock: Callable[[], float] = time.monotonic) -> None:
    """Drive the relays through ``hardware_controller.py --serve`` (test mode).

    ``all_on``/``all_off`` hold for ``seconds``; ``flash``/``step`` repeat whole
    pattern cycles until ``seconds`` have passed (the last cycle may run over).
    Test mode is always exited (lights off, GPIO released) before returning.
    """
    manager = manager_factory(timeout_minutes=max(1.0, seconds / 60.0 + 1.0))
    manager.enter(by="relay-test")
    try:
        if pattern in ("all_on", "all_off"):
            manager.set_all(pattern == "all_on")
            sleep(seconds)
        else:
            end = clock() + seconds
            while True:
                manager.run_pattern(pattern)
                if clock() >= end:
                    break
    finally:
        try:
            manager.exit(reason="relay test done")
        except Exception:  # noqa: BLE001 - make sure the serve process is gone
            log.exception("Exiting test mode after the relay test failed")
            manager.shutdown()
        # exit() leaves the manager's watchdog thread running; this manager is done
        stop = getattr(manager, "_watchdog_stop", None)
        if stop is not None:
            stop.set()


def run_relay_test(supervisor: ClientSupervisor, pattern: str, seconds: float,
                   runner: Callable[[str, float], None], user: str = "unknown") -> Dict[str, Any]:
    """Stop the show, run ``runner``, then always start the show again."""
    started = time.time()
    out: Dict[str, Any] = {"ok": False, "pattern": pattern, "seconds": seconds,
                           "error": None, "stop": None, "start": None, "elapsed_s": 0.0}
    try:
        out["stop"] = supervisor.stop(reason="relay test")
        # The show may take a moment to exit and free the GPIO
        deadline = time.monotonic() + STOP_WAIT_S
        state = supervisor.discover().get("state")
        while state != "stopped" and time.monotonic() < deadline:
            time.sleep(0.5)
            state = supervisor.discover().get("state")
        if state != "stopped":
            raise RuntimeError(f"the lights program didn't stop ({state})")
        runner(pattern, seconds)
        out["ok"] = True
    except Exception as e:  # noqa: BLE001 - reported to the caller
        log.warning("Relay test failed: %s", e)
        out["error"] = str(e) or e.__class__.__name__
    finally:
        try:
            out["start"] = supervisor.start(reason="after relay test")
        except Exception as e:  # noqa: BLE001
            log.exception("Starting the show after the relay test failed")
            out["start"] = {"action": "start", "ok": False, "reason": "after relay test",
                            "detail": str(e)}
    out["elapsed_s"] = round(time.time() - started, 2)
    event_log.record("client_action", source="api", action="relay_test", user=user,
                     ok=out["ok"], pattern=pattern, seconds=seconds, error=out["error"])
    return out


@router.post("/relay-test")
async def relay_test(body: RelayTestRequest,
                     user: dict = Depends(require_operator_or_client_key),
                     supervisor: ClientSupervisor = Depends(get_supervisor)):
    """
    Stop the show, run a relay test pattern for up to 30 s, then start the show.

    409 while another relay test runs. The show is started again even if the
    test fails; ``ok``/``error`` say how the test went.
    """
    if _relay_lock.locked():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="A relay test is already running")
    async with _relay_lock:
        runner = _relay_runner or default_relay_runner
        return await asyncio.to_thread(run_relay_test, supervisor, body.pattern,
                                       body.seconds, runner, _who(user))
