# Changelog

All notable changes to LightShowPi Neo will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Deprecated
- `[output:<name>] type = nanoleaf` and `[hardware] virtual_channels`: use an
  LED config with `led_connection = NANOLEAF` instead (EXTEND gives it its own
  channels). Both still work, log a warning at startup and are flagged by the
  web config editor; removal is planned after the 2026 season. Migration
  steps: `docs/nanoleaf.md`.

### Added
- **New Year's show.** `bin/start_new_year_show` stops the running show and plays a wall-clock
  countdown on every light: minutes and seconds, a ball drop and big digits on LED grids, a
  filling gold bar on strips and Nanoleaf, then fireworks shared by the grid, strips and relays.
  `--audio` starts a song at midnight (or `--audio-lead` seconds before), `--playlist` is what the buttons play during the show
  (skip changes the song, never ends the show), `--rehearse 75` tries it out. See
  `docs/howto/new-year-show.md`.
- **New Year countdown between songs.** `idle_countdown_date = 01-01` now counts down to the
  coming January 1 ("2027 / IN", "5H / 30M"), then says HAPPY 2027. It used this year's
  January 1 before, so it never showed.
- **Pattern lab: your FFT settings, overrides and light names (research).** `/api/layout`
  now reports the show's FFT settings (`fft`: `custom_channel_mapping`, min/max frequency,
  `custom_channel_frequencies`, chunk size, `SD_low`/`SD_high`) and `always_on` channels.
  The lab takes them from the saved layout instead of assuming `1,2,2,3,4,5,4` and chunk
  2048; `--fft-mapping`/`--fft-chunk` still override them, and a layout from an older Pi
  falls back with a warning. The Pi tab's new Lights panel lists each channel's band and relay
  override and names the relays on the Pi; the preview and the Edit tab show the names and bands.
- **Pattern lab: FFT benchmark (research).** `research/fft_bench.py` recomputes a song's FFT
  cache in the lab and compares it with the `.sync` the Pi wrote (levels, mean, std,
  brightness, relays on/off). A test builds the reference with the show's own decoder,
  `fft.py`, `save_cache` and `update_lights`, and the lab must match it exactly.
- **Pattern lab: matrix show storyboards (research).** `python -m lspcompose.storyboard build
  <storyboard>` turns a TOML storyboard (scenes cued at beat numbers, with repeatable blocks
  for choruses and verses) into drawn GIFs and the Matrix tab's show file, ready to preview and
  send to the Pi. `timing <song>` lists the beats, sections and sung phrases (from the Demucs
  vocals) to write one against. Night and day looks (`style`). A worked example is in
  `research/storyboards/example.toml`; your own storyboards there are gitignored.
  More drawings: a green grump's face in poses (with or without a Santa hat, an alarm border),
  his eyes alone, a dog with one antler, a sled with a sack (looping or crossing once), a
  steaming mug, a beating or breaking heart, a tree whose lights twinkle or go out, a snowy
  street (optionally under a "no" sign), a present under a "no" sign, a door being padlocked,
  a calendar page with a big number, ice glints round a word, a hazard sign and a turning
  police light. Reindeer (`reindeer` module): one standing in the snow that nods or hangs its
  head, its face close up, a row of heads that bob, laugh or sit under a "no" sign, a glowing
  nose (or a small light blinking in the dark), Santa's sleigh and team flying in place or
  across the stars, and fog drifting past a light. Each takes a `nose` colour, and `glow`
  lights a halo. For soul and disco songs (`groove`): a turning mirror ball, a stage of
  microphones under chasing spotlights, a face that smiles, cries or pouts (optionally under
  a "no" sign), a singer with an afro and a mic who points, spins and kicks while sliding across
  the stage, a bass player seen from the waist up, and big eyes glancing
  around. Toys (`toys`): a tin horn blowing notes, a toy drum, a curly-haired doll and a
  parade of an elephant, a sailboat and a kiddie car. Also Santa's list being ticked and checked
  again, night (a moon with Z's) or day (a sun), and `flip_words` (words taking turns, one a
  frame). `text` takes `scale = 2` for big numbers (normal size if the doubled word won't fit).
  For loud, dynamic instrumentals, a bullet train in a blizzard (`train`: from the side, head-on,
  its windows whipping past, braking in a shower of sparks, and crossing a viaduct under the
  northern lights) and winter magic (`winter`: ice
  crystals climbing a scale run, lightning, snowflake or shock-wave hits that cut to black, an
  avalanche, falling icicles, flakes landing one a note, a huge turning snowflake, a whirlwind,
  a snow globe with a skater, a wizard casting, and a light that swells under a held note).
  Pictures held or blacked out for several frames now keep their length: the GIFs used to fold
  repeated frames into one, which ran the rest of the scene ahead of the music.
  The drawings are now a package, `lspcompose/scenes/` (core, words, effects, holiday, donkey,
  grump, reindeer, groove, toys, train, winter), each registering its scenes with `@scene(...)`; your
  own drawings in the gitignored `lspcompose/scenes/local/` load automatically, for characters
  and one-offs that can't be published.
- **Pattern lab: drive the real LED grid (research).** A Real grid panel on the Compare and
  Matrix tabs sends to the sACN grid from the Mac. It can mirror the LED preview as it plays
  (pause and scrub included, with the tried brightness and wiring), run the wiring check, or
  show the idle screens. Only one sender should drive the grid: stop the Pi's show first if it
  does too.
- **`tools/led_matrix_check.py idle`** draws the idle screens (clock, countdown) on the real
  grid without a show. The check's test pictures moved to `py/matrix_check.py`, shared with the lab.
- **"Up next" idle screen.** `next` in `idle_screens` shows UP NEXT and the next song's playlist
  name, sliding when it is long. Left out when the next song isn't known (`randomize_playlist`,
  `--file`).
- **The idle countdown shows days, hours and minutes** ("XMAS / IN", "1D / 14H", "AND / 30M").
  It showed whole days only, so it read "1 DAY" all through December 23.
- **Idle screens on an LED grid between songs.** While a preshow or postshow runs, a grid with
  `idle_screens = clock,countdown` in its LED config rotates through a clock (time, AM/PM, date)
  in a bold 7-row font (2-pixel strokes) and a countdown to `idle_countdown_date` (default Christmas, `12-25`),
  `idle_dwell` seconds each (default 10), instead of following the relays. `idle_brightness`
  lets the text run brighter than `max_brightness`. Other LED/Nanoleaf outputs keep their
  `prepostshow_leds` behaviour, and the grid goes dark when the pre/postshow ends. Off by
  default (blank `idle_screens`).
- **Pattern lab: edit a sequence by hand (research).** The new Edit tab shows a song's sequence
  as a timeline (time across, channels down, with sections, beats and loudness) to paint, erase,
  select, copy, paste and move, with undo, beat snapping, zoom, playback and looping. Dimmable
  channels take a level. Relay-limit problems are marked as you go, and a Fix button repairs them
  on request. Edits are saved as new variants in `research/edits/` and added to the song's bundle,
  so Compare, ratings and push see them; rebuilds add them back.
- **Matrix shows: your own animations on an LED grid, per song section.** A song can have
  `<sequences_dir>/<song>/matrix.json` (made in the pattern lab) with animations cued to its
  sections, stepping on the beat with an optional beat accent. Turn it on with
  `matrix_show = True` in the grid's LED config; elsewhere the matrix patterns play as before.
  The picture follows song time, so throttled or dropped frames can't make it drift.
  - Admin API: `GET`, `PUT` and `DELETE /api/songs/{index}/matrix-show`.
  - **Pattern lab Matrix tab (research):** names the song's sections (repeats grouped), lets you
    move, split and merge them, assigns GIF or PNG animations by section name, previews the grid
    with the show's own LED code and sends the show to the Pi. Starter animations included.
- **Pattern lab: LED simulator (research).** The Compare tab draws what the show's LED
  configs (STRIP, MATRIX, GROUP, Nanoleaf) do with the selected variant, in time with the
  preview, using the show's own LED code. It reads `deploy/local/<pi>/config` without changing
  it, lets you try other LED settings next to the show's own, and gives a snippet to copy.
- **Any wiring for LED grids:** `matrix_start`, `matrix_direction`, `matrix_zigzag`,
  `matrix_skip_pixels` and `matrix_total_pixels` describe how the pixel string runs through
  the grid and keep left-over pixels dark. The defaults are the layout used so far.
  - New 27x18 template `config/contrib/matrix.led.cfg`.
  - `tools/led_matrix_check.py` works for any grid size and shows corner colours and an
    upright F to check the wiring.
- **Pattern lab: band patterns and zoom (research).** Four new patterns aim at three
  complaints about the composed looks: they're too blinky, they don't separate frequencies
  as cleanly as the FFT show, and scale sweeps don't show.
  - `bands_calm` is today's FFT look on the Pi's own bands and `custom_channel_mapping`,
    with on/off minimums in beats. On Wizards in Winter each light switches 75 times a
    minute, against the FFT's 191.
  - `bands_zoom` makes runs travel across the display:
    - Steve's zoom: when a passage's notes sit in one or two bands (the 92–97 s piano
      passage in Wizards in Winter), that range is spread over every light and the lights
      follow the loudest note.
    - Run sweeps: each fast scale run the note tracker finds lights one band per note,
      end to end. These cover the short runs between hits.
  - `onset_pi` and `onset_pi_zoom` are the dynamic hit pattern on the FFT's bands instead
    of an even mel split, with short gaps bridged. The zoom and sweeps are exempt from the
    drop cut, which had been erasing `onset_runs`' sweeps. One that starts in a drop stays
    dark for half a beat first (`zoom_dark_beats`), so the drop still reads.
  - Zoom and sweeps give every light that is on in the show its own step (in `--order`,
    else channel order) and skip the Pi's `always_off_channels`.
  - The `onset_runs` pattern now runs on the FFT's bands too, keeping what sets it apart:
    sweeps that fill the display (`sweep_style = "fill"`) and a flash of every light on
    the first hit after a stop (`flash_starts`). The legacy `onset_runs` base keeps its
    sweeps through the drop cut.
  - Other existing patterns render byte-for-byte as before unless the layout has
    `always_off` channels. New options: `bands` (base), `onset_bands` `bands = "pi"`,
    `bridge_beats`, `zoom*`, `follow_*`, `sweep_runs`, `sweep_style`, `flash_starts`,
    `quiet_damp` and `repeats`.
  - Hit patterns can find hits on the whole song (`hits = "song"`): on each, the bands
    carrying at least `hit_share` (0.3) of it fire together, instead of every band blipping
    on its own. `onset_pi`, `onset_pi_zoom` and `onset_runs` use it.
  - Sweeps walk (`sweep_style = "walk"`, the new default): a light up per rising note, down
    per falling one, carrying on from the last run; `"pitch"` keeps the old mapping.
  - Band patterns can light fewer bands in quiet passages (`dynamic`, `quiet_damp`, 0.3);
    `bands_calm` and `bands_zoom` use it.
  - Hit patterns can need bigger hits in quiet passages (`quiet_damp`); `onset_pi`,
    `onset_pi_zoom` and `onset_runs` use 0.5.
  - Steady repetition (a light pulsing every 8th or beat for two bars, like a guitar chug)
    can chase across the pulsing lights or thin out (`repeats = "chase" | "thin"`,
    `repeat_beats`); `bands_calm`, `bands_zoom`, `onset_pi`, `onset_pi_zoom` and `onset_runs`
    chase.
  - Band and hit patterns can use bands over the song's own range (`band_range = "song"`),
    zoom where the bass drops out so the lights follow the voices (`zoom_bassless_db`), and
    hit patterns can ignore silent bands' noise (`flux_floor_db`). New patterns
    `bands_voices` and `onset_pi_voices` use all three, for a cappella songs and quiet solos.
    Voices zoom lights one light at a time, held at least a beat (`voice_hold_beats`), at
    least 4 semitones per light (`voice_semitones`).
  - Run sweeps keep time with the run: they light from the run's first note even after a
    drop (`sweep_dark_beats`, 0), each step lasts its note (not half a beat), long runs are
    paced over the lights left instead of parking on the end light, the last light lets go
    at the next note, and run notes are snapped onto the audio's onsets.
- **`/api/layout` reports `always_off`**: the `[lightshow] always_off_channels` as 0-based
  show channels. The pattern lab keeps them dark in every build (`bundle.py --dead`
  overrides; `--dead none` for none).
- **Button manager as its own service** (`bin/install_buttons_service.sh`).
  The button manager drives the physical buttons and the audio relay, but
  only cron's `bin/start_music_and_lights` started it, and
  `bin/stop_music_and_lights` killed it. A show started from the web UI or
  the schedule ran without it, so the audio button did nothing. The installer
  sets up `lightshowpi-buttons.service` as the show user (not root) with this
  Pi's paths; it starts at boot, restarts after a crash, is no longer stopped
  with the API (`PartOf` removed), and the show stop scripts leave it
  running. The dashboard warns when it isn't running
  (`/api/buttons/status` `daemon_running`).
- **Operators can run the show and every client box from the admin site.**
  An operator account on the server (e.g. a neighbor, behind Cloudflare
  Access) now gets the admin dashboard instead of "This account can only
  manage a client box". It can:
  - start, stop, skip and restart the show, and use the button actions;
  - see the schedule, Activity and Insights;
  - open **Clients** and manage every client box through the proxy.

  Config, devices, schedule and song editing and test mode stay admin-only:
  the dashboard hides them and the API answers 403 (`OPERATOR_ALLOWED` in
  `tests/test_auth_hardening.py`). Setup: add the email to `admin_emails`,
  `make tunnel`, and create the operator on the server. See
  [docs/howto/client-box.md](docs/howto/client-box.md).
- **Server keepalive** (`[network] keepalive_interval`, default 1 s, 0 = off).
  The server sends only when lights change, so during a static stretch (a
  postshow pattern held for minutes) clients heard nothing and couldn't tell
  it from a dead server. It now resends its last frame after that many
  seconds without a send:
  - on the legacy transport (`server`, `serverjson`), byte for byte;
  - on sACN, as a full frame, which also keeps E1.31 receivers that drop a
    silent source after 2.5 s holding.

  The client's packet age now stays low during static patterns. It runs only
  while the show process does: between songs, after a stop and after a
  one-shot `--state` nothing is sent. So `[client] silence_blackout_s` stays
  0 by default; turn it on only above the longest such gap.
- **Client metrics written every 15 s, not every second**: the client's
  `lightshow_client.prom` now rewrites at most every `[client] metrics_interval`
  seconds (default 15, Prometheus's scrape interval). The status JSON in
  `/dev/shm` still updates every `status_interval`. This cuts the textfile
  writes from about 86,000 a day to under 6,000.
- **Client dashboard in the web UI**: on a client Pi (`/api/health` role
  `client`), every page is a phone-friendly dashboard behind login, for
  operator and admin accounts. It shows a green/amber/red banner from the
  lightshow doctor, the checks that need a look (with hints, passing ones
  folded into "N checks OK"), one tile per light with expected on/off and a
  warning when the relay readback disagrees, and the buttons **Restart lights
  program**, **Test the lights** (flash all or one at a time, 10 s) and
  **Restart the box** (with a confirm dialog). It polls every 5 s while the
  tab is visible. Technical details sit in a collapsed "Details for Steve"
  section. On the server, a new **Clients** screen in the admin dashboard
  lists the client Pis and opens the same dashboard through the
  `/api/clients/{id}` proxy. Operator accounts on a server see "This account
  can only manage a client box" instead of the admin dashboard. Devices shows
  "last heard" for client Pis, and Activity labels `client_action` events.
  How-to for the neighbor: [docs/howto/client-box.md](docs/howto/client-box.md).
- **Admin proxy to client Pi APIs** (server/standalone, admin only):
  `GET /api/clients` lists the client Pis from Devices with their last probe
  status and whether a key is set (never the key). A fixed allowlist,
  `/api/clients/{id}/status`, `doctor`, `show/restart|stop|start`, `reboot`
  and `relay-test`, forwards to the client's `/api/client/*` on port 8000 with
  `X-LSP-Client-Key`. The host comes only from Devices. Per-client keys come
  from `LSP_CLIENT_KEYS=name=key,...` in the server's `api.env` (Ansible renders
  it from `vault_lsp_client_keys`), with `LSP_CLIENT_KEY`/`[client] client_key`
  as a shared fallback. A client that doesn't answer in 3 s (35 s for a relay
  test) gives 504; a key the client refuses gives 502. `httpx` is now a runtime
  dependency.
- **Client Pi status file and Prometheus metrics** (off by default): with
  `[client] status_enabled = True`, a network client writes
  `/dev/shm/lightshowpi/client_status.json` once a second (packet counts and
  age, expected on/off per channel, overrides, GPIO readback of the relay
  pins) from its own thread, so it keeps updating when packets stop.
  `metrics_textfile_dir` also writes `lightshow_client.prom` for
  node_exporter's textfile collector. Optional `silence_blackout_s` turns the
  client's channels off after N seconds without frames (0 = off, relays hold
  their last state as before).
- **Monitoring with Prometheus and Grafana** (Ansible, optional; the show
  doesn't depend on it, and `node_exporter_enabled: false` on a host leaves
  that Pi out):
  `make monitoring` installs `prometheus-node-exporter` on every Pi, with the
  `wifi` and `systemd` collectors (`lightshowpi*`, `cloudflared*`, `ssh*`
  units only) and a textfile directory
  (`/run/lightshowpi/node-exporter`, in RAM so metrics never write to the SD
  card, recreated at boot by tmpfiles.d, writable by the show user's group),
  plus an `rpi-throttled` timer that exports the `vcgencmd get_throttled`
  bits every 30 s (`rpi_undervoltage_now` etc.). Hosts in a new `metrics`
  inventory group get Prometheus (30-day retention, targets generated from
  the inventory) and Grafana with a provisioned "LightShowPi fleet" dashboard
  (a row per Pi) and alerts for a Pi down, under-voltage, relay mismatch,
  low disk and a hot CPU, sent to an ntfy topic on your phone. New vault
  keys `vault_grafana_admin_password` and `vault_grafana_ntfy_topic`. See
  `docs/monitoring.md`.
- **Client show under systemd, with a supervisor**: Ansible installs
  `lightshowpi-client.service` on client Pis. It has `Restart=always` and
  cleans up the GPIO before and after. Setting `lsp_client_boot: systemd`
  enables the unit and drops the `@reboot` cron start; the default, `cron`,
  changes nothing. A polkit rule lets the show user restart only that unit and
  reboot the Pi, so the API needs no sudo. Client Pis also get Wi-Fi power save
  off and the hardware watchdog (`RuntimeWatchdogSec=15`). The new
  `api/services/client_supervisor.py` (not wired in yet) tells whether the show
  is managed by the unit, adopted from cron, duplicated or stopped. It restarts
  the show through systemd or the scripts, and its optional watchdog
  (`[client] supervise`) restarts a stopped or hung show, at most 3 times in
  10 minutes. It waits 2 minutes after the API starts before starting a
  stopped show, so the cron `@reboot` start isn't doubled. `LSP_CLIENT_KEY` in `api.env` now takes precedence over
  `[client] client_key`.
- `bin/stop_lightshow_client` now stops `lightshowpi-client.service` before
  killing the show, which systemd would otherwise start again. It also spares
  the API: its `pgrep -f lightshowpi` sweep used to kill the
  `bin/start_api.sh` wrapper, and with it the API.
- **API client mode**: on a client Pi (`[network] networking = client` or
  `sacn_client`) the API no longer starts the scheduler, show manager, button
  service, test mode, device monitor or cloud publisher, and never stops the
  show on shutdown (the client show runs from cron or a systemd unit). It
  mounts only the config, devices and events routers; show control,
  schedules, songs, buttons, test mode, layout and the public page return 404.
  `/api/health` adds `role` (`client`, `server` or `standalone`) and
  `networking`. Server and standalone Pis are unchanged.
- **Lightshow doctor and client control routes** (client Pis only): new
  `/api/client/*` routes for the neighbor's operator account, an admin, or
  the main show Pi with `X-LSP-Client-Key`. `GET status` shows how the show
  runs plus its status file. `GET doctor` runs plain-English checks: the show
  process, a frozen show, signal from the main show (red only while the
  server says it's playing), reaching the server, relays read back vs
  expected, Wi-Fi signal/drops/power save, undervoltage and throttling, CPU
  temperature, disk, clock sync, memory and a recent reboot. The checks read
  node_exporter on localhost:9100 when it runs, else `/proc`, `/sys`,
  `vcgencmd`, `iw` and `timedatectl`. `POST show/restart|stop|start`,
  `POST reboot` (`{"confirm": true}`) and `POST relay-test` (stops the show,
  runs a test pattern for up to 30 s, always starts the show again). The
  client supervisor is now wired in: its watchdog runs when `[client]
  supervise = True`, and every restart, stop, start, reboot and relay test is
  a `client_action` event. New optional `[client] server_host` /
  `server_api_port` tell the doctor where the main show Pi's API is.
- **Repeating group pattern for LED strips and Nanoleaf**: `pattern_type =
  GROUP` (STRIP, SACN or NANOLEAF) draws a group of `group_size` members,
  each `group_pixels` LEDs wide in its own colour (`group_colors`, e.g.
  `red / white / green`; `r,g,b` or colour names), and repeats it along the
  whole strip, cutting the last group short if needed. `group_mode = FREQ`
  shares the channels out over the members (group size need not match the
  channel count); `CHASE` lights one member at a time and steps it on each
  bass beat, bouncing back and forth along the group, detected live (`group_min_step` caps the step rate).
  Brightness follows the music in both. sACN strips set their length with
  `strip_pixels`; Nanoleaf fills every LED on the device (new `tile` fit).
  `--state on` lights every member. LED files without the new keys load
  unchanged.
- **LEDs and Nanoleaf during the pre/postshow**: new `[lightshow]
  prepostshow_leds` (default `mirror`). Pre/postshow scripts and
  `channel_control` only switched channels, so LED and Nanoleaf lights sat
  dark through the postshow. `mirror` sends every channel change to the LED
  outputs, drawn with each LED config's pattern, so a postshow twinkle shows
  on them too (MIRROR and EXTEND). `restore` hands Nanoleaf lights back to
  the scene they had before the show until the next song (sACN LEDs go dark).
  `off` keeps the old behaviour. Nanoleaf now always reads the current scene
  when it starts streaming (best effort unless `restore = True`).
- **Nanoleaf as an LED config**: `led_connection = NANOLEAF` in an LED config
  file, with the device in a new `[nanoleaf]` section (`host`, `token`,
  `token_file`, `port`, `brightness`, `reverse`, `transition`, `restore`,
  `leds`; documented in `led1.defaults.cfg`, example in
  `config/contrib/nanoleaf.led.cfg`). Nanoleaf lights get every LED pattern
  and colour map, STRIP or MATRIX, and MIRROR/EXTEND/LEDONLY like any strip,
  so EXTEND gives them their own CSV columns without virtual channels.
  Several sets are several LED config files. STRIP stretches the pattern
  over the device's LED count; MATRIX maps it 1:1. NANOLEAF configs always
  run on their own thread, reconnect by themselves, and show up in the
  device monitor. An `[output:*]` on the same host is skipped. The
  `[output:nanoleaf]` path is unchanged.
- **Variant CSV upload, delete and audition** on the Songs page (Settings →
  Variants) and in the API: `GET /api/songs/{index}/variants`,
  `PUT /api/songs/{index}/variants/{name}` (multipart `file`, up to 5 MB, every
  row checked against the channel count the show uses; `?replace=true` to
  overwrite) and `DELETE /api/songs/{index}/variants/{name}` (refused while the
  song's `sequence` setting uses it). Uploads and deletes are logged as
  `sequence_upload` / `sequence_delete` events. `POST /api/songs/{index}/play`
  takes an optional `{"variant": "<name>"}` to play the song once with that
  variant without changing its saved setting: the API sets state
  `sequence_once = <song>|<variant>` before `play_now`, and the show uses it for
  that one play and clears it. New `[lightshow] allow_sequence_audition`
  (default `True`); set it to `False` to turn auditions off.
- **Virtual show channels** so outputs like Nanoleaf can run their own
  pattern instead of mirroring the relays: `[hardware] virtual_channels = N`
  appends N non-physical show channels after the GPIO and LED EXTEND
  channels. GPIO and LED strips never see them; `[output:<name>] channels`
  can map to them (e.g. 7 relays, `virtual_channels = 6`,
  `[output:nanoleaf] channels = 7,8,9,10,11,12`). CSV sequences then need
  `gpio_len + N` columns. In FFT mode only the base channels are analysed
  (FFT bins and `.sync` caches are unchanged) and virtual channel i copies
  base channel `virtual_channel_source[i]` (default `i mod base`). Network
  servers send the full frame. Default `0` changes nothing.
- `GET /api/layout` (login required): the show's channel ranges (`physical`,
  `led_extend`, `virtual`), each output's channels, relay names from the
  device registry and config warnings (e.g. an output mapped past the last
  channel). Never returns hosts or tokens.
- **Pattern lab (research)**: `make lab` (`python -m research.lab serve` in the new Mac-only
  `lightshowpi-neo-lab` conda env, `environment-lab.yml`, created by `make lab-env`) runs a local browser GUI on the
  Mac. You build songs with any patterns, compare and rate variants, audition them once on the
  lights, push keepers to the Pi and set the song to rotate through them. The same commands
  exist on the CLI. Patterns are now data: `research/patterns.toml` holds the built-ins and
  `research/patterns.local.toml` your own. Mixes give each light source or channel group its
  own pattern. Bundles record every variant's recipe (manifest v2) and can take the Pi's
  layout (`--layout`).
- **Song details on the public home page**: while a song plays, the status
  card shows its artist, album and year (from the audio file's tags), the light
  pattern in use (`fft` shows as "Live audio-reactive", a variant like
  `onset_bands` as "Onset bands") and, from the event log, how many times it has
  played, been heard to the end and been skipped. The playlist shows each
  song's artist and year. New `[api] public_song_stats` (default `true`) hides
  the counts. `/api/public/now-playing` gains `artist`, `album`, `year`,
  `pattern` and `stats`; `/api/public/playlist` gains `details` (parallel to
  `songs`). The cloud Worker accepts and serves the new fields and still
  accepts payloads from a Pi without them, so deploy the Worker (`make cloud`)
  before the Pi.
- **Per-song sequence variants**: a song's `.<song-file>.cfg` can set
  `[custom_lightshow] sequence = fft | csv | <variant> | rotate:<v1>,<v2>,… |
  random:<v1>,…`. Variant CSVs live in `<sequences_dir>/<song>/<variant>.csv`
  (new `[lightshow] sequences_dir`, default `music/sequences`). `rotate:` plays
  the next one each time the song comes round (position kept in `state.cfg` as
  `seq_rot_<song>`); `fft` and `csv` (the legacy CSV beside the audio) can be
  mixed in. The sequence that played is published as the `song_sequence` state
  key. A missing or mismatched variant falls back to the legacy CSV or FFT with
  a warning instead of stopping the show. Songs without the key behave exactly
  as before.
- **Songs page** in the web UI and `/api/songs` (login required; changes need
  admin): playlist order, rename, disable/enable (disabled songs move to
  `<playlist>.disabled`, which the show never reads), per-song settings
  (sequence, always on/off, inverted and network channels, attenuation,
  pre/postshow) and play now. Settings are validated before they are written,
  since some blank or malformed values crash the show; files are written
  atomically with a `.bak` copy. Pre/postshow scripts set from the web must be
  existing `.py` files inside the LightShowPi folder, because the show runs
  them as root.
- `tools/install_sequences.py` copies research bundle CSVs
  (`research/out/<song>/full/<variant>/full.csv`) into the sequences folder.
- **Config editor in the web UI** (admin, `/api/config/*`): edit
  `overrides.cfg`, the LED configs named in `[configs] led_config` and other
  `config/*.cfg` files (defaults are read-only; `state.cfg` is never shown).
  Saves are parsed the way the show parses them (a file that doesn't parse is
  refused), warn about sections and keys the show doesn't know, show a diff
  first, back up the old file to `config/backups/` (last 20 per file, with
  restore), write atomically, and refuse to overwrite a file someone changed
  since you opened it. An "Effective config" view shows defaults plus
  overrides with secrets masked. Changes apply from the next song; API
  settings need an API restart.
- **Devices page** (admin, `/api/devices/*`): this Pi, network clients, other
  Pis you add, `[output:*]` outputs, LED configs (sACN targets such as an
  ESPixelStick) and one row per relay channel, seeded from the config and
  kept in sync without losing the names and notes you give them (name relays
  "letter", "snowflake"...). A background check (new `[devices]` section)
  shows whether each device answers: TCP for Pis and Nanoleaf, HTTP for sACN
  LED controllers. Relays have On/Off test buttons (test mode); enabling or
  disabling an output writes `enabled =` to `overrides.cfg` through the config
  editor's safe write path. `POST /api/devices/heartbeat` lets a client Pi
  report in.
- **Event log and show analytics**: the show, the button manager, the cron
  scripts and the API record what happened to `data/events.db` (its own SQLite
  file, WAL mode, separate from the API database): show start/stop with who
  started it (cron, API user, schedule, button), every song start and end
  (completed, skipped or stopped, seconds heard, light-sequence variant from
  `song_sequence` in state.cfg), skips, button presses, admin API changes,
  test mode and errors. Logging can't stop the show and adds only a short,
  bounded wait: each SQLite statement waits at most 0.5 s for a lock, the two
  song writes happen outside the audio loop, failures are dropped with a
  once-a-minute warning,
  and `[events] enabled = false` turns every hook off. Physical button presses
  honour the existing `[buttons] log_button_presses` and are counted once (by
  the API when the press went through it). New endpoints (login required):
  `GET /api/events` (paged, filter by type and time) and
  `GET /api/analytics/{songs,hours,summary}` (per-song plays, completion and
  skip rate, average listen %, plays and skips by hour and weekday). Web UI:
  **Activity** (event table with filters) and **Insights** (headline numbers,
  how each song ends, plays by hour and day, song table) from the dashboard.
  CLI: `python py/event_log.py show_start --source cron`.
- **Festive public Home page at `/`**: snowfall, a string-light header (both
  still under `prefers-reduced-motion`), a status card with a live song
  progress bar or the next show time ("Next show tonight at 5:30 PM", "Show's
  over for tonight"), and the playlist with the current song highlighted. A
  gear icon (top right) links to the admin UI, which moved to **`/admin`**.
  Mobile first; polls every 5 s and pauses while the tab is hidden. Build
  settings: `VITE_PUBLIC_API_BASE`, `VITE_ADMIN_URL`, `VITE_SHOW_NAME`.
- `GET /api/public/playlist`: song titles in playlist order (never paths) and
  the index playing now. Same cache and rate limit as the other public routes.
- `[api] public_show_start`, `public_show_stop`, `public_show_days`: the show
  window for the public page when the show runs from cron (the API's own
  schedules are empty then). Blank (the default) keeps the old behaviour.
- **Cloud copy of the public page** (optional): `cloud/worker/` is a
  Cloudflare Worker that serves the Home page and the `/api/public/*` data
  from Workers KV, so visitors never reach the Pi. Setting `[api] cloud_url`
  and `cloud_key` makes the API push the public data on every change plus a
  5-minute heartbeat; the page says "off" 15 minutes after pushes stop.
  Deploy with `make cloud PUBLIC_HOST=... ADMIN_HOST=...` (see
  `deploy/README.md`). Blank `cloud_url` (the default) leaves it off.
- **The API serves the built web UI**: after `npm run build` in `web/`, the
  UI is served from the API's own port (one origin, so no CORS, and one tunnel
  target). Client-side routes such as `/show` fall back to `index.html`;
  unknown `/api/*` paths stay JSON 404s. Override the folder with
  `[api] web_dist`. Without a build, `/` still returns API info.
- **Public read-only API** for the public show page: `GET /api/public/now-playing`
  (on/off, song title, progress) and `GET /api/public/schedule` (tonight's show
  window, enabled schedules, and the free-text `[api] public_schedule` note for
  cron-run shows). No login; no IPs, paths or controls; cached 3 s; 60 requests
  per minute per client IP. Now-playing reads `state.cfg`, so it works for shows
  started by cron, CLI or buttons, and treats state left behind by a crash as off.
- **Nanoleaf output** (`py/outputs/nanoleaf.py`): streams per-LED colour to
  Nanoleaf Essentials (tested: NL73K3 Permanent Outdoor Lights, 60 LEDs) over
  UDP extControl v2. Configure with an `[output:<name>]` section
  (`type = nanoleaf`; see the example at the end of `defaults.cfg`). The strip
  is split into one segment per show channel; runs on its own thread and
  re-enables stream mode every 30 s so it recovers from power or Wi-Fi drops.
- `[output:<name>]` config sections for extra outputs (decision D5).
- **sACN (E1.31) Pi-to-Pi networking works**: `networking = sacn_server` /
  `sacn_client`. The server unicasts to every address in `sacn_address`
  (recommended on Wi-Fi), handles show frames, pre/post-show single-channel
  changes and overrides, and survives a client dropping off the network.
  Clients drop out-of-order packets (E1.31 sequence rules), ignore other
  universes, and assemble multi-universe frames. Default GPIO
  `universe_start` is now 100, clear of LED controllers on universe 1.
- **Hardware test mode**: `/api/test/*` endpoints (enter, exit, status, per-channel
  on/off with brightness, all on/off, test patterns) backed by a long-running
  `hardware_controller.py --serve` process. Test mode and the lightshow are
  exclusive: the show, the start endpoint and scheduled starts are refused while
  test mode is active. It exits automatically after
  `[api] test_mode_timeout_minutes` (default 10) without commands, turning all
  lights off.
- **GPIO chip selection**: `py/gpio_adapter.py` now picks the gpiochip that drives the
  40-pin header instead of always opening `gpiochip0`. Set `LSP_GPIOCHIP` (e.g. `4`,
  `gpiochip4` or `/dev/gpiochip4`) to force one; otherwise it auto-detects by label
  (`pinctrl-rp1` on Pi 5, `pinctrl-bcm2711` on Pi 4, `pinctrl-bcm2835` on Pi 3) and
  falls back to `gpiochip0`. Fixes Pi 5 on older kernels where the header is `gpiochip4`.
- **Hardware test bench**: `tests/test_gpio_hardware.py` is now a pytest suite of GPIO
  loopback tests (digital, `Channel` active_low/inverted, soft-PWM duty) with wiring in
  `tests/bench.yaml`. Tests marked `gpio`, `audio` or `platform` are skipped unless
  `LSP_BENCH=1`, so they can run unattended on a Pi runner (`LSP_BENCH=1 pytest -m gpio`).
- `[lightshow] light_delay_legacy_math` (default `True`). Set it to `False` to
  get `light_delay` in true seconds; see Fixed.
- `py/outputs/`: an `Output` interface (`LedOutput` for LED configs) and
  `ThreadedOutput`, which runs a slow or network output on its own thread
  (newest frame wins, fps cap, retry with back-off). Groundwork for Nanoleaf.
- LED configs take `threaded` (default `True`) and `max_fps` (default 30). LEDs
  are drawn and sent on their own thread, so a slow matrix render or an sACN
  controller dropping off Wi-Fi no longer stalls or crashes the show. Set
  `threaded = False` for the old in-loop behaviour.

- `make media HOST=... SRC=<backup> [OLD_PREFIX=<old install path>]`: copies
  `music/` and per-device configs (`overrides.cfg`, `led*.cfg`) from a local
  backup to a Pi and rewrites old absolute paths. A git-ignored
  `deploy/local/<host>/config/` overlay is applied last.
- Ansible `show_schedule` role: installs the show's cron schedule
  (`show_schedule_entries` in the inventory) in root's crontab on show hosts,
  with the conda env on PATH and output in `logs/cron.log`.
- `py/examples/random_pattern_ci.py`: random twinkle postshow.
- `lsp_enable_api` (Ansible, default true; false for the `client` group): client
  Pis no longer run the API, whose scheduler could start a second show there.
  `show_schedule` also runs on clients and accepts `special_time` (e.g. a
  client that starts at boot).
- `tools/sacn_monitor.py`: watches sACN packets arriving on a Pi (packets/s,
  sequence gaps, sender, levels) with a pass/fail mode, and
  `docs/bench/SACN_BENCH.md`, the Pi-to-Pi sACN bench procedure for the D9 go/no-go.
- **Offline composer (research)**: `research/compose.py` analyses a song on the
  Mac (librosa beat tracking and loudness) and writes the headerless `song.csv`
  the Pi already plays, so it needs no show-code changes. `beat_chase` puts every
  relay edge on a beat with minimum on/off times for mechanical relays, and goes
  dark in quiet passages. Each run also scores today's FFT show on the same song
  and writes an HTML preview (song plus lamps). See `research/README.md`.
- **Show test bed (research)**: `research/bundle.py` builds every show variant
  (today's FFT, relay-safe FFT, beat chase, calm chase, VU meter, A/B, hits per
  band, sections, test pattern) for a song, full length and as a row-aligned
  30 s clip. `research/testbed.py` runs on the show Pi over ssh with a menu
  (play one, all back to back, or loop) and plays each variant through the
  normal show engine with the pre-show and postshow off.
- **Composer: dynamic "hits per band" and instrument-per-light (research)**:
  `onset_dynamic`/`onset_smooth`/`onset_sensitive` scale how many channels fire
  with loudness and cut to dark the instant the music drops (a sustained 10 dB
  or 6 dB fall, located on the loudness cliff); `stems` uses Demucs
  (htdemucs_6s) to give each light one instrument (kick, snare/hats, bass,
  low/high voice, guitar, piano, other). The test-bed menu and preview label
  each light with its instrument. Clips default to the song's biggest drop.
- **Composer: scale sweeps and dramatic starts (research)**: `onset_runs` adds,
  on top of dynamic hits per band, sweeps that light the display end to end
  with fast rising/falling scale runs (pitch from a CQT of the harmonic part;
  each light switches once per run) and a full flash on the first hit after
  every stop. `--order` sets the display's physical end-to-end channel order.
- **Composer: relay presets and syncopation (research)**: `--relays
  mechanical|ssr` (or `LSP_RELAYS`) sets the minimum on/off times (0.20/0.15 s
  or 0.05/0.05 s). A hit scheduler keeps close-together hits by shortening the
  previous pulse, overflowing to a neighbouring band's light, or keeping the
  stronger hit (on the samples with SSRs, the kick light fires 2.3x as often).

### Changed
- **Pattern lab: hit patterns follow the channel mapping (research).** `onset_bands`,
  `onset_dynamic`, `onset_smooth` and `onset_sensitive` now cut the mel spectrogram at the
  Pi's band edges (5 bands on 7 lights in production) instead of one even slice per light
  (still available as `bands = "mel_even"`). All hit patterns, the `bands = "pi"` ones
  included, schedule hits per band and copy them to every light in that band, so lights that
  share a band always fire together.
- **Pattern lab: always off/on and invert are relay overrides, as on the Pi (research).**
  No pattern sees them any more: the lab no longer empties `always_off_channels`, fills
  `always_on_channels` or skips them in chases and sweeps. The Pi applies them to the relays
  after the pattern, at show time, while LEDs and Nanoleafs on those channels follow the data.
  The `fft` variant and every pattern now carry every channel; the preview applies always
  off/on, then invert (now in `/api/layout` as `invert`), to the relay bulbs only. The lab's FFT also now matches the show's
  exactly: 2 input channels as `setup_audio` passes, the show's mean/std for silent channels,
  and `attenuate_pct`/`decay_factor` (now in `/api/layout`). `--dead` only marks channels
  with no light.
- **Dependencies**: the web app moves from `react-router-dom` 6 to `react-router` 7.18.7
  (fixes GHSA-wrjc-x8rr-h8h6 and GHSA-337j-9hxr-rhxg; same routes, no behaviour change).
  The Worker tests move from the deprecated `@cloudflare/vitest-pool-workers` to
  `@cloudflare/vitest-plugin` 1.10, which clears the `undici`, `sharp` and `zod` advisories in
  the test tooling. `npm audit` is clean in both. Nothing here shipped in the deployed Worker.
- **`make cloud` takes the KV namespace id** from `KV_ID=...` or `cloud/worker/.kv-id`
  (gitignored) and deploys from a generated `wrangler.deploy.toml`, so `wrangler.toml` stays a
  template with no per-account id. It also warns when `CLOUDFLARE_API_TOKEN` is set, since
  wrangler then uses that token instead of your login.
- The Terraform provider lock file (`deploy/terraform/cloudflare/.terraform.lock.hcl`) is now
  committed, so every `make tunnel` uses the same Cloudflare provider build.
- Test patterns in `hardware_controller.py` moved into a `Patterns` class so the
  CLI and serve mode share them.
- `py/gpio_adapter.py` no longer fails at import time when `lgpio` is missing; it
  raises a clear `RuntimeError` when GPIO is initialised instead.
- LEDs are driven through `hc.outputs`. Ambient mode, the exit blackout and
  scripts that call `hc.set_array` now light the LEDs too (they only moved GPIO
  before). With several LED configs, each one uses its own
  `led_channel_configuration`.
- The show loop re-reads `config/state.cfg` only when it changes (or once a
  second) instead of on every audio chunk.

### Security
- **Operator role, default-deny**: users now have a role, `admin` or
  `operator` (new `users.role` column, added on startup; existing users,
  including the button manager's `admin`, stay admins). The role is read from
  the database on every request, so `set-role` and deleting a user take
  effect on the next request (deleted users get 401). Every existing route is
  admin-only: operators get 403 everywhere except `GET /api/auth/me` (new:
  `{username, role}`) and `POST /api/auth/password`. Login responses and
  tokens include the role. New CLI commands: `python -m api.manage
  create-user <name> --role operator` (prompts, or `--password-stdin`),
  `set-role <name> admin|operator` and `list-users`. Routes for operators
  will use the new `require_operator` dependency.
- **Cloudflare Turnstile on the admin login** (optional, off by default). With
  `[api] turnstile_site_key` and `turnstile_secret_key` set, logins that come
  through the Cloudflare tunnel (any request carrying Cloudflare's `CF-Connecting-IP` header) must pass
  a Turnstile check, verified with Cloudflare before the password is tried. It
  fails closed (400 "Complete the CAPTCHA") and failures count toward the
  per-IP failed-login limit. LAN logins and the button manager are unchanged.
  New unauthenticated `GET /api/auth/config` tells the login page whether to
  show the widget; `POST /api/auth/login` accepts an optional `turnstile_token`.
  See "Turnstile on the admin login" in `deploy/README.md`.
- The web config editor refuses to add, change or remove `songname_command`,
  `stream_command_string`, `preshow_script` and `postshow_script` (any section),
  because the show runs them as root. Edit those over SSH; a file that already has
  them still saves as long as they are unchanged (403 otherwise, and Check shows why).
- **API auth hardening.** The API refuses to start without `JWT_SECRET_KEY`
  (32+ characters; Ansible writes it to `/etc/lightshowpi/api.env`), so tokens
  survive restarts and can't be forged. `LSP_DEV=1` allows a throwaway key for
  development and is now the only way to get uvicorn auto-reload.
- No default password: the `admin123` fallback and the log line that printed the
  first password are gone. The first `admin` comes from `ADMIN_PASSWORD`
  (8+ characters, `admin123` rejected); `python -m api.manage set-password <user>`
  creates or resets a user from the Pi.
- Password change: `POST /api/auth/password` and a **Password** button in the web UI.
- Login rate limit: 5 failed logins (or wrong current passwords) per minute per
  client IP, then `429` with `Retry-After`. Behind Cloudflare Tunnel the IP comes
  from `CF-Connecting-IP`, trusted only from loopback. The per-user IP whitelist
  is now checked against that IP. (In-process limiter, no new dependency.)
- `/api/lightshow/status` requires a token (it lists client IPs and file paths).
  Missing tokens get `401` on every protected route, and a test walks every route
  to make sure only health, login, docs and `/api/public/*` are open.
- CORS is off by default (the UI is same-origin); `[api] cors_origins` lists any
  other allowed origins, credentials are never allowed cross-origin.
- Web UI: any `401` returns to the login screen; the "admin / admin123" hint is gone.
- Removed the unused `python-jose` dependency (unfixed critical advisory; it also
  pulled in `ecdsa`, `rsa` and `pyasn1`, which had open advisories). Auth uses PyJWT.
- Raised minimum versions to releases with known advisories fixed: Pillow 13.0,
  PyJWT 2.15, certifi 2026.10.18 (removes compromised CA roots), Starlette
  0.49.1, Jinja2 3.1.6, python-multipart 0.0.18, requests 2.32.4, black 26.10.1.
- Web: Vite 6.4 (with esbuild 0.25), fixing dev-server file-access and
  cross-origin advisories; removed the unused `react-router-dom`. `npm audit`
  and an OSV scan of a fresh `requirements-dev.txt` install both report none.

### Fixed
- **sACN clients: postshow lights skip always on/off again.** A pre/postshow
  script that sets lights without overrides (`hc.turn_on_light(n)`, as
  `random_pattern_ci.py` does) lit an `always_off` channel on the server but not
  on `sacn_client` Pis: sACN frames dropped the `use_overrides` flag that legacy
  `BcastPin` messages carried, so clients applied overrides to every frame. The
  server now marks such frames with the E1.31 source name
  `LightShowPi;no-overrides` (in every packet and keepalive), and clients skip
  their overrides for them. Show frames and preshow/postshow transitions still
  apply them; ambient mode now matches the server too. Update the server and the
  clients; an older client simply keeps applying overrides.
- **No more two shows at once (cron and the web UI).** Both songs played and the
  relays and LEDs flipped between them every frame. `bin/start_music_and_lights`
  (cron) first runs `bin/stop_music_and_lights`, which killed a show the web UI
  had started; the API's playlist loop took that for a song ending and started
  the next one next to cron's new loop. Killing a show by hand had the same
  effect, and cron's 22:30 stop never stopped a web UI show. Now:
  - `bin/stop_music_and_lights` touches `logs/show_stop.request` before killing
    anything, and the API's playlist loop stops instead of starting the next song
    when that happened during its song. It also checks for a show started
    elsewhere before each next song, and a finished run no longer skips the
    start-time check.
  - `synchronized_lights.py` takes an exclusive lock (`logs/show.lock`, new
    `py/show_lock.py`) before touching audio or GPIO. A second show waits up to
    10 s (a stopped show may still be turning its lights off), then exits with
    code 75 and says which PID holds it. The API's loop and the bin/ loops stop
    on that code instead of retrying. `--createcache` doesn't take the lock.
- **Repeat mode stays in sync between the web UI and the buttons.** The API
  and the button manager each kept their own repeat flag, so they drifted: a
  web UI toggle didn't run the button manager's repeat loop, and the max-songs
  cutoff never reached the UI. Holding the physical repeat button to turn
  repeat off with the API up turned it back on in the button manager. Both now
  share `repeat_mode` in `config/state.cfg` (like `audio_on`), and the web UI
  shows repeat however it was switched on. Stopping the show (web UI or
  schedule) ends repeat mode, so the repeat loop can't restart it, and the
  button manager clears it when it starts or stops.
### Fixed
- **Web UI audio toggle now switches the relay.** It only flipped a flag in
  the API. The API and the button manager now share `audio_on` in
  `config/state.cfg`, so web presses switch the relay (within 0.5 s) and
  physical presses and the auto-shutoff show up in the web UI, however the
  show was started.
- The button manager switches the relay off on SIGTERM (`systemctl stop`) and
  exits non-zero after a crash, so `Restart=on-failure` brings it back.
- **The server API sees a show cron started.** It used to report idle, its
  Stop did nothing, and its Start launched a second show on the same GPIO.
  The API now adopts a running `synchronized_lights.py` it didn't start (or
  cron's playlist loop between songs):
  - status, `/api/health` and the dashboard say playing, with the song the
    show writes to the state file and "Started by: cron or by hand";
  - Start (web UI, schedule, buttons) is refused with 409 while it runs;
  - Stop ends it with `bin/stop_music_and_lights`, which now accepts
    `LSP_STOP_KEEP_BUTTONS=1` so the button manager keeps running;
  - an API restart (a deploy) never stops it.

  Show discovery is shared with the client supervisor
  (`api/services/show_processes.py`).
- **One Devices entry per client Pi, named by its hostname.** A client Pi
  added by hand and also listed in `ip_clients`/`sacn_address` showed up
  twice, and the IP-only entry said "No client key set". The config sync now
  merges the two (keeping the hand-added name and notes) and takes over a
  hand-added Pi at a config address instead of adding a second row. Adding or
  moving a Pi to an address that's already listed is refused. The device
  monitor resolves the names in `LSP_CLIENT_KEYS` (e.g. `piclient-neo.local`)
  in its own thread. A Pi listed by IP gets that hostname, which the key
  lookup uses, and a generated name like "Client 192.168.104.166" becomes
  `piclient-neo`. Key lookup also matches short hostnames, so
  `piclient-neo` finds a key listed as `piclient-neo.local`. The deploy
  fails clearly when per-client keys are set but none matches the client's
  inventory name, e.g. after renaming the host.
- The show now runs as the show user (the owner of the repo, in the `gpio`
  and `audio` groups) on every path, never as root. The `bin/` start and
  stop scripts no longer use `sudo` (lgpio needs only the `gpio` group), so a
  manual start no longer stalls at a password prompt partway through the
  show. Started as root (an old root crontab, `sudo`), a start script first
  stops the old show, then re-runs itself as that user. Stop scripts warn
  when a show process survives (e.g. a root-owned one). The Ansible show
  schedule moves from root's crontab to `lsp_user`'s, removes the old root
  entries and hands root-owned files in the repo back. Root runs had left
  root-owned `.sync` caches and logs that crashed shows started from the
  web UI. This replaces the run-as-root-once change from earlier today.
- `bin/stop_lightshow_client` now stops a client started by
  `start_lightshow_client` or the `@reboot` cron job. It matched only
  command lines that hold `$SYNCHRONIZED_LIGHTS_HOME`, which the relative
  `py/synchronized_lights.py` lacks, so the old client kept running, held the
  GPIO lines (`GPIO busy` in the new client) and shared the sACN port.
- A `.sync` cache file the show can't write no longer ends the show before
  its postshow. Shows started from the web UI run as the API user, and
  root runs (cron, bin scripts) had left root-owned `music/.<song>.sync`
  files, so every song crashed in `save_cache` and the postshow never ran.
  It now logs a warning (with the `chown` fix) and carries on.
- Several LED configs with `led_channel_configuration = EXTEND` now work
  together: each gets its own block of show channels, in `led_config`
  order. Before, the second one turned the first one's channels into GPIO
  channels and the first strip also received the second one's columns.
- An LED config with `led_channel_configuration = EXTEND` and no
  `[hardware] virtual_channels` no longer crashes the show at start
  (IndexError in `create_lights`).
- `[configs] led_config` accepts spaces after the commas and an inline
  `# comment` (`led2.cfg, nanoleaf_front.cfg`). Before, a space made the show
  look for `" nanoleaf_front.cfg"` and crash at start. A missing LED config
  file is now logged and skipped instead of stopping the show.
- `hardware_controller.py --state on/off` (and the lights-off at exit) waits
  up to 5 s for threaded LED and Nanoleaf outputs to send, instead of
  exiting before the worker thread reached the lights.
- **A root-owned show log no longer stops the show.** If
  `logs/music_and_lights.play.dbg` can't be opened (e.g. a `sudo` run created
  it and the API runs the show as a normal user), the show warns and logs to
  stderr, which the API captures, instead of exiting on start. Fix the file
  with `sudo chown -R $USER ~/lightshowpi/logs`.
- **Show crash causes now reach Activity.** When the web UI's start fails
  with "Show exited 3 times in a row" or "Process terminated immediately",
  the message now ends with the show's exit code and last output line (for a
  Python crash, the exception), and the `playlist_loop` error event stores
  `exit_code` and the last 15 output lines in `output`.
- **Bench runners going offline after a cold boot**: the Pis have no RTC
  battery, so the GitHub runner connected with a days-old clock, had its token
  rejected ("registration has been deleted") and exited for good. The
  `gh_runner` Ansible role now starts the runner only after NTP sync
  (`systemd-time-wait-sync`) and restarts it if it exits.
- **`bin/stop_music_and_lights` could not stop a cron-started show**: the
  playlist loop runs as root, so its unprivileged `kill -0` check failed, the
  loop was skipped and its pid file deleted; every later stop killed only the
  current song and the loop started the next. It now checks with `sudo`, and
  also finds playlist loops by name when the pid file is missing.
- **LED strips over sACN work again without BiblioPixel.** BiblioPixel can't be
  installed on Neo's Python, so `led_connection = SACN` with
  `led_configuration = STRIP` (e.g. an ESPixelStick) was silently disabled. It
  now runs natively (`py/led_module.py`, `py/led_colors.py`,
  `py/driver_sacn.SacnSender`), with the same patterns, colour maps, hue table
  and brightness maths as before. A network error on an LED send is now logged
  (at most every 30 s) and retried on the next frame instead of raising. A
  universe that's an exact multiple of `universe_boundary` no longer sends an
  extra empty universe, and a `universe_boundary` that isn't a multiple of 3
  logs a warning (use 510). SPI and SERIAL configs still need BiblioPixel
  (`py/led_bibliopixel.py`). They now log a clear error and are skipped instead
  of disabling every LED config.
- **LED matrices over sACN work again without BiblioPixel.** A strip folded
  zigzag into rows (`led_configuration = MATRIX`, e.g. 83 x 6 on an
  ESPixelStick) now runs natively in `py/led_matrix.py`, with all seven matrix
  patterns (SBARS, MBARS, IMAGE, PINWHEEL, CBARS, CIRCLES, BANNER) and the
  same layout as before. `tests/test_led_matrix.py` checks every pattern frame
  for frame against the legacy BiblioPixel code. IMAGE loads Pillow and the GIF
  only when it's in `matrix_pattern_type`; if either is missing, IMAGE is
  dropped with an error and the other patterns keep running. The plan is to move the LED
  sender onto the maintained `sacn` library after the season (see ROADMAP.md).
- sACN clients crashed on the first per-song override message from the server
  (`'SACNNetworking' object has no attribute 'get_overrides'`); they now honour
  `[network] get_overrides` like legacy clients. Found on the Pi bench.
- The show's log file (`logs/music_and_lights.play.dbg`) was never written on
  Pis without `bibliopixel`: an import-time warning claimed the root logger for
  the terminal first. `--log=DEBUG` (etc.) is now honoured too.
- **The API played only one song per Start.** `LightshowManager` now loops a
  playlist start song after song (skip moves to the next song) until stop or
  pause, the scheduler stops it, test mode becomes active, or three runs in a
  row end within 5 s (state ERROR instead of spinning). Single-song and
  ambient starts are unchanged.
- **`bin/start_music_and_lights` played only one song.** `synchronized_lights.py`
  plays one song per run; the start script now loops it over the playlist
  until `bin/stop_music_and_lights`, as the original LightShowPi did.
- **`bin/stop_music_and_lights` could miss a running show**: it matched
  `$SYNCHRONIZED_LIGHTS_HOME` in the command line, which a relative
  `py/synchronized_lights.py` under the conda python lacks. It now stops the
  playlist loop first, then the show and button manager by script name.
- `bin/start_lightshow_client` warned on every start unless networking was
  `sacn_client`; it now accepts `client` too.
- `preshow_script`/`postshow_script` accept `$SYNCHRONIZED_LIGHTS_HOME` and log a
  warning when the file is missing (it was silently skipped).
- Network clients never lit their LEDs during the show (the server sends
  `BcastArray`, clients only handled raw arrays).
- Clients with fewer channels than the server crashed on pre/post-show pin
  messages (`IndexError`).
- Clients ignored ambient mode's keepalive broadcast.
- A client dropping off Wi-Fi could crash the server (`TypeError` while
  handling the socket error); a garbled packet crashed the client.
- `serverjson` failed on every show frame.
- A blank or malformed playlist line exited the show instead of being skipped.
- `audio-in` mode never updated the lights (full ALSA periods were discarded).
- `light_delay` was 4x too long for stereo files (2x for mono). The old maths
  stays the default via `light_delay_legacy_math = True` so tuned shows don't
  shift.
- Client override handling crashed (`Channel.inverted` called as a method).
- `RunningStats` used an undefined `length`; `APIConfig.is_server()` /
  `is_client()` read a missing setting; values in `defaults.cfg` with inline
  comments were parsed including the comment.

## [0.9.1] - 2026-09-23

### Added
- **Button API integration**: `api/routers/buttons.py` and `api/services/button_manager.py`
  expose skip / audio toggle / repeat / outlet controls over the REST API; the
  physical button manager (`py/buttonmanager.py`) can drive the show through the API.
- **Virtual buttons** in the web dashboard mirroring the physical buttons.
- **Ambient mode**: lights on steady with no music (`--mode ambient`), selectable
  per schedule and from the dashboard.
- **Schedule modes**: each schedule can start the show in `playlist`, `ambient`,
  `audio-in` or `stream-in` mode (new `schedule.mode` column, migrated automatically).
- **Experimental sACN networking** (`py/networking_sacn.py`) for server/client shows,
  with a JSON control plane for channel overrides.
- **Client/server scripts**: `bin/start_lightshow_server`, `bin/stop_lightshow_server`,
  `bin/start_lightshow_client`, `bin/stop_lightshow_client`, `bin/start_buttons.sh`,
  `bin/stop_buttons.sh`.
- **systemd units** for the API and button manager (`systemd/`), with setup docs in
  `systemd/README.md`. Units are not installed automatically by `install.sh`.
- **`environment-dev.yml`**: conda environment for macOS/Linux development (no GPIO/ALSA).
- **Live song status**: `/api/lightshow/status` reports the song title, elapsed and total
  time, mode, and the next scheduled event; `synchronized_lights.py` publishes
  `song_title`, `song_path`, `song_duration` and `song_started_at` to the state file.
- **Schedule suspend/resume**: stopping with `mode=stop` suspends all scheduled
  start/stop jobs (stored in the `settings` table) until the show is started again
  with `resume_schedule=true`. The dashboard has separate Pause and Stop buttons and
  shows the next event.
- `/api/health` reports real uptime, lightshow state and online client count.
- **Configurable button API credentials**: `[buttons] api_url`, `api_username`,
  `api_password`, overridable by `LIGHTSHOWPI_API_URL`, `LIGHTSHOWPI_API_USERNAME`,
  `LIGHTSHOWPI_API_PASSWORD`. The systemd unit reads `/etc/lightshowpi/buttons.env`.
  The button manager logs in again automatically after a 401 (expired token or API restart).
- API and button service tests (`tests/test_button_endpoints.py`,
  `tests/test_button_manager_service.py`).

### Changed
- Audio decoding switched from **soundfile** to **audioread**, supporting more file formats.
- `requirements.txt`, `requirements-dev.txt` and `environment.yml` trued up so the Pi
  and development installs match; docs updated accordingly.
- Configuration loading uses fallbacks for `[lightshow]` keys, so older override files
  no longer crash on missing options.
- Missing or unreadable playlist files now produce a clear error message.
- **Breaking**: the button manager no longer falls back to the hardcoded
  `admin`/`admin123` login. Configure a password or it runs in direct mode.
- The API's button service now reads `[buttons] enabled`, `audio_auto_shutoff` and
  `button_cooldown` instead of hardcoded values. Virtual buttons in the web UI require
  `[buttons] enabled = True`.
- Button endpoints moved from `/buttons/*` to `/api/buttons/*`.

### Fixed
- **State file lost updates**: `Configuration.update_state` now re-reads `state.cfg`
  under an exclusive lock before writing, so concurrent writers (show, button manager,
  API) no longer overwrite each other's keys. New `update_states()` writes several keys
  at once.
- Lightshow status reported the `now_playing` flag ("0"/"1") as the song name.
- `/api/lightshow/status` could fail with a 500 for the `starting`/`stopping` states
  (duplicate `LightshowState` enums unified; client status enum renamed `ClientState`).
- `restart` dropped the current mode (e.g. ambient).
- Button manager API mode never connected: it used port 5000 (API listens on 8000), and
  both it and the web UI called `/api/buttons/*` while the router was mounted at `/buttons`.
- `api/core/auth.py` used `sqlite3` without importing it (duplicate username crashed).
- Raspberry Pi 5 install issues (`install.sh`, `environment.yml`, `bin/link_lgpio.sh`).
- Button manager bug fixes and test fixes on macOS.
- `requests` is now installed as a dependency.

## [0.9.0] - 2025-12-14

First beta of **LightShowPi Neo**, a modernization fork of the original LightShowPi (v3.21)
for Python 3.13 and Raspberry Pi 3/4/5. See [RELEASE_NOTES.md](RELEASE_NOTES.md) for the
full release notes.

### Added
- **FastAPI REST API** with JWT authentication, SQLite database, and lightshow
  start/stop/skip endpoints.
- **React web UI** with dashboard and schedule manager.
- **APScheduler-based scheduling** with per-day schedules and upcoming events.
- **Button manager** (`py/buttonmanager.py`) with `[buttons]` configuration: skip,
  audio toggle, repeat mode, outlet relay, cooldown and auto-shutoff timers.
- **pytest test suite** covering platform detection, GPIO adapter, configuration,
  FFT, audio decoding and the button manager, with macOS-friendly mocking.
- Documentation: README, CONTRIBUTING.md, FORK.md, LICENSE, GitHub issue/PR templates.

### Changed
- **GPIO**: lgpio via a compatibility adapter with WiringPi → BCM pin translation.
- **Audio processing**: CPU numpy FFT (GPU FFT removed); `audioop` replaced with numpy.
- **Audio decoding**: git-based decoder replaced with soundfile from PyPI
  (later replaced by audioread, see [Unreleased]).
- **Platform detection** simplified and fixed for newer Raspberry Pi OS cpuinfo formats.
- Default chunk size increased from 2048 to 4096 for Pi 3+.
- Dependencies updated for Python 3.13 (Pydantic v2, PyJWT).
- Configuration class no longer takes an SMS parameter.

### Removed
- **SMS control**: outdated, with security concerns.
- **Twitter integration**: API changes and limited usefulness.
- **FM broadcasting**: legal restrictions and liability concerns.
- **GPU FFT** and `rpi_audio_levels`: CPU FFT is sufficient on Pi 3+.
- **wiringPi**: deprecated, replaced by lgpio.
- **Git-based audio decoder**.
- **microweb** web interface: replaced by the React UI.
- **Raspberry Pi 1/2/Zero support**: insufficient performance for real-time FFT.

### Fixed
- Button manager: `Configuration(True)` SMS parameter bug, hardcoded home path,
  print statements replaced with logging.
- Configuration loader absolute path handling.
- Network cleanup race condition on shutdown.
- Playlist path environment variable expansion.
- JWT exception handling, schedule JSON parsing, frontend error display, API CORS/routing.

### Migration from original LightShowPi
- **Hardware**: Raspberry Pi 3 or newer (40-pin header) is required.
- **Installation**: run the new `install.sh`, or create the conda environment from
  `environment.yml`.
- **Configuration**: remove `[sms]`, Twitter and FM sections from `overrides.cfg`;
  add a `[buttons]` section if using the button manager and an `[api]` section for the API.
- **Verify**: run `pytest` before deploying and check the logs for deprecated features.

See [FORK.md](FORK.md) for a detailed comparison with the original LightShowPi.

---

## Original LightShowPi releases (2013-2021)

For the history of the original project this fork is based on, see the
[original LightShowPi repository](https://bitbucket.org/togiles/lightshowpi/).

[Unreleased]: https://github.com/CheeseMochi/lightshowpi-neo/compare/v0.9.1...HEAD
[0.9.1]: https://github.com/CheeseMochi/lightshowpi-neo/compare/v0.9.0...v0.9.1
[0.9.0]: https://github.com/CheeseMochi/lightshowpi-neo/releases/tag/v0.9.0
