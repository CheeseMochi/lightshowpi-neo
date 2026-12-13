"""The pattern lab's real-grid panel: research/lab/grid.py and its /api/grid routes.

Nothing is sent: the grid's sender is swapped for one that records frames.
"""
import base64
import os
import sys
import time

import numpy as np
import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for path in (REPO, os.path.join(REPO, "research")):
    if path not in sys.path:
        sys.path.insert(0, path)

from research.lab import grid as grid_mod  # noqa: E402
from tests.test_research_ledsim import SECRETS, config_dir, deploy, lab  # noqa: E402,F401

pytestmark = pytest.mark.unit


class Recorder:
    """Stands in for the sACN sender; keeps every frame."""

    instances = []

    def __init__(self, address):
        self.address = address
        self.frames = []
        self.closed = False
        Recorder.instances.append(self)

    def send(self, data):
        self.frames.append(bytes(data))

    def close(self):
        self.closed = True


@pytest.fixture(autouse=True)
def recorder(monkeypatch):
    import led_matrix
    Recorder.instances = []
    monkeypatch.setattr(led_matrix, "make_sender",
                        lambda settings, fit="stretch": Recorder(settings.sacn_address))
    return Recorder


def picture(width=27, height=18):
    grid = np.zeros((height, width, 3), dtype=np.uint8)
    grid[..., 0] = np.arange(width)[None, :] * 9
    grid[..., 1] = np.arange(height)[:, None] * 14
    grid[0, 0] = (1, 2, 3)
    return grid


def b64(grid):
    return base64.b64encode(np.ascontiguousarray(grid).tobytes()).decode()


def wait_for(test, seconds=3.0):
    end = time.monotonic() + seconds
    while not test():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.01)


class TestRoutes:

    def test_mirror_sends_the_frame_through_the_wiring(self, lab):
        c = lab()
        st = c.post("/api/grid/mode", json={"mode": "mirror", "file": "grid.cfg"}).json()
        assert (st["connected"], st["mode"], st["width"], st["height"]) == (True, "mirror", 27, 18)
        sender = Recorder.instances[-1]
        assert sender.address == "10.9.8.7"          # the config's, never shown
        r = c.post("/api/grid/frame", json={"rgb": b64(picture())}).json()
        assert r == {"sent": True, "mode": "mirror"}
        import led_matrix
        wiring = led_matrix.Wiring(27, 18, total=500)   # matrix.led.cfg: top left, rows, zigzag
        # as drawn: the preview's frames already carry the brightness
        assert (wiring.to_grid(sender.frames[-1]) == picture()).all()
        assert len(sender.frames[-1]) == 500 * 3      # left-over pixels kept dark

    def test_no_addresses_in_the_page(self, lab):
        c = lab()
        replies = [c.post("/api/grid/mode", json={"mode": "mirror", "file": "grid.cfg"}).content,
                   c.get("/api/grid").content]
        assert not [s for s in SECRETS for r in replies if s.encode() in r]

    def test_typed_ip_is_used(self, lab):
        c = lab()
        st = c.post("/api/grid/mode", json={"mode": "mirror", "file": "grid.cfg",
                                            "ip": "192.168.1.60"}).json()
        assert st["address"] == "192.168.1.60" and Recorder.instances[-1].address == "192.168.1.60"

    @pytest.mark.parametrize("ip", ["a b", "1.2.3.4;rm", "-x", "x" * 300])
    def test_bad_ip(self, lab, ip):
        r = lab().post("/api/grid/mode", json={"mode": "mirror", "file": "grid.cfg", "ip": ip})
        assert r.status_code == 422

    @pytest.mark.parametrize("file, tried, message", [
        ("leaf.cfg", {"led_configuration": "MATRIX"}, "sACN grids only"),
        ("leaf.cfg", {}, "MATRIX"),
        ("nope.cfg", {}, "no LED config")])
    def test_only_sacn_grids(self, lab, file, tried, message):
        r = lab().post("/api/grid/mode", json={"mode": "mirror", "file": file, "overrides": tried})
        assert r.status_code == 422 and message in r.json()["detail"]

    def test_mode_needs_a_grid(self, lab):
        r = lab().post("/api/grid/mode", json={"mode": "idle"})
        assert r.status_code == 422 and "LED config first" in r.json()["detail"]

    def test_wrong_size_frame(self, lab):
        c = lab()
        c.post("/api/grid/mode", json={"mode": "mirror", "file": "grid.cfg"})
        r = c.post("/api/grid/frame", json={"rgb": b64(picture(16, 16))})
        assert r.status_code == 422 and "draw the preview again" in r.json()["detail"]
        assert c.post("/api/grid/frame", json={"rgb": "not base64!"}).status_code == 422

    def test_frames_are_ignored_unless_mirroring(self, lab):
        c = lab()
        assert c.post("/api/grid/frame", json={"rgb": b64(picture())}).json() == \
            {"sent": False, "mode": "off"}
        c.post("/api/grid/mode", json={"mode": "mirror", "file": "grid.cfg"})
        c.post("/api/grid/mode", json={"mode": "off"})
        sender = Recorder.instances[-1]
        sent = len(sender.frames)
        assert c.post("/api/grid/frame", json={"rgb": b64(picture())}).json()["sent"] is False
        assert len(sender.frames) == sent and not np.frombuffer(sender.frames[-1], np.uint8).any()

    def test_tried_settings_rebuild_the_grid(self, lab):
        c = lab()
        c.post("/api/grid/mode", json={"mode": "mirror", "file": "grid.cfg"})
        c.post("/api/grid/mode", json={"mode": "mirror", "file": "grid.cfg"})
        assert len(Recorder.instances) == 1                  # same target: kept
        c.post("/api/grid/mode", json={"mode": "mirror", "file": "grid.cfg",
                                       "overrides": {"matrix_start": "bottom_right"}})
        old, new = Recorder.instances
        assert old.closed and not new.closed
        c.post("/api/grid/frame", json={"rgb": b64(picture())})
        import led_matrix
        wiring = led_matrix.Wiring(27, 18, start="bottom_right", total=500)
        assert (wiring.to_grid(new.frames[-1]) == picture()).all()

    def test_an_edited_config_is_read_again(self, lab, config_dir):  # noqa: F811
        c = lab()
        c.post("/api/grid/mode", json={"mode": "mirror", "file": "grid.cfg"})
        path = os.path.join(config_dir, "grid.cfg")
        text = open(path).read().replace("sacn_address = 10.9.8.7", "sacn_address = 10.9.8.9")
        open(path, "w").write(text)
        os.utime(path, ns=(time.time_ns(), time.time_ns() + 10**9))
        c.post("/api/grid/mode", json={"mode": "mirror", "file": "grid.cfg"})
        assert [r.address for r in Recorder.instances] == ["10.9.8.7", "10.9.8.9"]

    def test_switching_grids_does_not_restart_the_old_mode(self, lab, config_dir):  # noqa: F811
        c = lab()
        c.post("/api/grid/mode", json={"mode": "idle", "file": "grid.cfg"})
        st = c.post("/api/grid/mode", json={"mode": "mirror", "file": "grid.cfg",
                                            "overrides": {"matrix_start": "top_right"}}).json()
        assert st["mode"] == "mirror" and st["step"] == ""

    def test_shutdown_turns_the_grid_off(self, lab):
        with lab() as c:
            c.post("/api/grid/mode", json={"mode": "mirror", "file": "grid.cfg"})
            c.post("/api/grid/frame", json={"rgb": b64(picture())})
        sender = Recorder.instances[-1]
        assert sender.closed and not np.frombuffer(sender.frames[-1], np.uint8).any()


def connected(config_dir, **kw):  # noqa: F811
    """A GridLink on grid.cfg with a recording sender."""
    from lspcompose import ledsim
    import led_module
    _, entries, _ = ledsim.load_leds(config_dir, ["grid.cfg"], {})
    led = led_module.Led(entries[0]["settings"])
    link = grid_mod.GridLink(**kw)
    link.connect(led, ("grid.cfg",), {"file": "grid.cfg"})
    return link, Recorder.instances[-1]


class TestWorkers:

    def test_check_runs_and_ends_off(self, config_dir):  # noqa: F811
        link, sender = connected(config_dir, check_hold=0.006)
        link.set_mode("check")
        wait_for(lambda: link.mode == "off")
        assert link.status()["step"] == "check done"
        # corners, F, 18 rows, 20 pattern steps, off (plus the off before it started)
        assert len(sender.frames) >= 2 + 18 + 20 + 1
        assert not np.frombuffer(sender.frames[-1], np.uint8).any()

    def test_stop_part_way_through_a_check(self, config_dir):  # noqa: F811
        link, sender = connected(config_dir, check_hold=30)
        link.set_mode("check")
        wait_for(lambda: len(sender.frames) >= 2)
        started = time.monotonic()
        link.set_mode("off")
        assert time.monotonic() - started < 1.0 and link.mode == "off"
        assert not np.frombuffer(sender.frames[-1], np.uint8).any()

    def test_idle_draws_screens(self, config_dir):  # noqa: F811
        link, sender = connected(config_dir, wall=lambda: 1765800000.0)
        link.set_mode("idle")
        wait_for(lambda: len(sender.frames) >= 3)
        assert "clock,countdown" in link.status()["step"]
        assert np.frombuffer(sender.frames[-1], np.uint8).any()
        link.set_mode("off")
        assert not np.frombuffer(sender.frames[-1], np.uint8).any()

    def test_mirror_keeps_the_last_frame_alive(self, config_dir, monkeypatch):  # noqa: F811
        monkeypatch.setattr(grid_mod, "KEEPALIVE_S", 0.04)
        link, sender = connected(config_dir)
        link.set_mode("mirror")
        link.frame(picture().tobytes())
        sent = len(sender.frames)
        wait_for(lambda: len(sender.frames) >= sent + 2)
        assert sender.frames[-1] == sender.frames[sent - 1]
        link.disconnect()
        assert sender.closed and link.status() == {"connected": False, "mode": "off", "step": ""}
