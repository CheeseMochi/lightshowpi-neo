"""Check an sACN LED matrix by eye, without running the show.

Shows a colour in each corner, a letter F (is it upright and not mirrored?),
each row on its own from the top, then each channel's level through the
config's own pattern, then off. Uses the native led_matrix code, so it runs on
the Mac or a Pi without BiblioPixel.

    LED_CONFIG=config/led_grid.cfg LED_IP=<receiver ip> \\
        SYNCHRONIZED_LIGHTS_HOME=$(pwd) python tools/led_matrix_check.py

LED_CONFIG (default ~/raspberrypi/server/led2.cfg) picks the config,
LED_IP overrides its sacn_address, HOLD sets seconds per step (default 3),
CHANNELS the show channels (default 7).

If the F is wrong, change matrix_start, matrix_direction, matrix_zigzag or
matrix_skip_pixels in the LED config and run it again.
"""
import logging
import os
import sys
import time
from unittest.mock import Mock

import numpy as np

sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'py')]

F = ("#####",
     "#....",
     "####.",
     "#....",
     "#....",
     "#....")


def corners(height, width):
    """Red top left, green top right, blue bottom left, white bottom right."""
    grid = np.zeros((height, width, 3), dtype=int)
    grid[0, 0], grid[0, -1] = (255, 0, 0), (0, 255, 0)
    grid[-1, 0], grid[-1, -1] = (0, 0, 255), (255, 255, 255)
    return grid


def letter_f(height, width):
    """A white F in the top left, as big as fits (cut off on tiny grids)."""
    grid = np.zeros((height, width, 3), dtype=int)
    shape = np.array([[c == "#" for c in row] for row in F])
    size = max(1, min(height // shape.shape[0], width // shape.shape[1]))
    shape = shape.repeat(size, axis=0).repeat(size, axis=1)[:height, :width]
    grid[:shape.shape[0], :shape.shape[1]][shape] = 255
    return grid


def one_row(height, width, row):
    grid = np.zeros((height, width, 3), dtype=int)
    grid[row] = 255
    return grid


def load_led(path, channels, address=None):
    """The matrix driver for an LED config file."""
    import configuration_manager
    import led_matrix
    import led_module
    path = os.path.abspath(os.path.expanduser(path))
    c = configuration_manager.Configuration.__new__(configuration_manager.Configuration)
    c.config_dir = os.path.dirname(path) + '/'
    c.home_dir = os.environ['SYNCHRONIZED_LIGHTS_HOME']
    c.hardware = Mock()
    c.hardware.get.return_value = channels
    c.set_led(config_file=os.path.basename(path))
    if address:
        c.led.sacn_address = address
    led = led_module.Led(c.led)
    if not isinstance(led, led_matrix.SacnMatrixLed):
        raise SystemExit(f"{path} is not led_configuration = MATRIX")
    return led


def run(led, channels, hold, sleep=time.sleep):
    size = (led.h, led.w)
    led.skip = 0                                # every step must show
    print('1) corners: red top left, green top right, blue bottom left, white bottom right')
    led.draw_grid(corners(*size))
    sleep(hold)
    print('2) a white F, upright and not mirrored')
    led.draw_grid(letter_f(*size))
    sleep(hold)
    print(f'3) each of the {led.h} rows on its own, from the top')
    for row in range(led.h):
        led.draw_grid(one_row(*size, row))
        sleep(hold / 6)
    print(f"4) {','.join(led.patterns)}: all {channels} channels growing")
    for step in range(1, 21):
        led.write_now(np.full(channels, step / 20))
        sleep(hold / 6)
    print('5) off')
    led.all_leds_off()


def main():
    logging.basicConfig(level=logging.INFO, format='%(message)s')
    channels = int(os.environ.get('CHANNELS', 7))
    led = load_led(os.environ.get('LED_CONFIG', '~/raspberrypi/server/led2.cfg'), channels,
                   os.environ.get('LED_IP'))
    run(led, channels, float(os.environ.get('HOLD', 3)))


if __name__ == '__main__':
    main()
