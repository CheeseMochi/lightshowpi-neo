# Hardware

What you need to run LightShowPi Neo, and what works today.

## At a glance

| Part | Required? | Notes |
|------|-----------|-------|
| Raspberry Pi 3, 4 or 5 | Yes | 64-bit Raspberry Pi OS (Bookworm or Trixie). Pi 1, Pi 2 and Pi Zero models are not supported. |
| microSD card (16 GB+) or USB SSD | Yes | Music and the logs live here. A good A1/A2 card or an SSD survives a season better. |
| Official power supply | Yes | Pi 4: 5 V 3 A. Pi 5: 5 V 5 A (27 W). Undervoltage causes audio glitches and random reboots. |
| Relay board (solid-state recommended) | For mains lights | Driven straight from the Raspberry Pi GPIO header. |
| Audio output | For playlist mode | 3.5 mm jack (Pi 3/4), HDMI, or a USB sound card (needed on the Pi 5, which has no jack). |
| Amplifier/speakers or FM transmitter | For an audience | Neo has no built-in FM; use an external FM transmitter fed from the audio out. |
| Pixel controller (e.g. ESPixelStick) | For addressable LEDs | Speaks sACN/E1.31 over the network. |
| Nanoleaf Essentials lights | Optional | Driven over Wi-Fi. |
| Push buttons + an outlet relay | Optional | Skip, repeat and audio on/off for visitors. |
| Extra Pis | Optional | Network clients that mirror or extend the show. |

## Raspberry Pi

- **Pi 3, 4, 5** all work as server or client. GPIO uses `lgpio`, which finds the right GPIO chip automatically (the Pi 5's header chip is `pinctrl-rp1`). Override the chip with `LSP_GPIOCHIP=<n>` if detection fails.
- **RAM:** 1 GB is enough for the show; 2 GB+ is more comfortable if the API, web UI and Cloudflare tunnel also run.
- **Cooling:** a heatsink or the Pi 5 active cooler. The show runs for hours, and throttling causes audio stutter.
- **Network:** Ethernet is the most reliable for sACN pixels and multi-Pi shows. Wi-Fi works; use unicast addresses (see [Multi-Pi shows](howto/multi-pi.md)).

## Relays for mains (120/230 V) lights

Each show channel switches one relay, and each relay switches one outlet or string of lights.

**Solid-state relays (SSRs)** are recommended:

- They switch silently and don't wear out, so they can flicker hundreds of times a song.
- Zero-cross SSRs (most common) switch only at the AC zero crossing. That is fine for on/off shows, but `pwm` fading looks flickery on many LED strings.
- They handle less current. Common SSR boards (e.g. Omron G3MB-202P modules) are rated about 2 A per channel: plenty for LED strings, but a few incandescent strands can exceed it. Check the rating and add up the watts per channel (amps = watts ÷ volts).
- Most SSR boards are **active high**: the default `active_low_mode = no` is right.

**Mechanical relays** work but:

- They click and wear out. Never use `pin_modes = pwm` with them, and expect a busy song to switch each relay thousands of times a night.
- They handle more current, typically 10 A per channel on common boards, so incandescent strands and inflatables are fine.
- Most cheap mechanical boards are **active low**: set `active_low_mode = yes` (one value, or one per channel).
- The pattern lab's `--relays mechanical` preset enforces minimum on/off times (0.20/0.15 s) so sequences don't chatter.

**Wiring the relay board to the Pi**

- Relay inputs go to the GPIO pins in `gpio_pins` (see the pin table below), plus a common ground.
- Power the relay board's coil/logic side from its own 5 V supply if it draws more than a few hundred mA. Many 8-channel boards have a `JD-VCC` jumper for this.
- The Pi's GPIO pins are 3.3 V and source very little current. Boards built for 5 V logic usually still trigger from 3.3 V; if a channel won't switch, check the board's input spec.

> **Safety:** relays switch mains voltage. Use an enclosed relay board, fused outlets, GFCI/RCD protection for outdoor circuits, and wire it unplugged. If you aren't confident with mains wiring, use pre-built SSR outlet boxes.

## GPIO pin numbering (read this)

`[hardware] gpio_pins` uses **WiringPi numbers** (0, 1, 2, …), kept for compatibility with original LightShowPi configs. The adapter translates them to BCM GPIO numbers. **`[buttons]` pins use BCM numbers.** They are different numbering schemes on the same header.

| WiringPi (`gpio_pins`) | BCM GPIO | Physical pin | Notes |
|---|---|---|---|
| 0 | 17 | 11 | |
| 1 | 18 | 12 | |
| 2 | 27 | 13 | |
| 3 | 22 | 15 | |
| 4 | 23 | 16 | |
| 5 | 24 | 18 | |
| 6 | 25 | 22 | |
| 7 | 4 | 7 | |
| 8 | 2 | 3 | I2C SDA |
| 9 | 3 | 5 | I2C SCL |
| 10 | 8 | 24 | SPI CE0 (the default `[buttons] outlet_relay_pin` is BCM 8) |
| 11 | 7 | 26 | SPI CE1 |
| 12 | 10 | 19 | SPI MOSI |
| 13 | 9 | 21 | SPI MISO |
| 14 | 11 | 23 | SPI SCLK |
| 15 | 14 | 8 | UART TX |
| 16 | 15 | 10 | UART RX |
| 21 | 5 | 29 | |
| 22 | 6 | 31 | |
| 23 | 13 | 33 | |
| 24 | 19 | 35 | |
| 25 | 26 | 37 | the default `[buttons] audio_toggle_pin` is BCM 26 |
| 26 | 12 | 32 | |
| 27 | 16 | 36 | |
| 28 | 20 | 38 | the default `[buttons] repeat_pin` is BCM 20 |
| 29 | 21 | 40 | the default `[buttons] skip_pin` is BCM 21 |

The default `gpio_pins = 0,1,2,3,4,5,6,7` uses physical pins 11, 12, 13, 15, 16, 18, 22 and 7. Ground is on physical pins 6, 9, 14, 20, 25, 30, 34 and 39. The full header is at [pinout.xyz](https://pinout.xyz) (it shows BCM and WiringPi numbers).

Before you wire buttons, check that none of their BCM pins is also a light channel: for example, WiringPi 28 *is* BCM 20.

## Audio

- **Pi 3/4:** the 3.5 mm jack works but is noisy. A USB sound card or a DAC HAT sounds much better.
- **Pi 5:** has no analog jack. Use a USB sound card, a DAC HAT or HDMI audio.
- Pick the device with `[lightshow] audio_out_card` (list them with `aplay -L | grep sysdefault` or `tools/cards.sh`).
- **Audio-in mode** (lights follow a live source) needs a USB sound card with a line or mic input.
- **Headless Pi with no audio device?** Load the ALSA loopback (`sudo modprobe snd-aloop`). The bench Pis use this to pace playback.

## Addressable LEDs (pixels)

Neo drives pixels **over the network with sACN (E1.31)**. The Pi sends DMX universes to a pixel controller, which drives the strip.

- **Works natively:** `led_connection = SACN` with `STRIP` or `MATRIX`. Tested with ESPixelStick (ESP8266/ESP32) controllers. Any E1.31 receiver should work (Falcon, Kulp, WLED with E1.31 on).
- **Does not work in Neo:** `SPI` (pixels wired straight to the Pi's SPI pins) and `SERIAL` (AllPixel, Arduino over USB). Both need BiblioPixel, which can't be installed on Neo's Python. Use an sACN controller instead.
- The controller sets the pixel type (WS2811, WS2812B, …) and the colour order; `strip_type` is ignored for sACN.
- Power the pixels from their own supply, sized at about 60 mA per pixel at full white (less with `max_brightness`). Share ground between the supply and the controller only, never through the Pi.

See [Add LED lights](howto/led-lights.md).

## Nanoleaf

Nanoleaf **Essentials** lights (for example the NL73K3 Permanent Outdoor Lights) are driven over Wi-Fi using Nanoleaf's local streaming API. The Pi and the lights must be on the same network. Wi-Fi limits the useful frame rate to about 10 fps. See [Add Nanoleaf lights](howto/nanoleaf.md).

## Buttons

Momentary push buttons wired between a BCM GPIO pin and ground (the button manager uses the internal pull-ups). Optional: a relay on `outlet_relay_pin` that switches the speakers/amplifier on and off. See [Add buttons](howto/buttons.md).

## What doesn't work yet

These appear in older LightShowPi docs and in `config/contrib/`, but **don't work in Neo today**:

| Hardware | Status |
|---|---|
| Port expanders: MCP23017, MCP23008, MCP23016, MCP23S17, MCP23S08, PCF8574, 74HC595 (`[hardware] devices`) | The setup functions are placeholders: they log a warning and the expander pins (65+) are never driven. Use a second Pi as a network client, or pixels, for more channels. |
| PiGlow (`piglow = True`) | Untested, legacy. |
| SPI or USB-serial pixel strips | Need BiblioPixel (not installable). Use sACN. |
| Built-in FM transmitter (PiFM) | Removed. Use an external FM transmitter. |
| Pi 1, Pi 2, Pi Zero models | Not supported. |
