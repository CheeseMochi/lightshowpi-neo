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
# its own 6 channels after the relays
led_channel_configuration = EXTEND
led_channel_count = 6
# 6 × 25 = 150 pixels
per_channel = 25
max_brightness = 50
# rainbow by channel
pattern_color_map = FREQ1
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

A matrix is a strip folded into rows or columns. Start from the grid template, which is set up for 27 × 18 pixels on a 500 pixel string:

```bash
cp config/contrib/matrix.led.cfg config/led_grid.cfg
```

```ini
[led]
led_configuration = MATRIX
matrix_width = 27
matrix_height = 18
matrix_pattern_type = CBARS,PINWHEEL,CIRCLES
# switch pattern after 10 bass hits
beats = 10
```

Keep comments on their own line: text after a value becomes part of the value.

Tell the show how the string runs through the grid, seen from the front:

| Key | Default | Meaning |
|---|---|---|
| `matrix_start` | `top_left` | Corner of the first pixel: `top_left`, `top_right`, `bottom_left`, `bottom_right`. |
| `matrix_direction` | `rows` | The string runs along `rows` or `columns`. |
| `matrix_zigzag` | `True` | Every second line runs back the other way. |
| `matrix_skip_pixels` | `0` | Unused pixels before the grid. |
| `matrix_total_pixels` | blank | Pixels on the whole string. The ones left over after the grid are kept dark. |

The patterns are:

- `SBARS`: spectrum bars, one row per channel from the top. With fewer channels than rows, the rows below stay dark.
- `MBARS`: waterfall.
- `PINWHEEL`, `CBARS`, `CIRCLES`.
- `IMAGE`: a GIF with one frame per channel (`image_path`, needs Pillow). A channel's frame shows while the channel is on; it doesn't play as an animation.
- `BANNER`: scrolling `banner_text`.

Check the wiring by eye before running a show:

```bash
export SYNCHRONIZED_LIGHTS_HOME=$(pwd)
LED_CONFIG=config/led_grid.cfg LED_IP=192.168.1.60 python tools/led_matrix_check.py
```

It shows red top left, green top right, blue bottom left and white bottom right, then an upright letter F, each row from the top, and your pattern. If the F is turned or mirrored, change the keys above and run it again.

`python tools/led_matrix_check.py idle` draws the idle screens instead (the config's `idle_screens`, or clock and countdown when blank) until Ctrl-C, which turns the grid off.

On the Mac, the pattern lab's **Real grid** panel does both and also mirrors its previews (patterns, matrix shows) onto the real grid as they play. See [the lab's README](../../research/README.md#the-real-grid). Only one sender should drive the grid, so stop the Pi's show first if it drives the grid too.

To see patterns and settings without the lights, use the LED panel in the [pattern lab](../../research/README.md).

### Animations per section (matrix shows)

A matrix show plays your own animations on the grid: one GIF in the verses, another in the choruses, with the frames stepping on the beat. Make one in the pattern lab's Matrix tab, which saves it on the Pi as `<sequences_dir>/<song>/matrix.json`, next to the song's variant CSVs. Then turn it on in the grid's LED config:

```ini
matrix_show = True
```

- Sections without an animation, and songs without a matrix show, play `matrix_pattern_type` as before. So do the preshow and postshow, unless the grid has [idle screens](#between-songs-idle-screens).
- The animation follows the song's time, not the frame count, so `update_throttle` and dropped frames can't make it drift.
- The show's grid size must match `matrix_width` and `matrix_height`. If it doesn't, the log says so and the normal patterns play. Re-export it from the lab after changing the size.
- It needs `led_multiprocess = False` (the default).

### Between songs (idle screens)

While a preshow or postshow runs, the grid can show a clock, a countdown and the next song instead of following the relays. Add to the grid's LED config:

```ini
idle_screens = clock,countdown,next
idle_dwell = 10                # seconds per screen
idle_brightness = 60           # 1-100; blank = max_brightness
idle_countdown_date = 12-25    # MM-DD, Pi local time
idle_countdown_label = XMAS    # about 5 letters fit; a longer one slides across
```

- All text uses a bold 7-row font with 2-pixel strokes, so each screen has two lines. A word wider than the grid (MERRY on 28 columns) holds for a second, then slides until its end shows.
- `clock` shows the time over AM/PM. `countdown` shows the days, hours and minutes left, from 99 days before, as pages that share the screen time: "XMAS / IN", "1D / 14H", "AND / 30M" (on the last day "XMAS / IN", "14H / 30M"). On the day it says MERRY XMAS, and after the day it leaves the rotation. For New Year set `idle_countdown_date = 01-01`: it shows "2027 / IN", "5H / 30M" (the label can stay as it is), then HAPPY 2027 on January 1. For the midnight show, see [New Year's show](new-year-show.md).
- `next` shows "UP / NEXT", then the next song's name from the playlist. A long name slides past, and the screen stays past `idle_dwell` until all of it has been seen. Playlist changes and votes show up within a few seconds. It is left out when the next song isn't known: with `randomize_playlist`, or a single `--file`.
- Text lights only a few pixels, so `idle_brightness` can be higher than `max_brightness` on the same power supply. Only the idle screens use it; patterns and matrix shows keep `max_brightness`. At a low `max_brightness` (20 or so) the screens are hard to read without it.
- Only this grid changes. Other LED and Nanoleaf configs keep following `prepostshow_leds`.
- The grid goes dark when the preshow or postshow ends. Nothing runs outside show hours.
- Blank `idle_screens` (the default) turns it off. It needs `led_multiprocess = False`.
- Try it without playing a song: `python py/prepostshow.py postshow`.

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
