"""LED configs with led_connection = NANOLEAF.

The LED strip/matrix classes draw exactly as for sACN; driver_nanoleaf only
changes the wire. Uses a fake HTTP client and a fake UDP sender that decodes
v2 frames, so nothing touches the network.
"""
import configparser
import logging
import os
import shutil
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pytest

import configuration_manager
import hardware_controller
import led_module
import nanoleaf_protocol as nl
from driver_nanoleaf import NanoleafSender, fit_pixels
from outputs.led import LedOutput
from outputs.threaded import ThreadedOutput

pytestmark = pytest.mark.unit

REPO_CONFIG = os.path.join(os.path.dirname(__file__), "..", "config")


# ---------------------------------------------------------------------------
# fakes
# ---------------------------------------------------------------------------

class FakeClient:
    instances = []

    def __init__(self, host, port, token, timeout):
        self.host, self.port, self.token = host, port, token
        self.calls = []
        self.fail = None
        self.leds = 60
        FakeClient.instances.append(self)

    def _r(self, what, status=204):
        self.calls.append(what)
        if self.fail:
            raise OSError(self.fail)
        return nl.Response(status, None, b"")

    def length(self):
        self.calls.append("length")
        return self.leds

    def set_state(self, **kw):
        return self._r(("state", tuple(sorted(kw.items()))))

    def enable_ext_control(self, version="v2"):
        return self._r(("extControl", version))

    def info(self):
        self.calls.append("info")
        return nl.Response(200, {"state": {"on": {"value": False}, "brightness": {"value": 80},
                                           "colorMode": "effect"}}, b"")

    def selected_effect(self):
        return "Northern Lights"

    def select_effect(self, name):
        return self._r(("select", name))


class FakeSender:
    by_host = {}

    def __init__(self, host, port):
        self.frames = []
        self.closed = False
        FakeSender.by_host[host] = self

    def send(self, packets):
        leds = {}
        for p in packets:
            for led, r, g, b, w, t in nl.decode_frame_v2(p):
                leds[led] = (r, g, b)
        self.frames.append(leds)
        return 0.0

    def close(self):
        self.closed = True


@pytest.fixture(autouse=True)
def fakes(monkeypatch):
    FakeClient.instances = []
    FakeSender.by_host = {}
    monkeypatch.setattr(nl, "NanoleafClient", FakeClient)
    monkeypatch.setattr(nl, "StreamSender", FakeSender)


def make(clock=None, **kw):
    t = clock or [0.0]
    kw.setdefault("host", "10.0.0.9")
    kw.setdefault("token", "tok")
    sender = NanoleafSender(clock=lambda: t[0], **kw)
    return sender, t


def rgb_bytes(*pixels):
    return bytes(v for p in pixels for v in p)


def last_frame(host="10.0.0.9"):
    frame = FakeSender.by_host[host].frames[-1]
    return [frame[i] for i in sorted(frame)]


# ---------------------------------------------------------------------------
# fitting the pixel buffer onto the device
# ---------------------------------------------------------------------------

class TestFit:
    def test_stretch(self):
        px = np.array([[1, 1, 1], [2, 2, 2]], dtype=np.uint8)
        out = fit_pixels(px, 6, "stretch")
        assert [p[0] for p in out] == [1, 1, 1, 2, 2, 2]

    def test_stretch_down(self):
        px = np.arange(12, dtype=np.uint8).reshape(4, 3)
        assert len(fit_pixels(px, 2, "stretch")) == 2

    def test_equal_counts_are_one_to_one(self):
        px = np.arange(9, dtype=np.uint8).reshape(3, 3)
        for fit in ("stretch", "exact"):
            np.testing.assert_array_equal(fit_pixels(px, 3, fit), px)

    def test_exact_dark_tail(self):
        px = np.full((2, 3), 9, dtype=np.uint8)
        out = fit_pixels(px, 4, "exact")
        assert out.tolist() == [[9, 9, 9], [9, 9, 9], [0, 0, 0], [0, 0, 0]]

    def test_exact_drops_overflow(self):
        px = np.arange(15, dtype=np.uint8).reshape(5, 3)
        np.testing.assert_array_equal(fit_pixels(px, 2, "exact"), px[:2])

    def test_empty_buffer(self):
        assert fit_pixels(np.zeros((0, 3), dtype=np.uint8), 3, "stretch").tolist() == [[0] * 3] * 3

    def test_tile_repeats_with_partial_last(self):
        px = np.array([[1, 1, 1], [2, 2, 2], [3, 3, 3]], dtype=np.uint8)
        assert [p[0] for p in fit_pixels(px, 8, "tile")] == [1, 2, 3, 1, 2, 3, 1, 2]


# ---------------------------------------------------------------------------
# the sender
# ---------------------------------------------------------------------------

class TestSender:
    def test_no_network_before_first_frame(self):
        sender, _ = make()
        assert FakeClient.instances[0].calls == []
        assert FakeSender.by_host == {}

    def test_first_frame_sets_up_stream(self):
        sender, _ = make(brightness=70)
        sender.send(rgb_bytes((255, 0, 0)) * 1)
        calls = FakeClient.instances[0].calls
        assert calls == ["info", "length", ("state", (("on", True),)),
                         ("state", (("brightness", 70),)), ("extControl", "v2")]
        assert len(last_frame()) == 60
        assert set(last_frame()) == {(255, 0, 0)}   # one pixel stretched over the strip

    def test_configured_led_count_skips_length(self):
        sender, _ = make(leds=4)
        sender.send(rgb_bytes((1, 2, 3)) * 4)
        assert "length" not in FakeClient.instances[0].calls
        assert last_frame() == [(1, 2, 3)] * 4

    def test_reassert(self):
        sender, t = make(leds=2)
        sender.send(rgb_bytes((1, 1, 1), (2, 2, 2)))
        t[0] = 10
        sender.send(rgb_bytes((1, 1, 1), (2, 2, 2)))
        t[0] = 31
        sender.send(rgb_bytes((1, 1, 1), (2, 2, 2)))
        ext = [c for c in FakeClient.instances[0].calls if c == ("extControl", "v2")]
        assert len(ext) == 2

    @pytest.mark.parametrize("order, expected", [("RGB", (1, 2, 3)), ("GRB", (2, 1, 3)),
                                                 ("bgr", (3, 2, 1))])
    def test_channel_order(self, order, expected):
        sender, _ = make(leds=1, channel_order=order)
        sender.send(rgb_bytes((1, 2, 3)))
        assert last_frame() == [expected]

    def test_reverse(self):
        sender, _ = make(leds=3, reverse=True)
        sender.send(rgb_bytes((1, 1, 1), (2, 2, 2), (3, 3, 3)))
        assert last_frame() == [(3, 3, 3), (2, 2, 2), (1, 1, 1)]

    def test_errors_raise(self):
        sender, _ = make(leds=1)
        FakeClient.instances[0].fail = "unreachable"
        with pytest.raises(OSError):
            sender.send(rgb_bytes((1, 1, 1)))

    def test_close_blacks_out_and_restores(self):
        sender, _ = make(leds=2, restore=True)
        sender.send(rgb_bytes((9, 9, 9), (9, 9, 9)))
        udp = FakeSender.by_host["10.0.0.9"]
        sender.close()
        assert udp.frames[-1] == {0: (0, 0, 0), 1: (0, 0, 0)}
        assert udp.closed
        assert "info" in FakeClient.instances[0].calls   # state captured at start
        sender.close()   # safe to repeat

    def test_black_after_close_does_not_reconnect(self):
        sender, _ = make(leds=1, restore=True)
        sender.send(rgb_bytes((9, 9, 9)))
        sender.close()
        calls = list(FakeClient.instances[0].calls)
        sender.send(rgb_bytes((0, 0, 0)))          # shutdown's extra lights-off
        assert FakeClient.instances[0].calls == calls
        sender.send(rgb_bytes((5, 5, 5)))          # a real frame reconnects
        assert FakeClient.instances[0].calls[-1] == ("extControl", "v2")
        assert last_frame() == [(5, 5, 5)]

    def test_scene_read_failure_is_not_fatal_without_restore(self, monkeypatch):
        sender, _ = make(leds=1)
        monkeypatch.setattr(FakeClient, "info", lambda self: nl.Response(500, None, b""))
        sender.send(rgb_bytes((1, 1, 1)))              # streams anyway
        assert last_frame() == [(1, 1, 1)]
        assert sender._snapshot is None

    def test_release_restores_scene_and_resumes_on_next_frame(self):
        sender, _ = make(leds=2)
        sender.send(rgb_bytes((9, 9, 9), (9, 9, 9)))
        udp = FakeSender.by_host["10.0.0.9"]
        frames = len(udp.frames)
        sender.release()
        calls = FakeClient.instances[0].calls
        assert ("select", "Northern Lights") in calls     # the scene from before the show
        assert ("state", (("brightness", 80),)) in calls
        assert len(udp.frames) == frames                   # no blackout
        sender.release()                                   # second release: nothing to do
        sender.send(rgb_bytes((5, 5, 5), (5, 5, 5)))       # the next song takes over again
        assert calls[-1] == ("extControl", "v2")
        assert last_frame() == [(5, 5, 5)] * 2

    def test_close_after_release_does_not_black_out(self):
        sender, _ = make(leds=1)
        sender.send(rgb_bytes((9, 9, 9)))
        udp = FakeSender.by_host["10.0.0.9"]
        sender.release()
        frames = len(udp.frames)
        sender.close()
        assert len(udp.frames) == frames
        assert udp.closed

    def test_release_without_scene_blacks_out(self, monkeypatch):
        sender, _ = make(leds=1)
        monkeypatch.setattr(FakeClient, "info", lambda self: nl.Response(500, None, b""))
        sender.send(rgb_bytes((9, 9, 9)))
        sender.release()
        assert last_frame() == [(0, 0, 0)]

    def test_release_errors_are_logged_not_raised(self):
        sender, _ = make(leds=1)
        sender.send(rgb_bytes((9, 9, 9)))
        FakeClient.instances[0].fail = "unreachable"
        sender.release()

    def test_close_before_any_frame(self):
        sender, _ = make()
        sender.close()
        assert FakeClient.instances[0].calls == []

    def test_validation(self):
        with pytest.raises(ValueError, match="host"):
            NanoleafSender("", "tok")
        with pytest.raises(ValueError, match="token"):
            NanoleafSender("h", "")
        with pytest.raises(ValueError, match="channel_order"):
            NanoleafSender("h", "t", channel_order="XYZ")

    def test_from_config_uses_saved_token(self):
        with patch.object(nl, "lookup_device", return_value=("h", {"auth_token": "saved"})):
            NanoleafSender.from_config({"host": "h", "token": ""})
        assert FakeClient.instances[-1].token == "saved"

    def test_from_config_values(self):
        s = NanoleafSender.from_config({"host": "h", "token": "t", "port": "16022",
                                        "brightness": "40", "reverse": "True",
                                        "transition": "2", "restore": "yes", "leds": "120"},
                                       channel_order="GRB", fit="exact")
        assert (s.brightness, s.reverse, s.transition, s.restore, s.leds, s.fit) == \
            (40, True, 2, True, 120, "exact")
        assert FakeClient.instances[-1].port == 16022

    def test_threaded_output_backs_off(self):
        sender, _ = make(leds=1)
        FakeClient.instances[0].fail = "down"
        led = SimpleNamespace(write_all=lambda levels: sender.send(rgb_bytes((1, 1, 1))))
        out = ThreadedOutput(LedOutput(led, "MIRROR", 1, 1))
        out._send(("frame", np.zeros(1)))
        assert out.consecutive_failures == 1 and out.last_error


# ---------------------------------------------------------------------------
# config + LED classes
# ---------------------------------------------------------------------------

@pytest.fixture
def config_dir(tmp_path):
    d = tmp_path / "config"
    d.mkdir()
    shutil.copy(os.path.join(REPO_CONFIG, "defaults.cfg"), d / "defaults.cfg")
    shutil.copy(os.path.join(REPO_CONFIG, "led1.defaults.cfg"), d / "led1.defaults.cfg")
    return d


def write_led(config_dir, name, nanoleaf=None, drop_nanoleaf=False, **values):
    led = configparser.RawConfigParser(allow_no_value=True)
    led.read(config_dir / "led1.defaults.cfg")
    values.setdefault("led_connection", "NANOLEAF")
    for key, value in values.items():
        led.set("led", key, value)
    for key, value in (nanoleaf or {}).items():
        led.set("nanoleaf", key, value)
    if drop_nanoleaf:
        led.remove_section("nanoleaf")
    with open(config_dir / name, "w") as f:
        led.write(f)


def load(config_dir, leds, gpio_pins="0,1,2,3,4,5,6"):
    (config_dir / "overrides.cfg").write_text(
        "[hardware]\ngpio_pins = %s\n[configs]\nled_config = %s\n" % (gpio_pins, leds))
    return configuration_manager.load_channel_config(str(config_dir))


class TestConfig:
    def test_section_parsed(self, config_dir):
        write_led(config_dir, "nl.cfg", nanoleaf={"host": "10.0.0.9  # front yard",
                                                  "token": "abc", "reverse": "True"})
        cm, leds, errors = load(config_dir, "nl.cfg")
        assert errors == []
        assert cm.led.led_connection == "NANOLEAF"
        assert cm.led.nanoleaf["host"] == "10.0.0.9"
        assert cm.led.nanoleaf["token"] == "abc"
        assert cm.led.nanoleaf["reverse"] == "True"

    def test_old_led_file_without_section_still_loads(self, config_dir):
        write_led(config_dir, "old.cfg", drop_nanoleaf=True, led_connection="SACN")
        cm, _, errors = load(config_dir, "old.cfg")
        assert errors == []
        assert cm.led.nanoleaf["host"] == ""

    def test_extend_adds_channels(self, config_dir):
        write_led(config_dir, "nl.cfg", led_channel_configuration="EXTEND",
                  led_channel_count="6", nanoleaf={"host": "h", "token": "t"})
        cm, leds, _ = load(config_dir, "nl.cfg")
        assert cm.hardware.gpio_len == 13
        assert (leds[0]["channel_start"], leds[0]["channel_end"]) == (7, 13)

    def test_songs_expect_the_extended_columns(self, config_dir):
        from api.services.songs import expected_channels
        write_led(config_dir, "nl.cfg", led_channel_configuration="EXTEND",
                  led_channel_count="6", nanoleaf={"host": "h", "token": "t"})
        (config_dir / "overrides.cfg").write_text(
            "[hardware]\ngpio_pins = 0,1,2,3,4,5,6\n[configs]\nled_config = nl.cfg\n")
        cm, _, _ = configuration_manager.load_channel_config(str(config_dir), load_leds=False)
        assert expected_channels(cm) == 13


def led_config(config_dir, name="nl.cfg", **values):
    values.setdefault("led_channel_configuration", "EXTEND")
    values.setdefault("led_channel_count", "3")
    values.setdefault("max_brightness", "100")
    values.setdefault("update_throttle", "0")   # draw every frame
    nanoleaf = values.pop("nanoleaf", {"host": "10.0.0.9", "token": "t"})
    write_led(config_dir, name, nanoleaf=nanoleaf, **values)
    cm, _, errors = load(config_dir, name)
    assert errors == []
    return cm.led


class TestLedClasses:
    def test_strip_dispatch_and_stretch(self, config_dir):
        cfg = led_config(config_dir, per_channel="2", pattern_type="FULL",
                         pattern_color_map="MONO", pattern_color="255,255,255")
        led = led_module.Led(cfg)
        assert isinstance(led, led_module.SacnStripLed)
        assert isinstance(led.sender, NanoleafSender) and led.sender.fit == "stretch"
        led.write_all(np.array([1.0, 0.0, 0.5]))
        frame = last_frame()
        assert len(frame) == 60            # 6 buffer pixels stretched over 60 LEDs
        assert frame[:20] == [(255, 255, 255)] * 20
        assert frame[20:40] == [(0, 0, 0)] * 20
        assert frame[40:] == [(127, 127, 127)] * 20

    def test_strip_on_off_and_close(self, config_dir):
        led = led_module.Led(led_config(config_dir, per_channel="1", pattern_type="FULL",
                                        pattern_color_map="MONO"))
        led.all_leds_on()
        assert set(last_frame()) != {(0, 0, 0)}
        led.all_leds_off()
        assert set(last_frame()) == {(0, 0, 0)}
        led.close()
        assert FakeSender.by_host["10.0.0.9"].closed

    def test_matrix_maps_one_to_one(self, config_dir):
        cfg = led_config(config_dir, led_configuration="MATRIX", matrix_width="4",
                         matrix_height="2", matrix_pattern_type="CBARS")
        led = led_module.Led(cfg)
        assert type(led).__name__ == "SacnMatrixLed"
        assert led.sender.fit == "exact"
        led.write_all(np.array([1.0, 0.6, 0.3]))
        drawn = np.frombuffer(led.led.strip.frame(), dtype=np.uint8).reshape(-1, 3)
        frame = last_frame()
        assert len(frame) == 60
        assert frame[:8] == [tuple(int(v) for v in p) for p in drawn]   # same pixels, same ids
        assert frame[8:] == [(0, 0, 0)] * 52                              # dark tail
        assert any(p != (0, 0, 0) for p in frame[:8])

    def test_matrix_bigger_than_device_warns_once(self, config_dir, caplog):
        led = led_module.Led(led_config(config_dir, led_configuration="MATRIX",
                                        matrix_width="10", matrix_height="10",
                                        matrix_pattern_type="CBARS"))
        with caplog.at_level(logging.WARNING, logger="driver_nanoleaf"):
            led.write_all(np.array([1.0, 1.0, 1.0]))
            led.write_all(np.array([1.0, 1.0, 1.0]))
        assert caplog.text.count("the rest are dropped") == 1
        assert len(last_frame()) == 60

    def test_group_tiles_over_every_device_led(self, config_dir):
        cfg = led_config(config_dir, led_channel_configuration="MIRROR", pattern_type="GROUP",
                         group_size="3", group_pixels="7", group_colors="red / white / green")
        led = led_module.Led(cfg)
        assert led.sender.fit == "tile"
        assert led.led_count == 21                     # one group; the device repeats it
        led.write_all(np.array([1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0]))
        frame = last_frame()
        assert len(frame) == 60                        # 2 full groups + 18 of the third
        group = [(255, 0, 0)] * 7 + [(255, 255, 255)] * 7 + [(0, 255, 0)] * 7
        assert frame == (group * 3)[:60]

    def test_group_honours_reverse(self, config_dir):
        cfg = led_config(config_dir, led_channel_configuration="MIRROR", pattern_type="GROUP",
                         group_size="2", group_pixels="1", group_colors="red / green",
                         nanoleaf={"host": "10.0.0.9", "token": "t", "reverse": "True"})
        led = led_module.Led(cfg)
        led.all_leds_on()
        assert last_frame()[:2] == [(0, 255, 0), (255, 0, 0)]

    def test_strip_and_matrix_release_hand_back_the_scene(self, config_dir):
        for extra in ({}, {"led_configuration": "MATRIX", "matrix_width": "2",
                           "matrix_height": "2", "matrix_pattern_type": "CBARS"}):
            FakeClient.instances = []
            led = led_module.Led(led_config(config_dir, **extra))
            led.all_leds_on()
            led.release()
            assert ("select", "Northern Lights") in FakeClient.instances[0].calls

    def test_sacn_release_turns_the_strip_off(self, config_dir):
        cfg = led_config(config_dir, led_connection="SACN", sacn_address="10.0.0.5")
        led = led_module.Led(cfg)
        sent = []
        led.sender.send = sent.append
        led.led._send = sent.append
        led.all_leds_on()
        led.release()
        assert set(sent[-1]) == {0}

    def test_multiprocess_proxy_exposes_close(self, config_dir):
        """led_multiprocess proxies expose the public methods, close included."""
        from multiprocessing.managers import public_methods
        led = led_module.Led(led_config(config_dir))
        assert "close" in public_methods(led)

    def test_missing_host_fails_at_start(self, config_dir):
        cfg = led_config(config_dir, nanoleaf={"host": "", "token": ""})
        with pytest.raises(ValueError, match="host"):
            led_module.Led(cfg)

    def test_sacn_still_uses_sacn_sender(self, config_dir):
        from driver_sacn import SacnSender
        cfg = led_config(config_dir, led_connection="SACN", sacn_address="10.0.0.5")
        led = led_module.Led(cfg)
        assert isinstance(led.sender, SacnSender)
        led.close()


# ---------------------------------------------------------------------------
# Hardware wiring
# ---------------------------------------------------------------------------

class TestHardware:
    def _hardware(self, config_dir, overrides):
        (config_dir / "overrides.cfg").write_text(overrides)
        with patch.object(configuration_manager.Configuration, "add_virtual_channels"):
            cm, _, _ = configuration_manager.load_channel_config(str(config_dir),
                                                                 load_leds=False)
        cm.configs.led_multiprocess = False
        hc = hardware_controller.Hardware.__new__(hardware_controller.Hardware)
        hc.cm = cm
        hc.network = SimpleNamespace(networking="off")
        hc.outputs, hc.led = [], []
        for name in cm.configs.led:
            hc._add_led(name)
        cm.add_virtual_channels()
        hc._add_configured_outputs()
        return hc

    def _two_sets(self, config_dir, extra=""):
        common = dict(led_channel_configuration="EXTEND", led_channel_count="6",
                      per_channel="1", pattern_type="FULL", pattern_color_map="MONO",
                      max_brightness="100", threaded="False", update_throttle="0")
        write_led(config_dir, "front.cfg", nanoleaf={"host": "10.0.0.1", "token": "t",
                                                     "leds": "6"}, **common)
        write_led(config_dir, "back.cfg", nanoleaf={"host": "10.0.0.2", "token": "t",
                                                    "leds": "6"}, **common)
        return self._hardware(config_dir, "[hardware]\ngpio_pins = 0,1,2,3,4,5,6\n"
                                          "[configs]\nled_config = front.cfg,back.cfg\n" + extra)

    def test_two_sets_each_follow_their_columns(self, config_dir):
        hc = self._two_sets(config_dir)
        assert hc.cm.hardware.gpio_len == 19
        # NANOLEAF is always threaded, even with threaded = False
        assert all(isinstance(o, ThreadedOutput) for o in hc.outputs)
        frame = np.zeros(19, dtype="float32")
        frame[7:13] = 1.0
        for output in hc.outputs:
            output.inner.write_frame(frame)
        assert set(last_frame("10.0.0.1")) == {(255, 255, 255)}
        assert set(last_frame("10.0.0.2")) == {(0, 0, 0)}
        hc.close_outputs()
        assert FakeSender.by_host["10.0.0.1"].closed and FakeSender.by_host["10.0.0.2"].closed

    def test_real_hardware_init_without_virtual_channels(self, tmp_path, monkeypatch):
        """The migrated setup (relays + two NANOLEAF EXTEND sets, no virtual
        channels) builds a full Hardware: create_lights and set_overrides run."""
        home = tmp_path / "home"
        cfg = home / "config"
        cfg.mkdir(parents=True)
        shutil.copy(os.path.join(REPO_CONFIG, "defaults.cfg"), cfg / "defaults.cfg")
        shutil.copy(os.path.join(REPO_CONFIG, "led1.defaults.cfg"), cfg / "led1.defaults.cfg")
        for name, host in (("front.cfg", "10.0.0.1"), ("back.cfg", "10.0.0.2")):
            write_led(cfg, name, nanoleaf={"host": host, "token": "t"},
                      led_channel_configuration="EXTEND", led_channel_count="6")
        overrides = cfg / "overrides.cfg"
        overrides.write_text("[hardware]\ngpio_pins = 0,1,2,3,4,5,6\n"
                             "[configs]\nled_config = front.cfg,back.cfg\n"
                             "[network]\nnetworking = off\n")
        monkeypatch.setenv("SYNCHRONIZED_LIGHTS_HOME", str(home))
        monkeypatch.setattr(hardware_controller, "cm", hardware_controller.cm)  # restored after
        hc = hardware_controller.Hardware(param_config=str(overrides))
        hw = hc.cm.hardware
        assert (hw.gpio_len, hw.physical_gpio_len) == (19, 7)
        assert len(hc.channels) == 19
        assert [c.pin_number for c in hc.channels][7:] == list(range(1000, 1012))
        assert len(hc.outputs) == 2
        hc.close_outputs()

    def test_output_section_on_same_host_is_skipped(self, config_dir, caplog):
        with caplog.at_level(logging.ERROR):
            hc = self._two_sets(config_dir, "[output:old]\ntype = nanoleaf\n"
                                            "host = 10.0.0.1\ntoken = t\n"
                                            "[output:other]\ntype = nanoleaf\n"
                                            "host = 10.0.0.3\ntoken = t\n")
        names = [o.name for o in hc.outputs]
        assert not any(n.endswith("nanoleaf:old") for n in names)
        assert any(n.endswith("nanoleaf:other") for n in names)
        assert "already driven by a NANOLEAF LED config" in caplog.text
        hc.close_outputs()


# ---------------------------------------------------------------------------
# API: device registry, config viewer
# ---------------------------------------------------------------------------

class TestApi:
    def test_device_registry_role(self, config_dir):
        from api.services.devices import config_devices
        write_led(config_dir, "nl.cfg", nanoleaf={"host": "10.0.0.9", "token": "t"})
        (config_dir / "overrides.cfg").write_text(
            "[hardware]\ngpio_pins = 0\n[configs]\nled_config = nl.cfg\n")
        items = {d["config_key"]: d for d in config_devices(str(config_dir))}
        nl_dev = items["led:nl.cfg"]
        assert (nl_dev["role"], nl_dev["address"], nl_dev["port"]) == ("nanoleaf", "10.0.0.9", 16021)

    def test_token_masked_in_effective_view(self, config_dir):
        from api.services import config_files as cf
        write_led(config_dir, "nl.cfg", nanoleaf={"host": "h", "token": "s3cret"})
        (config_dir / "overrides.cfg").write_text("[configs]\nled_config = nl.cfg\n")
        view = cf.effective_config(str(config_dir))
        assert "s3cret" not in str(view)
        assert view["led_configs"]["nl.cfg"]["sections"]["nanoleaf"]["token"] == cf.MASK

    def test_validator_knows_nanoleaf_keys(self, config_dir):
        from api.services import config_files as cf
        (config_dir / "overrides.cfg").write_text("[configs]\nled_config = nl.cfg\n")
        text = "[led]\nled_connection = NANOLEAF\n[nanoleaf]\nhost = h\nbogus = 1\n"
        assert cf.validate(str(config_dir), "nl.cfg", text) == ["Unknown key 'bogus' in [nanoleaf]"]


class TestDeprecation:
    def test_validator_flags_old_nanoleaf_and_virtual_channels(self, config_dir):
        from api.services import config_files as cf
        text = ("[hardware]\nvirtual_channels = 6  # nanoleaf\n"
                "[output:nl]\ntype = nanoleaf\nhost = h\n")
        warnings = cf.validate(str(config_dir), "overrides.cfg", text)
        assert any("[output:nl] type = nanoleaf is deprecated" in w for w in warnings)
        assert any("[hardware] virtual_channels is deprecated" in w for w in warnings)
        assert all("docs/nanoleaf.md" in w for w in warnings)

    def test_validator_quiet_when_off(self, config_dir):
        from api.services import config_files as cf
        assert cf.validate(str(config_dir), "overrides.cfg", "[hardware]\nvirtual_channels = 0\n") == []

    def test_startup_warns_for_old_output(self, config_dir, caplog):
        (config_dir / "overrides.cfg").write_text(
            "[hardware]\ngpio_pins = 0\n[output:nl]\ntype = nanoleaf\nhost = h\ntoken = t\n")
        cm, _, _ = configuration_manager.load_channel_config(str(config_dir), load_leds=False)
        hc = hardware_controller.Hardware.__new__(hardware_controller.Hardware)
        hc.cm, hc.outputs = cm, []
        with caplog.at_level(logging.WARNING):
            hc._add_configured_outputs()
        assert len(hc.outputs) == 1   # still works
        assert "type = nanoleaf is deprecated" in caplog.text
        hc.close_outputs()

    def test_startup_warns_for_virtual_channels(self, tmp_path, monkeypatch, caplog):
        overrides = tmp_path / "virtual.cfg"
        overrides.write_text("[hardware]\ngpio_pins = 0,1,2\nvirtual_channels = 2\n"
                             "[configs]\nled_config =\n[network]\nnetworking = off\n")
        monkeypatch.setattr(hardware_controller, "cm", hardware_controller.cm)  # restored after
        with caplog.at_level(logging.WARNING):
            hc = hardware_controller.Hardware(param_config=str(overrides))
        assert hc.cm.hardware.gpio_len == 5   # still works
        assert "virtual_channels is deprecated" in caplog.text

    def test_no_warning_for_the_new_path(self, tmp_path, monkeypatch, caplog):
        overrides = tmp_path / "plain.cfg"
        overrides.write_text("[hardware]\ngpio_pins = 0,1,2\n"
                             "[configs]\nled_config =\n[network]\nnetworking = off\n")
        monkeypatch.setattr(hardware_controller, "cm", hardware_controller.cm)
        with caplog.at_level(logging.WARNING):
            hardware_controller.Hardware(param_config=str(overrides))
        assert "deprecated" not in caplog.text


# ---------------------------------------------------------------------------
# pre/postshow ([lightshow] prepostshow_leds) through the real output chain
# ---------------------------------------------------------------------------

class TestPrePostShowChain:
    def _hc(self, monkeypatch, outputs, channels=3):
        cm = SimpleNamespace(hardware=SimpleNamespace(physical_gpio_len=channels,
                                                      gpio_len=channels))
        monkeypatch.setattr(hardware_controller, "cm", cm)
        hc = hardware_controller.Hardware.__new__(hardware_controller.Hardware)
        hc.server = False
        hc.channels = [SimpleNamespace(set_action=lambda *a: None) for _ in range(channels)]
        hc.outputs = outputs
        hc.network = SimpleNamespace(unset_playing=lambda: None,
                                     close_connection=lambda: None)
        hc.set_pins_as_inputs = lambda: None
        return hc

    def test_mirror_ignores_update_throttle(self, config_dir, monkeypatch):
        """Mirror sends a frame per change; a throttled LED must not drop one."""
        cfg = led_config(config_dir, led_channel_configuration="MIRROR", per_channel="1",
                         pattern_type="FULL", pattern_color_map="MONO",
                         update_throttle="1", nanoleaf={"host": "10.0.0.9", "token": "t",
                                                        "leds": "7"})
        led = led_module.Led(cfg)
        hc = self._hc(monkeypatch, [LedOutput(led, "MIRROR", 7, 7)], channels=7)
        hc.set_prepostshow_leds("mirror")
        # throttle 1 skips every other draw: the third change would be lost
        hc.set_light(0, False, 1.0)
        hc.set_light(2, False, 1.0)
        hc.set_light(2, False, 0.0)
        white, off = (255, 255, 255), (0, 0, 0)
        assert last_frame() == [white] + [off] * 6

    def test_restore_then_clean_up_keeps_the_scene(self, config_dir, monkeypatch):
        cfg = led_config(config_dir, led_channel_configuration="MIRROR", per_channel="1",
                         pattern_type="FULL", pattern_color_map="MONO")
        out = ThreadedOutput(LedOutput(led_module.Led(cfg), "MIRROR", 7, 7))
        hc = self._hc(monkeypatch, [out], channels=7)
        out.start()
        hc.write_outputs(np.ones(7))                      # the song's last frame
        assert out.flush(timeout=2)
        hc.set_prepostshow_leds("restore")                # postshow starts
        assert out.flush(timeout=2)
        client = FakeClient.instances[0]
        udp = FakeSender.by_host["10.0.0.9"]
        calls, frames = len(client.calls), len(udp.frames)
        assert ("select", "Northern Lights") in client.calls
        hc.set_light(0, True, 0.0)                        # the postshow script runs
        hc.turn_on_lights(True)
        hc.clean_up()                                     # play_song's clean-up
        hc.write_outputs(np.zeros(7))                     # exit_function's lights-off
        assert len(udp.frames) == frames                  # never blacked out
        assert ("extControl", "v2") not in client.calls[calls:]
