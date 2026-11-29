# lightshowpi-neo Development Roadmap

This file documents the development roadmap and priorities for lightshowpi-neo.

## Key Initiatives

These are the near term priorities for lightshowpi-neo

### Automated Test Suite

The test suite has been upgraded and improved in this repo, but there are a few additions that are needed:

- Automated tests that run on every github PR
- Automated test harness for running the full test suite on Raspberry Pi and exercising the GPIOs

### Web Portal

A web portal for monitoring, controlling, and configuring lightshowpi-neo. The key requirements are:

- Can be hosted locally or in the cloud (with automated deployment scripts)
- Secure remote access for administrators
- Web portal drives configuration of new nodes

### Robust Multicolor LED support

When forked from lightshowpi, LED support was mostly experimental. LED support should be feature-complete

- Additional pattern generators for LEDs
- Automated configuration and zone assigment
- Support for additional LED array shapes

### Support for Additional Lighting APIs

Many light ecosystems enable their own APIs for controlling their lights, which lightshowpi-neo should be able to connect to.

- Modular output plugin interface to add more ecosystems in the future
- Support for Nanoleaf API

### Light Algorithm Research

Today the algorithm for creating shows is purely FFT based and separates channels by frequency bands. The goal is for this library to create more impactful shows that trigger on more than just frequency spikes in the music.

- An offline composer and the pattern lab (`research/`, `python -m research.lab serve`) compose per-song sequences on the Mac. The Pi plays them per song (`sequence = <variant>|rotate:…`).
- Experiments and the iterate loop: [docs/research/ROADMAP.md](docs/research/ROADMAP.md).

## After the 2026 Season

Ideas noted during the November 2026 sprint, to decide on after the holidays.

### Move sACN onto the `sacn` library

Pi-to-Pi sACN (`py/networking_sacn.py`) and the LED sACN driver (`py/driver_sacn.py`, `py/e131packet.py`) use in-house E1.31 code. It works for our own server and client but skips parts of the spec: sync packets, priority, stream termination and idle keepalive. Switching to the [`sacn`](https://pypi.org/project/sacn/) library (MIT, 1.11.0 as of Feb 2025) would make the show interoperable with xLights and other sACN tools.

- Its sender and receiver run their own threads with callbacks, so the client loop in `hardware_controller.receive_and_process` needs reworking, not just a swap
- Not on conda-forge: install it with pip inside the conda env
- Validate on the Pi 3 / Zero 2 W class hardware before switching production
- LED strips: `driver_sacn.SacnSender.send()` is the one seam to swap. Use `manual_flush=True` and call `flush()` once per frame so show timing, not the library's own 30 fps thread, decides when packets go out. Set its universe size to match `universe_boundary` (it caps universes at 512 channels)

### Fleet management: the server manages every box

**Goal:** the API and web UI on the server manage the configuration and the show on every box. A client registers, the server pushes its config, and from then on the server fully manages the show on that client (start/stop, test patterns, channel state, logs, health). This is the "web portal drives configuration of new nodes" requirement, and it fits the topology idea of a show-manager Pi with every relay box as a client.

**Where it stands:** the `[client]` block (`client_id`, `client_key`) was added for this but never plumbed through. `api/core/config.py` loads both keys and nothing reads them. Clients are found only through the server's `ip_clients`/`sacn_address` list or added by hand on the Devices page; with broadcast, a client that is online and playing never shows up. Unused or half-used pieces:

- `clients` table in `api/core/database.py`, and `list_clients()` in `api/routers/lightshow.py`, which nothing writes to
- `AuthManager.generate_client_key()` in `api/core/auth.py`, with no endpoint or UI that issues keys
- `POST /api/devices/heartbeat` (creates and marks a `pi` device), which nothing calls and which needs an admin login rather than a client key

Pieces that already work on one box and could be reused per client: the config editor with validation, backups and restore (`api/routers/config_files.py`), `LightshowManager` start/stop, test mode, and the device registry and monitor.

**Phases:**

1. **Registration:** the server UI issues a client ID and key (stored hashed, shown once, revocable); the client puts them in `[client]` and heartbeats in with version, role, show state and last-frame-received time. One registry (merge `clients` into `devices`). The Devices page then shows "receiving show", not just "ssh answers".
2. **Config push:** the server keeps each client's `overrides.cfg`, edits it with the existing editor, validates it and pushes it; the client writes it atomically with a backup and reports the version it applied. The Devices page flags drift.
3. **Show control:** start/stop the client's show (its listener in client mode), test patterns, channel state, logs, and restart after a config push, all from the server UI.
4. **Onboarding:** a fresh Pi gets a minimal bootstrap config (server address and key) and everything else comes from the server.

**Constraints:**

- The core in `py/` stays independent of the API; a client with no server must still play on its last-known config
- Broadcast server/client with no API keeps working as it does today
- Never push a config during a show without confirming; keep a rollback

**Open questions (Steve to decide):**

- What runs on the client: the full API in a "client role" (reuses the config editor, show manager and test mode; recommended) or a thin agent
- Direction: the server calls each client's API, or clients pull desired state on heartbeat (works through NAT and when the server restarts). Recommended: clients register and pull, the server can nudge
- Config model: a full `overrides.cfg` per client, or a shared base plus per-client differences
- Auth: per-client keys for client-to-server, and how the server authenticates to the client

### Finish removing BiblioPixel

LED strips and matrices over sACN no longer need BiblioPixel (Nov 2026: `py/led_module.py`, `py/led_matrix.py`, `py/led_colors.py`, `py/led_font.py`). Only the SPI/SERIAL connections still go through `py/led_bibliopixel.py`, which can't run on Neo's Python. Decide whether SPI/SERIAL are worth keeping; if not, delete `led_bibliopixel.py` (keep `tests/fixtures/make_led_matrix_goldens.py` working, as it reads the legacy `write_matrix` from it, or freeze the goldens).
