"""Idle screens on LED grids between songs (py/matrix_idle.py and its plumbing).

A grid with ``idle_screens`` set rotates through clock/countdown screens
while a pre/postshow runs. Those frames must not fight the relay mirror,
must not turn song matrix shows on, and the grid must be dark afterwards.
"""
import datetime
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

import matrix_idle
from matrix_idle import Big, ClockScreen, CountdownScreen, IdleShow
from matrix_show import SongPosition
from outputs.led import LedOutput
from outputs.threaded import ThreadedOutput
from prepostshow import PrePostShow
from tests.test_led_wiring import make_led
from tests.test_matrix_show import make
from tests.test_prepostshow_leds import frames, make_hc, script  # noqa: F401  (fixture)

pytestmark = pytest.mark.unit

W, H = 27, 18


def at(*args):
    """Epoch seconds for a local date and time."""
    return time.mktime(datetime.datetime(*args).timetuple())


def lit(frame):
    return frame.any(axis=-1)


# ---------------------------------------------------------------------------
# Text
# ---------------------------------------------------------------------------

class TestText:
    def test_glyphs_are_upright(self):
        """'T' has its bar on the top row and its stem down the middle column."""
        grid = np.zeros((6, 3, 3), dtype=np.uint8)
        matrix_idle.draw_text(grid, "T", 0, 0, (1, 1, 1))
        assert lit(grid)[0].tolist() == [True, True, True]
        assert lit(grid)[1:5, 1].all()
        assert not lit(grid)[1:5, 0].any() and not lit(grid)[1:5, 2].any()

    def test_width(self):
        assert matrix_idle.text_width("") == 0
        assert matrix_idle.text_width("A") == 3
        assert matrix_idle.text_width("TO XMAS") == 27     # fits the grid exactly

    def test_off_grid_pixels_are_dropped(self):
        grid = np.zeros((4, 5, 3), dtype=np.uint8)
        matrix_idle.draw_text(grid, "WIDE TEXT", -2, -1, (9, 9, 9))   # no IndexError
        assert lit(grid).any()

    def test_unknown_characters_draw_a_block(self):
        assert matrix_idle.glyph("é") == matrix_idle.led_font.UNDEF

    def test_lines_are_centred(self):
        grid = matrix_idle.draw_lines(W, H, ["I"])
        cols = np.where(lit(grid).any(axis=0))[0]
        rows = np.where(lit(grid).any(axis=1))[0]
        assert cols.min() + cols.max() == W - 1
        assert 6 <= rows.min() and rows.max() <= 11

    def test_three_lines_fill_the_grid(self):
        grid = matrix_idle.draw_lines(W, H, ["MMM", "MMM", "MMM"])
        rows = np.where(lit(grid).any(axis=1))[0].tolist()
        assert rows == [1, 2, 3, 4, 5, 7, 8, 9, 10, 11, 13, 14, 15, 16, 17]

    def test_big_line_uses_bold_digits(self):
        """A Big line is 7 rows of 2-pixel strokes; the same text small is 5 rows."""
        big = matrix_idle.draw_lines(W, H, [Big("8")])
        small = matrix_idle.draw_lines(W, H, ["8"])
        assert lit(big).any(axis=1).sum() == 7
        assert lit(small).any(axis=1).sum() == 5
        assert lit(big).sum() > 1.5 * lit(small).sum()
        assert matrix_idle.line_width(Big("12:05")) == 26
        assert Big("7:42") == "7:42"                    # compares as text

    def test_big_falls_back_to_small_for_letters(self):
        np.testing.assert_array_equal(matrix_idle.draw_lines(W, H, [Big("PM")]),
                                      matrix_idle.draw_lines(W, H, ["PM"]))

    def test_short_of_rows_small_lines_keep_their_gap(self):
        """Big + two small lines need 19 rows; the spare row goes between the
        small lines, so their letters don't run together."""
        grid = matrix_idle.draw_lines(W, H, [Big("11"), "DAYS", "TO XMAS"])
        rows = lit(grid).any(axis=1).tolist()
        assert rows[:12] == [True] * 12                 # number, then DAYS touching it
        assert rows[12] is False                        # the gap
        assert rows[13:] == [True] * 5


# ---------------------------------------------------------------------------
# Screens
# ---------------------------------------------------------------------------

class TestClock:
    @pytest.mark.parametrize("when,lines", [
        ((2026, 12, 12, 19, 42), ["7:42", "PM"]),
        ((2026, 12, 1, 0, 5), ["12:05", "AM"]),
        ((2026, 11, 30, 12, 0), ["12:00", "PM"]),
    ])
    def test_lines(self, when, lines):
        got = ClockScreen().lines(at(*when))
        assert got == lines
        assert isinstance(got[0], Big)                  # the time in bold digits

    def test_every_line_fits(self):
        widest = max(matrix_idle.line_width(line)
                     for line in ClockScreen().lines(at(2026, 12, 22, 22, 58)))
        assert widest <= 27


class TestCountdown:
    def test_days(self):
        lines = CountdownScreen().lines(at(2026, 12, 12, 19, 42))
        assert lines == ["12", "DAYS", "TO XMAS"]
        assert isinstance(lines[0], Big)

    def test_one_day(self):
        assert CountdownScreen().lines(at(2026, 12, 23, 23, 0))[:2] == ["1", "DAY"]

    def test_last_day_counts_hours_then_minutes(self):
        screen = CountdownScreen()
        assert screen.lines(at(2026, 12, 24, 22, 5)) == ["1", "HOUR", "TO XMAS"]
        assert screen.lines(at(2026, 12, 24, 20, 5)) == ["3", "HOURS", "TO XMAS"]
        assert screen.lines(at(2026, 12, 24, 23, 18)) == ["42", "MINS", "TO XMAS"]
        assert screen.lines(at(2026, 12, 24, 23, 59, 30)) == ["1", "MIN", "TO XMAS"]

    def test_on_the_day(self):
        screen = CountdownScreen()
        assert screen.lines(at(2026, 12, 25, 18, 0)) == ["MERRY", "XMAS"]
        assert screen.active(at(2026, 12, 25, 23, 59))

    def test_leaves_the_rotation_after_the_day(self):
        assert not CountdownScreen().active(at(2026, 12, 26, 0, 0))

    def test_other_date_and_label(self):
        screen = CountdownScreen(1, 1, "NEW")
        # this year's 01-01 has passed, so it is over and out of the rotation
        assert screen.lines(at(2026, 12, 30, 20, 30)) == ["MERRY", "NEW"]
        assert not screen.active(at(2026, 12, 30, 20, 30))
        screen = CountdownScreen(12, 31, "NYE")
        assert screen.lines(at(2026, 12, 29, 20, 30)) == ["1", "DAY", "TO NYE"]
        assert screen.lines(at(2026, 12, 30, 20, 30)) == ["3", "HOURS", "TO NYE"]

    def test_every_line_fits(self):
        for when in [(2026, 9, 17, 0, 1), (2026, 12, 1, 0, 0), (2026, 12, 24, 0, 1),
                     (2026, 12, 25, 1, 0)]:
            for line in CountdownScreen().lines(at(*when)):
                assert matrix_idle.line_width(line) <= 27, line

    def test_joins_the_rotation_99_days_before(self):
        screen = CountdownScreen()
        assert screen.lines(at(2026, 9, 17, 0, 1))[:2] == ["98", "DAYS"]
        assert screen.active(at(2026, 9, 17, 0, 1))
        assert not screen.active(at(2026, 9, 16, 23, 59))
        assert not screen.active(at(2026, 1, 5, 19, 0))     # January: next Christmas is far off


class TestIdleShow:
    def show(self, dwell=10):
        return IdleShow(W, H, [ClockScreen(), CountdownScreen()], dwell)

    def test_rotates_every_dwell(self):
        show = self.show()
        start = at(2026, 12, 12, 19, 0)        # a multiple of 10 s
        names = [show.screen_at(start + t).name for t in (0, 9.9, 10, 19.9, 20)]
        assert names == ["clock", "clock", "countdown", "countdown", "clock"]

    def test_frame_is_the_screen_drawn(self):
        show = self.show()
        now = at(2026, 12, 12, 19, 42)
        expected = matrix_idle.draw_lines(W, H, show.screen_at(now).lines(now))
        np.testing.assert_array_equal(show.frame_at(now), expected)
        assert show.frame_at(now).shape == (H, W, 3)

    def test_expired_countdown_leaves_clock_only(self):
        show = self.show()
        after = at(2026, 12, 28, 19, 0)
        assert {show.screen_at(after + t).name for t in range(0, 60, 5)} == {"clock"}

    def test_nothing_active_is_dark(self):
        show = IdleShow(W, H, [CountdownScreen()])
        assert not show.frame_at(at(2026, 12, 28, 19, 0)).any()

    def test_dwell_has_a_floor(self):
        assert IdleShow(W, H, [ClockScreen()], 0).dwell == matrix_idle.MIN_DWELL


class TestFromConfig:
    def config(self, **kw):
        values = dict(idle_screens="", idle_dwell="", idle_countdown_date="",
                      idle_countdown_label="")
        values.update(kw)
        return SimpleNamespace(**values)

    def test_blank_is_off(self):
        assert matrix_idle.from_config(self.config(), W, H) is None
        assert matrix_idle.from_config(SimpleNamespace(), W, H) is None   # older LED file

    def test_screens_in_order_with_defaults(self):
        show = matrix_idle.from_config(self.config(idle_screens="countdown, Clock"), W, H)
        assert [s.name for s in show.screens] == ["countdown", "clock"]
        assert show.dwell == 10.0
        countdown = show.screens[0]
        assert (countdown.month, countdown.day, countdown.label) == (12, 25, "XMAS")

    def test_settings(self):
        show = matrix_idle.from_config(self.config(
            idle_screens="countdown", idle_dwell="7.5", idle_countdown_date="01-01",
            idle_countdown_label="new"), W, H)
        assert show.dwell == 7.5
        assert (show.screens[0].month, show.screens[0].day, show.screens[0].label) == \
            (1, 1, "NEW")

    def test_bad_values_warn_and_fall_back(self, caplog):
        show = matrix_idle.from_config(self.config(
            idle_screens="clock,fireplace", idle_dwell="soon",
            idle_countdown_date="25/12"), W, H)
        assert [s.name for s in show.screens] == ["clock"]
        assert show.dwell == 10.0
        assert "fireplace" in caplog.text and "soon" in caplog.text
        show = matrix_idle.from_config(self.config(
            idle_screens="countdown", idle_countdown_date="25/12"), W, H)
        assert (show.screens[0].month, show.screens[0].day) == (12, 25)
        assert "25/12" in caplog.text

    def test_feb_29_is_refused(self, caplog):
        """It isn't a date every year, and the screen must not raise on every frame."""
        show = matrix_idle.from_config(self.config(
            idle_screens="countdown", idle_countdown_date="02-29"), W, H)
        assert (show.screens[0].month, show.screens[0].day) == (12, 25)
        assert "02-29" in caplog.text

    @pytest.mark.parametrize("value,level", [
        ("", None), ("60", 153), ("100", 255), ("12.5", 31),
        ("0", None), ("150", None), ("bright", None)])
    def test_idle_brightness(self, value, level):
        assert matrix_idle.brightness_from_config(self.config(idle_brightness=value)) == level

    def test_only_unknown_names_is_off(self):
        assert matrix_idle.from_config(self.config(idle_screens="fireplace"), W, H) is None


# ---------------------------------------------------------------------------
# The LED grid and its outputs
# ---------------------------------------------------------------------------

class TestMatrixLed:
    def test_off_by_default(self, tmp_path):
        led, _ = make_led(tmp_path)
        assert led.wants_idle is False
        assert led.idle_show is None

    def test_draws_upright_through_the_wiring(self, tmp_path):
        led, sender = make_led(tmp_path, idle_screens="clock,countdown",
                               matrix_start="bottom_right", matrix_direction="columns",
                               matrix_zigzag="False", matrix_total_pixels=500)
        assert led.wants_idle is True
        now = at(2026, 12, 12, 19, 42)
        led.write_idle(now)
        np.testing.assert_array_equal(led.wiring.to_grid(sender.frames[-1]),
                                      led.idle_show.frame_at(now))

    def test_idle_does_not_turn_song_shows_on(self, tmp_path):
        """idle_screens with matrix_show off: a song's matrix.json is not played."""
        (tmp_path / "idle").mkdir()
        (tmp_path / "ref").mkdir()
        led, sender = make_led(tmp_path / "idle", idle_screens="clock")
        assert led.wants_position is False
        ref, ref_sender = make_led(tmp_path / "ref")
        levels = np.linspace(0, 1, 7)
        led.write_all(levels, SongPosition(2.0, make()))
        ref.write_all(levels)
        assert sender.frames[-1] == ref_sender.frames[-1]

    def test_idle_brightness_for_idle_frames_only(self, tmp_path):
        """Text runs at idle_brightness; patterns stay at max_brightness."""
        led, sender = make_led(tmp_path, idle_screens="clock", max_brightness=20,
                               idle_brightness=60)
        now = at(2026, 12, 12, 19, 42)
        led.write_idle(now)
        frame = led.idle_show.frame_at(now).astype(int)
        np.testing.assert_array_equal(led.wiring.to_grid(sender.frames[-1]),
                                      (frame * (153 / 255.0)).astype(np.uint8))
        assert led.led.strip.brightness == int(0.2 * 255)     # back for the patterns
        led.write_all(np.ones(7))
        assert max(sender.frames[-1]) <= 51

    def test_blank_idle_brightness_uses_max_brightness(self, tmp_path):
        led, sender = make_led(tmp_path, idle_screens="clock", max_brightness=20)
        assert led.idle_level is None
        led.write_idle(at(2026, 12, 12, 19, 42))
        assert 0 < max(sender.frames[-1]) <= 51

    def test_throttle_does_not_delay_idle_frames(self, tmp_path):
        led, sender = make_led(tmp_path, idle_screens="clock", update_throttle=5)
        for n in range(3):
            led.write_idle(at(2026, 12, 12, 19, 42) + n)
        assert len(sender.frames) == 3


class TestOutputs:
    def test_led_output(self):
        grid = SimpleNamespace(write_idle=Mock(), wants_idle=True)
        out = LedOutput(grid, "MIRROR", 0, 7)
        assert out.wants_idle is True
        out.write_idle(5.0)
        grid.write_idle.assert_called_once_with(5.0)

    def test_led_output_without_idle(self):
        strip = Mock()          # a Mock's wants_idle is a Mock, not True
        out = LedOutput(strip, "MIRROR", 0, 7)
        assert out.wants_idle is False
        out.write_idle(5.0)
        strip.write_idle.assert_not_called()

    def test_threaded_output_passes_idle_on(self):
        inner = Mock(wants_idle=True, wants_position=False, max_fps=None, latency_s=0.0)
        out = ThreadedOutput(inner)
        assert out.wants_idle is True
        out.start()
        try:
            out.write_idle(7.0)
            assert out.flush(2.0)
        finally:
            out.close()
        inner.write_idle.assert_called_once_with(7.0)

    def test_threaded_off_after_idle_wins(self):
        """Lights-off posted after an idle frame is what the grid ends on."""
        inner = Mock(wants_idle=True, wants_position=False, max_fps=None, latency_s=0.0)
        gate = threading.Event()
        inner.start.side_effect = lambda: gate.wait(2.0)     # hold the worker
        out = ThreadedOutput(inner)
        out.start()
        try:
            out.write_idle(1.0)
            out.all_off()
            gate.set()
            assert out.flush(2.0)
        finally:
            out.close()
        inner.write_idle.assert_not_called()
        inner.all_off.assert_called_once_with()


# ---------------------------------------------------------------------------
# Hardware: the ticker
# ---------------------------------------------------------------------------

def idle_output():
    return Mock(wants_idle=True)


def plain_output():
    out = Mock()
    out.wants_idle = False
    return out


def last_command(output):
    """The last call an output got, not counting flush (which only waits)."""
    return [c[0] for c in output.method_calls if c[0] != "flush"][-1]


def test_stop_flushes_threaded_grids(monkeypatch):
    grid = idle_output()
    hc = make_hc(monkeypatch, [grid])
    hc.start_idle(fps=200)
    hc.stop_idle()
    assert [c[0] for c in grid.method_calls[-2:]] == ["all_off", "flush"]


def wait_for(condition, timeout=2.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.01)
    return False


class TestHardwareIdle:
    def test_no_idle_outputs_starts_nothing(self, monkeypatch):
        hc = make_hc(monkeypatch, [plain_output()])
        assert hc.start_idle() is False
        assert hc.__dict__.get("_idle_thread") is None
        hc.stop_idle()          # safe without a start

    def test_ticks_with_the_clock(self, monkeypatch):
        grid = idle_output()
        hc = make_hc(monkeypatch, [grid])
        assert hc.start_idle(clock=lambda: 123.0, fps=200)
        try:
            assert wait_for(lambda: grid.write_idle.call_count >= 3)
        finally:
            hc.stop_idle()
        assert {c.args for c in grid.write_idle.call_args_list} == {(123.0,)}

    def test_mirror_skips_the_grid_but_not_the_rest(self, monkeypatch):
        grid, leaf = idle_output(), plain_output()
        hc = make_hc(monkeypatch, [grid, leaf])
        hc.start_idle(fps=200)
        try:
            hc.set_prepostshow_leds("mirror")
            hc.turn_off_lights()
            hc.turn_on_light(0)
            hc.set_light(2, True, 0.5)
            hc.turn_on_lights()
            hc.write_outputs(np.zeros(3))
        finally:
            hc.stop_idle()
        # turn_off_lights, two changes, turn_on_lights: each channel mirrored
        assert frames(leaf)[3:5] == [[1.0, 0, 0], [1.0, 0, 0.5]]
        assert frames(leaf)[-1] == [1.0, 1.0, 1.0]
        leaf.all_off.assert_called_once_with()
        leaf.all_on.assert_called_once_with()
        grid.write_frame_now.assert_not_called()
        grid.write_frame.assert_not_called()
        grid.all_on.assert_not_called()

    def test_restore_does_not_release_the_grid(self, monkeypatch):
        grid, leaf = idle_output(), plain_output()
        hc = make_hc(monkeypatch, [grid, leaf])
        hc.start_idle(fps=200)
        try:
            hc.set_prepostshow_leds("restore")
        finally:
            hc.stop_idle()
        leaf.release.assert_called_once_with()
        grid.release.assert_not_called()

    def test_stop_turns_the_grid_off_last(self, monkeypatch):
        grid = idle_output()
        hc = make_hc(monkeypatch, [grid])
        hc.start_idle(fps=200)
        assert wait_for(lambda: grid.write_idle.called)
        hc.stop_idle()
        assert last_command(grid) == "all_off"
        count = grid.write_idle.call_count
        time.sleep(0.05)
        assert grid.write_idle.call_count == count       # the ticker has stopped
        hc.turn_off_lights()                             # and the grid is back
        assert grid.all_off.call_count == 2

    def test_a_failing_grid_is_logged_once_and_keeps_ticking(self, monkeypatch, caplog):
        grid = idle_output()
        grid.write_idle.side_effect = RuntimeError("receiver gone")
        hc = make_hc(monkeypatch, [grid])
        hc.start_idle(fps=200)
        try:
            assert wait_for(lambda: grid.write_idle.call_count >= 3)
        finally:
            hc.stop_idle()
        assert caplog.text.count("receiver gone") == 1

    def test_clean_up_stops_idle_before_lights_off(self, monkeypatch):
        grid = idle_output()
        hc = make_hc(monkeypatch, [grid])
        hc.network = Mock()
        hc.set_pins_as_inputs = Mock()
        hc.start_idle(fps=200)
        assert wait_for(lambda: grid.write_idle.called)
        hc.clean_up()
        names = [c[0] for c in grid.method_calls]
        assert names[-2:] == ["all_off", "close"]
        assert "write_idle" not in names[names.index("all_off"):]


# ---------------------------------------------------------------------------
# PrePostShow
# ---------------------------------------------------------------------------

class TestPrePostShow:
    def test_postshow_shows_idle_and_leaves_the_grid_dark(self, monkeypatch, script):
        grid, leaf = idle_output(), plain_output()
        hc = make_hc(monkeypatch, [grid, leaf], lightshow={"postshow": script})
        hc.cm.load_state = Mock()
        hc.cm.get_state = Mock(return_value="0")
        started = []
        real_start = hc.start_idle
        hc.start_idle = lambda: started.append(real_start(fps=200))
        assert PrePostShow("postshow", hc).execute() == PrePostShow.done
        assert started == [True]
        assert frames(leaf)[-1] == [0, 0, 1.0]           # the Nanoleaf still mirrors
        grid.write_frame_now.assert_not_called()
        assert last_command(grid) == "all_off"     # dark once the postshow ends
        assert hc.__dict__.get("_idle_thread") is None

    def test_play_now_interrupt_stops_idle(self, monkeypatch):
        grid = idle_output()
        transitions = {"transitions": [{"type": "on", "duration": 5}]}
        hc = make_hc(monkeypatch, [grid], lightshow={"postshow": transitions})
        hc.cm.load_state = Mock()
        hc.cm.get_state = Mock(return_value="1")         # play now requested
        assert PrePostShow("postshow", hc).execute() == PrePostShow.play_now_interrupt
        assert hc.__dict__.get("_idle_thread") is None
        assert last_command(grid) == "all_off"

    def test_no_show_configured_starts_no_idle(self, monkeypatch):
        grid = idle_output()
        hc = make_hc(monkeypatch, [grid], lightshow={"postshow": None})
        PrePostShow("postshow", hc).execute()
        grid.write_idle.assert_not_called()
        assert "_idle_thread" not in hc.__dict__


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

class TestConfigKeys:
    def test_led_config_reads_idle_keys(self, tmp_path):
        led, _ = make_led(tmp_path, idle_screens="countdown", idle_dwell="12",
                          idle_countdown_date="12-24", idle_countdown_label="EVE")
        assert led.led_config.idle_screens == "countdown"
        assert (led.idle_show.dwell, led.idle_show.screens[0].label) == (12.0, "EVE")

    def test_older_led_file_without_keys_is_off(self, tmp_path):
        led, _ = make_led(tmp_path)
        assert led.led_config.idle_screens == ""


# ---------------------------------------------------------------------------
# The real chain: LED grid -> LedOutput -> ThreadedOutput -> Hardware ticker
# ---------------------------------------------------------------------------

class TestEndToEnd:
    def test_clock_reaches_the_grid_and_it_ends_dark(self, monkeypatch, tmp_path):
        led, sender = make_led(tmp_path, idle_screens="clock")
        output = ThreadedOutput(LedOutput(led, "MIRROR", 0, 3))
        hc = make_hc(monkeypatch, [output])
        now = at(2026, 12, 12, 19, 42)
        output.start()
        try:
            assert hc.start_idle(clock=lambda: now, fps=100) is True
            assert wait_for(lambda: len(sender.frames) >= 2)
            np.testing.assert_array_equal(led.wiring.to_grid(sender.frames[-1]),
                                          led.idle_show.frame_at(now))
            hc.stop_idle()
            assert not any(sender.frames[-1])           # dark, and already sent
        finally:
            output.close()
