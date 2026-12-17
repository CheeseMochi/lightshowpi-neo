"""Server keepalive: resend the last frame while the show sends nothing, on the
legacy (pickle/JSON) and sACN transports. Sockets and the clock are faked; the
background thread is parked so tests drive tick() themselves."""

import configparser
import json
import os
import pickle
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import networking
import networking_sacn
from network_keepalive import Keepalive


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


_parked = []


def park(net, clock, interval=1.0):
    """Swap in a keepalive on the fake clock whose thread never ticks."""
    net._keepalive = Keepalive(interval, net._resend_last, clock=clock, poll=3600)
    _parked.append(net._keepalive)
    return net._keepalive


@pytest.fixture(autouse=True)
def stop_parked_keepalives():
    """Stop the parked threads so they don't outlive the test (and pin its mocks)."""
    yield
    while _parked:
        _parked.pop().stop()


def legacy(monkeypatch, mode="server", interval=1.0, clients=("10.0.0.2",)):
    monkeypatch.setattr(networking.Networking, "setup", lambda self: None)
    network = SimpleNamespace(networking=mode, ip_clients=list(clients), port=8888,
                              buffer=1024, channels={}, get_overrides=False,
                              keepalive_interval=interval)
    net = networking.Networking(SimpleNamespace(
        network=network, hardware=SimpleNamespace(gpio_len=3)))
    net.network_stream = Mock()
    return net


def sacn(monkeypatch, mode="sacn_server", interval=1.0):
    monkeypatch.setattr(networking_sacn.SACNNetworking, "setup", lambda self: None)
    network = SimpleNamespace(
        networking=mode, sacn_address="10.0.0.2", sacn_port=5568, sacn_control_port=8889,
        universe_start=100, universe_boundary=512, enable_multicast=False,
        sacn_priority=100, channels=list(range(3)), get_overrides=True,
        keepalive_interval=interval)
    net = networking_sacn.SACNNetworking(SimpleNamespace(
        network=network, hardware=SimpleNamespace(gpio_len=3)))
    net.network_stream = Mock()
    net.target_address = "10.0.0.2"
    return net


def sent(net):
    return [c.args[0] for c in net.network_stream.sendto.call_args_list]


# ---------------------------------------------------------------------------
# Keepalive itself
# ---------------------------------------------------------------------------

@pytest.mark.unit
class TestKeepalive:

    def test_resends_only_after_a_quiet_interval(self):
        clock, resend = Clock(), Mock()
        k = Keepalive(1.0, resend, clock=clock, poll=3600)
        assert k.tick() is False            # nothing sent yet: nothing to repeat
        k.sent()
        clock.now += 0.9
        assert k.tick() is False
        clock.now += 0.2
        assert k.tick() is True
        resend.assert_called_once()
        clock.now += 0.5                    # the resend restarts the interval
        assert k.tick() is False
        k.stop()

    def test_zero_interval_is_off_and_starts_no_thread(self):
        k = Keepalive(0, Mock())
        k.sent()
        assert k.enabled is False and k._thread is None

    def test_stop_ends_resends(self):
        clock, resend = Clock(), Mock()
        k = Keepalive(1.0, resend, clock=clock, poll=3600)
        k.sent()
        k.stop()
        clock.now += 5
        assert k.tick() is False
        resend.assert_not_called()

    def test_a_failing_resend_keeps_the_keepalive_alive(self):
        clock = Clock()
        k = Keepalive(1.0, Mock(side_effect=OSError(101, "Network is unreachable")),
                      clock=clock, poll=3600)
        k.sent()
        clock.now += 2
        assert k.tick() is True
        k.stop()

    def test_thread_resends_on_its_own(self):
        resend = Mock()
        k = Keepalive(0.05, resend, poll=0.01)
        with k.lock:
            k.sent()
        import time
        deadline = time.monotonic() + 2
        while not resend.called and time.monotonic() < deadline:
            time.sleep(0.01)
        k.stop()
        assert resend.called


# ---------------------------------------------------------------------------
# Legacy transport (server / serverjson)
# ---------------------------------------------------------------------------

@pytest.mark.unit
class TestLegacyServer:

    def test_resends_the_last_frame_byte_for_byte(self, monkeypatch):
        net = legacy(monkeypatch)
        clock = Clock()
        k = park(net, clock)
        net.broadcast(networking.BcastArray(array=[1.0, 0.0, 0.5], use_overrides=False))
        first = sent(net)[0]
        clock.now += 1.5
        assert k.tick() is True
        assert sent(net) == [first, first]
        assert pickle.loads(sent(net)[1])[0].array == [1.0, 0.0, 0.5]

    def test_never_repeats_an_older_frame_after_a_newer_one(self, monkeypatch):
        net = legacy(monkeypatch)
        clock = Clock()
        k = park(net, clock)
        net.broadcast(networking.BcastArray(array=[1, 1, 1], use_overrides=False))
        clock.now += 0.9
        net.broadcast(networking.BcastArray(array=[0, 0, 0], use_overrides=False))  # lights off
        clock.now += 0.5
        assert k.tick() is False             # off was just sent
        clock.now += 1.0
        assert k.tick() is True
        assert pickle.loads(sent(net)[-1])[0].array == [0, 0, 0]

    def test_overrides_are_not_repeated(self, monkeypatch):
        net = legacy(monkeypatch)
        clock = Clock()
        k = park(net, clock)
        net.broadcast(networking.BcastOverrides(always_off=[1], always_on=[], inverted=[]))
        clock.now += 5
        assert k.tick() is False
        net.broadcast(networking.BcastPin(pin=0, brightness=1.0, use_overrides=True))
        pin_packet = sent(net)[-1]
        net.broadcast(networking.BcastOverrides(always_off=[2], always_on=[], inverted=[]))
        clock.now += 5
        assert k.tick() is True
        assert sent(net)[-1] == pin_packet

    def test_serverjson_repeats_its_json_frame(self, monkeypatch):
        net = legacy(monkeypatch, mode="serverjson")
        clock = Clock()
        k = park(net, clock)
        net.broadcast([0.25, 1.0, 0.0])
        clock.now += 2
        assert k.tick() is True
        assert json.loads(sent(net)[-1])["data"] == ["0.25", "1.0", "0.0"]

    def test_close_stops_the_keepalive(self, monkeypatch):
        net = legacy(monkeypatch)
        clock = Clock()
        k = park(net, clock)
        net.broadcast([1, 1, 1])
        stream = net.network_stream
        net.close_connection()
        clock.now += 5
        assert k.tick() is False
        assert stream.sendto.call_count == 1

    def test_configured_interval_reaches_the_server(self, monkeypatch):
        assert legacy(monkeypatch, interval=2.5)._keepalive.interval == 2.5
        assert legacy(monkeypatch, interval=0)._keepalive.enabled is False

    def test_clients_never_keepalive(self, monkeypatch):
        net = legacy(monkeypatch, mode="client")
        assert net._keepalive.enabled is False


# ---------------------------------------------------------------------------
# sACN transport
# ---------------------------------------------------------------------------

@pytest.mark.unit
class TestSacnServer:

    def test_resends_the_full_frame(self, monkeypatch):
        net = sacn(monkeypatch)
        clock = Clock()
        k = park(net, clock)
        net.broadcast(networking.BcastArray(array=[1.0, 0.0, 1.0], use_overrides=False))
        net.broadcast(networking.BcastPin(pin=1, brightness=1.0, use_overrides=False))
        clock.now += 1.5
        assert k.tick() is True
        packets = sent(net)
        assert len(packets) == 3
        # Same DMX payload as the last frame (sequence numbers differ)
        assert packets[-1][-3:] == packets[-2][-3:] == bytes([255, 255, 255])

    def test_overrides_do_not_count_as_a_frame(self, monkeypatch):
        net = sacn(monkeypatch)
        clock = Clock()
        k = park(net, clock)
        net.control_stream = Mock()
        net.broadcast(networking.BcastOverrides(always_off=[1], always_on=[], inverted=[]))
        clock.now += 5
        assert k.tick() is False
        net.network_stream.sendto.assert_not_called()

    def test_clients_never_keepalive(self, monkeypatch):
        assert sacn(monkeypatch, mode="sacn_client")._keepalive.enabled is False


@pytest.mark.unit
def test_defaults_cfg_turns_the_keepalive_on_at_one_second():
    path = os.path.join(os.environ["SYNCHRONIZED_LIGHTS_HOME"], "config", "defaults.cfg")
    parser = configparser.RawConfigParser(allow_no_value=True)
    parser.read(path)
    assert parser.getfloat("network", "keepalive_interval") == 1.0
