# Add LED (pixel) lights

Neo sends pixel data over the network with **sACN (E1.31)** to a pixel controller such as an ESPixelStick, which drives the strip. Pixels wired straight to the Pi (SPI) or via USB serial don't work in Neo: they need BiblioPixel, which can't be installed.

## 1. Set up the controller

On the controller's web page (ESPixelStick shown; others are similar):

1. Give it a **static IP** or a DHCP reservation, e.g. `192.168.1.60`.
2. Input: **E1.31**, start universe **1**, universe size **510**. With 510, no RGB pixel is split across two universes.
3. Output: your pixel type (WS2811/WS2812B…), pixel count, and **colour order**. Neo always sends RGB, so fix swapped colours here, not in Neo.

## 2. Create the LED config

```bash
cp config/led1.defaults.cfg config/led_roof.cfg
```

Edit `config/led_roof.cfg`. The minimum for a 150-pixel strip split into 6 channels:

```ini
[led]
led_connection = SACN
led_configuration = STRIP
led_channel_configuration = EXTEND   # its own 6 channels after the relays
led_channel_count = 6
per_channel = 25                     # 6 × 25 = 150 pixels
max_brightness = 50
pattern_color_map = FREQ1            # rainbow by channel
pattern_type = CBARS
sacn_address = 192.168.1.60
universe_start = 1
universe_boundary = 510
```

List it in `config/overrides.cfg` (no spaces after commas):

```ini
[configs]
led_config = led_roof.cfg
```

### MIRROR, EXTEND or LEDONLY?

| Mode | Show channels | Use when |
|---|---|---|
| `MIRROR` | Same as the relays. LED channel *i* = relay channel *i*. Set `led_channel_count` equal to the relay count. | The strip should echo the relays. |
| `EXTEND` | Relays first, then `led_channel_count` new channels. They get their own FFT bands and their own CSV columns. | The strip should do its own thing. |
| `LEDONLY` | Only the LED channels. | No relays. |

With 7 relays and one EXTEND config of 6, the show has 13 channels, and CSV sequences need 13 columns. A second EXTEND config takes the next block of channels (13–18).

## 3. Test

```bash
python py/hardware_controller.py --state flash
python py/hardware_controller.py --state off
python py/synchronized_lights.py      # one song
```

To see whether packets leave the Pi, run `python tools/sacn_monitor.py --universe 1 --seconds 20` on another Linux machine or Pi on the network. It reports packets per second and gaps. Expect about 10–11 fps at `chunk_size = 4096`, or up to `max_fps`.

## Matrix (grid) displays

A matrix is a strip folded zig-zag into rows:

```ini
[led]
led_configuration = MATRIX
matrix_width = 16
matrix_height = 16
led_channel_count = 16                 # SBARS/MBARS: one row per channel
matrix_pattern_type = SBARS,PINWHEEL,CIRCLES
beats = 10                             # switch pattern after 10 bass hits
```

The patterns are:

- `SBARS`: spectrum bars.
- `MBARS`: waterfall.
- `PINWHEEL`, `CBARS`, `CIRCLES`.
- `IMAGE`: an animated GIF (`image_path`, needs Pillow).
- `BANNER`: scrolling `banner_text`.

`tools/led_matrix_check.py` is a quick eye test that sends patterns straight to the controller. It is configured with the `LED_CONFIG=config/led_matrix.cfg` and `LED_IP=` environment variables.

## Colours

- `MONO` + `pattern_color = 255,0,0`: all red, brightness follows the music.
- `FREQ1`: a fixed rainbow by channel. `FREQ1A` fades towards `pattern_color` at peaks.
- `MAP1`, `MAP2`: colour changes with loudness. The `A` versions peak at `pattern_color`.
- More maps are in `py/led_color_maps.py`. Any name there works.

## Repeating groups

`pattern_type = GROUP` (STRIP only) lights a short group of coloured lights and repeats it along the whole strip, so a strip that runs round the house shows the full pattern everywhere, not lows at one end and highs at the other.

```ini
pattern_type = GROUP
group_size = 3
group_pixels = 5
group_mode = FREQ
group_colors = red / white / green
strip_pixels = 300
```

`group_size` is the members per group and `group_pixels` the LEDs per member. `group_mode` is `FREQ` or `CHASE`. `group_colors` lists one colour per member (`r,g,b` or a name, `/` between them). `strip_pixels` is for sACN only; Nanoleaf fills the device.

- **FREQ:** the channels are shared out over the members, lowest frequencies first. Each member gets brighter and dimmer with its share of the music.
- **CHASE:** one member is lit at a time. It moves one place on each bass hit, bouncing back and forth along the group, as bright as the music is loud. `group_min_step` (seconds) sets how fast it may step.
- `--state on` lights every member in its colour. If the strip doesn't divide evenly, the last group is cut short.

## Tips

- **Power:** budget about 60 mA per pixel at full white (5 V strips). `max_brightness = 50` roughly halves it. Inject power every 100–150 pixels.
- **Wi-Fi controllers:** keep `threaded = True` (the default). A controller that drops off Wi-Fi then never stalls the music, and it reconnects by itself.
- **Universes:** keep LED universes (1+) away from the multi-Pi show universes (`[network] universe_start = 100`). If they overlap, a broadcast show frame would also drive your pixels.
