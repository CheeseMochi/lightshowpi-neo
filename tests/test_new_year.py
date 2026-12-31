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


class FakeCm:
    """The shared state file and sound card setting, in memory."""

    def __init__(self, **state):
        self.state = dict(state)
        self.log = []
        self.lightshow = types.SimpleNamespace(audio_out_card="")

    def refresh_state(self):
        pass

    def get_state(self, name, default=""):
        return self.state.get(name, default)

    def update_state(self, name, value):
        self.update_states({name: value})

    def update_states(self, values):
        self.state.update(values)
        self.log.append((time.time(), dict(values)))


class FakeTrack:
    channels, rate, duration = 2, 44100, 1.0

    def __init__(self, path, pieces=100000):
        self.path, self.pieces = path, pieces

    def chunks(self):
        return iter([self.path] * self.pieces)

    def close(self):
        pass


def wait_for(condition, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        if condition():
            return True
        time.sleep(0.005)
    return False


class TestPlayer:
    """Buttons play the playlist; the state keys are what a press writes."""

    @pytest.fixture
    def rig(self, monkeypatch):
        written = []            # (time, path) for every piece sent to the card
        open_cards = []

        class Pcm:
            def __init__(self, *args, **kwargs):
                assert not open_cards, "two sounds at once"
                open_cards.append(self)

            def write(self, chunk):
                written.append((time.time(), chunk))
                time.sleep(0.002)

            def close(self):
                open_cards.remove(self)

        monkeypatch.setitem(sys.modules, "alsaaudio", types.SimpleNamespace(
            PCM=Pcm, PCM_PLAYBACK=0, PCM_NORMAL=0, PCM_FORMAT_S16_LE=0))
        monkeypatch.setattr(new_year_show, "open_track", FakeTrack)
        monkeypatch.setattr(new_year_show, "ONE_PRESS_S", 0.05)
        monkeypatch.setattr(new_year_show, "POLL_S", 0.005)
        monkeypatch.setattr(new_year_show, "QUIET_S", 0.3)
        monkeypatch.setattr(new_year_show, "RELAY_LEAD_S", 0.15)
        players = []

        def start(seconds=60, songs=("a", "b"), song=None, lead=0.0, **state):
            cm = FakeCm(**state)
            player = new_year_show.Player(cm, time.time() + seconds,
                                          [(s.upper(), s) for s in songs], song,
                                          lead=lead)
            players.append(player)
            player.start()
            assert wait_for(lambda: cm.log)
            return cm, player
        yield types.SimpleNamespace(start=start, written=written)
        for player in players:
            player.stop()
            assert not player._thread.is_alive()

    @staticmethod
    def playing(rig):
        return rig.written[-1][1] if rig.written else None

    def test_silent_until_a_press_even_if_the_speakers_were_on(self, rig):
        cm, _ = rig.start(audio_on="1", play_now="-1")
        time.sleep(0.1)
        assert rig.written == [] and cm.state["audio_on"] == "0"

    @pytest.mark.parametrize("press", [{"audio_on": "1"}, {"play_now": "-1"},
                                       {"audio_on": "1", "play_now": "-1"}])
    def test_any_press_starts_the_first_song(self, rig, press):
        cm, _ = rig.start()
        for key, value in press.items():
            cm.update_state(key, value)
        assert wait_for(lambda: self.playing(rig) == "a")
        time.sleep(0.1)
        assert {path for _, path in rig.written} == {"a"}       # one press, no skip
        assert cm.state["audio_on"] == "1" and cm.state["play_now"] == "0"
        assert cm.state["song_title"] == "A"

    def test_skip_goes_to_the_next_song_and_wraps(self, rig):
        cm, player = rig.start()
        cm.update_state("play_now", "-1")
        for song in ("a", "b", "a"):
            assert wait_for(lambda: self.playing(rig) == song)
            time.sleep(0.08)
            cm.update_state("play_now", "-1")
        assert wait_for(lambda: self.playing(rig) == "b")
        assert player._thread.is_alive()

    def test_speakers_off_stops_the_music_and_a_press_starts_it_again(self, rig):
        cm, _ = rig.start()
        cm.update_state("audio_on", "1")
        assert wait_for(lambda: self.playing(rig) == "a")
        cm.update_state("audio_on", "0")
        time.sleep(0.05)
        count = len(rig.written)
        time.sleep(0.05)
        assert len(rig.written) == count
        cm.update_state("audio_on", "1")
        assert wait_for(lambda: self.playing(rig) == "b")

    def test_songs_follow_each_other(self, rig, monkeypatch):
        monkeypatch.setattr(new_year_show, "open_track", lambda p: FakeTrack(p, pieces=5))
        cm, _ = rig.start()
        cm.update_state("audio_on", "1")
        assert wait_for(lambda: len(rig.written) >= 15)
        assert [p for _, p in rig.written[:15]] == ["a"] * 5 + ["b"] * 5 + ["a"] * 5

    def test_bad_songs_are_skipped_and_a_bad_playlist_gives_up(self, rig, monkeypatch):
        monkeypatch.setattr(new_year_show, "open_track",
                            lambda p: FakeTrack(p) if p == "good" else None)
        cm, _ = rig.start(songs=("bad", "good"))
        cm.update_state("play_now", "-1")
        assert wait_for(lambda: self.playing(rig) == "good")
        cm2, _ = rig.start(songs=("bad", "bad"))
        cm2.update_state("audio_on", "1")
        assert wait_for(lambda: cm2.state["audio_on"] == "0")

    def test_no_playlist_ignores_presses(self, rig):
        cm, player = rig.start(songs=())
        cm.update_state("play_now", "-1")
        assert wait_for(lambda: cm.state["play_now"] == "0")
        assert rig.written == [] and player._thread.is_alive()

    def test_music_stops_before_midnight_and_the_song_starts_on_it(self, rig):
        cm, player = rig.start(0.8, song=FakeTrack("song"))
        cm.update_state("audio_on", "1")
        assert wait_for(lambda: self.playing(rig) == "song")
        first = next(t for t, path in rig.written if path == "song")
        last = max(t for t, path in rig.written if path == "a")
        assert last < player.song_at - 0.2
        assert player.song_at <= first < player.song_at + 0.2
        # The relay goes off and on, which restarts its auto-shutoff timer
        relay = [v["audio_on"] for t, v in cm.log if "audio_on" in v and t > last]
        assert relay[0] == "0" and "1" in relay

    def test_the_song_can_start_before_midnight(self, rig):
        midnight = time.time() + 1.2
        cm, _ = rig.start(1.2, song=FakeTrack("song"), lead=0.5)
        cm.update_state("audio_on", "1")
        assert wait_for(lambda: self.playing(rig) == "song")
        first = next(t for t, path in rig.written if path == "song")
        last = max(t for t, path in rig.written if path == "a")
        assert midnight - 0.5 <= first < midnight - 0.3
        assert last < first - 0.2                       # still quiet before it
        relay_on = max(t for t, v in cm.log if v.get("audio_on") == "1" and t < first - 0.05)
        assert relay_on > last

    def test_a_press_in_the_last_seconds_does_not_cost_the_song(self, rig):
        cm, player = rig.start(0.4, song=FakeTrack("song"))
        assert wait_for(lambda: cm.state.get("audio_on") == "1")
        cm.update_states({"audio_on": "0", "play_now": "-1"})
        assert wait_for(lambda: self.playing(rig) == "song")
        time.sleep(0.1)
        assert self.playing(rig) == "song"

    def test_skipping_the_midnight_song_plays_the_playlist(self, rig):
        cm, _ = rig.start(0.1, song=FakeTrack("song"))
        assert wait_for(lambda: self.playing(rig) == "song")
        cm.update_state("play_now", "-1")
        assert wait_for(lambda: self.playing(rig) == "a")

    def test_after_the_midnight_song_the_next_press_plays(self, rig):
        cm, _ = rig.start(0.1, song=FakeTrack("song", pieces=5))
        assert wait_for(lambda: self.playing(rig) == "song" and cm.state["audio_on"] == "0")
        cm.update_state("audio_on", "1")
        assert wait_for(lambda: self.playing(rig) == "a")

    def test_without_a_midnight_song_the_music_carries_on(self, rig):
        cm, player = rig.start(0.3)
        cm.update_state("audio_on", "1")
        assert wait_for(lambda: rig.written and rig.written[-1][0] > player.song_at + 0.1)
        assert cm.state["audio_on"] == "1"


class TestSoundFiles:
    def test_track_is_read_in_whole_periods(self):
        track = new_year_show.open_track(os.path.join(REPO, "tests/fixtures/test_tone.wav"))
        sizes = {len(chunk) for chunk in track.chunks()}
        track.close()
        assert track.duration > 0
        assert sizes == {new_year_show.CHUNK_FRAMES * 2 * track.channels}

    def test_missing_file_is_logged(self, caplog):
        assert new_year_show.open_track("/no/such/song.mp3") is None
        assert "Can't play" in caplog.text

    def test_playlist_paths(self, tmp_path):
        path = tmp_path / "party.playlist"
        path.write_text("One\t$SYNCHRONIZED_LIGHTS_HOME/music/one.mp3\nTwo\t/x/two.mp3\n")
        assert new_year_show.read_songs(str(path), "/home/me") == \
            [("One", "/home/me/music/one.mp3"), ("Two", "/x/two.mp3")]
        assert new_year_show.read_songs(str(tmp_path / "none"), "/") == []
        assert new_year_show.read_songs(None, "/") == []

    def test_broken_sound_card_never_ends_the_thread(self, monkeypatch, caplog):
        def pcm(*args, **kwargs):
            raise OSError("no card")
        monkeypatch.setitem(sys.modules, "alsaaudio", types.SimpleNamespace(
            PCM=pcm, PCM_PLAYBACK=0, PCM_NORMAL=0, PCM_FORMAT_S16_LE=0))
        monkeypatch.setattr(new_year_show, "open_track", FakeTrack)
        cm = FakeCm()
        player = new_year_show.Player(cm, time.time() + 60, [("A", "a")])
        player.start()
        assert wait_for(lambda: cm.log)
        cm.update_state("audio_on", "1")
        assert wait_for(lambda: "no card" in caplog.text)
        assert player._thread.is_alive()
        player.stop()
        assert not player._thread.is_alive()


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_start_script_is_valid_and_executable():
    path = os.path.join(REPO, "bin", "start_new_year_show")
    assert os.access(path, os.X_OK)
    assert subprocess.run(["bash", "-n", path]).returncode == 0
