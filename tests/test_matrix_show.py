"""Matrix show files (py/matrix_show.py) and how the show passes song positions to LED grids."""
import json
import logging
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

import hardware_controller
import matrix_show
from matrix_show import MatrixShowError, SongPosition
from outputs.led import LedOutput
from outputs.threaded import ThreadedOutput
from tests.test_led_wiring import make_led, picture
from tests.test_virtual_channels import make_show, sl  # noqa: F401  (fixture)

pytestmark = pytest.mark.unit

W, H = 27, 18
BEATS = [1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0]


def solid(value, width=W, height=H):
    return np.full((height, width, 3), value, dtype=np.uint8)


def cue(**kw):
    values = dict(start=1.0, end=4.0, section="verse", animation="count", step="beat",
                  beats_per_frame=1, fps=8, accent=0)
    values.update(kw)
    return values


def show_dict(cues=None, beats=BEATS, frames=4, width=W, height=H):
    animations = {"count": [solid(10 * (i + 1), width, height) for i in range(frames)]}
    return matrix_show.build(width, height, beats, animations, cues or [cue()])


def make(cues=None, **kw):
    return matrix_show.parse(show_dict(cues, **kw))


def level(frame):
    """The one value a solid frame holds."""
    values = np.unique(frame)
    assert values.size == 1
    return int(values[0])


class TestParse:

    def test_round_trip_bytes_text_and_dict(self):
        data = show_dict()
        for form in (data, json.dumps(data), json.dumps(data).encode()):
            show = matrix_show.parse(form)
            assert (show.width, show.height) == (W, H)
            assert len(show.animations["count"]) == 4
            assert show.cues[0].section == "verse"

    @pytest.mark.parametrize("change, message", [
        (lambda d: d.update(version=2), "version"),
        (lambda d: d.update(width=0), "width"),
        (lambda d: d.update(width=True), "width"),
        (lambda d: d.update(width=100, height=100), "larger"),
        (lambda d: d.update(beats=[2.0, 1.0]), "ascending"),
        (lambda d: d.update(beats=[float("nan")]), "finite"),
        (lambda d: d["animations"].update(count=[]), "at least one frame"),
        (lambda d: d["animations"]["count"].__setitem__(0, "!!"), "base64"),
        (lambda d: d["animations"]["count"].__setitem__(0, "AAAA"), "bytes"),
        (lambda d: d["cues"][0].update(animation="nope"), "unknown animation"),
        (lambda d: d["cues"][0].update(end=0.5), "ends before"),
        (lambda d: d["cues"][0].update(step="bar"), "step"),
        (lambda d: d["cues"][0].update(accent=2), "accent"),
        (lambda d: d["cues"][0].update(fps="8"), "fps"),
        (lambda d: d["cues"].append(cue(start=3.0, end=5.0)), "overlap"),
        (lambda d: d.update(cues={}), "cues"),
    ])
    def test_rejects(self, change, message):
        data = show_dict()
        change(data)
        with pytest.raises(MatrixShowError, match=message):
            matrix_show.parse(data)

    def test_rejects_non_json_and_huge(self):
        with pytest.raises(MatrixShowError, match="JSON"):
            matrix_show.parse(b"not json")
        with pytest.raises(MatrixShowError, match="larger"):
            matrix_show.parse(b" " * (matrix_show.MAX_BYTES + 1))

    def test_too_many_frames(self, monkeypatch):
        monkeypatch.setattr(matrix_show, "MAX_FRAMES", 3)
        with pytest.raises(MatrixShowError, match="frames"):
            make()


class TestFrameAt:

    def test_nothing_outside_cues(self):
        show = make()
        assert show.frame_at(0.5) is None
        assert show.frame_at(4.0) is None       # end is exclusive
        assert show.frame_at(1.0) is not None

    def test_one_frame_per_beat_looping(self):
        show = make()
        got = [level(show.frame_at(t)) for t in (1.0, 1.49, 1.5, 2.0, 2.5, 3.0, 3.6)]
        assert got == [10, 10, 20, 30, 40, 10, 20]

    def test_fractional_and_slow_beats(self):
        half = make([cue(beats_per_frame=0.5)])
        assert [level(half.frame_at(t)) for t in (1.0, 1.25, 1.5, 1.75)] == [10, 20, 30, 40]
        two = make([cue(beats_per_frame=2)])
        assert [level(two.frame_at(t)) for t in (1.0, 1.5, 2.0, 3.0)] == [10, 10, 20, 30]

    def test_cue_starting_between_beats_counts_from_its_start(self):
        show = make([cue(start=1.25)])
        assert level(show.frame_at(1.25)) == 10
        assert level(show.frame_at(1.74)) == 10
        assert level(show.frame_at(1.75)) == 20

    def test_after_the_last_beat_keeps_the_tempo(self):
        show = make([cue(end=6.0)])
        # beats every 0.5 s end at 4.0; 4.5 is one more beat
        assert level(show.frame_at(4.49)) == level(show.frame_at(4.0))
        assert level(show.frame_at(4.5)) != level(show.frame_at(4.0))

    def test_fps_steps(self):
        show = make([cue(step="fps", fps=4)])
        assert [level(show.frame_at(t)) for t in (1.0, 1.24, 1.25, 1.5, 2.0)] == [10, 10, 20, 30, 10]

    def test_beat_mode_without_beats_uses_fps(self):
        show = make([cue(fps=2)], beats=[])
        assert [level(show.frame_at(t)) for t in (1.0, 1.5, 2.0)] == [10, 20, 30]

    def test_accent_full_on_beat_and_dimmed_between(self):
        show = make([cue(accent=0.5)], frames=1)
        assert level(show.frame_at(1.0)) == 10          # on the beat
        assert level(show.frame_at(1.2)) < 10           # fading
        assert level(show.frame_at(1.45)) == 5          # past the fade: half
        assert level(show.frame_at(1.5)) == 10          # next beat

    def test_depends_only_on_song_time(self):
        """10 fps and 40 fps sampling see the same picture at the same moments."""
        show = make([cue(accent=0.4, end=4.0)])
        times = np.arange(40, 160) / 40.0
        fast = {t: show.frame_at(t) for t in times}
        slow = {t: show.frame_at(t) for t in times[::4]}
        for t, frame in slow.items():
            np.testing.assert_array_equal(frame, fast[t])


class TestLoadForSong:

    def write(self, tmp_path, text):
        folder = tmp_path / "seq" / "carol"
        folder.mkdir(parents=True)
        (folder / "matrix.json").write_text(text)

    def test_loads_next_to_variants(self, tmp_path):
        self.write(tmp_path, json.dumps(show_dict()))
        show = matrix_show.load_for_song(str(tmp_path / "seq"), "/music/carol.mp3")
        assert show.width == W

    def test_missing_is_none(self, tmp_path):
        assert matrix_show.load_for_song(str(tmp_path), "/music/carol.mp3") is None
        assert matrix_show.load_for_song("", "/music/carol.mp3") is None

    def test_bad_file_is_logged_and_none(self, tmp_path, caplog):
        self.write(tmp_path, "{broken")
        with caplog.at_level(logging.WARNING):
            assert matrix_show.load_for_song(str(tmp_path / "seq"), "/music/carol.mp3") is None
        assert "not used" in caplog.text

    def test_not_listed_as_a_variant(self, tmp_path):
        import sequence_select
        self.write(tmp_path, json.dumps(show_dict()))
        assert sequence_select.list_variants(str(tmp_path / "seq"), "/music/carol.mp3") == []


def led_in(folder, **settings):
    """make_led in its own folder, so two LEDs in one test don't share a file."""
    folder.mkdir(parents=True, exist_ok=True)
    return make_led(folder, **settings)


def grid_of(led, sender):
    """The last frame sent, as seen from the front."""
    return led.wiring.to_grid(sender.frames[-1])


class TestMatrixLed:

    def test_off_by_default(self, tmp_path):
        led, sender = make_led(tmp_path)
        assert led.wants_position is False

    def test_draws_show_upright_through_the_wiring(self, tmp_path):
        led, sender = make_led(tmp_path, matrix_show="True", matrix_start="bottom_right",
                               matrix_direction="columns", matrix_zigzag="False",
                               matrix_total_pixels=500)
        pic = picture(W, H).astype(np.uint8)
        show = matrix_show.parse(matrix_show.build(W, H, BEATS, {"p": [pic]},
                                                   [cue(animation="p")]))
        led.write_all(np.zeros(7), SongPosition(2.0, show))
        np.testing.assert_array_equal(grid_of(led, sender), pic)
        assert len(sender.frames[-1]) == 500 * 3

    def test_pattern_outside_cues_and_without_position(self, tmp_path):
        on, sent_on = led_in(tmp_path / "a", matrix_show="True")
        off, sent_off = led_in(tmp_path / "b")
        levels = np.linspace(0, 1, 7)
        show = make()
        on.write_all(levels, SongPosition(0.2, show))     # before the cue
        off.write_all(levels)
        assert sent_on.frames[-1] == sent_off.frames[-1]
        on.write_all(levels)                              # pre/postshow: no position
        off.write_all(levels)
        assert sent_on.frames[-1] == sent_off.frames[-1]

    def test_matrix_show_off_ignores_positions(self, tmp_path):
        led, sender = make_led(tmp_path)
        ref, ref_sender = led_in(tmp_path / "ref")
        levels = np.linspace(0, 1, 7)
        led.write_all(levels, SongPosition(2.0, make()))
        ref.write_all(levels)
        assert sender.frames[-1] == ref_sender.frames[-1]

    def test_wrong_size_logs_once_and_plays_pattern(self, tmp_path, caplog):
        led, sender = make_led(tmp_path, matrix_show="True")
        ref, ref_sender = led_in(tmp_path / "ref")
        small = make(width=16, height=16)
        levels = np.linspace(0, 1, 7)
        with caplog.at_level(logging.WARNING):
            for _ in range(3):
                led.write_all(levels, SongPosition(2.0, small))
                ref.write_all(levels)
        assert caplog.text.count("16x16") == 1
        assert sender.frames[-1] == ref_sender.frames[-1]

    def test_max_brightness_applies(self, tmp_path):
        led, sender = make_led(tmp_path, matrix_show="True", max_brightness=50)
        led.write_all(np.zeros(7), SongPosition(1.0, make()))
        # frame value 10 at brightness int(0.5 * 255), truncated like every frame
        assert level(grid_of(led, sender)) == int(10 * 127 / 255.0)

    def test_throttled_frames_still_follow_song_time(self, tmp_path):
        """With update_throttle, the frames that are drawn show their own time."""
        led, sender = make_led(tmp_path, matrix_show="True", update_throttle=3)
        show = make([cue(accent=0.3)])
        times = np.arange(1.0, 3.9, 0.025)
        drawn = []
        for t in times:
            before = len(sender.frames)
            led.write_all(np.zeros(7), SongPosition(float(t), show))
            if len(sender.frames) > before:
                drawn.append(t)
                np.testing.assert_array_equal(grid_of(led, sender), show.frame_at(float(t)))
        assert 0 < len(drawn) < len(times)


class TestOutputsPassPositions:

    POS = SongPosition(1.0, None)
    FRAME = np.zeros(7, dtype="float32")

    def test_led_output_passes_position_only_when_wanted(self):
        grid = SimpleNamespace(write_all=Mock(), wants_position=True)
        out = LedOutput(grid, "MIRROR", 0, 7)
        out.write_frame(self.FRAME, self.POS)
        assert grid.write_all.call_args.args[1] is self.POS
        strip = Mock()      # a Mock's attributes are Mocks, not True
        out = LedOutput(strip, "MIRROR", 0, 7)
        assert out.wants_position is False
        out.write_frame(self.FRAME, self.POS)
        assert len(strip.write_all.call_args.args) == 1

    def test_hardware_passes_position_only_to_outputs_that_want_it(self, monkeypatch):
        monkeypatch.setattr(hardware_controller, "cm", SimpleNamespace(
            hardware=SimpleNamespace(physical_gpio_len=0, gpio_len=7)))
        hc = hardware_controller.Hardware.__new__(hardware_controller.Hardware)
        wants = Mock(wants_position=True)
        plain = Mock()
        hc.outputs = [wants, plain]
        assert hc.wants_position is True
        hc.write_outputs(self.FRAME, self.POS)
        assert wants.write_frame.call_args.args[1] is self.POS
        assert len(plain.write_frame.call_args.args) == 1
        hc.outputs = [plain]
        assert hc.wants_position is False

    def test_set_array_without_position_is_unchanged(self, monkeypatch):
        monkeypatch.setattr(hardware_controller, "cm", SimpleNamespace(
            hardware=SimpleNamespace(physical_gpio_len=0, gpio_len=7)))
        hc = hardware_controller.Hardware.__new__(hardware_controller.Hardware)
        hc.server = False
        hc.channels = []
        hc.write_outputs = Mock()
        hc.set_array(self.FRAME, True)
        hc.write_outputs.assert_called_once_with(self.FRAME)
        hc.set_array(self.FRAME, True, position=self.POS)
        assert hc.write_outputs.call_args.args[1] is self.POS

    def test_threaded_output_keeps_levels_and_position_together(self):
        """Newest wins, but a frame's levels never travel with another frame's position."""
        got = []
        gate = threading.Event()

        class Inner:
            wants_position = True
            max_fps = None

            def write_frame(self, levels, position=None):
                gate.wait(2)
                got.append((float(levels[0]), position.seconds))

        out = ThreadedOutput(Inner())
        assert out.wants_position is True
        for i in range(50):
            out.write_frame(np.full(7, i, dtype="float32"), SongPosition(float(i), None))
        gate.set()
        assert out.flush(5)
        out.close()
        assert got and all(a == b for a, b in got)
        assert got[-1] == (49.0, 49.0)

    def test_threaded_plain_output_gets_one_argument(self):
        inner = Mock(spec=["write_frame", "start", "close"])
        out = ThreadedOutput(inner)
        out.write_frame(self.FRAME, self.POS)
        assert out.flush(5)
        out.close()
        assert len(inner.write_frame.call_args.args) == 1


class TestShowLoop:

    def test_update_lights_passes_position(self, sl, monkeypatch):  # noqa: F811
        show, hc = make_show(sl, monkeypatch, 4, [], sequence_type="csv")
        row = np.array([255, 0, 0, 0], dtype="float32")
        show.update_lights(row)
        assert hc.set_array.call_args.kwargs == {}
        pos = SongPosition(3.0, None)
        show.update_lights(row, pos)
        assert hc.set_array.call_args.kwargs == {"position": pos}

    def test_song_position_allows_for_light_delay(self, sl, monkeypatch):  # noqa: F811
        show, _ = make_show(sl, monkeypatch, 4, [])
        show.matrix_show = object()
        show.light_delay, show.chunk_size, show.sample_rate = 4, 1102, 44100
        pos = show.song_position(44)
        assert pos.seconds == pytest.approx(40 * 1102 / 44100)
        assert pos.show is show.matrix_show
        show.matrix_show = None
        assert show.song_position(44) is None

    def test_load_matrix_show_only_when_an_output_wants_it(self, sl, monkeypatch, tmp_path):  # noqa: F811
        show, hc = make_show(sl, monkeypatch, 4, [])
        folder = tmp_path / "carol"
        folder.mkdir()
        (folder / "matrix.json").write_text(json.dumps(show_dict()))
        monkeypatch.setattr(sl, "cm", SimpleNamespace(
            lightshow=SimpleNamespace(sequences_dir=str(tmp_path))))
        show.song_filename = "/music/carol.mp3"
        hc.wants_position = False
        assert show.load_matrix_show() is None
        hc.wants_position = True
        assert show.load_matrix_show().width == W

    def test_load_matrix_show_never_raises(self, sl, monkeypatch):  # noqa: F811
        show, hc = make_show(sl, monkeypatch, 4, [])
        hc.wants_position = True
        monkeypatch.setattr(sl.matrix_show, "load_for_song", Mock(side_effect=RuntimeError("x")))
        monkeypatch.setattr(sl, "cm", SimpleNamespace(lightshow=SimpleNamespace(sequences_dir="/x")))
        show.song_filename = "/music/carol.mp3"
        assert show.load_matrix_show() is None


class TestMultiprocess:

    def test_proxy_without_attribute_keeps_patterns(self):
        proxy = Mock(spec=["write_all"])
        out = LedOutput(proxy, "MIRROR", 0, 7)
        assert out.wants_position is False

    def test_hardware_warns_when_matrix_show_needs_inline_leds(self, monkeypatch, caplog):
        hc = hardware_controller.Hardware.__new__(hardware_controller.Hardware)
        hc.cm = SimpleNamespace(configs=SimpleNamespace(led_multiprocess=True),
                                led=SimpleNamespace(matrix_show="True"),
                                set_led=Mock())

        class Manager:
            def start(self):
                pass

            def LED(self, config):
                return Mock(spec=["write_all"])

        monkeypatch.setattr(hardware_controller, "LEDManager", Manager)
        hc.led = []
        hc._add_led_output = Mock()
        with caplog.at_level(logging.WARNING):
            hc._add_led("grid.cfg")
        assert "led_multiprocess = False" in caplog.text


def test_led_module_still_builds_matrix_without_the_key(tmp_path):
    import led_matrix
    led, _ = make_led(tmp_path)
    assert isinstance(led, led_matrix.SacnMatrixLed)


class TestPlaySong:
    """The real play_song loop with a matrix show on disk (CSV sequence, light_delay 2)."""

    ROWS = 12
    DELAY = 2

    def run(self, sl, monkeypatch, tmp_path, wants=True):  # noqa: F811
        folder = tmp_path / "seq" / "carol"
        folder.mkdir(parents=True)
        (folder / "matrix.json").write_text(json.dumps(show_dict([cue(start=0.0, end=10.0)])))
        csv = tmp_path / "carol.csv"
        csv.write_text("".join("%d,0,0\n" % (i % 256) for i in range(self.ROWS)))

        hc = Mock(wants_position=wants)
        monkeypatch.setattr(sl, "hc", hc)
        monkeypatch.setattr(sl, "song_tracker", Mock())
        monkeypatch.setattr(sl, "PrePostShow", Mock())
        monkeypatch.setattr(sl, "args", SimpleNamespace(file=None, playlist=None, createcache=False, readcache=False))
        monkeypatch.setattr(sl, "cm", SimpleNamespace(
            get_state=lambda key, default=None: "0", update_state=Mock(), update_states=Mock(),
            refresh_state=Mock(), hardware=SimpleNamespace(gpio_len=3),
            lightshow=SimpleNamespace(sequences_dir=str(tmp_path / "seq"), mode="playlist"),
            custom_sequences=SimpleNamespace(brightness_range=255)))

        chunks = iter([b"x"] * self.ROWS + [b""])
        show = sl.Lightshow.__new__(sl.Lightshow)
        show.get_song = Mock()
        show.load_custom_config = Mock()
        show.network = Mock()
        show.output = lambda data: None
        show.terminal = None
        show.virtual_sources = []
        show.fft_channel_count = 3
        show.cache_found = True
        show.song_filename = "/music/carol.mp3"

        def setup_audio():
            show.music_file = SimpleNamespace(readframes=lambda n: next(chunks))
            show.sequence_type = "csv"
            show.sequence_filename = str(csv)
            show.chunk_size, show.sample_rate, show.light_delay = 1102, 44100, self.DELAY
        show.setup_audio = setup_audio
        show.play_song()
        return hc

    def test_positions_follow_the_rows_shown(self, sl, monkeypatch, tmp_path):  # noqa: F811
        hc = self.run(sl, monkeypatch, tmp_path)
        calls = [c for c in hc.set_array.call_args_list if "position" in c.kwargs]
        # rows 2..11 are played; each shows CSV row (row - light_delay) with that row's time
        assert len(calls) == self.ROWS - self.DELAY
        for shown, c in enumerate(calls):
            assert c.args[0][0] == pytest.approx(shown / 255)
            assert c.kwargs["position"].seconds == pytest.approx(shown * 1102 / 44100)
            assert c.kwargs["position"].show.width == W

    def test_no_grid_wanting_it_means_old_calls(self, sl, monkeypatch, tmp_path):  # noqa: F811
        hc = self.run(sl, monkeypatch, tmp_path, wants=False)
        frames = [c for c in hc.set_array.call_args_list if c.args and len(c.args[0]) == 3
                  and c.args[1] is True]
        assert len(frames) == self.ROWS - self.DELAY
        assert all(c.kwargs == {} for c in frames)
