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

`bin/start_music_and_lights` also starts it, as your user, when `[buttons] enabled = True`. For boot start-up, use `systemd/lightshowpi-buttons.service` (edit paths first; see [systemd/README.md](../../systemd/README.md)). That unit still runs as `root`, but buttons need only the `gpio` group. Setting `User=<you>` keeps `config/state.cfg` owned by your user, which matters in direct mode.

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
