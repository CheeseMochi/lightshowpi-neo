"""Client status file, Prometheus textfile metrics and the silence blackout.

Sockets and GPIO are fakes, so these run anywhere.
"""
import configparser
import importlib
import json
import math
import os
import socket
import sys
import types
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

import client_status
import configuration_manager
import hardware_controller
import networking
import networking_sacn
from e131packet import E131Packet

pytestmark = pytest.mark.unit


class FakeClock:
    def __init__(self, now=1000.0):
        self.now = now

    def __call__(self):
        return self.now


class Pins:
    """Stand-in for the GPIO backend: records what each channel drove."""

    def __init__(self):
        self.levels = {}

    def write(self, pin, value):
        self.levels[pin] = value


def make_channels(n=4, active_low=False, pins=None):
    pins = pins if pins is not None else Pins()
    channels = []
    for i in range(n):
        ch = hardware_controller.Channel(i, False, active_low, 100)
        ch.action = (lambda p: (lambda b: pins.write(p, int(b > 0.5))))(i)
        channels.append(ch)
    return channels


class FakeNet:
    """A client network whose receive() plays back a script.

    Items: a frame tuple, None (bad packet) or "timeout".
    """

    def __init__(self, script, channels):
        self.script = list(script)
        self.channels = channels
        self.rx_timed_out = False

    def receive(self):
        item = self.script.pop(0) if self.script else "timeout"
        if item == "timeout":
            self.rx_timed_out = True
            return None
        return item


def make_hardware(net, channels, monkeypatch):
    cm = SimpleNamespace(hardware=SimpleNamespace(
        gpio_len=len(channels), physical_gpio_len=len(channels),
        gpio_pins=list(range(len(channels)))))
    monkeypatch.setattr(hardware_controller, "cm", cm)
    hw = hardware_controller.Hardware.__new__(hardware_controller.Hardware)
    hw.network = net
    hw.server = False
    hw.channels = channels
    hw.outputs = []
    return hw


# --- ClientStats / status JSON -------------------------------------------

class TestStatusJson:
    def test_round_trip_with_numpy_levels(self, monkeypatch, tmp_path):
        clock, wall = FakeClock(50.0), FakeClock(1.7e9)
        stats = client_status.ClientStats(mode="sacn_client", clock=clock, wall=wall)
        channels = make_channels(4)
        net = FakeNet([(np.array([1.0, 0.0, 0.75, 0.2], dtype="float32"),)], [0, 1, 2, 3])
        hw = make_hardware(net, channels, monkeypatch)
        hw.client_stats = stats
        hw.receive_and_process()
        clock.now = 52.5

        path = tmp_path / "shm" / "client_status.json"
        writer = client_status.StatusWriter(stats, channels, str(path),
                                            clock=clock, wall=wall)
        assert writer.write_once()
        status = json.loads(path.read_text())

        assert status["schema"] == 1
        assert status["running"] is True
        assert status["pid"] == os.getpid()
        assert status["mode"] == "sacn_client"
        assert status["packets_total"] == 1
        assert status["packets_bad"] == 0
        assert status["last_packet_mono"] == 50.0
        assert status["last_packet_wall"] == 1.7e9
        assert status["last_packet_age_s"] == 2.5
        assert status["written_mono"] == 52.5
        assert status["channel_levels"] == pytest.approx([1.0, 0.0, 0.75, 0.2])
        assert status["expected"] == [True, False, True, False]
        assert status["expected_pin"] == [1, 0, 1, 0]
        assert status["overrides"] == {"always_on": [], "always_off": [], "inverted": []}
        assert status["relay_readback"] is None
        assert status["relay_mismatch"] is None
        assert "boot_id" in status
        assert oct(os.stat(path).st_mode & 0o777) == oct(0o644)

    def test_never_received_is_null(self, tmp_path):
        stats = client_status.ClientStats()
        status = client_status.build_status(stats, make_channels(2))
        assert status["last_packet_mono"] is None
        assert status["last_packet_age_s"] is None
        assert status["expected"] == [None, None]
        json.dumps(status)

    def test_active_low_and_overrides(self):
        channels = make_channels(3, active_low=True)
        channels[0].set_always_on(True)
        channels[2].set_inverted(True)
        for ch in channels:
            ch.set_action(True, 0.0)
        state = client_status.channel_state(channels)
        # active low: logical off drives the pin high; always_on forces 1
        assert state["overrides"] == {"always_on": [1], "always_off": [], "inverted": [3]}
        assert state["expected_pin"][1] == 1
        assert state["expected"][1] is False

    def test_control_and_bad_packets_counted(self, monkeypatch):
        stats = client_status.ClientStats()
        channels = make_channels(2)
        net = FakeNet([None, None, "timeout"], [0, 1])
        hw = make_hardware(net, channels, monkeypatch)
        hw.client_stats = stats
        for _ in range(3):
            hw.receive_and_process()
        snap = stats.snapshot()
        assert snap["packets_bad"] == 2  # the timeout isn't a bad packet
        assert snap["packets_total"] == 0
        stats.record_control("overrides")
        assert stats.snapshot()["last_control_type"] == "overrides"
        assert stats.snapshot()["last_control_msg"] is not None

    def test_legacy_pin_messages_count_as_packets(self, monkeypatch):
        stats = client_status.ClientStats()
        channels = make_channels(2)
        net = FakeNet([(networking.BcastPin(pin=1, brightness=1.0, use_overrides=False),)],
                      [0, 1])
        hw = make_hardware(net, channels, monkeypatch)
        hw.client_stats = stats
        hw.receive_and_process()
        assert stats.snapshot()["packets_total"] == 1
        assert client_status.channel_state(channels)["expected"] == [None, True]


# --- Readback ------------------------------------------------------------

class TestReadback:
    def test_mismatch_counted(self):
        channels = make_channels(3)
        for ch, level in zip(channels, (1.0, 0.0, 1.0)):
            ch.set_action(False, level)
        status = client_status.build_status(client_status.ClientStats(), channels,
                                            readback=lambda: [1, 1, None])
        assert status["relay_readback"] == [1, 1, None]
        assert status["relay_mismatch"] == 1

    def test_active_low_readback_in_logical_domain(self):
        channels = make_channels(2, active_low=True)
        channels[0].set_action(False, 1.0)  # light on: pin driven low
        channels[1].set_action(False, 0.0)  # light off: pin driven high
        status = client_status.build_status(client_status.ClientStats(), channels,
                                            readback=lambda: [0, 1])
        assert status["expected"] == [True, False]
        assert status["relay_readback"] == [1, 0]  # same domain as expected
        assert status["relay_readback_pin"] == [0, 1]
        assert status["relay_mismatch"] == 0
        _, _, samples = parse_prom(client_status.render_prometheus(status))
        assert samples['lightshow_client_channel_readback{channel="0"}'] == 1
        assert samples['lightshow_client_channel_expected{channel="0"}'] == 1
        assert samples["lightshow_client_relay_mismatch"] == 0

    def test_real_gpio_adapter_readback(self, monkeypatch):
        import gpio_adapter
        lgpio = Mock()
        lgpio.gpio_read.side_effect = lambda handle, bcm: 1 if bcm == 17 else 0
        monkeypatch.setattr(gpio_adapter, "lgpio", lgpio)
        monkeypatch.setattr(gpio_adapter, "_chip_handle", 7)
        monkeypatch.setattr(gpio_adapter, "_translate_pin", lambda pin: pin)
        monkeypatch.setattr(hardware_controller, "wiringpi", gpio_adapter)
        hw = hardware_controller.Hardware.__new__(hardware_controller.Hardware)
        channels = make_channels(2)
        channels[0].pin_number, channels[1].pin_number = 17, 70  # 70: expander
        hw.channels = channels
        assert hw.read_relay_levels() == [1, None]
        lgpio.gpio_read.assert_called_once_with(7, 17)

    def test_channel_changing_during_read_is_skipped(self):
        channels = make_channels(2)
        for ch in channels:
            ch.set_action(False, 0.0)

        def readback():
            channels[0].set_action(False, 1.0)  # the show writes mid-read
            return [0, 0]

        status = client_status.build_status(client_status.ClientStats(), channels,
                                            readback=readback)
        assert status["relay_readback"] == [None, 0]
        assert status["relay_mismatch"] == 0

    def test_readback_error_gives_none(self):
        def boom():
            raise RuntimeError("gpio gone")
        status = client_status.build_status(client_status.ClientStats(), make_channels(1),
                                            readback=boom)
        assert status["relay_readback"] is None

    def test_hardware_readback_none_on_mock_backend(self, monkeypatch):
        hw = hardware_controller.Hardware.__new__(hardware_controller.Hardware)
        hw.channels = make_channels(2)
        monkeypatch.setattr(hardware_controller, "wiringpi",
                            types.SimpleNamespace(__name__="wiring_pi"))
        assert hw.read_relay_levels() is None

    def test_hardware_readback_via_lgpio(self, monkeypatch):
        lgpio = Mock()
        lgpio.gpio_read.side_effect = lambda handle, pin: {17: 1, 18: 0}[pin]
        fake = types.SimpleNamespace(__name__="gpio_adapter", lgpio=lgpio, _chip_handle=3,
                                     _translate_pin=lambda pin: {0: 17, 1: 18}[pin])
        monkeypatch.setattr(hardware_controller, "wiringpi", fake)
        hw = hardware_controller.Hardware.__new__(hardware_controller.Hardware)
        channels = make_channels(3)
        channels[2].pwm = True
        hw.channels = channels
        assert hw.read_relay_levels() == [1, 0, None]

    def test_hardware_readback_none_when_uninitialised(self, monkeypatch):
        fake = types.SimpleNamespace(__name__="gpio_adapter", lgpio=Mock(), _chip_handle=None)
        monkeypatch.setattr(hardware_controller, "wiringpi", fake)
        hw = hardware_controller.Hardware.__new__(hardware_controller.Hardware)
        hw.channels = make_channels(1)
        assert hw.read_relay_levels() is None


# --- Atomic writes and error survival ------------------------------------

class TestAtomicWrite:
    def test_replace_failure_keeps_old_file(self, tmp_path, monkeypatch):
        path = tmp_path / "status.json"
        path.write_text("old\n")

        def fail(src, dst):
            raise OSError(28, "No space left on device")
        monkeypatch.setattr(client_status.os, "replace", fail)
        with pytest.raises(OSError):
            client_status.atomic_write(str(path), "new\n")
        assert path.read_text() == "old\n"
        assert os.listdir(tmp_path) == ["status.json"]  # temp file removed

    def test_writer_survives_errors_and_recovers(self, tmp_path, monkeypatch, caplog):
        path = tmp_path / "status.json"
        writer = client_status.StatusWriter(client_status.ClientStats(), make_channels(1),
                                            str(path))
        real_replace = os.replace
        monkeypatch.setattr(client_status.os, "replace",
                            Mock(side_effect=OSError(13, "Permission denied")))
        with caplog.at_level("ERROR"):
            assert writer.write_once() is False
            assert writer.write_once() is False
        assert len([r for r in caplog.records if "write failed" in r.message]) == 1
        monkeypatch.setattr(client_status.os, "replace", real_replace)
        assert writer.write_once() is True
        assert json.loads(path.read_text())["schema"] == 1

    def test_thread_writes_and_stops_with_final_status(self, tmp_path):
        path = tmp_path / "d" / "status.json"
        prom_dir = tmp_path / "prom"
        writer = client_status.StatusWriter(client_status.ClientStats(), make_channels(1),
                                            str(path), interval=0.1,
                                            metrics_textfile_dir=str(prom_dir))
        assert writer.daemon
        writer.start()
        writer.stop()
        assert not writer.is_alive()
        assert json.loads(path.read_text())["running"] is False
        assert "lightshow_client_up 0" in (prom_dir / "lightshow_client.prom").read_text()
        assert writer.writes >= 1

    def test_prom_rewritten_at_most_every_metrics_interval(self, tmp_path, monkeypatch):
        now = [100.0]
        prom_dir = tmp_path / "prom"
        writer = client_status.StatusWriter(client_status.ClientStats(), make_channels(1),
                                            str(tmp_path / "status.json"),
                                            metrics_textfile_dir=str(prom_dir),
                                            metrics_interval=15.0, clock=lambda: now[0])
        prom_writes = []
        real_write = client_status.atomic_write

        def counting_write(path, text):
            if path.endswith(".prom"):
                prom_writes.append(now[0])
            return real_write(path, text)

        monkeypatch.setattr(client_status, "atomic_write", counting_write)
        for _ in range(15):          # 15 one-second status writes
            assert writer.write_once() is True
            now[0] += 1.0
        assert len(prom_writes) == 1
        assert writer.writes == 15   # the JSON still updates every tick
        now[0] = 115.0
        writer.write_once()
        assert prom_writes == [100.0, 115.0]
        writer.write_once(running=False)   # the final write always lands
        assert prom_writes == [100.0, 115.0, 115.0]
        assert "lightshow_client_up 0" in (prom_dir / "lightshow_client.prom").read_text()

    def test_metrics_interval_zero_writes_every_time(self, tmp_path):
        writer = client_status.StatusWriter(client_status.ClientStats(), make_channels(1),
                                            str(tmp_path / "s.json"),
                                            metrics_textfile_dir=str(tmp_path / "p"),
                                            metrics_interval=0, clock=lambda: 5.0)
        assert writer._prom_due(True) is True
        writer.write_once()
        assert writer._prom_due(True) is True


# --- Prometheus text format ----------------------------------------------

def parse_prom(text):
    helps, types_, samples = {}, {}, {}
    for line in text.splitlines():
        if line.startswith("# HELP "):
            name, _, rest = line[7:].partition(" ")
            helps[name] = rest
        elif line.startswith("# TYPE "):
            name, kind = line[7:].split(" ")
            types_[name] = kind
        else:
            key, value = line.rsplit(" ", 1)
            samples[key] = float(value)
    return helps, types_, samples


class TestPrometheus:
    def _status(self, readback=None):
        clock = FakeClock(10.0)
        stats = client_status.ClientStats(clock=clock, wall=FakeClock(1.7e9))
        stats.record_packet()
        stats.record_bad()
        channels = make_channels(2)
        channels[0].set_action(False, 1.0)
        channels[1].set_action(False, 0.0)
        clock.now = 13.0
        return client_status.build_status(stats, channels, readback=readback, clock=clock)

    def test_format(self):
        text = client_status.render_prometheus(self._status())
        assert text.endswith("\n")
        helps, types_, samples = parse_prom(text)
        assert set(helps) == set(types_)
        assert types_["lightshow_client_packets_total"] == "counter"
        assert samples["lightshow_client_up"] == 1
        assert samples["lightshow_client_start_time_seconds"] == 1.7e9
        assert samples["lightshow_client_packets_total"] == 1
        assert samples["lightshow_client_packets_bad_total"] == 1
        assert samples["lightshow_client_last_packet_age_seconds"] == 3.0
        assert samples['lightshow_client_channel_expected{channel="0"}'] == 1
        assert samples['lightshow_client_channel_expected{channel="1"}'] == 0
        # no readback: no readback or mismatch metrics at all
        assert not any("readback" in k or "mismatch" in k for k in samples)

    def test_readback_metrics(self):
        text = client_status.render_prometheus(self._status(readback=lambda: [0, 0]))
        _, _, samples = parse_prom(text)
        assert samples['lightshow_client_channel_readback{channel="0"}'] == 0
        assert samples["lightshow_client_relay_mismatch"] == 1

    def test_never_received_age_is_nan(self):
        status = client_status.build_status(client_status.ClientStats(), [])
        _, _, samples = parse_prom(client_status.render_prometheus(status))
        assert math.isnan(samples["lightshow_client_last_packet_age_seconds"])


# --- Silence blackout ----------------------------------------------------

class TestSilenceBlackout:
    def test_fires_once_after_timeout_and_rearms(self, monkeypatch):
        clock = FakeClock(0.0)
        pins = Pins()
        channels = make_channels(2, pins=pins)
        frame = (np.array([1.0, 1.0], dtype="float32"),)
        net = FakeNet([frame], [0, 1])
        hw = make_hardware(net, channels, monkeypatch)
        hw.client_stats = client_status.ClientStats(clock=clock)
        hw.silence_blackout = client_status.SilenceBlackout(5.0, clock=clock)

        hw.receive_and_process()
        assert pins.levels == {0: 1, 1: 1}
        clock.now = 4.0
        hw.receive_and_process()  # timeout, not yet
        assert pins.levels == {0: 1, 1: 1}
        clock.now = 5.5
        hw.receive_and_process()
        assert pins.levels == {0: 0, 1: 0}
        assert hw.client_stats.snapshot()["blackouts"] == 1

        channels[0].set_action(False, 1.0)  # fires only once
        clock.now = 9.0
        hw.receive_and_process()
        assert pins.levels[0] == 1

        net.script = [frame]  # frames return: re-armed
        hw.receive_and_process()
        assert not hw.client_stats.snapshot()["blacked_out"]
        clock.now = 20.0
        hw.receive_and_process()
        assert hw.client_stats.snapshot()["blackouts"] == 2

    def test_not_armed_before_first_frame(self):
        clock = FakeClock(0.0)
        guard = client_status.SilenceBlackout(1.0, clock=clock)
        clock.now = 100.0
        assert guard.check() is False

    def test_foreign_traffic_does_not_prevent_blackout(self, monkeypatch):
        clock = FakeClock(0.0)
        pins = Pins()
        channels = make_channels(1, pins=pins)
        net = FakeNet([(np.array([1.0], dtype="float32"),)] + [None] * 5, [0])
        hw = make_hardware(net, channels, monkeypatch)
        hw.silence_blackout = client_status.SilenceBlackout(2.0, clock=clock)
        hw.receive_and_process()
        for t in (1.0, 2.0, 3.0):
            clock.now = t
            hw.receive_and_process()
        assert pins.levels[0] == 0

    def test_disabled_does_nothing(self, monkeypatch):
        pins = Pins()
        channels = make_channels(1, pins=pins)
        net = FakeNet([(np.array([1.0], dtype="float32"),), None, "timeout"], [0])
        hw = make_hardware(net, channels, monkeypatch)
        assert hw.client_stats is None and hw.silence_blackout is None
        for _ in range(3):
            hw.receive_and_process()
        assert pins.levels == {0: 1}


# --- Networking receive timeouts -----------------------------------------

class TimeoutSocket:
    def __init__(self):
        self.timeout = None

    def settimeout(self, seconds):
        self.timeout = seconds

    def recvfrom(self, size):
        raise socket.timeout()


class TestReceiveTimeout:
    def test_legacy_timeout_returns_none_not_zero_frame(self):
        net = networking.Networking.__new__(networking.Networking)
        net.network_stream = TimeoutSocket()
        net.network_buffer = 4096
        net.set_receive_timeout(1.0)
        assert net.network_stream.timeout == 1.0
        assert net.receive() is None
        assert net.rx_timed_out is True

    def test_sacn_timeout_flagged(self):
        net = networking_sacn.SACNNetworking.__new__(networking_sacn.SACNNetworking)
        net.network_stream = TimeoutSocket()
        net.set_receive_timeout(1.0)
        assert net.receive() is None
        assert net.rx_timed_out is True

    def test_sacn_bad_packet_not_flagged_as_timeout(self):
        class Junk:
            def recvfrom(self, size):
                return b"junk", ("10.0.0.1", 5568)
        net = networking_sacn.SACNNetworking.__new__(networking_sacn.SACNNetworking)
        net.network_stream = Junk()
        assert net.receive() is None
        assert getattr(net, "rx_timed_out", False) is False


# --- Config --------------------------------------------------------------

def config_with(text):
    cfg = configuration_manager.Configuration.__new__(configuration_manager.Configuration)
    cfg.config = configparser.RawConfigParser(allow_no_value=True)
    cfg.config.read_string(text)
    cfg.set_client()
    return cfg.client


class TestConfig:
    def test_defaults_when_section_missing(self):
        client = config_with("[network]\nport = 1\n")
        assert client.status_enabled is False
        assert client.status_file == "/dev/shm/lightshowpi/client_status.json"
        assert client.status_interval == 1.0
        assert client.metrics_textfile_dir == ""
        assert client.metrics_interval == 15.0
        assert client.silence_blackout_s == 0.0

    def test_values_read(self):
        client = config_with("[client]\nstatus_enabled = True\nstatus_interval = 2.5\n"
                             "metrics_textfile_dir = /var/lib/prom\n"
                             "metrics_interval = 30\n"
                             "silence_blackout_s = 30\n")
        assert client.status_enabled is True
        assert client.status_interval == 2.5
        assert client.metrics_textfile_dir == "/var/lib/prom"
        assert client.metrics_interval == 30.0
        assert client.silence_blackout_s == 30.0

    def test_garbage_values_fall_back(self):
        client = config_with("[client]\nstatus_enabled = maybe\nstatus_interval = fast\n"
                             "silence_blackout_s = -4\nstatus_file =\n")
        assert client.status_enabled is False
        assert client.status_interval == 1.0
        assert client.silence_blackout_s == 0.0
        assert client.status_file == "/dev/shm/lightshowpi/client_status.json"

    def test_defaults_cfg_parses_with_client_keys(self):
        path = os.path.join(os.environ["SYNCHRONIZED_LIGHTS_HOME"], "config", "defaults.cfg")
        parser = configparser.RawConfigParser(allow_no_value=True)
        parser.read(path)
        assert parser.getboolean("client", "status_enabled") is False
        assert parser.getfloat("client", "silence_blackout_s") == 0
        assert parser.getboolean("client", "supervise") is False


# --- network_client wiring -----------------------------------------------

@pytest.fixture(scope="module")
def sl():
    """synchronized_lights, importable without ALSA."""
    stubbed = False
    try:
        import alsaaudio  # noqa: F401
    except ImportError:
        sys.modules["alsaaudio"] = types.ModuleType("alsaaudio")
        stubbed = True
    had_module = "synchronized_lights" in sys.modules
    try:
        module = importlib.import_module("synchronized_lights")
    except Exception as error:  # pragma: no cover - depends on the platform
        module = None
        reason = str(error)
    try:
        if module is None:
            pytest.skip(f"synchronized_lights not importable: {reason}")
        yield module
    finally:
        if stubbed:
            sys.modules.pop("alsaaudio", None)
            if not had_module:
                sys.modules.pop("synchronized_lights", None)


class TestStartClientStatus:
    def _setup(self, sl, monkeypatch, **client):
        values = dict(status_enabled=False, status_file="", status_interval=0.1,
                      metrics_textfile_dir="", metrics_interval=15.0,
                      silence_blackout_s=0.0)
        values.update(client)
        cm = SimpleNamespace(client=SimpleNamespace(**values),
                             network=SimpleNamespace(networking="sacn_client"))
        hc = hardware_controller.Hardware.__new__(hardware_controller.Hardware)
        hc.channels = make_channels(2)
        hc.network = Mock()
        monkeypatch.setattr(sl, "cm", cm, raising=False)
        monkeypatch.setattr(sl, "hc", hc, raising=False)
        return hc

    def test_all_off_by_default(self, sl, monkeypatch):
        hc = self._setup(sl, monkeypatch)
        assert sl.Lightshow.start_client_status() is None
        assert hc.client_stats is None and hc.silence_blackout is None
        hc.network.set_receive_timeout.assert_not_called()

    def test_enabled_starts_writer_and_blackout(self, sl, monkeypatch, tmp_path):
        path = tmp_path / "status.json"
        hc = self._setup(sl, monkeypatch, status_enabled=True, status_file=str(path),
                         silence_blackout_s=10.0)
        writer = sl.Lightshow.start_client_status()
        try:
            assert writer.is_alive()
            assert hc.client_stats is writer.stats
            hc.network.set_receive_timeout.assert_called_once_with(1.0)
            assert hc.silence_blackout.timeout_s == 10.0
        finally:
            assert sl.Lightshow.stop_client_status(writer) is None
        assert json.loads(path.read_text())["running"] is False

    def test_real_packet_through_sacn_client(self, monkeypatch):
        """An actual E1.31 frame updates the counters and expected state."""
        monkeypatch.setattr(networking_sacn.SACNNetworking, "setup", lambda self: None)
        cm = SimpleNamespace(
            network=SimpleNamespace(
                networking="sacn_client", sacn_address="", sacn_port=5568,
                sacn_control_port=8889, universe_start=100, universe_boundary=512,
                enable_multicast=False, sacn_priority=100, channels=[0, 1],
                get_overrides=True),
            hardware=SimpleNamespace(gpio_len=2))
        net = networking_sacn.SACNNetworking(cm)
        packet = E131Packet(name="LightShowPi", universe=100, data=[255, 0],
                            sequence=1).packet_data

        class OnePacket:
            def recvfrom(self, size):
                return bytes(packet), ("10.0.0.2", 5568)
        net.network_stream = OnePacket()
        net.control_stream = None
        channels = make_channels(2)
        hw = make_hardware(net, channels, monkeypatch)
        hw.client_stats = client_status.ClientStats()
        hw.receive_and_process()
        assert hw.client_stats.snapshot()["packets_total"] == 1
        assert client_status.channel_state(channels)["expected"] == [True, False]
