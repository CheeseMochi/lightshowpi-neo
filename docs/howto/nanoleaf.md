# Add Nanoleaf lights

Nanoleaf Essentials lights (for example NL73K3 Permanent Outdoor Lights) run as an **LED config** with `led_connection = NANOLEAF`, just like an sACN strip. They get every LED pattern and colour map, STRIP or MATRIX, and MIRROR/EXTEND/LEDONLY. Each set of lights is its own file.

## 1. Pair once

The Pi and the lights must be on the same network. Find the device and pair:

```bash
conda activate lightshowpi-neo
python tools/nanoleaf_probe.py --discover            # mDNS: lists IPs
python tools/nanoleaf_probe.py --pair --host 192.168.1.50
```

While `--pair` waits (90 s), open the Nanoleaf app → the device's settings → **Connect to API**. The device accepts pairing for about 30 s. The token prints and is saved to `~/.config/lightshowpi/nanoleaf.json`.

Check it:

```bash
python tools/nanoleaf_probe.py --host 192.168.1.50 --info
python tools/nanoleaf_probe.py --host 192.168.1.50 --stream-test
```

Give the lights a DHCP reservation in your router so the IP doesn't change.

## 2. Create the LED config

```bash
cp config/contrib/nanoleaf.led.cfg config/nanoleaf_front.cfg
```

Set the host. If the show runs as the same user who paired (the normal setup), it finds the saved token by itself and `token =` can stay blank. Paste the token into the file if a different user runs the show.

```ini
[nanoleaf]
host = 192.168.1.50
token = <token from pairing>
```

The example's `[led]` section uses `EXTEND` with 6 channels, `pattern_type = FULL`, `FREQ1` colours and `max_fps = 10`, which suits Wi-Fi.

List it in `config/overrides.cfg`, alongside any other LED configs (no spaces after commas):

```ini
[configs]
led_config = nanoleaf_front.cfg
```

## 3. Test on the Pi

```bash
python py/hardware_controller.py --state on
python py/hardware_controller.py --state flash
python py/hardware_controller.py --state off
python py/synchronized_lights.py
```

## Several sets

Copy the file again (for example `nanoleaf_back.cfg`) with the second device's host and token, and list both: `led_config = nanoleaf_front.cfg,nanoleaf_back.cfg`.

Each EXTEND config takes the next block of channels, in `led_config` order. With 7 relays, front is channels 7–12 and back is 13–18, so CSV sequences need 19 columns.

## How the pattern fits the lights

- **STRIP:** the pattern is drawn at `led_channel_count × per_channel` pixels, then stretched over the device's real LED count. Each channel covers an equal share.
- **STRIP with `pattern_type = GROUP`:** one group (`group_size × group_pixels` LEDs) is repeated over every LED on the device, so each stretch of the strip shows the whole pattern. The last group may be cut short. See [LED lights: Repeating groups](led-lights.md#repeating-groups).
- **MATRIX:** pixel *i* goes to LED *i* (zig-zag `matrix_width × matrix_height`). LEDs past the matrix stay dark.
- `reverse = True` runs it from the other end. `transition` fades between frames (100 ms units). `channel_order` fixes swapped colours.
- During the pre/postshow the lights follow the pre/postshow's channels (`[lightshow] prepostshow_leds = mirror`, the default), or with `prepostshow_leds = restore` go back to the app's scene until the next song. Set `restore = True` here too, so a skipped song also puts the scene back.
- `restore = True` puts back the app's scene when the show stops. Each song is a separate process, so that scene also flashes briefly between songs.

## Legacy `[output:nanoleaf]`

Older configs used an `[output:nanoleaf]` section in `overrides.cfg` plus `[hardware] virtual_channels`. It still works, but the LED config is preferred and the old path is planned for removal after the 2026 season. If both point at the same host, the `[output:*]` one is skipped.

| Old | New (LED config file) |
|---|---|
| `[output:nanoleaf]` `host`, `token`, `token_file`, `port`, `brightness`, `reverse`, `leds`, `restore`, `transition` | Same keys in `[nanoleaf]` |
| `virtual_channels = 6` + `channels = 7,…,12` | `led_channel_configuration = EXTEND`, `led_channel_count = 6`. Remove `virtual_channels` |
| `channels = 0,1,2,…` (follow the relays) | `led_channel_configuration = MIRROR` |
| `colors = …` | `pattern_color_map` (`FREQ1` = rainbow; `MONO` + `pattern_color`) |
| `color_order` | `channel_order` |
| `max_fps` | `[led] max_fps` |

CSV sequences keep their column count: 7 relays + 6 virtual channels and 7 relays + 6 EXTEND channels are both 13 columns.

## Troubleshooting

| Symptom | Check |
|---|---|
| `401` / unauthorised | Token wrong or missing. Re-pair, and put `token =` in the file. |
| Nothing happens, no error | Wrong `host`, or the device's IP changed. Run `nanoleaf_probe.py --info`. |
| Laggy or stuttering | Wi-Fi signal. Keep `max_fps = 10` or lower, and move the access point closer. |
| Colours swapped | `channel_order` (e.g. `grb`). |
| Lights stay on the app's scene | The show isn't driving them. Check the log for Nanoleaf errors, and that the file is in `led_config`. |
