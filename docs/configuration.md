# Configuration reference

Every setting, what it does, and its default. `config/defaults.cfg` has the long-form comments; this page is the quick reference.

- [How config files layer](#how-config-files-layer)
- [Channel numbering cheat sheet](#channel-numbering-cheat-sheet)
- [hardware](#hardware) · [configs](#configs) · [lightshow](#lightshow) · [ambient](#ambient) · [audio_processing](#audio_processing) · [network](#network) · [terminal](#terminal) · [custom_sequences](#custom_sequences) · [buttons](#buttons) · [api](#api) · [events](#events) · [client](#client) · [devices](#devices) · [output:name](#outputname-legacy)
- [LED config files](#led-config-files) (`[led]`, `[nanoleaf]`)
- [Per-song config](#per-song-config-songext-cfg)
- [Environment variables](#environment-variables)
- [state.cfg](#statecfg-runtime-state)

## How config files layer

| File | Who edits it | What it is |
|------|---|---|
| `config/defaults.cfg` | Nobody (checked in) | Every setting with its default and documentation. Updates overwrite it. |
| `config/overrides.cfg` | You (git-ignored, per Pi) | Only the settings you change. Loaded on top of defaults. |
| `config/<name>.cfg` listed in `[configs] led_config` | You | One file per LED output (sACN strip/matrix, Nanoleaf set). Template: `config/led1.defaults.cfg`. |
| `music/.<song.ext>.cfg` | You or the web UI | Per-song overrides, next to the audio file. |
| `config/state.cfg` | The show and the API | Runtime state. Don't edit while the show runs. |

**Keep `overrides.cfg` small.** Put only the section headers and keys you change in it:

```ini
[hardware]
gpio_pins = 0,1,2,3,4,5,6
pin_modes = onoff

[lightshow]
playlist_path = $SYNCHRONIZED_LIGHTS_HOME/music/.playlist
always_off_channels = 2
```

`--config other.cfg` on `synchronized_lights.py` or `hardware_controller.py` loads a different overrides file. You can also edit the files in the web UI's **Config** page. It validates before saving, shows a diff, and keeps the last 20 backups in `config/backups/`. `defaults.cfg` is read-only there.

**JSON values** (`devices`, `preshow_configuration`) may span several lines, but every continuation line must be indented.

> **Gotcha: the "common" show options belong in `[lightshow]`.** In `defaults.cfg`, `always_on_channels`, `always_off_channels`, `invert_channels`, `decay_factor`, `attenuate_pct`, `SD_low`, `SD_high`, `light_delay`, `light_delay_legacy_math` and `log_level` appear *after* the `[ambient]` header, but the show reads them from **`[lightshow]`**. In `overrides.cfg`, always put them under `[lightshow]`. (Their built-in fallbacks equal the documented defaults, so nothing breaks if you leave them alone.)

## Channel numbering cheat sheet

Different settings count channels differently. Channel "1" in a 1-based list is channel "0" in a 0-based list.

| Setting | Base |
|---|---|
| `[hardware] gpio_pins` | WiringPi pin numbers, not channels (see [hardware](hardware.md#gpio-pin-numbering-read-this)) |
| `[buttons]` pins | BCM GPIO numbers |
| `always_on_channels`, `always_off_channels`, `invert_channels` (global and per-song) | **1-based** |
| `preshow_configuration` / `postshow_configuration` `channel_control` | **1-based** |
| `custom_channel_mapping` values | **1-based** |
| `[ambient] channels` | **0-based** |
| `[network] channels` | **0-based** |
| `[output:*] channels`, `virtual_channel_source` | **0-based** |
| `hardware_controller.py --light` | **0-based** |
| CSV sequence columns | Column 1 = channel 0, in channel order |

Channel order is: the `gpio_pins` channels, then each EXTEND LED config's channels in `led_config` order, then any `virtual_channels`.

## [hardware]

| Key | Default | Description |
|---|---|---|
| `gpio_pins` | `0,1,2,3,4,5,6,7` | One entry per relay channel, as **WiringPi** numbers. The count sets the number of show channels (`gpio_len`). |
| `pin_modes` | `onoff` | `onoff` (switch at a threshold) or `pwm` (fade). One value for all pins or one per pin. Don't use `pwm` with mechanical relays. |
| `active_low_mode` | `no` | `yes` for active-low relay boards (most mechanical ones). One value or one per pin. |
| `pwm_range` | `100` | Software PWM range. 100 ≈ 100 Hz (DC LEDs), 167 ≈ 60 Hz, 500 ≈ 20 Hz (zero-cross SSRs on AC). |
| `devices` | `{}` | JSON for port expanders (`mcp23017`, `mcp23008`, `mcp23016`, `mcp23s17`, `mcp23s08`, `pcf8574`, `sr595`). **Not functional in Neo**: see [hardware](hardware.md#what-doesnt-work-yet). |
| `piglow` | `False` | Legacy PiGlow support. Untested. |
| `virtual_channels` | `0` | **Legacy.** Extra non-GPIO channels appended to the show, for `[output:*]` sections. Prefer an EXTEND LED config. CSVs must then have `gpio_len + N` columns. |
| `virtual_channel_source` | blank | 0-based base channel each virtual channel copies in FFT mode. Blank = channel `i mod gpio_len`. |

## [configs]

| Key | Default | Description |
|---|---|---|
| `led_config` | blank | Comma-separated LED config files in `config/`, e.g. `led_sacn.cfg,nanoleaf_front.cfg`. **Don't put spaces after the commas** on this release. |
| `led_multiprocess` | `False` | Experimental: run LED outputs in separate processes. |

## [lightshow]

### Mode and playlist

| Key | Default | Description |
|---|---|---|
| `mode` | `playlist` | `playlist`, `ambient` (steady lights, no music), `audio-in` (USB line/mic input), `stream-in` (a command's audio output). `--mode` on the CLI and the web UI override it. |
| `playlist_path` | `$SYNCHRONIZED_LIGHTS_HOME/music/sample/.playlist` | Playlist file. See [Songs and playlists](howto/songs-and-sequences.md). |
| `randomize_playlist` | `no` | Shuffle instead of playing in order. |
| `sequences_dir` | blank (= `music/sequences`) | Folder of per-song CSV variants: `<dir>/<song stem>/<variant>.csv`. |
| `allow_sequence_audition` | `True` | Allow the web UI's "Play now with <variant>" one-time audition. |
| `songname_command` | blank | Command run with the song name as its first argument at each song start (e.g. an LCD or RDS updater). |

### Audio devices and input modes

| Key | Default | Description |
|---|---|---|
| `audio_out_card` | `default` | ALSA output device, e.g. `sysdefault:CARD=Device` for a USB card. List with `aplay -L \| grep sysdefault`. |
| `audio_in_card` | `default` | ALSA input for `audio-in`. List with `python tools/audio_in_cards.py`. |
| `input_channels` | `1` | `audio-in`/`stream-in`: 1 = mono/mic, 2 = stereo/stream. |
| `input_sample_rate` | `48000` | `audio-in`/`stream-in` rate: 48000 for a mic, 44100 for most streams. |
| `stream_command_string` | `sudo mpg123 --stdout http://…` | `stream-in`: command whose stdout is raw audio, e.g. `shairport-sync -v -o stdout` (AirPlay). Drop the `sudo` from the default: the show runs as your user. Set `input_channels = 2`, `input_sample_rate = 44100`. |
| `use_fifo` | `False` | `stream-in`: read through a FIFO (needs the ALSA plugin in `config/contrib/asound.conf`). |
| `stream_song_delim` | `ICY-META: StreamTitle=` | `stream-in`: text in the stream's output that marks a new song. |
| `stream_song_exit_count` | `0` | `stream-in`: exit after this many songs. 0 = never. |

### Pre-show and post-show

| Key | Default | Description |
|---|---|---|
| `preshow_configuration` | on 10 s, off 1 s | JSON run before each song. See below. |
| `preshow_script` | blank | Script to run instead of `preshow_configuration`. |
| `postshow_configuration` | blank | Same format, run after each song. |
| `postshow_script` | blank | Script to run instead of `postshow_configuration`. |
| `prepostshow_leds` | `mirror` | What LED/Nanoleaf lights do during the pre/postshow: `mirror` (follow the pre/postshow's channels, drawn with each LED config's pattern), `restore` (Nanoleaf returns to its own scene until the next song; sACN LEDs go dark; pair it with `[nanoleaf] restore = True`) or `off` (only all-on/all-off transitions, the old behaviour). |

```ini
[lightshow]
preshow_configuration =
	{
		"transitions": [
			{"type": "on",  "duration": 30, "channel_control": {"off": [3]}},
			{"type": "off", "duration": 5,  "channel_control": {"on": [1, 3]}}
		],
		"audio_file": null
	}
```

- `type` is `on` or `off` for all channels.
- `channel_control` overrides it for the listed **1-based** channels, and beats `always_on`/`always_off`.
- `audio_file` plays a clip (path or `null`).
- To disable the preshow, set both `preshow_configuration =` and `preshow_script =` to blank.

### Light behaviour (read from `[lightshow]`)

| Key | Default | Description |
|---|---|---|
| `always_on_channels` | `-1` (off) | 1-based channels held on during songs. |
| `always_off_channels` | `-1` | 1-based channels held off. |
| `invert_channels` | `-1` | 1-based channels that are on when the music is quiet and off when it's loud. |
| `decay_factor` | `0` | FFT mode: fade after a peak instead of snapping off. 0.05–0.20 is typical; smaller = longer glow. |
| `attenuate_pct` | `0` | FFT mode: lower all responses by this percent (20–50 typical). Higher = more dark time in `onoff` mode. |
| `SD_low` | `0.5` | FFT mode: level below `mean − SD_low·σ` is off. |
| `SD_high` | `0.75` | FFT mode: level above `mean + SD_high·σ` is full brightness. Lower both to make the show busier. |
| `light_delay` | `0.0` | Seconds to delay the lights behind the audio (e.g. Bluetooth/FM latency). |
| `light_delay_legacy_math` | `True` | `True` keeps the original maths, which makes the real delay 4× `light_delay` for stereo files and 2× for mono. Set `False` and re-tune for true seconds. No effect at 0. |
| `log_level` | `INFO` | Show log level: `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL`. `--log` overrides it. |

## [ambient]

Used when `mode = ambient`: lights held steady, no music.

| Key | Default | Description |
|---|---|---|
| `channels` | blank (= all) | **0-based** channels to light, e.g. `0,1,3,4,5,6`. With an EXTEND LED config or virtual channels, a list must include those too. |
| `brightness` | `1.0` | 0.0–1.0 (needs `pwm` pins for anything between off and on). |

## [audio_processing]

Changing these invalidates the `.sync` caches; songs re-analyse on the next play automatically.

| Key | Default | Description |
|---|---|---|
| `chunk_size` | `4096` | FFT window (power of 2, 1024–8192). Smaller = faster light response and more CPU. Also sets the LED/sACN frame rate (≈10.8 fps at 4096, ≈21.5 at 2048 for 44.1 kHz). |
| `min_frequency` | `20` | Lowest frequency (Hz) mapped to a channel. |
| `max_frequency` | `15000` | Highest frequency mapped to a channel. The range is split evenly in log steps across the channels. |
| `custom_channel_mapping` | blank | 1-based list, one per channel, choosing which frequency band each channel follows. `1,2,3,4,4,3,2,1` mirrors; `1,2,1,4,…` gives channel 3 the lowest band. |
| `custom_channel_frequencies` | blank | Explicit band edges (Hz), `channels + 1` values (or max mapping + 1). Overrides min/max. |
| `use_gpu` | `False` | Removed; always CPU numpy. Ignored. |

## [network]

Multi-Pi shows. See [Multi-Pi shows](howto/multi-pi.md).

| Key | Default | Description |
|---|---|---|
| `networking` | `off` | `off`, `sacn_server` / `sacn_client` (recommended), or legacy `server` / `client` (pickle over UDP) and `serverjson`. Server and clients must use the same family. |
| `channels` | blank (= mirror) | **Clients:** 0-based server channels each local channel plays, e.g. `0,1,2,3,0,1,2,3`. A negative number leaves that local channel unused. |
| `get_overrides` | `False` | Clients: also apply the server's per-song always-on/off/invert overrides. |
| `ip_clients` | blank (= broadcast) | Legacy server: comma-separated client IPs. |
| `port` | `8888` | Legacy server/client UDP port. |
| `buffer` | `1024` | Legacy receive buffer (enough for 16 channels; raise in multiples of 8 for more). |
| `sacn_address` | blank (= broadcast) | sACN server: client IPs, comma-separated. **Use unicast on Wi-Fi.** |
| `sacn_port` | `5568` | E1.31 data port. |
| `sacn_control_port` | `8889` | Port for per-song override messages. Must differ from `sacn_port`. |
| `universe_start` | `100` | First universe for show channels. Keep it away from your pixel controllers' universes (usually 1+). |
| `universe_boundary` | `512` | Channels per universe. |
| `enable_multicast` | `False` | Send to multicast `239.255.x.y` instead of unicast/broadcast. |
| `sacn_priority` | `100` | E1.31 priority (0–200), for networks with several sources. |

## [terminal]

| Key | Default | Description |
|---|---|---|
| `enabled` | `False` | Draw channel levels as bars in the terminal instead of driving hardware. Runs on a Pi or Linux (not macOS, which has no ALSA). |

## [custom_sequences]

For CSV sequences (Vixen/xLights exports, or pattern lab variants).

| Key | Default | Description |
|---|---|---|
| `timing` | `25` | Milliseconds per CSV row. |
| `brightness_range` | `255` | Value that means full on in the CSV. |

## [buttons]

See [Add buttons](howto/buttons.md). Pins are **BCM**.

| Key | Default | Description |
|---|---|---|
| `enabled` | `False` | Enable the button manager and the web UI's virtual buttons. |
| `repeat_pin` | `20` | Hold for `repeat_hold_time` s to toggle repeat (continuous play). |
| `skip_pin` | `21` | Skip to the next song (or start the show). |
| `audio_toggle_pin` | `26` | Toggle the outlet relay (speakers). |
| `outlet_relay_pin` | `8` | Output pin driving the speaker/amp relay. |
| `button_cooldown` | `5` | Seconds between accepted presses. |
| `audio_auto_shutoff` | `300` | Seconds after which the audio relay switches off again. |
| `repeat_max_iterations` | `10` | Max songs in repeat mode. |
| `repeat_hold_time` | `5` | Seconds to hold the repeat button. |
| `log_button_presses` | `True` | Record presses in the event log. |
| `api_url` | blank | API base incl. `/api`. Blank = `http://localhost:<[api] port>/api`. Env `LIGHTSHOWPI_API_URL` wins. |
| `api_username` | `admin` | Env `LIGHTSHOWPI_API_USERNAME` wins. |
| `api_password` | blank | Prefer `LIGHTSHOWPI_API_PASSWORD` in `/etc/lightshowpi/buttons.env`. Without one, `--mode auto` falls back to direct (state-file) mode. |

## [api]

| Key | Default | Description |
|---|---|---|
| `enabled` | `False` | `python -m api.main` refuses to start unless `true`. |
| `host` | `0.0.0.0` | Listen address (`127.0.0.1` = this Pi only). |
| `port` | `8000` | API and web UI port. |
| `db_path` | blank (= `data/lightshowpi.db`) | Users and schedules database. |
| `cors_origins` | blank | Extra browser origins allowed to call the API. Not needed when the UI is served by the API. |
| `web_dist` | blank (= `web/dist`) | Built web UI to serve. No `index.html` → API only. |
| `test_mode_timeout_minutes` | `10` | Web test mode exits (lights off) after this long idle. |
| `turnstile_site_key`, `turnstile_secret_key` | blank | Cloudflare Turnstile CAPTCHA on logins that come through the tunnel. Both or neither. |
| `public_schedule` | blank | Free-text show times on the public page, e.g. `Nightly 5:30-10:30 PM`. |
| `public_show_start`, `public_show_stop` | blank | `HH:MM` window for "next show at…" when the show runs from cron. Used only if no web UI schedule is enabled. |
| `public_show_days` | blank (= every day) | e.g. `Fri,Sat,Sun`. |
| `public_song_stats` | `true` | Show play/finish/skip counts for the current song on the public page. |
| `cloud_url`, `cloud_key` | blank | Push public data to the optional Cloudflare Worker. See [deploy/README.md](../deploy/README.md#cloud-public-page-optional). |

The secrets `JWT_SECRET_KEY` and `ADMIN_PASSWORD` are environment variables, not config keys (see [Environment variables](#environment-variables)).

## [events]

| Key | Default | Description |
|---|---|---|
| `enabled` | `true` | Record show starts/stops, songs (completed/skipped/stopped), button presses, admin actions and errors for the Activity and Insights pages. Works without the API. |
| `db_path` | blank (= `data/events.db`) | Event database (SQLite). |

## [client]

| Key | Default | Description |
|---|---|---|
| `client_id`, `client_key` | blank | Reserved for API-based client registration. Not used by the sACN/legacy networking. |

## [devices]

The web UI's Devices page (API only; restart the API after changes).

| Key | Default | Description |
|---|---|---|
| `enabled` | `True` | Background reachability checks (Pis: TCP 22, Nanoleaf: 16021, sACN controllers: HTTP). |
| `probe_interval` | `60` | Seconds between checks (min 10). |
| `probe_timeout` | `2` | Seconds per device (max 2). |
| `sync_on_start` | `True` | Add devices found in the config when the API starts. |

## [output:name] (legacy)

The original way to drive Nanoleaf. **Prefer an LED config with `led_connection = NANOLEAF`** ([guide](howto/nanoleaf.md)). If both name the same host, the `[output:*]` one is skipped.

```ini
[output:nanoleaf]
type = nanoleaf
enabled = true
host = 192.168.1.50
token = <from pairing>
channels = 0,1,2,3,4,5,6        # 0-based show channels, one segment each (default: all)
colors = #ff0000;#ff8000;#ffff00 # one per segment, ';' separated (default: rainbow)
leds =                           # LED count (default: ask the device)
brightness =                     # 1-100 at start (default: unchanged)
reverse = false
color_order = rgb
max_fps = 10
transition = 0                   # fade, 100 ms units
restore = false                  # restore the previous scene on exit
```

## LED config files

One file per LED output, listed in `[configs] led_config`. Copy `config/led1.defaults.cfg` (sACN strip), `config/contrib/matrix.led.cfg` (sACN grid) or `config/contrib/nanoleaf.led.cfg` (Nanoleaf) to `config/<name>.cfg`.

### [led]

| Key | Default (led1) | Description |
|---|---|---|
| `led_connection` | `SACN` | `SACN` (network pixel controller) or `NANOLEAF`. `SPI` and `SERIAL` need BiblioPixel and don't work in Neo. |
| `led_configuration` | `STRIP` | `STRIP` or `MATRIX` (zig-zag folded strip). |
| `led_channel_configuration` | `MIRROR` | `MIRROR`: the LEDs show the same channels as the relays. `EXTEND`: the LEDs get `led_channel_count` *new* channels after the relays (own FFT bands, own CSV columns). `LEDONLY`: LEDs only. |
| `led_channel_count` | `8` | Channels on the LEDs (for EXTEND/LEDONLY). |
| `per_channel` | `1` | Pixels per channel. `led_channel_count × per_channel ≤` pixel count. |
| `custom_per_channel` | blank | Pixels per channel, one value each, e.g. `2,4,2,8`. Overrides the two above. |
| `max_brightness` | `50` | Global cap, 1–100. Lowers power draw. |
| `pattern_color_map` | `FREQ1` | `MONO` (one colour), `FREQ1`/`FREQ1A` (colour by frequency: rainbow), `MAP1`/`MAP1A`/`MAP2`/`MAP2A` (colour by intensity). `…A` maps end at `pattern_color`. More in `py/led_color_maps.py`. |
| `pattern_color` | `255,255,255` | RGB for `MONO` and the `A` maps. |
| `pattern_type` | `CBARS` | STRIP: `CBARS` (bars grow from each segment's centre), `FULL` (whole segment lights) or `GROUP` (a group of coloured lights repeated along the whole strip; keys below). |
| `group_size` | `3` | GROUP: members in each group. Need not match the channel count. |
| `group_pixels` | `1` | GROUP: LEDs per member. |
| `group_mode` | `FREQ` | GROUP: `FREQ` (channels shared out over the members, each follows its share) or `CHASE` (one member lit, moves one place per beat, bouncing back and forth). |
| `group_colors` | `red / white / green` | GROUP: member colours, `/`-separated, each `r,g,b` or a name (`red`, `white`, `green`, `gold`, …). Fewer colours than members repeat. |
| `group_min_step` | `0.25` | GROUP CHASE: shortest time between steps, in seconds. |
| `strip_pixels` | blank | GROUP over sACN: pixels on the whole strip (blank = `led_channel_count × per_channel`). Nanoleaf always fills the device. |
| `channel_order` | `rgb` | Colour order for NANOLEAF (and SPI/SERIAL). sACN always sends RGB; set the order on the controller. |
| `strip_type` | blank | SPI/SERIAL only. Ignored for sACN (the controller sets the pixel type). |
| `threaded` | `True` | Draw and send frames on a background thread, so a slow or offline controller never stalls the music. |
| `max_fps` | `30` | Frame-rate cap when threaded. 0 = none. 10 for Nanoleaf. |
| `update_throttle` | `1` | Skip this many updates between sends (SERIAL relief). |
| **sACN** | | |
| `sacn_address` | blank | Controller IP (unicast). Blank needs `enable_multicast = True`. |
| `enable_multicast` | `False` | Multicast to the universe's group address instead. |
| `sacn_port` | `5568` | |
| `universe_start` | `1` | Controller's first universe. More universes follow automatically. |
| `universe_boundary` | `512` | Channels per universe. Use 510 so no RGB pixel straddles two universes, and set the controller to match. |
| **MATRIX** | | |
| `matrix_width`, `matrix_height` | `16`, `16` | Grid size. |
| `matrix_start` | `top_left` | Corner of the first pixel, seen from the front: `top_left`, `top_right`, `bottom_left`, `bottom_right`. |
| `matrix_direction` | `rows` | The string runs along `rows` or `columns`. |
| `matrix_zigzag` | `True` | Every second line runs back the other way (row 1 left→right, row 2 right→left, …). |
| `matrix_skip_pixels` | `0` | Unused pixels on the string before the grid. |
| `matrix_total_pixels` | blank | Pixels on the whole string; those outside the grid are kept dark. Blank = the string ends with the grid. |
| `matrix_show` | `False` | Play the song's matrix show (`<sequences_dir>/<song>/matrix.json`, made in the pattern lab) where it has one; the patterns play elsewhere. See [Animations per section](howto/led-lights.md#animations-per-section-matrix-shows). |
| `matrix_pattern_type` | `IMAGE` | One or more of `SBARS`, `MBARS`, `PINWHEEL`, `CBARS`, `CIRCLES`, `IMAGE`, `BANNER` (comma-separated rotates). |
| `beats` | `10` | Switch to the next matrix pattern after this many bass hits. |
| `image_path` | `config/resources/16x16star8chan.gif` | GIF for `IMAGE`, one frame per channel (needs Pillow). |
| `banner_text` | `"    Hello World !"` | Text for `BANNER`. |
| **SERIAL** (not functional) | | `device_id`, `device_address`, `hardware_id`, `baud_rate`. |

### [nanoleaf]

Used only with `led_connection = NANOLEAF`.

| Key | Default | Description |
|---|---|---|
| `host` | blank | IP or hostname of the Nanoleaf device. |
| `token` | blank | API token from pairing. Blank = the token `nanoleaf_probe.py --pair` saved for the user running the show. Put it here if a different user runs the show. |
| `token_file` | blank | Alternative token location. Blank = `~/.config/lightshowpi/nanoleaf.json` of the user running the show. |
| `port` | blank (= 16021) | Nanoleaf API port. |
| `brightness` | blank | Device brightness 0–100 at show start. Blank = unchanged. |
| `reverse` | `False` | Run the pattern from the other end. |
| `transition` | `0` | Fade between frames, 100 ms units. |
| `restore` | `False` | Put back the previous scene when the show process exits. Each song is its own process, so this flashes the old scene between songs. |
| `leds` | blank | LED count. Blank = ask the device. |

## Per-song config (`.<song.ext>.cfg`)

A file named `.` + the **full audio file name** + `.cfg`, next to the song: `music/carol.mp3` → `music/.carol.mp3.cfg`. The Songs page in the web UI edits it for you.

```ini
[custom_lightshow]
sequence = rotate:onset_bands,stems,fft
always_off_channels = 2
attenuate_pct = 20

[custom_audio_processing]
min_frequency = 40
max_frequency = 12000
```

| Section | Keys |
|---|---|
| `[custom_lightshow]` | `sequence`; `always_on_channels`, `always_off_channels`, `invert_channels` (1-based); `network_always_on`, `network_always_off`, `network_invert` (sent to clients with `get_overrides`); `attenuate_pct`; `preshow_configuration`/`preshow_script`; `postshow_configuration`/`postshow_script` |
| `[custom_audio_processing]` | `min_frequency`, `max_frequency`, `custom_channel_mapping`, `custom_channel_frequencies` (changing these re-analyses the song) |
| `[fft]` | Written by the show to validate the `.sync` cache. **Don't edit.** |

`sequence` values:

| Value | Plays |
|---|---|
| (no key) | `<song>.csv` next to the audio if present, else FFT (the original behaviour). |
| `fft` | Live FFT, ignoring any CSV. |
| `csv` | The legacy `<song stem>.csv` next to the audio. |
| `<variant>` | `music/sequences/<song stem>/<variant>.csv`. |
| `rotate:a,b,fft` | The next one in the list each play (position kept in `state.cfg`). |
| `random:a,b` | A random one each play. |

A missing or wrong-width variant falls back (legacy CSV, then FFT) with a warning; it never stops the show.

**Don't leave keys with empty values** in a per-song file (`always_on_channels =`): they can crash the song. Delete the line instead. The web UI removes keys you clear.

## Environment variables

| Variable | Used by | Meaning |
|---|---|---|
| `SYNCHRONIZED_LIGHTS_HOME` | Everything | Repo root. Required. |
| `JWT_SECRET_KEY` | API | 32+ chars. Required unless `LSP_DEV=1`. Keep it in `/etc/lightshowpi/api.env`. |
| `ADMIN_PASSWORD` | API | Creates the `admin` user on an empty database only. 8+ chars, not `admin123`. |
| `LSP_DEV` | API | `1` = dev mode: throwaway JWT key, auto-reload, CORS for `localhost:3000`. Never on a show Pi. |
| `LIGHTSHOWPI_API_URL`, `_USERNAME`, `_PASSWORD` | Button manager | API login (beat `[buttons] api_*`). |
| `LSP_GPIOCHIP` | GPIO | Force `/dev/gpiochipN`. |
| `LSP_BENCH` | Tests | `1` runs real-hardware tests (`gpio`, `audio`, `platform`). |
| `LSP_EVENT_SOURCE` | `bin/start_music_and_lights` | Source label on `show_start` events (default `cron`). |
| `LSP_MIN_RUN_SECONDS` | `bin/start_music_and_lights` | A show run shorter than this (default 5 s) waits 5 s before retrying, so a broken config can't spin. |
| `LSP_RELAYS`, `LSP_PI`, `LSP_PI_PASSWORD`, `LSP_MUSIC_DIR` | Pattern lab | See [the lab guide](howto/pattern-lab.md). |

## state.cfg (runtime state)

Written by the show, the API and the button manager under a lock. Useful for debugging; don't hand-edit while the show runs.

| Key | Meaning |
|---|---|
| `song_to_play` | Next playlist index. Set it to `0` to restart the playlist. |
| `current_song` | Index of the song playing. |
| `play_now` | Request from buttons/API: `-1` skip, `N+1` play song N, `0` none. |
| `now_playing`, `song_title`, `song_path`, `song_duration`, `song_started_at`, `song_sequence` | What's on now (feeds the web UI and public page). |
| `sequence_once` | `<song>|<variant>` one-time audition. |
| `seq_rot_<song>` | Rotation position for `rotate:` sequences. |
