"""pattern_type = GROUP: a group of coloured lights repeated along an LED strip.

Pure pattern logic (led_group), the sACN strip drawing it at strip_pixels,
and the config keys (with fallbacks for LED files written before GROUP).
Nanoleaf tiling is covered in test_led_nanoleaf.py.
"""
import configparser
import os
import shutil

import numpy as np
import pytest

import configuration_manager
import led_group
import led_module
from led_group import BeatDetector, GroupPattern, member_levels, parse_colors, tile

pytestmark = pytest.mark.unit

REPO_CONFIG = os.path.join(os.path.dirname(__file__), "..", "config")
RED, WHITE, GREEN = (255, 0, 0), (255, 255, 255), (0, 255, 0)


class Clock:
    """A settable monotonic clock."""

    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


# ---------------------------------------------------------------------------
# colours
# ---------------------------------------------------------------------------

class TestParseColors:
    def test_blank_is_red_white_green(self):
        assert parse_colors("") == [RED, WHITE, GREEN]
        assert parse_colors(None) == [RED, WHITE, GREEN]

    def test_names_and_rgb(self):
        assert parse_colors("Red / 255,255,255 / green") == [RED, WHITE, GREEN]

    def test_semicolon_separator_and_spaces(self):
        assert parse_colors(" 1, 2, 3 ; gold ") == [(1, 2, 3), (255, 215, 0)]

    @pytest.mark.parametrize("text", ["purpleish", "1,2", "1,2,300", "a,b,c"])
    def test_bad_entry(self, text):
        with pytest.raises(ValueError, match="group_colors"):
            parse_colors(text)


# ---------------------------------------------------------------------------
# sharing channels out over the members
# ---------------------------------------------------------------------------

class TestMemberLevels:
    def test_same_count_is_one_to_one(self):
        np.testing.assert_allclose(member_levels([0.1, 0.5, 0.9], 3), [0.1, 0.5, 0.9])

    def test_fewer_members_take_loudest_of_their_share(self):
        # 7 channels over 3 members: [0,1] [2,3] [4,5,6]
        levels = [0.2, 0.6, 0.1, 0.3, 0.0, 0.9, 0.4]
        np.testing.assert_allclose(member_levels(levels, 3), [0.6, 0.3, 0.9])

    def test_more_members_share_channels(self):
        np.testing.assert_allclose(member_levels([0.2, 0.8], 4), [0.2, 0.2, 0.8, 0.8])

    def test_no_channels(self):
        np.testing.assert_allclose(member_levels([], 3), [0, 0, 0])


# ---------------------------------------------------------------------------
# beats
# ---------------------------------------------------------------------------

class TestBeatDetector:
    def feed(self, det, clock, frames, dt=0.05):
        beats = []
        for levels in frames:
            beats.append(det.update(levels))
            clock.t += dt
        return beats

    def test_bass_hit_is_a_beat_and_sustain_is_not(self):
        clock = Clock()
        det = BeatDetector(min_step=0.25, clock=clock)
        quiet, hit = [0.1, 0.5, 0.5, 0.5], [0.9, 0.5, 0.5, 0.5]
        beats = self.feed(det, clock, [quiet] * 10 + [hit] * 10)
        assert beats[10] is True
        assert not any(beats[:10]) and not any(beats[11:])

    def test_min_step_skips_fast_hits(self):
        clock = Clock()
        det = BeatDetector(min_step=0.25, rise=0.15, clock=clock)
        # hits every 0.1 s: only every third (0.3 s apart) can count
        frames = ([[0.0]] * 5 + [[1.0], [0.0]]) + ([[1.0], [0.0]] * 6)
        beats = self.feed(det, clock, frames, dt=0.05)
        times = [i * 0.05 for i, b in enumerate(beats) if b]
        assert len(times) >= 2
        assert all(b - a >= 0.25 - 1e-9 for a, b in zip(times, times[1:]))

    def test_only_bass_channels_count(self):
        clock = Clock()
        det = BeatDetector(clock=clock)
        beats = self.feed(det, clock, [[0.0, 0.0, 0.0, 0.0]] * 5 + [[0.0, 0.0, 0.0, 1.0]])
        assert not any(beats)

    def test_empty_levels(self):
        assert BeatDetector(clock=Clock()).update([]) is False


# ---------------------------------------------------------------------------
# the pattern
# ---------------------------------------------------------------------------

class TestGroupPattern:
    def test_freq_scales_each_member_colour(self):
        g = GroupPattern(3, pixels=2, mode="FREQ", colors=[RED, WHITE, GREEN])
        px = g.frame([1.0, 0.5, 0.0])
        assert px.shape == (6, 3)
        assert px.tolist() == [list(RED)] * 2 + [[127, 127, 127]] * 2 + [[0, 0, 0]] * 2

    def test_colours_repeat_when_fewer_than_members(self):
        g = GroupPattern(4, colors=[RED, GREEN])
        assert g.all_on().tolist() == [list(RED), list(GREEN), list(RED), list(GREEN)]

    def test_levels_are_clipped(self):
        g = GroupPattern(1, colors=[RED])
        assert g.frame([2.0]).tolist() == [list(RED)]

    @pytest.mark.parametrize("size,expected", [
        (1, [0, 0, 0]), (2, [0, 1, 0, 1]), (3, [0, 1, 2, 1, 0, 1, 2]),
        (4, [0, 1, 2, 3, 2, 1, 0, 1])])
    def test_bounce_positions(self, size, expected):
        assert [led_group.bounce_position(i, size) for i in range(len(expected))] == expected

    def test_chase_moves_one_member_per_beat(self):
        clock = Clock()
        g = GroupPattern(3, mode="chase", colors=[RED, WHITE, GREEN], clock=clock)
        quiet, hit = [0.0, 0.4], [1.0, 0.4]

        def lit(levels):
            clock.t += 0.3
            px = g.frame(levels)
            return [i for i, p in enumerate(px.tolist()) if any(p)]

        assert lit(quiet) == [0]           # member 0 at the quiet level
        assert lit(hit) == [1]             # beat: moves on
        assert lit(hit) == [1]             # held bass: no new beat
        assert lit(quiet) == [1]
        assert lit(hit) == [2]
        assert lit(quiet) == [2]
        assert lit(hit) == [1]             # bounces back
        assert lit(quiet) == [1]
        assert lit(hit) == [0]

    def test_chase_brightness_is_overall_loudness(self):
        g = GroupPattern(2, mode="CHASE", colors=[WHITE, WHITE], clock=Clock())
        assert g.frame([0.0, 0.5]).tolist() == [[127, 127, 127], [0, 0, 0]]

    def test_all_on_lights_every_member_in_chase_mode(self):
        g = GroupPattern(3, mode="CHASE", colors=[RED, WHITE, GREEN], clock=Clock())
        assert g.all_on().tolist() == [list(RED), list(WHITE), list(GREEN)]

    @pytest.mark.parametrize("kw", [{"size": 0}, {"size": 3, "pixels": 0},
                                    {"size": 3, "mode": "SPIN"}])
    def test_validation(self, kw):
        with pytest.raises(ValueError):
            GroupPattern(**kw)


class TestTile:
    def test_partial_last_group(self):
        group = np.array([[1, 1, 1], [2, 2, 2], [3, 3, 3]])
        assert [p[0] for p in tile(group, 7)] == [1, 2, 3, 1, 2, 3, 1]

    def test_shorter_than_group(self):
        group = np.array([[1, 1, 1], [2, 2, 2], [3, 3, 3]])
        assert [p[0] for p in tile(group, 2)] == [1, 2]

    def test_empty(self):
        assert tile(np.zeros((0, 3)), 3).tolist() == [[0, 0, 0]] * 3


# ---------------------------------------------------------------------------
# config files and the sACN strip
# ---------------------------------------------------------------------------

@pytest.fixture
def config_dir(tmp_path):
    d = tmp_path / "config"
    d.mkdir()
    shutil.copy(os.path.join(REPO_CONFIG, "defaults.cfg"), d / "defaults.cfg")
    shutil.copy(os.path.join(REPO_CONFIG, "led1.defaults.cfg"), d / "led1.defaults.cfg")
    return d


def write_led(config_dir, name="strip.cfg", drop=(), **values):
    led = configparser.RawConfigParser(allow_no_value=True)
    led.read(config_dir / "led1.defaults.cfg")
    values.setdefault("led_connection", "SACN")
    values.setdefault("sacn_address", "10.0.0.5")
    values.setdefault("led_channel_configuration", "MIRROR")
    values.setdefault("max_brightness", "100")
    values.setdefault("update_throttle", "0")
    for key, value in values.items():
        led.set("led", key, value)
    for key in drop:
        led.remove_option("led", key)
    with open(config_dir / name, "w") as f:
        led.write(f)


def load(config_dir, name="strip.cfg"):
    (config_dir / "overrides.cfg").write_text(
        "[hardware]\ngpio_pins = 0,1,2,3,4,5,6\n[configs]\nled_config = %s\n" % name)
    cm, _, errors = configuration_manager.load_channel_config(str(config_dir))
    assert errors == []
    return cm.led


class RecordingSender:
    """Stands in for SacnSender: keeps the frames."""

    def __init__(self, *args, **kw):
        self.frames = []

    def send(self, data):
        self.frames.append(bytes(data))

    def close(self):
        pass

    def pixels(self):
        return [tuple(p) for p in np.frombuffer(self.frames[-1], dtype=np.uint8).reshape(-1, 3)]


@pytest.fixture
def sacn(monkeypatch):
    monkeypatch.setattr(led_module, "SacnSender", RecordingSender)


class TestConfig:
    def test_led_file_without_group_keys_still_loads(self, config_dir):
        keys = configuration_manager.GROUP_KEYS
        write_led(config_dir, drop=keys)
        cfg = load(config_dir)
        assert all(getattr(cfg, key) == "" for key in keys)

    def test_group_keys_parsed_without_inline_comments(self, config_dir):
        write_led(config_dir, pattern_type="GROUP", group_size="4  # members",
                  group_colors="red / gold", group_mode="CHASE", strip_pixels="30")
        cfg = load(config_dir)
        assert cfg.pattern_type == "GROUP"
        assert (cfg.group_size, cfg.group_colors, cfg.group_mode, cfg.strip_pixels) == \
            ("4", "red / gold", "CHASE", "30")

    def test_validator_knows_group_keys(self, config_dir):
        from api.services import config_files as cf
        (config_dir / "overrides.cfg").write_text("[configs]\nled_config = strip.cfg\n")
        text = "[led]\npattern_type = GROUP\ngroup_size = 3\ngroup_pixels = 2\n" \
               "group_mode = FREQ\ngroup_colors = red\ngroup_min_step = 0.3\nstrip_pixels = 9\n"
        assert cf.validate(str(config_dir), "strip.cfg", text) == []


class TestSacnStrip:
    def test_freq_repeats_over_strip_pixels(self, config_dir, sacn):
        write_led(config_dir, pattern_type="GROUP", group_size="3", group_pixels="2",
                  strip_pixels="10")
        led = led_module.Led(load(config_dir))
        led.write_all(np.array([1.0, 1.0, 0.5, 0.5, 0.0, 0.0, 0.0]))
        px = led.sender.pixels()
        half = (127, 127, 127)
        assert px == [RED, RED, half, half, (0, 0, 0), (0, 0, 0),
                      RED, RED, half, half]             # last group cut short

    def test_blank_strip_pixels_uses_channel_pixels(self, config_dir, sacn):
        write_led(config_dir, pattern_type="GROUP", per_channel="2")
        led = led_module.Led(load(config_dir))
        led.all_leds_on()
        assert len(led.sender.pixels()) == 14           # 7 relays x 2
        assert led.sender.pixels()[:4] == [RED, WHITE, GREEN, RED]

    def test_state_on_lights_every_member_in_chase(self, config_dir, sacn):
        write_led(config_dir, pattern_type="GROUP", group_mode="CHASE", strip_pixels="6")
        led = led_module.Led(load(config_dir))
        led.all_leds_on()
        assert led.sender.pixels() == [RED, WHITE, GREEN] * 2
        led.all_leds_off()
        assert set(led.sender.pixels()) == {(0, 0, 0)}

    def test_max_brightness_applies(self, config_dir, sacn):
        write_led(config_dir, pattern_type="GROUP", strip_pixels="3", max_brightness="50",
                  group_colors="white")
        led = led_module.Led(load(config_dir))
        led.all_leds_on()
        assert led.sender.pixels()[0] == (127, 127, 127)

    def test_other_patterns_unchanged(self, config_dir, sacn):
        write_led(config_dir, pattern_type="FULL", pattern_color_map="MONO", per_channel="1")
        led = led_module.Led(load(config_dir))
        assert led.group is None
        led.write_all(np.array([1.0, 0, 0, 0, 0, 0, 0]))
        assert led.sender.pixels()[:2] == [WHITE, (0, 0, 0)]

    @pytest.mark.parametrize("key,value", [("group_size", "x"), ("group_pixels", "0"),
                                           ("group_mode", "SPIN"), ("group_colors", "nope"),
                                           ("group_min_step", "fast"), ("strip_pixels", "-3")])
    def test_bad_value_stops_this_led_config(self, config_dir, sacn, key, value):
        write_led(config_dir, pattern_type="GROUP", **{key: value})
        with pytest.raises(ValueError):
            led_module.Led(load(config_dir))

    def test_group_helper_defaults(self):
        from types import SimpleNamespace
        g = led_module.group_from_config(SimpleNamespace())
        assert (g.size, g.pixels, g.mode) == (3, 1, "FREQ")
        assert g.beats.min_step == 0.25
        assert isinstance(g, led_group.GroupPattern)


class TestThrottledFrames:
    def test_chase_sees_beats_in_skipped_frames(self, config_dir, sacn, monkeypatch):
        """update_throttle skips drawing, never beat detection."""
        clock = Clock()
        monkeypatch.setattr(led_group.time, "monotonic", clock)
        write_led(config_dir, pattern_type="GROUP", group_mode="CHASE", strip_pixels="3",
                  update_throttle="1", group_colors="red / white / green")
        led = led_module.Led(load(config_dir))
        quiet, kick = [0.0] * 7, [1.0] + [0.0] * 6
        frames = [quiet, quiet, kick, quiet, quiet, quiet]   # frames 1, 3, 5 are skipped
        for levels in frames:
            clock.t += 0.093                       # chunk_size 4096 at 44.1 kHz
            led.write_all(np.array(levels))
        assert led.group.position == 1
