"""Check an sACN LED matrix by eye, without running the show.

Shows a colour in each corner, a letter F (is it upright and not mirrored?),
each row on its own from the top, then each channel's level through the
config's own pattern, then off. Uses the native led_matrix code, so it runs on
the Mac or a Pi without BiblioPixel.

    LED_CONFIG=config/led_grid.cfg LED_IP=<receiver ip> \\
        SYNCHRONIZED_LIGHTS_HOME=$(pwd) python tools/led_matrix_check.py [idle]

LED_CONFIG (default ~/raspberrypi/server/led2.cfg) picks the config,
LED_IP overrides its sacn_address, HOLD sets seconds per step (default 3),
CHANNELS the show channels (default 7).

If the F is wrong, change matrix_start, matrix_direction, matrix_zigzag or
matrix_skip_pixels in the LED config and run it again.

``idle [--seconds 60]`` draws the idle screens the pre/postshow shows between
songs instead: the config's idle_screens, or clock,countdown when blank.
Ctrl-C stops it and turns the grid off. The pattern lab's real-grid panel does
both of these, and mirrors its previews onto the grid.
"""
import argparse
import logging
import os
import sys
import time
from unittest.mock import Mock

sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'py')]

from matrix_check import corners, idle_show, letter_f, one_row, run_check  # noqa: E402,F401

#: Idle screen frames a second (the Pi's pre/postshow ticker runs at 10)
IDLE_FPS = 10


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
    """The wiring check (see matrix_check.run_check)."""
    run_check(led, channels, hold, sleep=sleep)


def run_idle(led, seconds=None, wall=time.time, fps=IDLE_FPS, clock=time.monotonic,
             sleep=time.sleep):
    """Draw the idle screens through ``write_idle``, as the pre/postshow does.

    ``seconds`` None runs until Ctrl-C. Frames follow the clock, not a count.
    """
    show = idle_show(led)
    print(f"idle screens {','.join(s.name for s in show.screens)}, "
          f"{show.dwell:g} s each{'' if seconds else ' (Ctrl-C to stop)'}")
    start = clock()
    period = 1.0 / fps
    while True:
        t = clock() - start
        if seconds is not None and t >= seconds:
            return
        led.write_idle(wall())
        sleep(max(0.0, period - (clock() - start - t)))


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest='mode')
    sub.add_parser('check', help='corners, F, rows and the pattern (the default)')
    idle = sub.add_parser('idle', help='the idle screens between songs')
    idle.add_argument('--seconds', type=float, default=None, help='stop after this long')
    return p.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    logging.basicConfig(level=logging.INFO, format='%(message)s')
    channels = int(os.environ.get('CHANNELS', 7))
    led = load_led(os.environ.get('LED_CONFIG', '~/raspberrypi/server/led2.cfg'), channels,
                   os.environ.get('LED_IP'))
    try:
        if args.mode == 'idle':
            run_idle(led, args.seconds)
        else:
            run(led, channels, float(os.environ.get('HOLD', 3)))
    except KeyboardInterrupt:
        pass
    finally:
        led.all_leds_off()
        led.close()


if __name__ == '__main__':
    main()
