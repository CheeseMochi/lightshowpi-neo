# FAQ

**Is this the official LightShowPi?**
No. Neo is an independent fork that modernises LightShowPi for Python 3, Pi 3/4/5 and lgpio, and adds a web UI, an API, network LEDs and the pattern lab. The original is at [lightshowpi.org](http://lightshowpi.org/). See [FORK.md](../FORK.md).

**Can I use my old LightShowPi `overrides.cfg`?**
Mostly. `gpio_pins` still uses WiringPi numbers, so pin lists carry over. The following no longer work:

- SMS and Twitter features
- PiFM
- GPU FFT
- the microweb UI
- port expanders
- SPI/serial LEDs (BiblioPixel)

Also check [the `[lightshow]` gotcha](configuration.md#how-config-files-layer).

**Do I need the API and web UI?**
No. The show runs from the CLI, cron and buttons alone. The API adds remote control, schedules, the Songs page, the config editor, test mode, show history and the public page.

**Do I need sudo?**
No, and you shouldn't use it for the show. Neo's GPIO library (lgpio) only needs your user in the `gpio` group, and audio needs the `audio` group. Running the show as root leaves root-owned caches and logs that break web UI starts. The `bin/` scripts re-run themselves as the repo owner if started as root. See [Run as your user, not root](setup.md#run-as-your-user-not-root). `sudo` is still used for system tasks such as `apt` and `systemctl`.

**How many channels can I have?**
The header has about 26 usable GPIO pins. Beyond that, add [client Pis](howto/multi-pi.md) or [pixels](howto/led-lights.md) with EXTEND (hundreds of pixel channels). Port expanders don't work in Neo yet.

**Why does my relay click constantly / wear out?**
Mechanical relays aren't made for light shows. Use SSRs, never use `pwm` with mechanical relays, and build sequences with `--relays mechanical` for minimum on/off times.

**FFT or sequences?**
FFT needs no prep and reacts to any song, but it can look random. Pattern lab variants follow the actual beats and instruments, and are fully repeatable. You can mix them per song, and even rotate between them (`sequence = rotate:onset_bands,fft`).

**Can I use xLights or Vixen sequences?**
Yes, if they're exported as CSV with one column per show channel and the row time matching `[custom_sequences] timing` (default 25 ms). Save the CSV as `<song stem>.csv` next to the audio file, or upload it as a variant. Neo can't yet act as an xLights E1.31 player.

**Can visitors tune their radio to the show?**
Yes, with an external FM transmitter fed from the Pi's audio output. Neo has no built-in FM. If the lights lead the radio audio, add `light_delay`.

**Can I play from Spotify or AirPlay?**
Yes, with `mode = stream-in` and a `stream_command_string` (e.g. `shairport-sync -v -o stdout` for AirPlay). The lights follow FFT only: sequences need a known song file.

**Can I run the show without hardware to test?**
On a Pi or other Linux, set `[terminal] enabled = True` to draw the channels as bars in the terminal. On a Mac, you can preview sequences in the pattern lab, but the show itself needs Linux.

**How do I make one song different?**
Use the web UI's Songs → Settings, or `music/.<song.ext>.cfg` (see [Per-song config](configuration.md#per-song-config-songext-cfg)).

**How do I leave the lights on after the show?**
Schedule an `ambient` block after the playlist (web UI), or run `--mode ambient` from cron, or `hardware_controller.py --state on --light …`.

**How do I let people see what's playing?**
The public Home page at `http://<pi>:8000/` shows the current song, tonight's songs and show times. To serve it to phones on the street without exposing the Pi, use the Cloudflare tunnel or the cloud Worker in [deploy/README.md](../deploy/README.md).

**I changed `chunk_size` (or frequencies) and every song takes a moment to start.**
Each song's `.sync` cache is rebuilt on its next play. This happens once per song.

**Where are my settings when I update?**
In `config/overrides.cfg` and the LED and per-song files. Updates never overwrite them, only `defaults.cfg`.

**I forgot the admin password.**
On the Pi, run `python -m api.manage set-password admin` in the env, from the repo root.

**How do I contribute?**
See [CONTRIBUTING.md](../CONTRIBUTING.md) and [AGENTS.md](../AGENTS.md). Run `pytest -q` before opening a PR.
