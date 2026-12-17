# LightShowPi Neo - FastAPI Backend

Modern REST API backend for LightShowPi Neo, providing web UI, scheduling, analytics, and remote control capabilities.

## ⚠️ Important: This is OPTIONAL

The FastAPI backend is **completely optional**. LightShowPi Neo works perfectly fine without it using traditional CLI, cron, and button control methods. Enable the API only if you want:

- Web-based control and monitoring
- Advanced scheduling
- Analytics tracking
- Multi-client management
- Cloud-based access (optional)

## 🎯 Current Status

### ✅ Phase 1: Core Infrastructure (COMPLETED)

**Database Layer:**
- SQLite schema with 8 tables
- User authentication with bcrypt
- Client registration system
- Schedule management
- Playlist tracking
- Analytics (song plays, skips)
- System events logging

**Authentication:**
- Secure password hashing with bcrypt
- JWT token-based auth
- Optional IP whitelisting per user
- 24-hour token expiration

**Configuration:**
- Backward-compatible config extension
- New `[api]` section in defaults.cfg
- `enabled` flag for easy toggle
- Cloud mode support (optional)

**FastAPI App:**
- Main app structure
- CORS middleware
- Lifecycle management
- Health check endpoint
- Login endpoint
- Auto-generated API docs

### ✅ Phase 2: Core Functionality (COMPLETED)

**Subprocess Manager:**
- Manage synchronized_lights.py as subprocess
- Start/stop/restart control
- Output monitoring
- State synchronization

**Core API Endpoints:**
- `POST /api/lightshow/start` - Start the show
- `POST /api/lightshow/stop` - Stop with pause/stop modes
- `POST /api/lightshow/skip` - Skip to next song
- `GET /api/lightshow/status` - Get current status
- `/api/buttons/*` - Button controls (skip, audio, repeat, outlet)
- `WS /api/lightshow/websocket` - Real-time updates (planned)

**Songs (`routers/songs.py`; login to read, admin to change):**
- `GET /api/songs` - Playlist in show order plus disabled songs
- `PUT /api/songs/order`, `PATCH /api/songs/{index}`, `PATCH /api/songs/disabled/{index}` - Reorder, rename, disable/enable
- `GET|PUT /api/songs/{index}/settings` - Per-song `[custom_lightshow]` settings
- `GET /api/songs/{index}/variants` - Variant CSVs in `<sequences_dir>/<song>/`:
  `{index, gpio_len, folder, variants: [{name, size, rows, columns, mtime, problem}]}`
  (`problem` is null when the CSV is usable)
- `PUT /api/songs/{index}/variants/{name}[?replace=true]` - Upload a variant CSV
  (multipart field `file`, max 5 MB). 422 for a bad or reserved name (`fft`,
  `csv`, `rotate`, `random`), an oversize file or any row without `gpio_len`
  numeric columns; 409 if it exists and `replace` isn't set. `gpio_len` counts
  LED channels from EXTEND/LEDONLY LED configs, as the show does. Logged as a
  `sequence_upload` event.
- `DELETE /api/songs/{index}/variants/{name}` - Delete a variant; 409 while the
  song's saved `sequence` setting uses it. Logged as `sequence_delete`.
- `GET|PUT|DELETE /api/songs/{index}/matrix-show` (admin) - The song's LED grid
  animations, `<sequences_dir>/<song>/matrix.json` (see `py/matrix_show.py`).
  `GET` returns `{exists, size, mtime, width, height, cues, animations, sections,
  problem}`; `PUT` takes multipart field `file` (max 5 MB), checks it with the
  show's parser (422 if unusable) and replaces any earlier one; `DELETE` is 404
  when there is none. Logged as `sequence_upload`/`sequence_delete` with variant
  `matrix.json`.
- `POST /api/songs/{index}/play` - Play now (state `play_now`). Optional body
  `{"variant": "<name>"}` plays that variant once (state
  `sequence_once = <song stem>|<variant>`, written before `play_now`) without
  changing the saved setting; 404/422 if the variant is missing or unusable,
  409 when `[lightshow] allow_sequence_audition = False`

**Scheduling System:**
- APScheduler integration
- Configurable start/stop times
- Days of week support
- Per-schedule mode (playlist, ambient, audio-in, stream-in)
- Schedule override modes (pause vs stop)
- Auto-start on reboot logic (planned)

### 📅 Phase 3: Multi-Client Support (PLANNED)

**Client Management:**
- Client registration API
- Client key generation
- Client status tracking
- Individual client control
- Test mode per client

**Endpoints:**
- `GET /api/clients` - List all clients
- `POST /api/clients` - Register new client
- `GET /api/clients/{id}/status` - Client status
- `POST /api/clients/{id}/test/channel/{n}` - Test mode

### 📅 Phase 4: Playlist & Song Management (PLANNED)

**Playlist Management:**
- CRUD operations for playlists
- Activate/deactivate playlists
- Song metadata tracking
- File-based playlist sync

**Song Upload:**
- Multi-part file upload
- 100MB file size limit
- Format validation (MP3, FLAC, WAV, etc.)
- Optional FFT pre-generation
- Disk space warnings

**Endpoints:**
- `GET /api/playlists` - List playlists
- `POST /api/playlists` - Create playlist
- `POST /api/songs/upload` - Upload song
- `DELETE /api/songs/{id}` - Delete song

### 📅 Phase 5: Analytics & Monitoring (PLANNED)

**Analytics Tracking:**
- Song play counts
- Skip statistics
- Completion rates
- Time-based patterns
- Per-client analytics

**Dashboard:**
- Most played songs
- Most skipped songs
- Highest completion rates
- System uptime
- Error frequency

**Endpoints:**
- `GET /api/analytics/plays` - Play statistics
- `GET /api/analytics/skips` - Skip statistics
- `GET /api/analytics/popular` - Popular songs

### 🚧 Phase 6: Web UI (IN PROGRESS)

**Frontend** (see [web/README.md](../web/README.md)):
- ✅ React-based web UI
- ✅ Admin authentication
- ✅ Lightshow controls and virtual buttons
- ✅ Schedule management
- Planned: real-time updates via WebSocket, playlist editor, song upload,
  test mode controls, analytics dashboard, system logs viewer

### 📅 Phase 7: Cloud Mode (PLANNED)

**Cloud Relay:**
- WebSocket client on Pi
- Connects to external web app
- Bi-directional command/status
- Auto-reconnect logic
- Offline mode support

## 📁 Directory Structure

```
api/
├── README.md                 # This file
├── main.py                   # FastAPI application
├── __init__.py
├── core/                     # Core infrastructure
│   ├── __init__.py
│   ├── database.py           # SQLite database manager
│   ├── config.py             # Configuration loader
│   └── auth.py               # Authentication & JWT
├── models/                   # Pydantic models
│   ├── __init__.py
│   └── schemas.py            # Request/response models
├── routers/                  # API route handlers
│   ├── __init__.py
│   ├── lightshow.py          # Lightshow control (start/stop/skip/status)
│   ├── schedules.py          # Schedule management
│   └── buttons.py            # Physical/virtual button controls
└── services/                 # Business logic
    ├── __init__.py
    ├── lightshow_manager.py  # synchronized_lights.py subprocess management
    ├── scheduler.py          # APScheduler wrapper
    └── button_manager.py     # Button state (skip, audio, repeat, outlet)
```

Planned (not yet implemented): `routers/clients.py` (client management),
`routers/playlists.py` (playlist CRUD), `routers/songs.py` (song upload),
`routers/analytics.py` and `services/analytics_tracker.py` (analytics).

## 🚀 Getting Started

### Prerequisites

```bash
# Install dependencies
pip install -r requirements.txt
```

### Configuration

1. **Enable API mode** in `config/overrides.cfg`:

```ini
[api]
enabled = True
host = 0.0.0.0
port = 8000
```

2. **Set the JWT key and the first admin password** (required). On a Pi
   provisioned with Ansible both are already in `/etc/lightshowpi/api.env`.

```bash
export JWT_SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
export ADMIN_PASSWORD="your_secure_password_here"   # 8+ characters, read only on a fresh database
```

   The API refuses to start without a `JWT_SECRET_KEY` of at least 32 characters,
   unless `LSP_DEV=1` (development: a random key, so logins end on restart). There
   is no default password: without `ADMIN_PASSWORD` no user is created, and
   `python -m api.manage set-password admin` creates or resets one.

3. **Initialize database**:

```bash
python -m api.core.database
```

### Running the API

**Development mode** (auto-reload, Vite CORS, throwaway JWT key):

```bash
LSP_DEV=1 python -m api.main
```

**Production mode** (with systemd, see [systemd/README.md](../systemd/README.md)):

```bash
sudo systemctl start lightshowpi-api
```

### Access the API

- **API Docs:** http://localhost:8000/docs
- **Health Check:** http://localhost:8000/api/health
- **Login:** POST to http://localhost:8000/api/auth/login

## 📖 API Documentation

### Authentication

All authenticated endpoints require a JWT token in the Authorization header:

```bash
# Login
curl -X POST http://localhost:8000/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username": "admin", "password": "your_password"}'

# Response
{
  "access_token": "eyJ0eXAiOiJKV1...",
  "token_type": "bearer"
}

# Use token in subsequent requests
curl -X GET http://localhost:8000/api/lightshow/status \
  -H "Authorization: Bearer eyJ0eXAiOiJKV1..."
```

### Public, read-only endpoints (no login)

For the public show page; the tunnel's public hostname routes only `/api/public/*`
(plus the page's static files) to the API. They return no IPs, paths or controls,
are cached for 3 s and allow 60 requests per minute per client IP (then `429`).

```bash
curl http://localhost:8000/api/public/now-playing
# {"state": "playing", "title": "Carol of the Bells", "elapsed_s": 50.0, "duration_s": 200.0}
# state is "playing", "ambient" or "off"; title is null for audio-in/stream-in

curl http://localhost:8000/api/public/schedule
# {"note": "Nightly 5:30-10:30 PM",
#  "tonight": {"days": ["Sun", ...], "start": "17:30", "stop": "22:30"},
#  "shows": [...]}
```

`now-playing` reads `config/state.cfg`, so it works however the show was started
(cron, CLI, buttons or the API). `schedule` lists enabled schedules made in the web
UI; a show run from cron isn't visible to the API, so set `[api] public_schedule`
(free text) for the page to show its times.

### Health Check

```bash
GET /api/health

# Response
{
  "api_version": "0.9.1",
  "uptime": 3600.5,
  "lightshow_state": "idle",
  "database_ok": true,
  "clients_online": 2
}
```

## 🔒 Security

### Password Hashing
- Bcrypt with auto-generated salt
- Minimum 8 characters
- Stored as hash (never plain text)

### JWT Tokens
- HS256 algorithm
- 24-hour expiration
- Includes user ID and username

- Signing key from `JWT_SECRET_KEY` (required, 32+ characters); changing it logs everyone out
- Any request without a valid token gets `401`; only `/api/health`, `/api/auth/login`,
  `/api/public/*` and the docs are open (a test walks every route to enforce this)

### Login protection
- 5 failed logins (or wrong current passwords) per minute per client IP, then `429`
  with `Retry-After`. Successful logins are not counted.
- Behind Cloudflare Tunnel the client IP comes from `CF-Connecting-IP`, trusted only
  when the connection is from loopback (cloudflared on the Pi).

### Passwords
- No default password. The first `admin` comes from `ADMIN_PASSWORD`; `admin123` is rejected.
- Change it in the web UI (**Password** button) or `POST /api/auth/password`
  with `{"current_password", "new_password"}`. Existing tokens stay valid until they expire.
- Reset from the Pi: `python -m api.manage set-password admin` (as the API's user, not sudo).
- If the button manager logs in with that account, update `/etc/lightshowpi/buttons.env` too.

### CORS
- Off by default: the UI is same-origin (served by the API or proxied by Vite).
- `[api] cors_origins` lists any other allowed origins; `LSP_DEV=1` adds `http://localhost:3000`.

### IP Whitelisting (Optional)
- Per-user IP whitelist
- Configured in database
- Checked on login against the client IP

### Recommendations
1. Use HTTPS in production (Cloudflare Tunnel or a reverse proxy)
2. Enable IP whitelisting for admin users
3. Rotate the JWT secret key periodically
4. Use strong passwords (12+ characters)

## 🧪 Testing

```bash
# Run all tests
pytest api/

# Run with coverage
pytest --cov=api --cov-report=html api/

# Test specific module
pytest api/core/test_auth.py
```

## 📝 Configuration Reference

### [api] Section

```ini
[api]
# Enable/disable API backend
enabled = False

# Server configuration
host = 0.0.0.0      # 0.0.0.0 = all interfaces, 127.0.0.1 = localhost only
port = 8000         # API port

# Database
db_path =           # Leave blank for default (data/lightshowpi.db)

# Cloud mode (optional)
cloud_url =         # External web app URL
cloud_key =         # Authentication key
```

### [client] Section (for Client Pis)

```ini
[client]
# API-based client registration (when API is enabled)
client_id =         # Generated by server web UI
client_key =        # Generated by server web UI
```

## 🛠️ Development

### Adding New Endpoints

1. Create router in `api/routers/`:

```python
from fastapi import APIRouter, Depends
from api.core.auth import require_admin

router = APIRouter(prefix="/api/feature", tags=["Feature"])

@router.get("/")
async def list_items(user = Depends(require_admin)):
    return {"items": []}
```

2. Include router in `api/main.py`:

```python
from api.routers import feature

app.include_router(feature.router)
```

### Database Migrations

For schema changes, update `api/core/database.py` and run:

```bash
python -m api.core.database
```

## 🐛 Troubleshooting

### API won't start

**Check configuration:**
```bash
python -c "from api.core.config import get_api_config; c = get_api_config(); print(f'Enabled: {c.enabled}, Port: {c.port}')"
```

**Check if port is in use:**
```bash
lsof -i :8000
```

### Database errors

**Reset database:**
```bash
rm data/lightshowpi.db
python -m api.core.database
```

### Authentication fails

**Reset admin password:**
```bash
python -m api.manage set-password admin
```

**API won't start, "JWT_SECRET_KEY must be set":** set it in
`/etc/lightshowpi/api.env` (Ansible does this), or use `LSP_DEV=1` on a dev machine.

## 📚 Resources

- **FastAPI Docs:** https://fastapi.tiangolo.com/
- **Pydantic Docs:** https://docs.pydantic.dev/
- **APScheduler Docs:** https://apscheduler.readthedocs.io/
- **JWT.io:** https://jwt.io/

## 🤝 Contributing

See [CONTRIBUTING.md](../CONTRIBUTING.md) for guidelines on contributing to LightShowPi Neo.

## 📄 License

BSD 2-Clause License - see [LICENSE](../LICENSE)

---

**Questions?** Open an [issue](https://github.com/CheeseMochi/lightshowpi-neo/issues) on GitHub.
