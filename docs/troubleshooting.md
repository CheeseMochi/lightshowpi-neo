# Troubleshooting

## Where to look first

| Source | Command |
|---|---|
| Show log | `tail -f ~/lightshowpi/logs/music_and_lights.play.dbg` |
| Errors only | `grep -nE 'Traceback\|ERROR' ~/lightshowpi/logs/music_and_lights.play.dbg \| tail` |
| API (and the show it starts, as `[lightshow]` lines) | `journalctl -u lightshowpi-api -f` |
| Button manager | `journalctl -u lightshowpi-buttons -f` |
| Cron runs | `~/lightshowpi/logs/music_and_lights.play`, `logs/cron.log` (Ansible) |
| Event history | Web UI → **Activity** (filter: Errors) |
| What's playing / state | `cat ~/lightshowpi/config/state.cfg` |
| Running processes | `pgrep -af 'synchronized_lights\|buttonmanager\|uvicorn\|api.main'` |

For more detail, run one song in the foreground with debug logging:

```bash
cd $SYNCHRONIZED_LIGHTS_HOME
python py/synchronized_lights.py --log DEBUG --file music/sample/ovenrake_deck-the-halls.mp3
```

## Debug in layers

Work from the bottom up. Each step rules out everything below it.

1. **Environment:** `echo $SYNCHRONIZED_LIGHTS_HOME`; `python -c "import lgpio, alsaaudio, numpy"` in the env.
2. **Relays:** `python py/hardware_controller.py --state flash`. If this fails, the problem is wiring, pins or permissions, not music.
3. **Audio alone:** `speaker-test -c2 -t wav` or `aplay -D <card> some.wav`.
4. **One song:** the foreground command above.
5. **Playlist loop:** `bin/start_music_and_lights`, then watch the log.
6. **API control:** start it from the web UI, then watch `journalctl -u lightshowpi-api -f`.
7. **Network outputs:** `tools/sacn_monitor.py`, `tools/nanoleaf_probe.py --info`.

## Common problems

### Show won't start

| Symptom | Cause / fix |
|---|---|
| `SYNCHRONIZED_LIGHTS_HOME` not set / config not found | `export SYNCHRONIZED_LIGHTS_HOME=~/lightshowpi`, and add it to `~/.bashrc`. Cron doesn't read `.bashrc`: set it (and `PATH`) at the top of the crontab. |
| `ModuleNotFoundError: lgpio` (or `numpy`, `alsaaudio`) | The env isn't active, or cron's `PATH` lacks the env: `conda activate lightshowpi-neo`, then `./bin/link_lgpio.sh` for lgpio. |
| `Permission denied` on `/dev/gpiochip*` or `GPIO not allowed` | Your user isn't in the `gpio` group: `sudo usermod -aG gpio,audio $USER`, then log out and in (`groups` should list them). Don't work around it with `sudo`. |
| `ModuleNotFoundError: alsaaudio` on a Mac | Expected: the show needs Linux/ALSA. Use a Pi. |
| Web UI start fails, "Show exited 3 times in a row", log `PermissionError`, or a warning that a `.sync` cache can't be written | Files under the repo are owned by root from an earlier root run (`sudo`, root's crontab): `find ~/lightshowpi ! -user $USER`, then `sudo chown -R $USER: ~/lightshowpi`. Move any show entries from root's crontab to your own. |
| `JSONDecodeError` / config parse error | Bad `devices` or `preshow_configuration` JSON. Indent every continuation line, and check the JSON at jsonlint.com. |
| `ValueError: invalid literal for int()` | A key with an empty value (`always_on_channels =`) in `overrides.cfg` or a song's `.cfg`. Delete the line or use `-1`. |
| Legacy `<song>.csv` column error | The CSV's column count ≠ show channels. Regenerate it, or remove it. Variants fall back to FFT instead. |
| Starts, then immediately the next song | A broken song file, or a missing path in the playlist (tab-separated?). Check the log for the path. |

### API / web UI

| Symptom | Cause / fix |
|---|---|
| API exits: JWT key | `/etc/lightshowpi/api.env` needs `JWT_SECRET_KEY` (32+ chars). |
| `python -m api.main` says "API is not enabled" | `[api] enabled = true` in `overrides.cfg`. |
| Can't log in, no users | `ADMIN_PASSWORD` is only used on an empty database. Run `python -m api.manage set-password admin`. |
| 429 on login | 5 failed attempts per minute. Wait a minute. |
| `/` shows JSON, not the UI | No `web/dist/index.html`. Build it: `cd web && npm ci && npm run build`. |
| Port 8000 in use | `sudo ss -ltnp \| grep :8000`. Usually a second API (e.g. `bin/start_api.sh` plus systemd). |
| Status says playing but nothing happens | A show started by cron or the CLI is running alongside. `pgrep -af synchronized_lights`; stop it with `bin/stop_music_and_lights`. |
| Turnstile CAPTCHA won't pass | Only tunnel logins need it. Log in on the LAN (`http://<pi>:8000/admin`), or check both `turnstile_*` keys. |

### Lights

| Symptom | Cause / fix |
|---|---|
| Inverted (on when they should be off) | Flip `active_low_mode`. |
| Wrong relay responds | `gpio_pins` uses **WiringPi** numbers (see the [pin table](hardware.md#gpio-pin-numbering-read-this)). Buttons use BCM. |
| A channel never switches | Check `always_off_channels` (1-based!), the per-song `.cfg`, and the pin conflict with `[buttons]`. Then `--state on --light N` (0-based). |
| One channel always on | `always_on_channels` or `invert_channels`, globally or per song. |
| Expander channels (65+) dead | Port expanders aren't implemented in Neo. |
| Lights lag/lead the music | `[lightshow] light_delay`. With `light_delay_legacy_math = True`, the real delay is 4× (stereo). |
| Too blinky / too dark | `attenuate_pct`, `SD_low`/`SD_high`, `decay_factor` (see [GPIO how-to](howto/gpio-lights.md#4-tune-the-look-fft-mode)). Delete `.sync` files if one song is off. |
| Mechanical relays chattering | Use `onoff`, not `pwm`. For sequences, build with `--relays mechanical`. |

### Audio

| Symptom | Cause / fix |
|---|---|
| No sound | `aplay -L \| grep sysdefault`; set `audio_out_card`. On a Pi 5 there's no jack: use USB/HDMI. Check volume with `alsamixer` or `bin/vol`. |
| Stutter / underruns | CPU or heat (`vcgencmd get_throttled`), an SD card that's too slow, or `chunk_size` too small. Close other heavy processes. |
| M4A/AAC won't play | `sudo apt install ffmpeg`. |
| `Device or resource busy` | Another process holds the sound card (a second show, PulseAudio/PipeWire). `pgrep -af synchronized_lights`; `fuser -v /dev/snd/*`. |

### LEDs and network

| Symptom | Cause / fix |
|---|---|
| Pixels dark | Run `sacn_monitor.py` on the LAN. Check that `sacn_address` is the controller and that the universe matches. Then check the controller's own status page. |
| Pixels mostly right, a few wrong colours | The controller's colour order. A pixel straddling universes → `universe_boundary = 510` on both sides. |
| Relays fine, pixels freeze on Wi-Fi | Expected when the controller drops off: `threaded = True` keeps the music going, and the controller reconnects. Improve Wi-Fi, or lower `max_fps`. |
| SPI/SERIAL LED config → ImportError (BiblioPixel) | Not supported in Neo. Use an sACN controller. |
| Client Pi dark | Same `universe_start` on both sides? `sacn_address` lists the client's IP? Stop the client, then run `sacn_monitor.py --universe 100` on it. |
| Nanoleaf 401 / no response | Re-pair; put `token =` in the LED file; check the IP with `nanoleaf_probe.py --info`. |
| Terminal tools fail: `Error opening terminal: xterm-…` | Install your terminal's terminfo on the Pi (see [setup](setup.md#1-prepare-the-pi)). |

### Buttons

| Symptom | Cause / fix |
|---|---|
| No response | `python py/buttonmanager.py --log-level DEBUG` shows each press. Pins are BCM; the button goes to ground. |
| `mode: direct` but you wanted API | Set `LIGHTSHOWPI_API_PASSWORD` in `/etc/lightshowpi/buttons.env`, then restart the service. |
| Worked, then stopped after a password change | Update `buttons.env`. |
| GPIO busy | Another button manager or show holds the pins: `bin/stop_buttons.sh`, then `python py/buttonmanager.py --cleanup`. Two schedulers (web UI and cron) starting shows at once also cause it. |

## Client Pi: the lightshow doctor

On a client Pi (`[network] networking = client` or `sacn_client`, with the API
enabled) the API answers under `/api/client/`. The doctor runs plain-English
checks for whoever hosts the client: is the show running or frozen, is it
getting signal from the main show (only red while the main show says it's
playing), can it reach the main show Pi, do the relays read back what the show
asked for, plus Wi-Fi signal/drops/power save, undervoltage, CPU temperature,
disk, clock sync, memory and a recent reboot. It reads node_exporter
(localhost:9100) when that runs, else `/proc`, `/sys`, `vcgencmd`, `iw` and
`timedatectl`. A relay that is welded shut reads back fine: if a light is on
when it should be off, unplug that outlet and plug it back in.

Give the neighbor an operator account on the client Pi (run from the repo, in
the show's conda env):

```bash
python -m api.manage create-user <name> --role operator
```

| Route | What it does |
|---|---|
| `GET /api/client/status` | How the show runs (`managed`, `adopted`, `duplicate`, `stopped`), the watchdog, the status file, hostname and uptime |
| `GET /api/client/doctor` | `{overall, checks, generated_at}`; each check has `status` ok/warn/fail/skip, `summary` and `hint` |
| `POST /api/client/show/restart`, `/show/stop`, `/show/start` | Supervisor actions (systemd unit when installed, else the scripts) |
| `POST /api/client/reboot` | Body `{"confirm": true}`; reboots about 2 s later (202) |
| `POST /api/client/relay-test` | Body `{"pattern": "flash"\|"step"\|"all_on"\|"all_off", "seconds": 1-30}`; stops the show, runs the test, always starts the show again (409 while one runs) |

They take an operator or admin token, or the header `X-LSP-Client-Key` with
the client key (`LSP_CLIENT_KEY` in `/etc/lightshowpi/api.env`, or `[client]
client_key`). Set `[client] server_host` (and `server_api_port` if the main
Pi's API isn't on this Pi's `[api] port`) so the doctor can ask the main Pi
whether the show is playing; `[client] status_enabled = True` gives it the
status file; `[client] supervise = True` turns on the watchdog. Every restart,
stop, start, reboot and relay test is a `client_action` event in the activity
log.

```bash
TOK=$(curl -s -X POST http://piclient-neo:8000/api/auth/login -H 'Content-Type: application/json' \
  -d '{"username":"<name>","password":"<password>"}' | jq -r .access_token)
curl -s -H "Authorization: Bearer $TOK" http://piclient-neo:8000/api/client/doctor | jq
```

## Hardware self-tests (Pi only)

```bash
LSP_BENCH=1 pytest -m gpio -rs        # needs the loopback jumpers in tests/bench.yaml
LSP_GPIOCHIP=4 …                       # force a gpiochip if auto-detection picks the wrong one
```

## Known issues

These are stale or broken in this release. Avoid them.

| Item | Problem | Use instead |
|---|---|---|
| `bin/start_lightshow_server` | Points at an old API path and port, and plays only one song. | `bin/start_music_and_lights` plus the systemd API. |
| `bin/start_api.sh` | Runs the API as root from `~/miniconda3`. | The systemd unit (as your user), or `python -m api.main` in the env. |
| `tools/led_test.py` | Needs BiblioPixel. | `tools/led_matrix_check.py`, or `hardware_controller.py --state flash`. |
| `py/light_simulator.py` | Python 2 only. | Terminal mode on a Pi (`[terminal] enabled = True`). |
| `tools/sync_file_generator.py` | Needs `soundfile`, which isn't in the Pi env. | `synchronized_lights.py --file <song> --createcache`. |
| Port expanders (`[hardware] devices`) | Not implemented: the pins are never driven. | A client Pi, or LEDs. |
| Terminal mode on macOS | Needs ALSA. | Run it on a Pi or Linux. |
| `led_config` with spaces after commas | Not accepted on this release. | `a.cfg,b.cfg`. |

## Reporting a bug

Include:

- the commit (`git rev-parse --short HEAD`)
- the Pi model (`cat /proc/device-tree/model`)
- the OS (`cat /etc/os-release | head -2`)
- the relevant part of `overrides.cfg` (remove the secrets)
- the last 50 lines of the show log or `journalctl`
