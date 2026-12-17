"""Several LED configs with led_channel_configuration = EXTEND.

Each EXTEND config gets its own block of show channels after the relays, in
``[configs] led_config`` order. The relay count (``physical_gpio_len``) never
grows, and each LED output sees only its own columns.
"""
import configparser
import os
import shutil
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
import pytest

import configuration_manager
import hardware_controller
from outputs.led import LedOutput

pytestmark = pytest.mark.unit

REPO_CONFIG = os.path.join(os.path.dirname(__file__), "..", "config")


@pytest.fixture
def config_dir(tmp_path):
    d = tmp_path / "config"
    d.mkdir()
    shutil.copy(os.path.join(REPO_CONFIG, "defaults.cfg"), d / "defaults.cfg")
    shutil.copy(os.path.join(REPO_CONFIG, "led1.defaults.cfg"), d / "led1.defaults.cfg")
    return d


def write_led(config_dir, name, **values):
    led = configparser.RawConfigParser(allow_no_value=True)
    led.read(config_dir / "led1.defaults.cfg")
    for key, value in values.items():
        led.set("led", key, value)
    with open(config_dir / name, "w") as f:
        led.write(f)


def setup_two_extend(config_dir, extra=""):
    write_led(config_dir, "front.cfg", led_channel_configuration="EXTEND",
              led_channel_count="6")
    write_led(config_dir, "back.cfg", led_channel_configuration="EXTEND",
              led_channel_count="6")
    (config_dir / "overrides.cfg").write_text(
        "[hardware]\ngpio_pins = 0,1,2,3,4,5,6\n" + extra +
        "[configs]\nled_config = front.cfg,back.cfg\n")


class TestConfiguration:
    def test_channels_and_relays(self, config_dir):
        setup_two_extend(config_dir)
        cm, leds, errors = configuration_manager.load_channel_config(str(config_dir))
        hw = cm.hardware
        assert errors == []
        assert (hw.gpio_len, hw.physical_gpio_len) == (19, 7)
        assert [(e["channel_start"], e["channel_end"]) for e in leds] == [(7, 13), (13, 19)]
        # Placeholder pins are unique across configs
        assert hw.gpio_pins[7:] == list(range(1000, 1012))
        assert cm.channel_layout() == {"gpio_len": 19, "physical": [0, 7],
                                       "led_extend": [7, 19], "virtual": None}

    def test_mirror_then_extend(self, config_dir):
        write_led(config_dir, "mirror.cfg", led_channel_configuration="MIRROR")
        write_led(config_dir, "ext.cfg", led_channel_configuration="EXTEND",
                  led_channel_count="4")
        (config_dir / "overrides.cfg").write_text(
            "[hardware]\ngpio_pins = 0,1,2\n[configs]\nled_config = mirror.cfg,ext.cfg\n")
        cm, leds, _ = configuration_manager.load_channel_config(str(config_dir))
        assert (cm.hardware.gpio_len, cm.hardware.physical_gpio_len) == (7, 3)
        assert [(e["channel_start"], e["channel_end"]) for e in leds] == [(0, 3), (3, 7)]

    def test_with_virtual_channels_after(self, config_dir):
        setup_two_extend(config_dir, "virtual_channels = 2\n")
        cm, leds, _ = configuration_manager.load_channel_config(str(config_dir))
        assert (cm.hardware.gpio_len, cm.hardware.base_channel_count) == (21, 19)
        assert leds[1]["channel_end"] == 19


class TestLayoutApi:
    def test_layout_lists_each_range(self, config_dir):
        from api.services import layout
        setup_two_extend(config_dir)
        with patch.object(layout, "led_module_available", return_value=True):
            body = layout.channel_layout(str(config_dir))
        outputs = {o["name"]: o["channels"] for o in body["outputs"]}
        assert outputs["led:front.cfg"] == list(range(7, 13))
        assert outputs["led:back.cfg"] == list(range(13, 19))

    def test_layout_reports_the_fft_settings(self, config_dir):
        from api.services import layout
        (config_dir / "overrides.cfg").write_text(
            "[hardware]\ngpio_pins = 0,1,2,3,4,5,6\n"
            "[audio_processing]\ncustom_channel_mapping = 1,2,2,3,4,5,4  # five bands\n"
            "min_frequency = 30\n[lightshow]\nSD_low = 0.4\n")
        with patch.object(layout, "led_module_available", return_value=False):
            body = layout.channel_layout(str(config_dir))
        fft = body["fft"]
        assert fft["custom_channel_mapping"] == [1, 2, 2, 3, 4, 5, 4]
        assert fft["custom_channel_frequencies"] is None
        assert (fft["min_frequency"], fft["max_frequency"]) == (30.0, 15000.0)
        assert (fft["chunk_size"], fft["sd_low"], fft["sd_high"]) == (4096, 0.4, 0.75)
        assert body["warnings"] == []

    def test_layout_warns_on_a_bad_mapping(self, config_dir):
        from api.services import layout
        (config_dir / "overrides.cfg").write_text(
            "[hardware]\ngpio_pins = 0,1,2\n[audio_processing]\ncustom_channel_mapping = 1,x,2\n")
        with patch.object(layout, "led_module_available", return_value=False):
            body = layout.channel_layout(str(config_dir))
        assert body["fft"]["custom_channel_mapping"] is None
        assert any("custom_channel_mapping" in w for w in body["warnings"])


class TestHardware:
    """Hardware._add_led wiring with the LED driver mocked out."""

    def _hardware(self, config_dir):
        # Hold back the virtual channels until the LEDs are loaded, as
        # Hardware.__init__ does.
        with patch.object(configuration_manager.Configuration, "add_virtual_channels"):
            cm, _, _ = configuration_manager.load_channel_config(str(config_dir),
                                                                 load_leds=False)
        hc = hardware_controller.Hardware.__new__(hardware_controller.Hardware)
        hc.cm = cm
        cm.configs.led_multiprocess = False
        hc.network = SimpleNamespace(networking="off")
        hc.outputs, hc.led = [], []
        drivers = []

        def fake_led(led_config):
            drivers.append(Mock(name=led_config.led_channel_configuration))
            return drivers[-1]

        with patch.object(hardware_controller.led_module, "Led", side_effect=fake_led):
            for name in cm.configs.led:
                hc._add_led(name)
        cm.add_virtual_channels()
        return hc, drivers

    def test_each_output_gets_its_own_columns(self, config_dir):
        setup_two_extend(config_dir, "virtual_channels = 2\n")
        hc, drivers = self._hardware(config_dir)
        frame = np.arange(21, dtype="float32") / 100
        for output in hc.outputs:
            inner = getattr(output, "inner", output)
            assert isinstance(inner, LedOutput)
            inner.write_frame(frame)
        front = drivers[0].write_all.call_args[0][0]
        back = drivers[1].write_all.call_args[0][0]
        np.testing.assert_allclose(front, frame[7:13])
        np.testing.assert_allclose(back, frame[13:19])

    def test_gpio_loops_cover_relays_only(self, config_dir, monkeypatch):
        setup_two_extend(config_dir)
        hc, _ = self._hardware(config_dir)
        monkeypatch.setattr(hardware_controller, "cm", hc.cm)
        hc.outputs = []
        hc.set_light = Mock()
        hc.turn_on_lights()
        assert sorted(c.args[0] for c in hc.set_light.call_args_list) == list(range(7))


class TestRegressions:
    def test_led_output_start_is_still_callable(self):
        """The [start, end) range must not shadow Output.start() (TypeError on the Pi)."""
        out = LedOutput(Mock(), "EXTEND", physical_gpio_len=7, gpio_len=13, start=7, end=13)
        out.start()   # base no-op; an int attribute here raised 'int' object is not callable

    def test_threaded_led_starts_without_failure(self):
        from outputs.threaded import ThreadedOutput
        led = Mock()
        out = ThreadedOutput(LedOutput(led, "EXTEND", 7, 13, start=7, end=13))
        out.all_off()
        assert out.flush(timeout=2.0) is True
        assert out.failures == 0
        out.close()

    def test_only_relay_pins_are_set_up(self, config_dir, monkeypatch):
        """EXTEND placeholder pins (1000+) are never set up as GPIO (PWM warnings on the Pi)."""
        setup_two_extend(config_dir, "virtual_channels = 1\n")
        cm, _, _ = configuration_manager.load_channel_config(str(config_dir))
        monkeypatch.setattr(hardware_controller, "cm", cm)
        hc = hardware_controller.Hardware.__new__(hardware_controller.Hardware)
        hc.channels = [Mock() for _ in range(cm.hardware.gpio_len)]
        hc.set_pins_as_outputs()
        hc.set_pins_as_inputs()
        assert [c.set_as_output.called for c in hc.channels] == [True] * 7 + [False] * 13
        assert [c.set_as_input.called for c in hc.channels] == [True] * 7 + [False] * 13


class TestPatternsReachLeds:
    """Test patterns (flash, fade, cylon, ...) light one channel at a time; LED
    channels have no relay, so the outputs must get a frame for each step."""

    def _hc(self, monkeypatch, physical=2, total=4):
        hw = SimpleNamespace(gpio_len=total, physical_gpio_len=physical, gpio_pins=list(range(total)),
                             is_pin_pwm=[False] * physical + [True] * (total - physical))
        cm = SimpleNamespace(hardware=hw, audio_processing=SimpleNamespace(custom_channel_mapping=0))
        monkeypatch.setattr(hardware_controller, "cm", cm)
        hc = hardware_controller.Hardware.__new__(hardware_controller.Hardware)
        hc.cm = cm
        hc.server = False
        hc.channels = [Mock() for _ in range(total)]
        out = Mock()
        hc.outputs = [out]
        return hc, out

    def test_flash_sends_frames_for_led_channels(self, monkeypatch):
        hc, out = self._hc(monkeypatch)
        monkeypatch.setattr(hardware_controller.time, "sleep", lambda s: None)
        patterns = hardware_controller.Patterns(hc, lights=[3], flashes=1, echo=lambda *a: None)
        frames = []
        out.write_frame.side_effect = lambda levels: frames.append(levels.tolist())
        patterns.flash(repeat=False)
        assert frames == [[0, 0, 0, 1], [0, 0, 0, 0]]
        hc.channels[3].set_action.assert_called()   # placeholder channel still updated as before

    def test_frame_builds_up_and_resets_on_all_off(self, monkeypatch):
        hc, out = self._hc(monkeypatch)
        hc.set_test_light(0, False, 1.0)
        hc.set_test_light(2, False, 0.5)
        np.testing.assert_allclose(out.write_frame.call_args[0][0], [1, 0, 0.5, 0])
        hc.turn_off_lights()
        out.all_off.assert_called_once_with()
        hc.set_test_light(3, False, 1.0)
        np.testing.assert_allclose(out.write_frame.call_args[0][0], [0, 0, 0, 1])

    def test_set_light_alone_never_writes_outputs(self, monkeypatch):
        """Network clients call set_light per pin after their own write_outputs."""
        hc, out = self._hc(monkeypatch)
        hc.set_light(3, False, 1.0)
        out.write_frame.assert_not_called()


class TestLedConfigList:
    @pytest.mark.parametrize("text, expected", [
        ("led2.cfg,nanoleaf.cfg", ["led2.cfg", "nanoleaf.cfg"]),
        ("led2.cfg, nanoleaf.cfg", ["led2.cfg", "nanoleaf.cfg"]),
        (" led2.cfg ,nanoleaf.cfg,  # porch", ["led2.cfg", "nanoleaf.cfg"]),
        ("", []),
        ("   # none yet", []),
    ])
    def test_list_parsing(self, config_dir, text, expected):
        (config_dir / "overrides.cfg").write_text(
            "[hardware]\ngpio_pins = 0\n[configs]\nled_config = %s\n" % text)
        cm, _, _ = configuration_manager.load_channel_config(str(config_dir), load_leds=False)
        assert cm.configs.led == expected

    def test_spaces_load_both_configs_in_order(self, config_dir):
        write_led(config_dir, "led2.cfg", led_channel_configuration="EXTEND", led_channel_count="4")
        write_led(config_dir, "nanoleaf.cfg", led_channel_configuration="EXTEND",
                  led_channel_count="6")
        (config_dir / "overrides.cfg").write_text(
            "[hardware]\ngpio_pins = 0,1,2,3,4,5,6\n[configs]\nled_config = led2.cfg, nanoleaf.cfg\n")
        cm, leds, errors = configuration_manager.load_channel_config(str(config_dir))
        assert errors == []
        assert [(e["name"], e["channel_start"], e["channel_end"]) for e in leds] == \
            [("led2.cfg", 7, 11), ("nanoleaf.cfg", 11, 17)]

    def test_missing_file_is_skipped_not_fatal(self, config_dir, caplog):
        import logging
        write_led(config_dir, "led2.cfg", led_channel_configuration="EXTEND", led_channel_count="4")
        (config_dir / "overrides.cfg").write_text(
            "[hardware]\ngpio_pins = 0,1,2,3,4,5,6\n[configs]\nled_config = typo.cfg,led2.cfg\n")
        with caplog.at_level(logging.ERROR):
            hc, drivers = TestHardware()._hardware(config_dir)
        assert "LED config typo.cfg not loaded" in caplog.text
        assert hc.cm.hardware.gpio_len == 11 and len(drivers) == 1
