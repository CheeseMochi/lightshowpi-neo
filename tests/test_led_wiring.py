"""Matrix wiring (led_matrix.Wiring), the injectable sender and tools/led_matrix_check.py."""
import importlib.util
import itertools
import os
from unittest.mock import Mock

import numpy as np
import pytest

import configuration_manager
import led_module
from led_matrix import DIRECTIONS, START_CORNERS, Wiring
from tests.test_led_native import fake_socket, parse_led, sent_frames  # noqa: F401  (fixture)

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SIZES = [(27, 18), (83, 6), (16, 16)]
LAYOUTS = list(itertools.product(START_CORNERS, DIRECTIONS, (True, False)))

pytestmark = pytest.mark.unit


class Recorder:
    """A sender that keeps the frames."""

    def __init__(self):
        self.frames = []

    def send(self, data):
        self.frames.append(bytes(data))

    def close(self):
        pass


def make_led(tmp_path, **settings):
    values = dict(led_configuration="MATRIX", led_channel_configuration="MIRROR",
                  update_throttle=0, max_brightness=100, matrix_width=27, matrix_height=18,
                  matrix_pattern_type="SBARS", led_channel_count=7)
    values.update(settings)
    config = parse_led(tmp_path, **{k: str(v) for k, v in values.items()})
    config.led_count = 7
    sender = Recorder()
    return led_module.Led(config, sender=sender), sender


def picture(width, height):
    """Every pixel a different colour."""
    n = np.arange(width * height).reshape(height, width)
    return np.stack([n % 251, n // 251 + 1, (n * 7) % 253], axis=-1)


class TestWiring:

    @pytest.mark.parametrize("size", SIZES)
    @pytest.mark.parametrize("start,direction,zigzag", LAYOUTS)
    def test_every_position_once_and_back_again(self, size, start, direction, zigzag):
        w, h = size
        wiring = Wiring(w, h, start, direction, zigzag, skip=3, total=w * h + 10)
        assert sorted(wiring.positions.ravel()) == list(range(3, w * h + 3))
        corner = (0 if start.startswith("top") else h - 1, 0 if start.endswith("left") else w - 1)
        assert wiring.positions[corner] == 3
        along = wiring.positions[corner[0]] if direction == "rows" else wiring.positions[:, corner[1]]
        assert sorted(along) == list(range(3, 3 + len(along)))

    def test_small_layouts_by_hand(self):
        assert Wiring(3, 2).positions.tolist() == [[0, 1, 2], [5, 4, 3]]
        assert Wiring(3, 2, zigzag=False).positions.tolist() == [[0, 1, 2], [3, 4, 5]]
        assert Wiring(3, 2, "bottom_left").positions.tolist() == [[5, 4, 3], [0, 1, 2]]
        assert Wiring(3, 2, "top_right").positions.tolist() == [[2, 1, 0], [3, 4, 5]]
        assert Wiring(3, 2, "bottom_right", "columns").positions.tolist() == [[5, 2, 1], [4, 3, 0]]

    @pytest.mark.parametrize("size", SIZES)
    def test_defaults_send_the_drawn_bytes_untouched(self, size):
        wiring = Wiring(*size)
        frame = bytes(size[0] * size[1] * 3)
        assert wiring.identity and wiring.to_string(frame) is frame

    @pytest.mark.parametrize("kwargs,message", [
        ({"start": "middle"}, "matrix_start"), ({"direction": "up"}, "matrix_direction"),
        ({"skip": -1}, "matrix_skip_pixels"), ({"total": 485}, "needs 486"),
        ({"skip": 20, "total": 500}, "needs 506")])
    def test_bad_settings(self, kwargs, message):
        with pytest.raises(ValueError, match=message):
            Wiring(27, 18, **kwargs)


class TestMatrixLed:

    @pytest.mark.parametrize("start,direction,zigzag", LAYOUTS)
    def test_picture_is_upright_whatever_the_wiring(self, tmp_path, start, direction, zigzag):
        led, sender = make_led(tmp_path, matrix_start=start, matrix_direction=direction,
                               matrix_zigzag=zigzag, matrix_skip_pixels=4,
                               matrix_total_pixels=500)
        led.draw_grid(picture(27, 18))
        np.testing.assert_array_equal(led.wiring.to_grid(sender.frames[-1]), picture(27, 18))
        string = np.frombuffer(sender.frames[-1], np.uint8).reshape(-1, 3)
        assert len(string) == 500
        assert not string[:4].any() and not string[490:].any()     # left over: dark

    @pytest.mark.parametrize("pattern", ["SBARS", "MBARS", "CBARS", "PINWHEEL", "CIRCLES"])
    def test_patterns_look_the_same_whatever_the_wiring(self, tmp_path, pattern):
        usual, a = make_led(tmp_path, matrix_pattern_type=pattern)
        other, b = make_led(tmp_path, matrix_pattern_type=pattern, matrix_start="bottom_right",
                            matrix_direction="columns", matrix_total_pixels=500)
        for step in range(5):
            levels = np.linspace(step / 5, 1, 7)
            usual.write_all(levels)
            other.write_all(levels)
        assert a.frames[-1] != b.frames[-1] and any(a.frames[-1])
        np.testing.assert_array_equal(usual.wiring.to_grid(a.frames[-1]),
                                      other.wiring.to_grid(b.frames[-1]))

    def test_settings_allow_comments_and_blank(self, tmp_path):
        led, _ = make_led(tmp_path, matrix_start="Bottom_Left  # by the door", matrix_zigzag="no",
                          matrix_total_pixels="")
        assert led.wiring.positions[17, 0] == 0 and led.wiring.positions[16, 0] == 27

    @pytest.mark.parametrize("key,value", [("matrix_zigzag", "maybe"),
                                           ("matrix_total_pixels", "lots")])
    def test_bad_text_names_the_key(self, tmp_path, key, value):
        with pytest.raises(ValueError, match=key):
            make_led(tmp_path, **{key: value})

    def test_strip_takes_a_sender_too(self, tmp_path):
        led, sender = make_led(tmp_path, led_configuration="STRIP", per_channel=2)
        led.all_leds_on()
        assert led.sender is sender and len(sender.frames[-1]) == 7 * 2 * 3


def test_contrib_grid_template_loads(tmp_path):
    (tmp_path / "defaults.cfg").write_text(open(os.path.join(REPO, "config/defaults.cfg")).read())
    (tmp_path / "grid.cfg").write_text(
        open(os.path.join(REPO, "config/contrib/matrix.led.cfg")).read())
    (tmp_path / "overrides.cfg").write_text("[configs]\nled_config = grid.cfg\n")
    _, leds, errors = configuration_manager.load_channel_config(str(tmp_path), home_dir=REPO)
    assert errors == []
    led = led_module.Led(leds[0]["settings"], sender=Recorder())
    assert (led.w, led.h, led.wiring.total) == (27, 18, 500)
    assert leds[0]["settings"].image_path.startswith(REPO)      # home_dir, not tmp_path


@pytest.fixture
def tool():
    spec = importlib.util.spec_from_file_location(
        "led_matrix_check", os.path.join(REPO, "tools", "led_matrix_check.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_check_tool_reads_a_config_and_sends(tool, fake_socket, monkeypatch):  # noqa: F811
    monkeypatch.setenv("SYNCHRONIZED_LIGHTS_HOME", REPO)
    led = tool.load_led(os.path.join(REPO, "config/contrib/matrix.led.cfg"), 7, "10.0.0.2")
    tool.run(led, 7, 1, sleep=lambda s: None)
    sock = fake_socket.instances[0]
    assert {addr[0] for _, addr in sock.sent} == {"10.0.0.2"}
    assert [(u, len(d)) for u, _, d in sent_frames(sock)[:3]] == [(1, 510), (2, 510), (3, 480)]


def test_check_tool_refuses_a_strip(tool, fake_socket, monkeypatch):  # noqa: F811
    monkeypatch.setenv("SYNCHRONIZED_LIGHTS_HOME", REPO)
    with pytest.raises(SystemExit, match="MATRIX"):
        tool.load_led(os.path.join(REPO, "config/led1.defaults.cfg"), 7, "10.0.0.2")


def test_sbars_fills_rows_from_the_top(tmp_path):
    led, sender = make_led(tmp_path)
    led.write_all(np.ones(7))
    lit = led.wiring.to_grid(sender.frames[-1]).any(axis=(1, 2))
    assert np.flatnonzero(lit).tolist() == list(range(7))


def test_check_tool_steps(tool, tmp_path, capsys):
    led, sender = make_led(tmp_path, matrix_start="top_right", matrix_total_pixels=500)
    tool.run(led, 7, 1, sleep=lambda s: None)
    grids = [led.wiring.to_grid(f) for f in sender.frames]
    assert grids[0][0, 0].tolist() == [255, 0, 0] and grids[0][17, 26].tolist() == [255] * 3
    f = grids[1][:, :, 0] > 0
    assert f[0, 0] and f[17, 0] and f[0, 14] and not f[17, 14]   # stem left, bar on top
    assert [int(np.flatnonzero(g.any(axis=(1, 2)))[0]) for g in grids[2:20]] == list(range(18))
    assert not grids[-1].any()
    assert "18 rows" in capsys.readouterr().out


# --- led_matrix_check idle mode ----------------------------------------------

class FakeClock:
    """A clock that only moves when the tool sleeps."""

    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += max(seconds, 0.001)


def test_check_tool_idle_defaults_to_clock_and_countdown(tool, tmp_path, capsys):
    led, sender = make_led(tmp_path)
    assert led.idle_show is None                    # idle_screens blank in the config
    clock = FakeClock()
    wall = 1765800000.0                             # 2025-12-15: the countdown is on
    tool.run_idle(led, seconds=1.0, wall=lambda: wall + clock.now, clock=clock,
                  sleep=clock.sleep, fps=4)
    assert [s.name for s in led.idle_show.screens] == ["clock", "countdown"]
    assert len(sender.frames) == 4
    assert led.wiring.to_grid(sender.frames[-1]).any()
    assert "clock,countdown" in capsys.readouterr().out


def test_check_tool_idle_uses_the_configs_screens(tool, tmp_path):
    led, sender = make_led(tmp_path, idle_screens="clock", idle_dwell=5)
    clock = FakeClock()
    tool.run_idle(led, seconds=0.5, clock=clock, sleep=clock.sleep, fps=4)
    assert [s.name for s in led.idle_show.screens] == ["clock"]
    assert len(sender.frames) == 2


def test_check_tool_turns_the_grid_off_on_ctrl_c(tool, monkeypatch):
    led = Mock()
    monkeypatch.setattr(tool, "load_led", lambda *a: led)
    monkeypatch.setattr(tool, "run_idle", Mock(side_effect=KeyboardInterrupt))
    tool.main(["idle"])
    led.all_leds_off.assert_called_once_with()
    led.close.assert_called_once_with()
