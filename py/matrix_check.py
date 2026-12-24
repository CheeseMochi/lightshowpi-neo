"""Test pictures for an LED grid, drawn on the real lights.

The wiring check shows a colour in each corner, a letter F (is it upright and
not mirrored?), each row on its own from the top, then each channel's level
through the config's own pattern, then off. Used by tools/led_matrix_check.py
and the pattern lab's real-grid panel, with any ``SacnMatrixLed``.

Imports only the standard library and numpy.
"""
import time

import numpy as np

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
    """Row ``row`` white, the rest dark."""
    grid = np.zeros((height, width, 3), dtype=int)
    grid[row] = 255
    return grid


def run_check(led, channels, hold, sleep=time.sleep, say=print):
    """Draw the wiring check on ``led``, ``hold`` seconds for the long steps.

    ``sleep`` may raise to stop part way (the lab's Stop button does).
    ``say`` gets a line as each step starts.
    """
    size = (led.h, led.w)
    led.skip = 0                                # every step must show
    say('1) corners: red top left, green top right, blue bottom left, white bottom right')
    led.draw_grid(corners(*size))
    sleep(hold)
    say('2) a white F, upright and not mirrored')
    led.draw_grid(letter_f(*size))
    sleep(hold)
    say(f'3) each of the {led.h} rows on its own, from the top')
    for row in range(led.h):
        led.draw_grid(one_row(*size, row))
        sleep(hold / 6)
    say(f"4) {','.join(led.patterns)}: all {channels} channels growing")
    for step in range(1, 21):
        led.write_now(np.full(channels, step / 20))
        sleep(hold / 6)
    say('5) off')
    led.all_leds_off()


#: What the "next" idle screen names when no show is running
SAMPLE_SONG = "Jingle Bell Rock"


def idle_show(led, say=print):
    """The grid's idle screens: its config's ``idle_screens``, else clock and countdown.

    No show is running, so the ``next`` screen gets a sample song name."""
    import matrix_idle
    if led.idle_show is None:
        say('idle_screens is blank in this config: showing clock,countdown')
        led.idle_show = matrix_idle.IdleShow(
            led.w, led.h, [matrix_idle.ClockScreen(), matrix_idle.CountdownScreen()])
    led.idle_show.set_next_song(SAMPLE_SONG)
    return led.idle_show
