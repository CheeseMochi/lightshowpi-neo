# Add GPIO (relay) lights

Each relay channel is one GPIO pin driving one relay, which switches one outlet of lights.

> Hardware behaviour can only be confirmed on the Pi. Run the checks at the end of each step there.

## 1. Wire the relay board

1. Unplug everything from the mains.
2. Connect the relay board's `IN1…INn` to the header pins you'll use (default physical pins 11, 12, 13, 15, 16, 18, 22, 7). Connect board `GND` to a Pi ground pin.
3. Power the board's relay side from its own 5 V supply if it has a `JD-VCC` jumper and more than 4 channels.
4. Wire one string of lights (or outlet) per relay output.

The full pin table is in [hardware.md](../hardware.md#gpio-pin-numbering-read-this).

## 2. Configure the pins

In `config/overrides.cfg`:

```ini
[hardware]
# WiringPi numbers, one per channel, in the order you want them
gpio_pins = 0,1,2,3,4,5,6
pin_modes = onoff
active_low_mode = no      # yes for most mechanical relay boards
```

- **Adding a channel:** append a WiringPi number to `gpio_pins`. Free ones besides 0–7 include 21–29 (BCM 5, 6, 13, 19, 26, 12, 16, 20, 21). Avoid any that `[buttons]` uses (BCM 20, 21, 26 and 8 by default).
- **Order matters:** channel 0 is the first entry. In FFT mode it gets the lowest frequencies. In CSV sequences it is column 1.
- **Mixed relay types:** `active_low_mode = no,no,yes,yes,…` and `pin_modes = onoff,onoff,pwm,…` take one value per pin.

## 3. Test each channel

```bash
cd $SYNCHRONIZED_LIGHTS_HOME
python py/hardware_controller.py --state flash            # each channel in turn
python py/hardware_controller.py --state on --light 3     # one channel, 0-based
python py/hardware_controller.py --state off
python py/hardware_controller.py --state cylon             # chase, Ctrl-C to stop
```

Other patterns: `fade`, `step`, `dance`, `random_pattern`, plus `--test` for a basic check. `--sleep`, `--flashes` and `--pwm_speed` tune them. `--state cleanup` turns everything off and releases the pins.

With the API running, the web UI's **Devices → Test mode** does the same per relay from a phone. It stops the show while active and exits by itself after `test_mode_timeout_minutes`.

If **all lights are on when they should be off** (and vice versa), flip `active_low_mode`.

## 4. Tune the look (FFT mode)

| Want | Change |
|---|---|
| Fewer, punchier flashes | Raise `[lightshow] attenuate_pct` (20–50), or raise `SD_low`/`SD_high` |
| Busier | Lower `SD_low`/`SD_high` |
| Glow instead of blink (pwm only) | `decay_factor = 0.1` |
| Channel 3 to follow the bass too | `[audio_processing] custom_channel_mapping = 1,2,1,4,5,6,7` |
| Mirror left/right | `custom_channel_mapping = 1,2,3,4,3,2,1` |
| Ignore sub-bass / hiss | Raise `min_frequency` / lower `max_frequency` |
| One prop always on (e.g. a star) | `[lightshow] always_on_channels = 7` (1-based) |
| A prop off for the show | `always_off_channels = 2` (1-based) |
| Lights lag the speakers | `light_delay` (seconds; see the legacy-maths note in [configuration](../configuration.md#light-behaviour-read-from-lightshow)) |

Changing `[audio_processing]` settings makes each song re-analyse on its next play. For designed shows instead of FFT, see the [pattern lab](pattern-lab.md).

## 5. Fading (PWM)

`pin_modes = pwm` fades with software PWM.

- **DC LEDs** (via MOSFETs): the default `pwm_range = 100` works.
- **Incandescent on random-turn-on SSRs:** `pwm_range = 167` (~60 Hz).
- **Zero-cross SSRs:** fading is coarse (try `pwm_range = 500`). Many LED strings with rectifiers just flicker. On/off usually looks better.
- **Mechanical relays:** never use PWM.

## More than ~26 channels

Port expanders (MCP23017 etc.) **don't work in Neo yet**. To add channels:

- Add a second Pi as a [network client](multi-pi.md). It has its own 8+ relays.
- Use [sACN pixels](led-lights.md) or [Nanoleaf](nanoleaf.md) with `EXTEND`, which add channels without GPIO.
