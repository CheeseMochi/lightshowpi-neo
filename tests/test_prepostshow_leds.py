"""[lightshow] prepostshow_leds: LED/Nanoleaf outputs during the pre/postshow.

Pre/postshow scripts and channel_control switch channels with set_light,
which never reached the LED outputs, so the LEDs sat dark. ``mirror`` sends
each change to the outputs, ``restore`` hands Nanoleaf lights back to their
own scene, ``off`` keeps the old behaviour.
"""
import configparser
import os
import shutil
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

import configuration_manager
import hardware_controller
from outputs.base import Output
from outputs.led import LedOutput
from outputs.threaded import ThreadedOutput
from prepostshow import PrePostShow

pytestmark = pytest.mark.unit

REPO_CONFIG = os.path.join(os.path.dirname(__file__), "..", "config")


def make_hc(monkeypatch, outputs, channels=3, physical=None, mode="mirror", lightshow=None):
    """A Hardware with mocked channels, no GPIO and no network."""
    physical = channels if physical is None else physical
    cm = SimpleNamespace(
        hardware=SimpleNamespace(physical_gpio_len=physical, gpio_len=channels,
                                 gpio_pins=list(range(channels))),
        lightshow=SimpleNamespace(prepostshow_leds=mode, **(lightshow or {})))
    cm.lightshow.get = lambda key: getattr(cm.lightshow, key, None)
    monkeypatch.setattr(hardware_controller, "cm", cm)
    hc = hardware_controller.Hardware.__new__(hardware_controller.Hardware)
    hc.cm = cm
    hc.server = False
    hc.channels = [Mock() for _ in range(channels)]
    hc.outputs = outputs
    return hc


def frames(output):
    """Frames the mirror sent (write_frame_now) to a Mock output."""
    return [list(np.round(c.args[0], 3)) for c in output.write_frame_now.call_args_list]


# ---------------------------------------------------------------------------
# Hardware
# ---------------------------------------------------------------------------

class TestHardwareModes:
    def test_show_mode_set_light_never_writes_outputs(self, monkeypatch):
        out = Mock()
        hc = make_hc(monkeypatch, [out])
        hc.set_light(1, True, 1.0)
        out.write_frame.assert_not_called()
        out.write_frame_now.assert_not_called()

    def test_mirror_sends_each_channel_change(self, monkeypatch):
        out = Mock()
        hc = make_hc(monkeypatch, [out])
        hc.set_prepostshow_leds("mirror")
        hc.turn_on_light(0)
        hc.set_light(2, True, 0.5)
        hc.turn_off_light(0)
        assert frames(out) == [[1.0, 0, 0], [1.0, 0, 0.5], [0, 0, 0.5]]
        assert hc.channels[2].set_action.call_args.args == (True, 0.5)   # relays still set

    def test_mirror_covers_extend_led_channels(self, monkeypatch):
        """Scripts loop over every show channel, including EXTEND LED columns."""
        out = Mock()
        hc = make_hc(monkeypatch, [out], channels=4, physical=2)
        hc.set_prepostshow_leds("mirror")
        hc.set_light(3, False, 1.0)
        assert frames(out) == [[0, 0, 0, 1.0]]

    def test_mirror_test_light_is_sent_once(self, monkeypatch):
        out = Mock()
        hc = make_hc(monkeypatch, [out])
        hc.set_prepostshow_leds("mirror")
        hc.set_test_light(1, False, 1.0)
        assert out.write_frame_now.call_count == 1
        out.write_frame.assert_not_called()

    def test_mirror_keeps_all_on_off(self, monkeypatch):
        out = Mock()
        hc = make_hc(monkeypatch, [out])
        hc.set_prepostshow_leds("mirror")
        hc.turn_on_lights()
        out.all_on.assert_called_once_with()
        hc.turn_off_lights()
        out.all_off.assert_called_once_with()

    def test_restore_releases_and_then_leaves_outputs_alone(self, monkeypatch):
        out = Mock()
        hc = make_hc(monkeypatch, [out])
        hc.set_prepostshow_leds("restore")
        out.release.assert_called_once_with()
        hc.turn_on_lights()
        hc.turn_off_lights()
        hc.set_test_light(0, False, 1.0)
        hc.set_light(1, False, 1.0)
        out.all_on.assert_not_called()
        out.all_off.assert_not_called()
        out.write_frame.assert_not_called()
        out.write_frame_now.assert_not_called()
        assert all(c.set_action.called for c in hc.channels)              # relays still run

    def test_restore_failure_does_not_stop_other_outputs(self, monkeypatch):
        bad, good = Mock(), Mock()
        bad.release.side_effect = OSError("gone")
        hc = make_hc(monkeypatch, [bad, good])
        hc.set_prepostshow_leds("restore")
        good.release.assert_called_once_with()

    def test_off_is_the_old_behaviour(self, monkeypatch):
        out = Mock()
        hc = make_hc(monkeypatch, [out])
        hc.set_prepostshow_leds("off")
        hc.set_light(0, False, 1.0)
        out.write_frame.assert_not_called()
        out.write_frame_now.assert_not_called()
        hc.turn_on_lights()
        out.all_on.assert_called_once_with()

    def test_back_to_show_mode(self, monkeypatch):
        out = Mock()
        hc = make_hc(monkeypatch, [out])
        hc.set_prepostshow_leds("restore")
        hc.set_prepostshow_leds(None)
        hc.turn_on_lights()
        out.all_on.assert_called_once_with()
        hc.set_light(0, False, 1.0)
        assert out.write_frame.call_count == 0
        out.write_frame_now.assert_not_called()


# ---------------------------------------------------------------------------
# PrePostShow
# ---------------------------------------------------------------------------

SCRIPT = '''
def main(exit_event):
    hc.turn_on_light(0)
    hc.turn_on_light(2)
    hc.turn_off_light(0)
'''


@pytest.fixture
def script(tmp_path, request):
    name = "pp_script_%s" % request.node.name.replace("[", "_").replace("]", "_")
    path = tmp_path / (name + ".py")
    path.write_text(SCRIPT)
    yield str(path)
    sys.modules.pop(name, None)


class TestPrePostShow:
    def test_postshow_script_shows_on_the_leds(self, monkeypatch, script):
        out = Mock()
        hc = make_hc(monkeypatch, [out], lightshow={"postshow": script})
        hc.cm.load_state = Mock()
        hc.cm.get_state = Mock(return_value="0")
        assert PrePostShow("postshow", hc).execute() == PrePostShow.done
        out.all_off.assert_called()                 # the script runner's lights-off
        assert frames(out)[-1] == [0, 0, 1.0]       # then the script's pattern
        assert hc._prepostshow_leds == "mirror"     # kept for clean_up after the postshow

    def test_restore_postshow_releases(self, monkeypatch, script):
        out = Mock()
        hc = make_hc(monkeypatch, [out], mode="restore", lightshow={"postshow": script})
        hc.cm.load_state = Mock()
        hc.cm.get_state = Mock(return_value="0")
        PrePostShow("postshow", hc).execute()
        out.release.assert_called_once_with()
        out.write_frame.assert_not_called()
        out.write_frame_now.assert_not_called()
        out.all_off.assert_not_called()
        hc.turn_off_lights()                        # clean_up after the postshow
        out.all_off.assert_not_called()             # the scene stays

    def test_preshow_gives_outputs_back_to_the_song(self, monkeypatch):
        out = Mock()
        transitions = {"transitions": [{"type": "on", "duration": 0,
                                        "channel_control": {"off": [2]}}]}
        hc = make_hc(monkeypatch, [out], lightshow={"preshow": transitions})
        PrePostShow("preshow", hc).execute()
        out.all_on.assert_called_once_with()
        assert frames(out)[-1] == [1.0, 0, 1.0]     # channel_control reached the LEDs
        assert hc._prepostshow_leds is None

    def test_no_show_configured_changes_nothing(self, monkeypatch):
        out = Mock()
        hc = make_hc(monkeypatch, [out], lightshow={"postshow": None})
        PrePostShow("postshow", hc).execute()
        assert "_prepostshow_leds" not in hc.__dict__


# ---------------------------------------------------------------------------
# outputs
# ---------------------------------------------------------------------------

class TestOutputRelease:
    def test_base_release_turns_off(self):
        class Out(Output):
            def write_frame(self, levels):
                pass
        out = Out()
        out.all_off = Mock()
        out.release()
        out.all_off.assert_called_once_with()

    def test_led_output_release(self):
        led = Mock()
        led.all_set_on = True
        LedOutput(led, "MIRROR", 3, 3).release()
        led.release.assert_called_once_with()
        assert led.all_set_on is False

    def test_led_output_without_release_turns_off(self):
        led = SimpleNamespace(all_set_on=True, all_leds_off=Mock())
        LedOutput(led, "MIRROR", 3, 3).release()
        led.all_leds_off.assert_called_once_with()

    def test_threaded_output_passes_release_on(self):
        inner = Mock(max_fps=None, latency_s=0.0)
        out = ThreadedOutput(inner)
        out.release()
        assert out.flush(timeout=2)
        inner.release.assert_called_once_with()
        out.close()


# ---------------------------------------------------------------------------
# config
# ---------------------------------------------------------------------------

@pytest.fixture
def config_dir(tmp_path):
    d = tmp_path / "config"
    d.mkdir()
    shutil.copy(os.path.join(REPO_CONFIG, "defaults.cfg"), d / "defaults.cfg")
    shutil.copy(os.path.join(REPO_CONFIG, "led1.defaults.cfg"), d / "led1.defaults.cfg")
    return d


@pytest.fixture
def lightshow(config_dir, monkeypatch):
    """Load the full configuration from a temp home; returns its [lightshow]."""
    monkeypatch.setenv("SYNCHRONIZED_LIGHTS_HOME", str(config_dir.parent))
    (config_dir.parent / "logs").mkdir(exist_ok=True)

    def load(value=None):
        text = "[hardware]\ngpio_pins = 0,1,2\n[configs]\nled_config =\n"
        if value is not None:
            text += "[lightshow]\nprepostshow_leds = %s\n" % value
        (config_dir / "overrides.cfg").write_text(text)
        return configuration_manager.Configuration().lightshow
    return load


class TestConfig:
    def test_default_is_mirror(self, lightshow):
        assert lightshow().prepostshow_leds == "mirror"

    def test_missing_from_defaults_still_mirror(self, config_dir, lightshow):
        cfg = configparser.RawConfigParser(allow_no_value=True)
        cfg.read(config_dir / "defaults.cfg")
        cfg.remove_option("lightshow", "prepostshow_leds")
        with open(config_dir / "defaults.cfg", "w") as f:
            cfg.write(f)
        assert lightshow().prepostshow_leds == "mirror"

    @pytest.mark.parametrize("value,expected", [("Restore", "restore"), ("off  # dark", "off"),
                                                ("sparkle", "mirror"), ("", "mirror")])
    def test_values(self, lightshow, value, expected):
        assert lightshow(value).prepostshow_leds == expected
