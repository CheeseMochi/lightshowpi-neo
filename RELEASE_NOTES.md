# LightShowPi Neo - Release Notes

## Version 0.10.0 (in progress)

Draft. See the [Unreleased] section of [CHANGELOG.md](CHANGELOG.md).

### ✨ Highlights

- **Ring in the New Year**: a countdown between songs (`idle_countdown_date = 01-01`) and a
  midnight show with a ball drop and fireworks on the grid, Nanoleaf and relays, with a song
  at zero if you like. See [New Year's show](docs/howto/new-year-show.md).
- **The pattern lab splits the music like your show does**: it reads the Pi's own FFT settings
  (your `custom_channel_mapping`), computes the FFT exactly as the show does (check a song with
  `research/fft_bench.py` and its `.sync` from the Pi), applies always on/off and invert
  only to the relays, after the pattern, like the Pi (LEDs on those channels still follow the music), and lights that
  share a band fire together in the hit patterns. Name your
  lights in the lab's Pi tab (they're the Pi's relay names) and the preview and Edit tab show
  each light's name and band. Fetch the layout again after updating the Pi.
- **Clock, Christmas countdown and next song on the LED grid between songs**: set
  `idle_screens = clock,countdown,next` in the grid's LED config and, during the postshow, the
  grid shows the time, the days, hours and minutes left to Christmas and what song is up
  next in big bold text, about 10 seconds each,
  while the relays twinkle as before. Set `idle_brightness` (say 60) so the text stands out
  even when `max_brightness` is low.
- **A grid show written as a storyboard**: describe which scene plays at which beat in a small
  file (a donkey that trots and kicks, Santa's sleigh, bells, a waving flag, words in bold) and
  `python -m lspcompose.storyboard build` draws it and hands it to the Matrix tab to preview and
  send to the Pi. Start from `research/storyboards/example.toml`. See
  [Storyboards](research/README.md#storyboards-a-matrix-show-from-a-text-file).
- **Fix a sequence by hand**: the pattern lab's Edit tab lets you paint lights on and off along
  the song, copy a good chorus to the next one, and save it as a new variant to compare and send
  to the Pi. See [Editing a sequence by hand](research/README.md#editing-a-sequence-by-hand).
- **Your own animations on the LED grid**: in the pattern lab's Matrix tab, give each part of a
  song (verse, chorus, …) a GIF that steps on the beat, preview it and send it to the Pi. Turn it
  on with `matrix_show = True` in the grid's LED config. See
  [Animations per section](docs/howto/led-lights.md#animations-per-section-matrix-shows).
- **LED grids wired any way round**: set the first pixel's corner, the direction and the
  left-over pixels in the LED config, and check it with `tools/led_matrix_check.py`. See
  [Matrix displays](docs/howto/led-lights.md#matrix-grid-displays).
- **See your LEDs before they're up**: the pattern lab's Compare tab draws strips, grids and
  Nanoleaf in time with the song and lets you try settings without touching the show. See
  [LEDs](research/README.md#leds).
- **Buttons and the audio relay work however the show starts**: the button
  manager now runs as its own service (`bin/install_buttons_service.sh`), and
  the web UI's audio toggle switches the real relay. Before, a show started
  from the web UI or the schedule had no button manager, so the audio button
  did nothing. See [Add buttons](docs/howto/buttons.md#run).
- **Lightshow doctor on client Pis**: a client Pi's API answers under
  `/api/client/` with plain-English health checks (is the show running, is it
  getting signal from the main show, Wi-Fi, power supply, temperature, relays
  and more), plus restart, stop, start, a relay test and reboot. The neighbor
  hosting a client gets an operator account
  (`python -m api.manage create-user <name> --role operator`). See
  [the lightshow doctor](docs/troubleshooting.md#client-pi-the-lightshow-doctor).
- **A web page for the client box**: open `http://<client>.local:8000` on a
  phone and log in to see a green, amber or red banner, what needs a look,
  which lights are on, and big buttons to restart the lights program, test
  the lights or restart the box. Admins open the same page for any client from
  **Clients** in the server's dashboard. See
  [The client box page](docs/howto/client-box.md).
- **Repeating colour groups along a strip**: `pattern_type = GROUP` repeats a
  short group of coloured lights (say red, white, green) all the way along an
  LED strip or Nanoleaf set, so every stretch of a whole-house strip shows the
  full pattern. Each member follows its share of the frequencies (`FREQ`), or
  one lit member bounces back and forth along the group on the beat (`CHASE`). See
  [Repeating groups](docs/howto/led-lights.md#repeating-groups).
- **LEDs stay lit for the postshow**: LED and Nanoleaf lights now follow the
  pre/postshow pattern instead of going dark (`prepostshow_leds = mirror`, the
  default), or Nanoleaf goes back to its own scene from the app
  (`prepostshow_leds = restore`). `off` keeps the old dark behaviour.
- **More about each song on the public page**: artist, album and year, the
  light pattern playing, and how often the song has been played, heard to the
  end and skipped. The playlist lists each song's artist and year. Turn the
  counts off with `public_song_stats = false` under `[api]`.
- **Songs page**: reorder, rename, disable and play songs from the web UI, and
  edit each song's settings (always on/off channels, attenuation, pre/postshow)
  without touching its `.cfg` file.
- **Sequence variants per song**: pick FFT, the song's CSV, one composed
  variant, or rotate/randomize across several, so each play of a song can look
  different. Copy research variants in with `tools/install_sequences.py`.
  Songs you don't configure play exactly as before.
- **Upload and audition variants from the web**: a song's Settings panel lists
  its variant CSVs, uploads new ones (checked against your channel count before
  they're saved) and deletes unused ones. "Play now with" plays the song once
  with a chosen variant, leaving its saved sequence alone. To turn auditions
  off, set `allow_sequence_audition = False` under `[lightshow]` in
  `overrides.cfg`.
- **Nanoleaf as an LED config**: `led_connection = NANOLEAF` treats Nanoleaf
  lights like any LED strip (patterns, colour maps, MIRROR/EXTEND, STRIP or
  MATRIX), one LED config file per set. Start from
  `config/contrib/nanoleaf.led.cfg`. Several EXTEND LED configs now stack
  correctly, each with its own channels. The old `[output:nanoleaf]` +
  `virtual_channels` setup is deprecated (startup warning); see
  `docs/nanoleaf.md` to move over.
- **Virtual channels**: give Nanoleaf (or any output) its own pattern with
  `[hardware] virtual_channels`; extra CSV columns drive it while the relays
  keep theirs. Off (0) by default.
- **Config editor** in the web UI: edit `overrides.cfg` and LED configs from
  the browser, with a diff before saving, automatic backups you can restore,
  and an effective-config view. A file that wouldn't parse is never saved.
  Changes apply from the next song.
- **Devices page**: every Pi, output (Nanoleaf, ESPixelStick) and relay
  channel in one place, with a green/red reachability dot, friendly relay
  names and On/Off test buttons.
- **Show history and insights.** Every song play is now recorded: whether it
  was played out, skipped or stopped, and how much of it was heard. The web UI
  gains an **Activity** page (who started or stopped the show, button presses,
  admin changes, errors) and an **Insights** page (skip and completion rates per
  song, average listen %, busiest hours and days). The log lives in
  `data/events.db` and works whether the show runs from cron, buttons or the
  API. If anything goes wrong with it, the show carries on; to turn it off,
  set `enabled = false` under `[events]` in `overrides.cfg`.
- **A festive Home page for visitors** at `/`: what's playing with a live
  progress bar, tonight's show time, and the playlist. The admin UI is now at
  `/admin` (the gear icon on the Home page).
- **Optional cloud copy** of that page on Cloudflare Workers, fed by the Pi,
  so a crowd of phones never touches the Pi. Off unless `[api] cloud_url` is
  set; see "Cloud public page" in `deploy/README.md`.
- Cron-run shows can publish their times with `[api] public_show_start` /
  `public_show_stop` (and optionally `public_show_days`).
- **Optional CAPTCHA on the admin login** from outside the house: set
  `[api] turnstile_site_key` and `turnstile_secret_key` and logins through the
  Cloudflare tunnel get a Cloudflare Turnstile check. Logins on your home
  network don't. See "Turnstile on the admin login" in `deploy/README.md`.
- **Operator accounts**: `python -m api.manage create-user <name> --role
  operator` makes a limited login for helpers. For now operators can only log
  in and change their own password; everything else stays admin-only. Existing
  users are admins, so nothing changes for you or the button manager.
- **Reach client Pis from the server**: admins can check a client Pi's status
  and doctor, restart, stop or start its show, run a relay test or reboot it
  through the server's API (`/api/clients`), without logging in to the client.
  Give each client a key in the Ansible vault (`vault_lsp_client_keys`), or set
  `LSP_CLIENT_KEYS=name=key,...` in the server's `api.env`. See "Client API" in
  `deploy/README.md`.

### 🐛 Notable Fixes

- Multi-Pi shows: a postshow script that turns lights on past `always_off_channels`
  (e.g. `random_pattern_ci.py`) does so on sACN clients again, as it does on the
  server. Update both the server and the clients.
- Two songs no longer play at once when cron starts the show while one started
  from the web UI is playing. Only one show can run on a Pi now; a second one
  stops with "Another show is already running (PID …)". Cron's stop time also
  stops a show started from the web UI.
- Repeat mode is the same in the web UI and on the buttons: the dashboard
  shows it whether you switched it on there or held the physical button, and
  either one switches it off. Stopping the show ends repeat mode.
- LED strips and matrices over sACN (e.g. an ESPixelStick) light up again: they
  no longer need BiblioPixel, which can't be installed on Neo. All matrix
  patterns draw exactly as before. SPI and SERIAL LED configs still need
  BiblioPixel and are skipped with an error in the log. After the
  season the LED sender moves to the maintained `sacn` library.
- Multi-Pi shows: client LEDs now follow the show, clients with fewer channels
  no longer crash, and a client dropping off Wi-Fi no longer crashes the server.
- A blank line in the playlist no longer stops the show.
- `audio-in` mode drives the lights again.
- `bin/stop_music_and_lights` stops a show started from root's crontab again
  (it used to kill only the current song).

### ⚠️ Upgrade Notes

- `light_delay` keeps its old timing by default. To use true seconds, set
  `light_delay_legacy_math = False` under `[lightshow]` in `overrides.cfg` and
  re-tune `light_delay` (expect roughly 4x the old value for stereo files).
- `sacn_server` / `sacn_client` networking now works (Pi-to-Pi over E1.31);
  the default GPIO `universe_start` is 100.
- **The API needs `JWT_SECRET_KEY`** (32+ characters) and, on a fresh database,
  `ADMIN_PASSWORD`; there is no `admin123` default any more. Ansible-provisioned
  Pis already have both in `/etc/lightshowpi/api.env`. Manual installs: see
  `systemd/README.md`. Development: `LSP_DEV=1`.
- `/api/lightshow/status` now needs a login. Anything that polled it without a
  token must log in first (the web UI and the button manager already do).
- Changing the admin password breaks the button manager's API login until
  `/etc/lightshowpi/buttons.env` is updated too.
- Ambient mode and `set_array` scripts now light LED strips as well as GPIO.
- The config editor writes to `config/` and `config/backups/` as the user the
  API runs as. Saving keeps each file's permissions (and its owner when the
  API runs as root).
- The API now checks devices in the background every 60 s (`[devices]`; set
  `enabled = False` to turn it off).

## Version 0.9.1 - Beta 2 (September 2026)

Second beta. It integrates the button manager with the API, adds live status and
schedule suspend/resume, and fixes several bugs that stopped API features from working.
See [CHANGELOG.md](CHANGELOG.md) for the full list.

### ✨ Highlights

- **Buttons through the API**: physical buttons (`py/buttonmanager.py`) and new virtual
  buttons in the dashboard now drive the show through `/api/buttons/*`.
- **Live status**: the dashboard shows the song title, elapsed/total time and the
  next scheduled event.
- **Pause vs Stop**: *Pause* stops until the next scheduled start. *Stop* suspends
  the schedule until you press *Start* again.
- **Ambient mode** and per-schedule modes (playlist, ambient, audio-in, stream-in).
- **systemd units** for the API and button manager (`systemd/`, installed manually).
- **Experimental sACN** server/client networking.
- **audioread** decoder (more formats) and Raspberry Pi 5 install fixes.

### 🐛 Notable Fixes

- The button manager's API mode never connected (wrong port and route prefix).
- Concurrent writes to `config/state.cfg` could drop each other's keys.
- `/api/lightshow/status` returned `"0"`/`"1"` as the song name, and could fail
  during start/stop.
- `/api/health` always reported idle with zero uptime.

### ⚠️ Upgrade Notes

- **Button manager password**: the hardcoded `admin`/`admin123` login is gone. Set
  `LIGHTSHOWPI_API_PASSWORD` (e.g. in `/etc/lightshowpi/buttons.env`) or
  `[buttons] api_password` in `config/overrides.cfg`. Without one, `--mode auto`
  runs in direct mode and `--mode api` exits. See [systemd/README.md](systemd/README.md).
- **Virtual buttons** need `[buttons] enabled = True`.
- **Button endpoints** moved from `/buttons/*` to `/api/buttons/*`.
- The `schedule.mode` database column is added automatically on first start.

---

## Version 0.9.0 - Beta 1 (December 2025)

### 🚧 Beta Release - Functional but Not Feature-Complete

This is the first **beta release** of **LightShowPi Neo**, a modernization of the original LightShowPi project for Python 3.13 and Raspberry Pi 3/4/5.

**Status**: Core functionality works, API and web UI are operational, but many planned features are not yet implemented. See "What's Missing" section below.

### ✨ New Features

#### Core System
- **Python 3.13 Support**: Full compatibility with latest Python
- **Raspberry Pi 5 Support**: Works on Pi 3, 4, and 5 (Pi 1, 2, Zero not supported)
- **Modern GPIO**: Uses lgpio instead of deprecated RPi.GPIO/wiringPi
- **Pure PyPI Dependencies**: All dependencies installable via pip/conda
- **Conda Environment Support**: First-class conda/miniconda support

#### API Backend (NEW!)
- **FastAPI REST API**: Modern async API for remote control
- **JWT Authentication**: Secure token-based authentication
- **Real-time Status**: WebSocket-ready status updates
- **Schedule Management**: Full CRUD API for automatic schedules
- **Database**: SQLite database for schedules and settings

#### Web Frontend (NEW!)
- **React 18 UI**: Modern single-page application
- **Real-time Dashboard**: Live status updates every 2 seconds
- **Remote Control**: Start/stop/skip lightshow from any device
- **Schedule Manager**: Visual interface for creating/editing schedules
- **Responsive Design**: Works on desktop, tablet, and mobile
- **Dark Theme**: Christmas-themed dark UI

#### Scheduling System (NEW!)
- **APScheduler Integration**: Cron-style automatic scheduling
- **Multiple Schedules**: Support for multiple daily schedules
- **Day Selection**: Choose which days each schedule runs
- **Auto Start/Stop**: Automatic lightshow control
- **Upcoming Events**: View next scheduled events

### 🔧 Technical Improvements

#### Platform Detection
- Fixed /proc/cpuinfo parsing for newer Raspberry Pi OS versions
- Supports both old ("Hardware") and new ("Model") cpuinfo formats
- Accurate Pi 3/4/5 detection

#### GPIO System
- WiringPi to BCM pin number translation
- Software PWM via lgpio
- GPIO expander support (MCP23017, MCP23008, etc.)
- Proper cleanup on shutdown

#### Audio Processing
- Replaced removed `audioop` module with numpy
- ALSA compatibility (via pyalsaaudio with alsa-lib)
- No audio quality degradation

#### Dependencies
- **Pydantic v2**: Updated all validators and field definitions
- **PyJWT**: Fixed exception handling for newer versions
- **Python 3.13**: Replaced all deprecated APIs

### 📚 Documentation

- Complete README with installation instructions
- API documentation (auto-generated via FastAPI)
- Testing guide with 76+ unit tests
- GPIO permissions and sudo usage guide
- Troubleshooting section

### 🧪 Testing

- 76+ unit and integration tests
- Platform compatibility tests
- GPIO hardware tests (with loopback support)
- Pydantic v2 compatibility tests
- Python 3.13 compatibility tests

### 🐛 Bug Fixes

- Fixed network cleanup race condition
- Fixed playlist path environment variable expansion
- Fixed JWT exception handling
- Fixed schedule JSON parsing
- Fixed frontend error display
- Fixed API CORS and routing

### 🔒 Security

- JWT token-based authentication
- bcrypt password hashing
- Secure default password warning
- CORS middleware for web frontend

### 📦 Installation Methods

1. **Conda (Recommended)**: Full conda environment with all dependencies
2. **venv**: Standard Python virtual environment
3. **System**: Direct installation (not recommended)

### 🚀 Quick Start

```bash
# Clone repository
git clone https://github.com/CheeseMochi/lightshowpi-neo.git
cd lightshowpi-neo

# Install dependencies
conda env create -f environment.yml
conda activate lightshowpi-neo

# Install system lgpio
sudo apt-get install python3-lgpio
./bin/link_lgpio.sh

# Configure
cp config/defaults.cfg config/overrides.cfg
nano config/overrides.cfg

# Run
sudo $(which python) py/synchronized_lights.py
```

### 🌐 API/Web UI Quick Start

```bash
# Start API backend
sudo $(which python) -m api.main

# Start web frontend (separate terminal)
cd web && npm install && npm run dev

# Access at http://YOUR_PI_IP:3000
```

### ⚙️ Configuration

- **API**: Edit `config/overrides.cfg`, add `[api]` section
- **GPIO Pins**: Uses wiringPi numbering (0-7) with automatic BCM translation
- **Schedules**: Manage via web UI or API
- **Network**: Client/server mode for synchronized multi-Pi shows

### 🙏 Credits

**Original LightShowPi**: Todd Giles, Tom Enos, Chris Usey, and all contributors

**Neo Modernization**: Complete rewrite for Python 3.13 compatibility

### 📝 License

BSD License (same as original LightShowPi)

---

## ⚠️ What's Missing (Planned for 1.0)

### Done since 0.9.0
- [x] **Button manager API integration** - Physical and virtual buttons control the show through the API
- [x] **Systemd units** - Provided in `systemd/` (manual install; `install.sh` does not set up auto-start yet)

### High Priority
- [ ] **Public web hosting** - Website currently only runs locally
- [ ] **Control plane architecture** - Remote control infrastructure
- [ ] **Test mode** - Individual channel control for testing
- [ ] **Song upload** - Upload music files via web UI
- [ ] **User management** - Multiple users, permissions
- [ ] **Auto-start on boot** - `install.sh` should install and enable the systemd units

### Medium Priority
- [ ] **Analytics dashboard** - View usage stats, play history
- [ ] **Multi-client UI** - Register and manage multiple Pis
- [ ] **WebSocket support** - Real-time updates without polling
- [ ] **Cloud relay mode** - Control from anywhere
- [ ] **Mobile app** - Native iOS/Android apps
- [ ] **Playlist management** - Create/edit playlists in UI
- [ ] **Audio visualization** - Real-time FFT display

### Low Priority
- [ ] **Configuration UI** - Edit config through web interface
- [ ] **Backup/restore** - Backup schedules and settings
- [ ] **Firmware updates** - Update LightShowPi through UI
- [ ] **Multi-language** - Internationalization support

## Known Issues

- systemd units must be installed manually (see `systemd/README.md`)
- Web UI must be accessed via local network (no public hosting yet)
- Error messages could be more user-friendly
- No progress indicator for long-running operations
- Schedule conflicts not prevented (can have overlapping schedules)
- No password change functionality in UI yet

## Roadmap to 1.0

- **v0.9.1**: Button manager API integration and virtual buttons, ambient mode and
  per-schedule modes, experimental sACN networking, audioread decoder, systemd units,
  Pi 5 install fixes, live song title/elapsed time in status, schedule suspend/resume
  ("stop" disables the schedule until the next start), configurable button API credentials
- **v0.9.5**: Test mode, multi-client support, public hosting, control plane
- **v1.0.0**: Feature-complete, production-ready
