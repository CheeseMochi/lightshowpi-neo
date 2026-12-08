# Add buttons

Physical buttons let visitors control the show. They are handled by a separate process, `py/buttonmanager.py`.

| Button | Default pin (BCM) | Does |
|---|---|---|
| Skip | 21 | Next song. When nothing is playing, starts one. |
| Repeat | 20 | Hold `repeat_hold_time` (5 s) to toggle repeat mode: songs play back to back, up to `repeat_max_iterations`. |
| Audio | 26 | Toggles the outlet relay (speakers/amp). Starts a song if none is playing. Switches off again after `audio_auto_shutoff` (300 s) unless repeat is on. |
| Outlet relay (output) | 8 | Drives the speaker relay. |

Presses within `button_cooldown` (5 s) of each other are ignored.

## Wire

Wire each button between its BCM pin and a ground pin. Internal pull-ups are used, so no resistors are needed. These are **BCM** numbers, unlike `gpio_pins`. Check that they don't collide with a light channel (see the [pin table](../hardware.md#gpio-pin-numbering-read-this)).

## Configure

```ini
[buttons]
enabled = True
skip_pin = 21
repeat_pin = 20
audio_toggle_pin = 26
outlet_relay_pin = 8
```

`enabled = True` also shows the virtual buttons in the web UI's dashboard.

## Run

```bash
python py/buttonmanager.py --log-level DEBUG          # foreground, to test
./bin/start_buttons.sh auto INFO                      # background
./bin/stop_buttons.sh
```

**For the show, run it as a service.** It must be running for the buttons and the audio relay to work, and nothing else starts it for a show begun from the web UI or the schedule. Install it once, as your show user with the conda env active:

```bash
conda activate lightshowpi-neo
bin/install_buttons_service.sh        # fills in your user and paths, enables and starts it
journalctl -u lightshowpi-buttons -f  # watch presses
```

It starts at boot, restarts after a crash, and keeps running whoever starts or stops the show: the show stop scripts leave it alone. The dashboard's **Button Controls** card warns when it isn't running.

Without the service, `bin/start_music_and_lights` (cron) still starts it when `[buttons] enabled = True`, and `bin/stop_music_and_lights` stops it again.

### Web UI audio toggle

The dashboard's audio toggle (and skip and repeat, which switch audio on or off) writes `audio_on` to `config/state.cfg`. The button manager switches the relay to match within half a second, and writes the key back when a physical press or the auto-shutoff changes the relay. This works in every mode, including direct mode with no API password.

Repeat mode is shared the same way, through `repeat_mode` in `config/state.cfg`. The dashboard shows repeat whether it was switched on in the web UI or by holding the physical button, and either one switches it off. The button manager runs the repeat loop either way. Repeat turns off when the show is stopped (web UI or schedule), when it reaches `repeat_max_iterations`, and when the button manager starts or stops.

### Modes

- `--mode api`: presses go to the API, which runs the show. The API must be running.
- `--mode direct`: presses write `config/state.cfg` directly. No API needed.
- `--mode auto` (the default): tries the API, and falls back to direct.

API mode needs the admin password:

```bash
sudo mkdir -p /etc/lightshowpi
echo "LIGHTSHOWPI_API_PASSWORD=<admin password>" | sudo tee /etc/lightshowpi/buttons.env
sudo chmod 600 /etc/lightshowpi/buttons.env
sudo systemctl restart lightshowpi-buttons
journalctl -u lightshowpi-buttons -n 20 | grep "mode:"      # expect: mode: API
```

When you change the admin password, update `buttons.env` too.

## Test

Run it in the foreground with `--log-level DEBUG` and press each button: every press is logged. The web UI's **Activity** page lists button presses (`[buttons] log_button_presses`).
