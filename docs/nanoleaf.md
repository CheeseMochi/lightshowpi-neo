# Nanoleaf lights

Nanoleaf Essentials lights (for example NL73K3 Permanent Outdoor Lights) run as an
LED config, like any sACN pixel strip: `led_connection = NANOLEAF` in an LED config
file, with the device in its `[nanoleaf]` section. They get every LED pattern and
colour map, STRIP or MATRIX, and MIRROR, EXTEND or LEDONLY. Each set of lights is
its own file.

The older `[output:nanoleaf]` section and `[hardware] virtual_channels` still work,
but they are deprecated and will be removed after the 2026 season. The show logs a
warning at startup while you still use them.

## Set up one set

1. Pair once. In the Nanoleaf app, tap "Connect to API", then within 30 s:

   ```bash
   python tools/nanoleaf_probe.py --pair --host <ip>
   ```

2. Copy the example config and set the host and token:

   ```bash
   cp config/contrib/nanoleaf.led.cfg config/nanoleaf_front.cfg
   ```

   ```ini
   [nanoleaf]
   host = 192.168.1.50
   token = <token from pairing>
   ```

   The show runs as root (sudo, cron), so it won't find the token saved under your
   own user. Put the token in the file.

3. List it in `overrides.cfg`:

   ```ini
   [configs]
   led_config = nanoleaf_front.cfg
   ```

4. Check it on the Pi:

   ```bash
   sudo $(which python) py/hardware_controller.py --state on
   sudo $(which python) py/hardware_controller.py --state flash
   sudo $(which python) py/hardware_controller.py --state off
   ```

The example uses `led_channel_configuration = EXTEND` with 6 channels. With 7
relays, the strip takes show channels 7–12 (CSV columns 8–13). In audio mode those
channels get their own FFT bands. `MIRROR` follows the relays instead.

## More than one set

Copy the file again (for example `nanoleaf_back.cfg`) with the second device's host,
and list both:

```ini
[configs]
led_config = nanoleaf_front.cfg,nanoleaf_back.cfg
```

Each EXTEND config gets the next block of channels in `led_config` order: with 7
relays, front is 7–12 and back is 13–18, so CSV sequences need 19 columns.

## How the pattern fits the strip

- **STRIP:** the pattern is drawn at `led_channel_count × per_channel` pixels, then
  stretched over the device's real LED count, so each channel covers an equal share.
- **MATRIX:** pixel i goes to LED i (`matrix_width × matrix_height`, zigzag). LEDs
  past the matrix stay dark; pixels past the device are dropped with one warning.

## Moving from `[output:nanoleaf]` and virtual channels

| Old (`overrides.cfg`) | New (LED config file) |
|---|---|
| `[output:nanoleaf]` `host`, `token`, `token_file`, `port`, `brightness`, `reverse`, `leds`, `restore`, `transition` | Same keys in `[nanoleaf]` |
| `[hardware] virtual_channels = 6` + `channels = 7,8,9,10,11,12` | `led_channel_configuration = EXTEND`, `led_channel_count = 6`; remove `virtual_channels` |
| `virtual_channel_source` (FFT mirror) | None: EXTEND channels get their own FFT bands. For the old look, use `MIRROR` |
| `channels = 0,1,2,...` (follow the relays) | `led_channel_configuration = MIRROR` |
| `colors = #ff0000;...` | `pattern_color_map` (`FREQ1` = rainbow; `MONO` + `pattern_color` = one colour) |
| `color_order` | `channel_order` |
| `max_fps` | `[led] max_fps` (10 suits Wi-Fi) |
| `enabled = false` | Remove the file from `led_config` |

Steps:

1. Back up `overrides.cfg`.
2. Create the LED config as above, copying the host and token from the old section.
3. Add it to `led_config`, then delete the `[output:nanoleaf]` section and the
   `virtual_channels` / `virtual_channel_source` lines.
4. Run the checks above, then play a song. The first play of each song rebuilds its
   `.sync` cache.

CSV sequences keep their column layout: 7 relays + 6 virtual channels and 7 relays
+ 6 EXTEND channels are both 13 columns. If an `[output:nanoleaf]` and a NANOLEAF LED
config name the same host, the show skips the `[output:*]` one.
