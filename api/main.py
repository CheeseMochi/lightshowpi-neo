"""
LightShowPi Neo - FastAPI Backend

Main application file for the optional FastAPI backend that provides
web UI, scheduling, analytics, and remote control capabilities.

This backend is OPTIONAL - LightShowPi can run without it using the
traditional CLI/cron/button control methods.
"""

import asyncio
import os
import sys
import time
import logging
from typing import List

from fastapi import FastAPI, Depends, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager

# Add py directory to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'py'))

from api.core.database import init_database
from api.core.config import APIConfig, get_api_config
from api.core.frontend import add_frontend_routes, index_response, resolve_dist_dir
from api.core.auth import (
    AuthManager, configure_secret_key, dev_mode, ensure_admin_user, get_authenticated_user,
    password_problem, record_api_action, set_user_db_provider,
)
import event_log
from fastapi.concurrency import run_in_threadpool

from api.core import turnstile
from api.core.rate_limit import RateLimiter, client_ip, is_tunnel_request
from api.models.schemas import (
    UserLogin, AuthConfig, CurrentUser, PasswordChange, Token, SystemHealth, LightshowState
)
from api.routers import lightshow, schedules, buttons, test_mode, public, events
from api.routers import clients, config_files, devices, layout, songs
from api.routers import client as client_router
from api.services.client_supervisor import ClientSupervisor
from api.services.device_monitor import DeviceMonitor
from api.services.devices import DeviceStore
from api.services.lightshow_manager import LightshowManager
from api.services.scheduler import SchedulerService
from api.services.button_manager import ButtonManagerService
from api.services.cloud_publisher import start_cloud_publisher
from api.services.test_mode_manager import TestModeManager, set_test_mode_manager

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
log = logging.getLogger(__name__)

# Global instances
db = None
auth_manager = None
api_config = None
lightshow_manager = None
scheduler_service = None
button_manager = None
test_mode_manager = None
device_monitor = None
cloud_publisher = None
client_supervisor = None
client_supervisor_task = None

# API version
API_VERSION = "0.9.1"

# Failed logins (and wrong current passwords) allowed per client IP per minute
LOGIN_FAILURES_PER_MINUTE = 5
login_limiter = RateLimiter(max_events=LOGIN_FAILURES_PER_MINUTE, window_s=60.0)

# Vite dev server origins, allowed only with LSP_DEV=1
DEV_ORIGINS = ["http://localhost:3000", "http://127.0.0.1:3000"]


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Lifecycle manager for FastAPI app.

    Handles startup and shutdown tasks.
    """
    global db, auth_manager, api_config

    # Startup
    log.info("Starting LightShowPi Neo API...")
    app.state.start_time = time.time()

    # Refuse to start without a persistent JWT key (LSP_DEV=1 allows a random one)
    configure_secret_key()

    # Load configuration
    api_config = get_api_config()

    if not api_config.enabled:
        log.warning("API is not enabled in configuration. Set api.enabled=true to use the API.")
        log.warning("LightShowPi will continue to work in traditional mode.")

    # Event log ([events]): data/events.db, separate from the API database
    event_log.configure(api_config.config)
    log.info(f"Event log {'enabled' if event_log.is_enabled() else 'disabled'}: "
             f"{event_log.get_db_path()}")

    # Initialize database
    db = init_database(api_config.db_path if api_config.db_path else None)
    auth_manager = AuthManager(db)

    # First run: create admin from $ADMIN_PASSWORD (there is no default password)
    ensure_admin_user(auth_manager, db)

    client_mode = api_config.is_client()
    if client_mode:
        # The show runs outside the API on a client (cron or a systemd unit),
        # so nothing here may start, schedule or stop it
        log.info("API running in client mode: scheduler/show manager disabled "
                 f"(networking={api_config.networking_mode()})")
        config_files.set_config_dir(api_config.cm.config_dir)
        devices.set_store(DeviceStore(db))
        _start_client_services()
    else:
        _start_server_services(app)

    log.info(f"LightShowPi Neo API {API_VERSION} started successfully")

    yield

    # Shutdown
    log.info("Shutting down LightShowPi Neo API...")
    if client_mode:
        await _stop_client_services()
    else:
        _stop_server_services()


def record_client_action(entry: dict) -> None:
    """Supervisor hook: every restart/stop/start/reboot/give-up becomes a ``client_action`` event."""
    reason = str(entry.get("reason") or "")
    event_log.record("client_action",
                     source="watchdog" if reason.startswith("watchdog") else "api",
                     action=entry.get("action"), ok=entry.get("ok"),
                     reason=reason, detail=entry.get("detail"))


def _start_client_services() -> None:
    """
    Client Pi: the show supervisor (and its watchdog when ``[client] supervise``)
    and the /api/client routes. Never starts the show itself.
    """
    global client_supervisor, client_supervisor_task
    client_supervisor = ClientSupervisor(supervise=api_config.client_supervise,
                                         on_action=record_client_action)
    client_router.configure(api_config, client_supervisor)
    if api_config.client_supervise:
        client_supervisor_task = asyncio.create_task(
            client_supervisor.run(status_file=api_config.client_status_file))
        log.info("Client show watchdog started")


async def _stop_client_services() -> None:
    """Stop the watchdog (the show keeps running) and unset the client routes."""
    global client_supervisor, client_supervisor_task
    task, client_supervisor_task = client_supervisor_task, None
    if task is not None:
        task.cancel()
        try:
            await task
        except (asyncio.CancelledError, Exception):  # noqa: BLE001
            pass
    client_router.configure(None, None)
    client_supervisor = None


def _start_server_services(app: FastAPI) -> None:
    """
    Start what only a server or standalone Pi runs: the show manager, the
    button service, test mode, the scheduler, the device monitor and the
    cloud publisher.
    """
    global lightshow_manager, scheduler_service, button_manager
    global test_mode_manager, device_monitor, cloud_publisher

    # Initialize lightshow manager
    lightshow_manager = LightshowManager(api_config)
    lightshow.set_manager(lightshow_manager)
    lightshow.set_database(db)
    public.set_config(api_config)
    songs.set_config(api_config)
    config_files.set_config_dir(api_config.cm.config_dir)

    # Initialize button manager from the [buttons] config section
    button_config = {
        'button_manager': {
            'enabled': api_config._get_bool('buttons', 'enabled', False),
            'audio_timeout': api_config._get_int('buttons', 'audio_auto_shutoff', 300),
            'cooldown': api_config._get_int('buttons', 'button_cooldown', 5)
        }
    }
    button_manager = ButtonManagerService(button_config, lightshow_manager,
                                          state=api_config,
                                          state_lock=public._state_lock)
    buttons.set_button_manager(button_manager)
    log.info("Button manager service initialized "
             f"(enabled={button_config['button_manager']['enabled']})")

    # Initialize test mode (exclusive with the lightshow)
    test_mode_manager = TestModeManager(
        timeout_minutes=api_config.test_mode_timeout_minutes,
        lightshow_manager=lightshow_manager,
    )
    set_test_mode_manager(test_mode_manager)
    lightshow_manager.set_test_mode_manager(test_mode_manager)
    log.info("Test mode manager initialized "
             f"(timeout={api_config.test_mode_timeout_minutes} min)")

    # Initialize and start scheduler
    scheduler_service = SchedulerService(db, lightshow_manager,
                                         test_mode_manager=test_mode_manager)
    schedules.set_scheduler(scheduler_service)
    scheduler_service.start()
    log.info("Scheduler service started")

    # Devices: registry seeded from config, plus background status checks
    device_store = DeviceStore(db)
    devices.set_store(device_store)
    if api_config.devices_sync_on_start:
        try:
            device_store.sync_from_config(api_config.cm.config_dir)
        except Exception as e:
            log.warning(f"Device sync from config failed: {e}")
    device_monitor = DeviceMonitor(
        device_store,
        interval_s=api_config.devices_probe_interval,
        timeout_s=api_config.devices_probe_timeout,
        enabled=api_config.devices_enabled,
        version=API_VERSION,
        start_time=app.state.start_time,
        client_names=lambda: api_config.client_keys().keys(),
    )
    devices.set_monitor(device_monitor)
    device_monitor.start()
    # Admin proxy to the client Pis' APIs (keys from LSP_CLIENT_KEYS / LSP_CLIENT_KEY)
    clients.set_config(api_config)
    # Push the public show data to the cloud page ([api] cloud_url; blank = off)
    cloud_publisher = start_cloud_publisher(api_config, lambda: scheduler_service)


def _stop_server_services() -> None:
    """Stop what _start_server_services started, the show last (never on a client)."""
    global cloud_publisher

    if device_monitor:
        device_monitor.stop()
    if cloud_publisher:
        cloud_publisher.stop()
        cloud_publisher = None

    # Stop scheduler
    if scheduler_service:
        scheduler_service.stop()
        log.info("Scheduler service stopped")

    # Exit test mode (lights off, GPIO released) before stopping the show
    if test_mode_manager:
        test_mode_manager.shutdown()
        set_test_mode_manager(None)

    # Stop the show this API started; one cron started keeps running
    if lightshow_manager:
        lightshow_manager.stop(graceful=True, include_adopted=False)


# Create FastAPI app
app = FastAPI(
    title="LightShowPi Neo API",
    description="Modern API for controlling LightShowPi synchronized Christmas lights",
    version=API_VERSION,
    lifespan=lifespan
)

def load_cors_origins() -> List[str]:
    """
    Origins allowed to call the API from another site ([api] cors_origins).

    The web UI is served from the same origin as the API (or proxied to it by
    Vite), so it needs no CORS at all; the default is an empty list. LSP_DEV=1
    adds the Vite dev server origins. Auth is a bearer token, not a cookie, so
    credentials are never allowed cross-origin.
    """
    origins: List[str] = []
    try:
        origins = APIConfig().cors_origins
    except Exception as e:
        log.warning(f"Could not read [api] cors_origins, allowing none: {e}")
    if dev_mode():
        origins = origins + [o for o in DEV_ORIGINS if o not in origins]
    return origins


# CORS is read at import: Starlette builds the middleware stack before the
# lifespan runs, so it can't come from the config loaded at startup.
cors_origins = load_cors_origins()
if cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )

# Routers mounted on a server or standalone Pi, in include order
SERVER_ROUTERS = [lightshow, schedules, buttons, test_mode, public, songs,
                  config_files, devices, layout, events, clients]
# A client Pi plays another Pi's show (started by cron or a systemd unit), so it
# gets no show control, schedules, songs, buttons, test mode, layout or public
# page: a smaller surface. Client-only routers go at the end of this list.
CLIENT_ROUTERS = [config_files, devices, events, client_router]


def routers_for(client: bool) -> list:
    """The router modules mounted on a client (True) or a server/standalone Pi."""
    return list(CLIENT_ROUTERS if client else SERVER_ROUTERS)


def mount_routers(target: FastAPI, client: bool) -> None:
    """Include the routers for this role (before the frontend catch-all)."""
    for module in routers_for(client):
        target.include_router(module.router)


def load_client_mode() -> bool:
    """``[network] networking`` is a client mode (read at import, like CORS)."""
    try:
        return APIConfig().is_client()
    except Exception as e:
        log.warning(f"Could not read [network] networking, assuming server: {e}")
        return False


# Mounted at import for the same reason as CORS; the lifespan re-reads the mode
CLIENT_MODE = load_client_mode()
mount_routers(app, CLIENT_MODE)


# Dependency to get database
def get_db():
    """Dependency for getting database instance."""
    global db
    if db is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database not initialized"
        )
    return db


# The auth dependencies load the user's role from this module's db, read per
# request so that tests swapping main.db are honoured.
set_user_db_provider(lambda: db)


# Dependency to get auth manager
def get_auth_manager(database = Depends(get_db)):
    """Dependency for getting auth manager."""
    return AuthManager(database)


# ============================================================================
# Authentication Endpoints
# ============================================================================

def _too_many_attempts(ip: str) -> HTTPException:
    retry = int(login_limiter.retry_after(ip)) + 1
    log.warning(f"Too many failed login attempts from {ip}; retry in {retry}s")
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail="Too many failed attempts. Try again later.",
        headers={"Retry-After": str(retry)},
    )


def _turnstile_required(request: Request) -> bool:
    """Turnstile is configured and this request came through the tunnel."""
    site, _ = turnstile.keys(api_config)
    return bool(site) and is_tunnel_request(request)


@app.get("/api/auth/config", response_model=AuthConfig, tags=["Authentication"])
async def auth_config(request: Request):
    """
    Login page settings (no login needed).

    ``required`` is true only when Turnstile is configured and this request
    came through the Cloudflare tunnel; LAN users see no CAPTCHA. The secret
    key is never returned.
    """
    site, _ = turnstile.keys(api_config)
    return AuthConfig(turnstile_site_key=site or None,
                      required=_turnstile_required(request))


@app.post("/api/auth/login", response_model=Token, tags=["Authentication"])
async def login(
    credentials: UserLogin,
    request: Request,
    auth_mgr: AuthManager = Depends(get_auth_manager)
):
    """
    Authenticate and receive a JWT token.

    **Security:**
    - Passwords are hashed with bcrypt
    - JWT tokens expire after 24 hours
    - Optional IP whitelisting per user
    - 5 failed attempts per minute per client IP, then 429 until the window passes
    - Via the Cloudflare tunnel with Turnstile configured: ``turnstile_token``
      is required and verified before the password (400 if missing or invalid)
    """
    ip = client_ip(request)
    if login_limiter.is_limited(ip):
        raise _too_many_attempts(ip)

    # Turnstile (CAPTCHA) for logins via the Cloudflare tunnel, checked before
    # the password. Failures count toward the failed-login limit so a bot
    # can't use this endpoint to hammer Cloudflare's siteverify.
    if _turnstile_required(request):
        _, secret = turnstile.keys(api_config)
        ok = await run_in_threadpool(turnstile.verify, secret,
                                     credentials.turnstile_token or "", ip)
        if not ok:
            login_limiter.record(ip)
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Complete the CAPTCHA and try again",
            )

    user = auth_mgr.authenticate_user(
        credentials.username,
        credentials.password,
        client_ip=ip,
    )

    if not user:
        login_limiter.record(ip)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Create access token. The role claim is informational: requests re-read
    # the role from the database, so a demotion applies straight away.
    access_token = auth_mgr.create_access_token(
        data={"sub": user['username'], "user_id": user['id'], "role": user['role']}
    )

    return {"access_token": access_token, "token_type": "bearer", "role": user['role']}


@app.get("/api/auth/me", response_model=CurrentUser, tags=["Authentication"])
async def me(current_user: dict = Depends(get_authenticated_user)):
    """The logged-in user's name and role (``admin`` or ``operator``)."""
    return {"username": current_user["username"], "role": current_user["role"]}


@app.post("/api/auth/password", status_code=status.HTTP_204_NO_CONTENT,
          tags=["Authentication"])
async def change_password(
    body: PasswordChange,
    request: Request,
    current_user: dict = Depends(get_authenticated_user),
    auth_mgr: AuthManager = Depends(get_auth_manager)
):
    """
    Change the logged-in user's password (any role).

    Requires the current password. Existing tokens stay valid until they expire
    (24 hours). If the button manager logs in with this account, update
    /etc/lightshowpi/buttons.env too.
    """
    ip = client_ip(request)
    if login_limiter.is_limited(ip):
        raise _too_many_attempts(ip)

    username = current_user["username"]
    if not auth_mgr.authenticate_user(username, body.current_password, client_ip=ip):
        login_limiter.record(ip)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="Current password is incorrect")

    problem = password_problem(body.new_password)
    if problem is None and body.new_password == body.current_password:
        problem = "New password must differ from the current one"
    if problem:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=problem)

    if not auth_mgr.set_password(username, body.new_password):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    record_api_action(request, current_user)


# ============================================================================
# Health Check Endpoint
# ============================================================================

def count_clients_online(database) -> int:
    """Number of registered clients whose status is 'online'."""
    if database is None:
        return 0
    try:
        with database.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) FROM clients WHERE status = 'online'")
            return cursor.fetchone()[0]
    except Exception as e:
        log.warning(f"Could not count online clients: {e}")
        return 0


@app.get("/api/health", response_model=SystemHealth, tags=["System"])
async def health_check():
    """
    Get system health status.

    This endpoint does not require authentication and can be used
    for monitoring and health checks.
    """
    start_time = getattr(app.state, 'start_time', None) or time.time()

    lightshow_state = LightshowState.IDLE
    if lightshow_manager is not None:
        try:
            lightshow_state = LightshowState(lightshow_manager.get_status()["state"])
        except Exception as e:
            log.warning(f"Could not get lightshow state: {e}")
            lightshow_state = LightshowState.ERROR

    return {
        "api_version": API_VERSION,
        "uptime": time.time() - start_time,
        "lightshow_state": lightshow_state,
        "database_ok": db is not None,
        "clients_online": count_clients_online(db),
        **network_role(),
    }


def network_role() -> dict:
    """``role`` (client/server/standalone) and ``networking`` mode for /api/health."""
    cfg = api_config
    try:
        if cfg is None:  # lifespan not run (tests): read the config files
            cfg = APIConfig()
        return {"role": cfg.role(), "networking": cfg.networking_mode()}
    except Exception as e:
        log.warning(f"Could not read [network] networking: {e}")
        return {"role": "client" if CLIENT_MODE else "standalone",
                "networking": "unknown"}


# ============================================================================
# Root Endpoint
# ============================================================================

@app.get("/", tags=["Info"])
async def root():
    """
    The web UI when a build is served, otherwise API information.
    """
    if FRONTEND_INDEX is not None:
        return index_response(FRONTEND_INDEX)
    return {
        "name": "LightShowPi Neo API",
        "version": API_VERSION,
        "docs": "/docs",
        "health": "/api/health"
    }


def load_web_dist() -> str:
    """``[api] web_dist`` (blank means ``<repo>/web/dist``)."""
    try:
        return APIConfig().web_dist
    except Exception as e:
        log.warning(f"Could not read [api] web_dist, using the default: {e}")
        return ""


# Registered last: its catch-all route must not shadow any API route. Read at
# import for the same reason as CORS (routes exist before the lifespan runs).
FRONTEND_INDEX = add_frontend_routes(app, resolve_dist_dir(load_web_dist()))


if __name__ == "__main__":
    import uvicorn

    # Load config to get port
    config = get_api_config()

    if not config.enabled:
        print("ERROR: API is not enabled in configuration")
        print("Set api.enabled=true in config/overrides.cfg to use the API")
        sys.exit(1)

    print(f"Starting LightShowPi Neo API on {config.host}:{config.port}")
    print(f"Docs available at: http://{config.host}:{config.port}/docs")

    uvicorn.run(
        "api.main:app",
        host=config.host,
        port=config.port,
        reload=dev_mode(),  # auto-reload on code changes only with LSP_DEV=1
        log_level="info"
    )
