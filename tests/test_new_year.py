"""The New Year's show: pictures from the clock (new_year.py), the path to every
light (write_scene) and the runner (new_year_show.py)."""
import datetime
import os
import shutil
import subprocess
import sys
import time
import types
from unittest.mock import Mock

import numpy as np
import pytest

import new_year_show
from new_year import NewYearShow
from outputs.base import Output
from outputs.led import LedOutput
from outputs.threaded import ThreadedOutput
from tests.test_led_native import parse_led
from tests.test_led_wiring import Recorder, make_led
from tests.test_prepostshow_leds import make_hc

pytestmark = pytest.mark.unit

MIDNIGHT = datetime.datetime(2027, 1, 1).timestamp()
SIZES = [(28, 18), (27, 18)]
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def show(length=300):
    return NewYearShow(MIDNIGHT, 2027, length)


class TestPictures:
    @pytest.mark.parametrize("width,height", SIZES + [(16, 16), (8, 8), (83, 6)])
    def test_every_moment_draws_on_any_grid(self, width, height):
        s = show(60)
        for t in np.arange(-70, 62, 0.37):
            frame = s.grid(width, height, MIDNIGHT + t)
            assert frame.shape == (height, width, 3) and frame.dtype == np.uint8

    def test_hours_away(self):
        assert show().grid(28, 18, MIDNIGHT - 5400).any()

    @pytest.mark.parametrize("width,height", SIZES)
    def test_digits_change_on_the_second(self, width, height):
        """The 1 shows right up to midnight, then the greeting."""
        s = show()
        side = slice(width // 5 + 4, None)             # right of the ball
        def digits(t):
            return s.grid(width, height, MIDNIGHT + t)[:, side].any(axis=-1)
        assert (digits(-0.99) == digits(-0.01)).all()
        assert (digits(-1.01) != digits(-0.99)).any()
        assert (digits(-0.01) != digits(0.0)).any()

    @pytest.mark.parametrize("width,height", SIZES)
    def test_big_digits_and_greeting_fit(self, width, height):
        s = show()
        for t in (-59.5, -9.5, -8.5, -3.5):
            frame = s.grid(width, height, MIDNIGHT + t)
            assert not frame[:, -1].any()
        lit = s.grid(width, height, MIDNIGHT).any(axis=-1)
        cols = np.where(lit.any(axis=0))[0]
        assert cols[-1] - cols[0] + 1 == 26             # HAPPY, whole

    def test_ball_reaches_the_bottom_at_midnight(self):
        s = show()
        def bottom(t):
            frame = s.grid(28, 18, MIDNIGHT + t)
            return np.where((frame[:, 6].astype(int).sum(axis=-1) > 0))[0].max()
        assert bottom(-59.9) < 9
        assert bottom(-0.01) == 17

    def test_fireworks_stay_within_a_small_power_budget(self):
        """The grid runs on one supply: never near all-white, sparse on average."""
        s = show()
        loads = [s.grid(28, 18, MIDNIGHT + t).mean() / 255 for t in np.arange(-60, 300, 0.1)]
        assert max(loads) < 0.35
        assert np.mean(loads) < 0.12

    def test_same_time_same_picture_whatever_came_before(self):
        a, b = show(), show()
        a.grid(28, 18, MIDNIGHT + 3)
        now = MIDNIGHT + 40.2
        assert (a.grid(28, 18, now) == b.grid(28, 18, now)).all()
        assert (a.strip(90, now) == b.strip(90, now)).all()

    def test_dark_when_done(self):
        s = show(60)
        end = MIDNIGHT + 60
        assert s.done(end) and not s.done(end - 0.01)
        assert not s.grid(28, 18, end).any()
        assert not s.strip(90, end).any()
        assert not s.levels(7, end).any()
        assert all(b.at + b.life <= 60 + 1e-6 for b in s.bursts)

    @pytest.mark.parametrize("count", [1, 6, 36, 90, 5000])
    def test_strips_of_any_length(self, count):
        s = show()
        for t in (-600, -30, -5.5, 0, 1.2, 100):
            frame = s.strip(count, MIDNIGHT + t)
            assert frame.shape == (count, 3)
            assert frame.any() or t == 100      # one LED may miss a burst


class TestRelays:
    def test_on_then_a_blink_a_second_then_fireworks(self):
        s = show()
        assert s.levels(7, MIDNIGHT - 300).all()
        assert not s.levels(7, MIDNIGHT - 9.9).any()
        assert s.levels(7, MIDNIGHT - 9.5).all()
        assert s.levels(7, MIDNIGHT + 0.5).all()
        burst = s.bursts[5]
        assert s.levels(7, MIDNIGHT + burst.at + 0.1).any()

    def test_no_channel_flashes_faster_than_3_a_second(self):
        s = show()
        rows = np.array([s.levels(7, MIDNIGHT + t) for t in np.arange(-12, 300, 0.05)]) > 0.5
        for channel in rows.T:
            on = np.where(~channel[:-1] & channel[1:])[0] * 0.05
            for start in on:
                assert ((on >= start) & (on < start + 1)).sum() <= 3


class TestEveryLight:
    def test_grid_draws_the_picture_at_max_brightness(self, tmp_path):
        led, sender = make_led(tmp_path, matrix_width=28, max_brightness=50)
        now = MIDNIGHT - 5.5
        led.write_scene(show(), now)
        sent = led.wiring.to_grid(sender.frames[-1])
        want = (show().grid(28, 18, now) * (127 / 255.0)).astype(np.uint8)
        assert (sent == want).all()

    def test_countdown_uses_idle_brightness_and_fireworks_do_not(self, tmp_path):
        led, sender = make_led(tmp_path, matrix_width=28, max_brightness=50, idle_brightness=80)
        for now, level in ((MIDNIGHT - 5.5, 204), (MIDNIGHT + 10, 127)):
            led.write_scene(show(), now)
            want = (show().grid(28, 18, now) * (level / 255.0)).astype(np.uint8)
            assert (led.wiring.to_grid(sender.frames[-1]) == want).all()

    def make_strip(self, tmp_path, sender):
        import led_module
        config = parse_led(tmp_path, led_configuration="STRIP", pattern_type="GROUP",
                           led_channel_configuration="MIRROR", max_brightness="50",
                           led_channel_count="7", per_channel="10")
        config.led_count = 7
        return led_module.Led(config, sender=sender)

    def test_strip_covers_every_led_of_the_device_not_one_group(self, tmp_path):
        sender = Recorder()
        sender.leds = 75
        led = self.make_strip(tmp_path, sender)
        led.write_scene(show(), MIDNIGHT)
        want = (show().strip(75, MIDNIGHT) * (127 / 255.0)).astype(np.uint8)
        assert sender.frames[-1] == want.tobytes()

    def test_strip_before_the_device_has_connected(self, tmp_path):
        sender = Recorder()
        sender.leds = None
        led = self.make_strip(tmp_path, sender)
        led.write_scene(show(), MIDNIGHT)
        assert len(sender.frames[-1]) == 3 * led.led_count

    def test_threaded_output_passes_the_scene_on(self):
        led = Mock()
        out = ThreadedOutput(LedOutput(led, "MIRROR", 7, 7))
        scene = object()
        out.write_scene(scene, 12.5)
        assert out.flush(2)
        led.write_scene.assert_called_once_with(scene, 12.5)
        out.close()

    def test_led_without_scenes_is_skipped(self):
        LedOutput(types.SimpleNamespace(), "MIRROR", 7, 7).write_scene(show(), MIDNIGHT)

    def test_hardware_sets_relays_with_overrides_and_draws_outputs(self, monkeypatch):
        bad, good = Mock(spec=Output), Mock(spec=Output)
        bad.write_scene.side_effect = RuntimeError("gone")
        hc = make_hc(monkeypatch, [bad, good])
        hc.server, hc.broadcast = True, Mock()
        s = show()
        hc.write_scene(s, MIDNIGHT - 100)
        for channel in hc.channels:
            channel.set_action.assert_called_once_with(True, 1.0)
        sent = hc.broadcast.call_args.args[0]
        assert list(sent.array) == [1, 1, 1] and sent.use_overrides is True
        good.write_scene.assert_called_once_with(s, MIDNIGHT - 100)
        good.write_frame.assert_not_called()


class TestRunner:
    @pytest.mark.parametrize("now,year", [
        ((2026, 12, 31, 23, 50), 2027),
        ((2027, 1, 1, 0, 2), 2027),         # started late: join the fireworks
        ((2027, 1, 1, 0, 6), 2028),
    ])
    def test_next_midnight(self, now, year):
        midnight = new_year_show.next_midnight(datetime.datetime(*now).timestamp(), 300)
        assert midnight == datetime.datetime(year, 1, 1).timestamp()
        assert new_year_show.coming_year(midnight) == year

    def test_rehearsal_shows_the_coming_year(self):
        now = datetime.datetime(2026, 12, 31, 15, 0).timestamp()
        assert new_year_show.coming_year(now + 75) == 2027

    def test_run_follows_the_clock_to_the_end(self):
        t = [MIDNIGHT - 1.0]
        hc = Mock()
        def sleep(seconds):
            t[0] += max(seconds, 0.05)
        new_year_show.run(hc, show(5), clock=lambda: t[0], sleep=sleep)
        times = [c.args[1] for c in hc.write_scene.call_args_list]
        assert times[0] == MIDNIGHT - 1.0 and MIDNIGHT + 4.8 < times[-1] < MIDNIGHT + 5

    def test_refuses_out_of_season(self, monkeypatch, capsys):
        monkeypatch.setenv("SYNCHRONIZED_LIGHTS_HOME", REPO)
        monkeypatch.setattr(new_year_show.time, "time",
                            lambda: datetime.datetime(2026, 7, 4).timestamp())
        assert new_year_show.main([]) == 1
        assert "--rehearse" in capsys.readouterr().out


class TestSong:
    def test_relay_goes_off_then_on_to_restart_its_timer(self):
        cm, sleep = Mock(), Mock()
        new_year_show.switch_audio_on(cm, sleep)
        assert [c.args for c in cm.update_state.call_args_list] == \
            [("audio_on", "0"), ("audio_on", "1")]
        assert 0 < sleep.call_args.args[0] < new_year_show.RELAY_LEAD_S

    def device(self, monkeypatch, written, fail=False):
        def pcm(*args, **kwargs):
            if fail:
                raise OSError("no card")
            return types.SimpleNamespace(write=lambda d: written.append((time.time(), len(d))))
        monkeypatch.setitem(sys.modules, "alsaaudio", types.SimpleNamespace(
            PCM=pcm, PCM_PLAYBACK=0, PCM_NORMAL=0, PCM_FORMAT_S16_LE=0))

    def test_starts_at_midnight_after_the_relay(self, monkeypatch):
        written, relay = [], []
        self.device(monkeypatch, written)
        song = new_year_show.Song(os.path.join(REPO, "tests/fixtures/test_tone.wav"), "default",
                                  on_start=lambda: relay.append(time.time()))
        assert song.open() and song.duration > 0
        midnight = time.time() + 0.4
        song.start(midnight)
        song._thread.join(10)
        assert relay[0] < midnight <= written[0][0] < midnight + 0.3
        assert len({size for _, size in written}) == 1      # whole periods only

    def test_missing_file_is_silent(self, caplog):
        assert new_year_show.Song("/no/such/song.mp3", "default").open() is False
        assert "No sound" in caplog.text

    def test_broken_sound_card_is_silent(self, monkeypatch, caplog):
        self.device(monkeypatch, [], fail=True)
        song = new_year_show.Song(os.path.join(REPO, "tests/fixtures/test_tone.wav"), "default")
        assert song.open()
        song.start(time.time())
        song._thread.join(5)
        assert "no card" in caplog.text

    def test_stop_while_waiting(self, monkeypatch):
        written = []
        self.device(monkeypatch, written)
        song = new_year_show.Song(os.path.join(REPO, "tests/fixtures/test_tone.wav"), "default")
        assert song.open()
        song.start(time.time() + 60)
        song.stop()
        assert not song._thread.is_alive() and written == []


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_start_script_is_valid_and_executable():
    path = os.path.join(REPO, "bin", "start_new_year_show")
    assert os.access(path, os.X_OK)
    assert subprocess.run(["bash", "-n", path]).returncode == 0
