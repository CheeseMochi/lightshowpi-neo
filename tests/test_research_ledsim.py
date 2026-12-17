"""The pattern lab's LED simulator: research/lspcompose/ledsim.py and its routes."""
import hashlib
import json
import os
import struct
import sys

import numpy as np
import pytest
from fastapi.testclient import TestClient

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for path in (REPO, os.path.join(REPO, "research")):
    if path not in sys.path:
        sys.path.insert(0, path)

from lspcompose import csvio, ledsim  # noqa: E402
from lspcompose.timing import row_times  # noqa: E402
from research.lab import server, store  # noqa: E402

pytestmark = pytest.mark.unit
SECRETS = ("tok-secret-1", "cloud-secret-2", "10.9.8.7", "10.9.8.6")


def led_text(name, **values):
    text = open(os.path.join(REPO, "config", "contrib", name)).read()
    for key, value in values.items():
        lines = text.split("\n")
        hits = [i for i, line in enumerate(lines) if line.startswith(f"{key} =")]
        assert len(hits) == 1, key
        lines[hits[0]] = f"{key} = {value}"
        text = "\n".join(lines)
    return text


@pytest.fixture
def deploy(tmp_path):
    """deploy/local with a client (no LEDs) and a server with a grid and a Nanoleaf."""
    (tmp_path / "deploy" / "aclient" / "config").mkdir(parents=True)
    (tmp_path / "deploy" / "aclient" / "config" / "overrides.cfg").write_text("[network]\n")
    d = tmp_path / "deploy" / "show" / "config"
    d.mkdir(parents=True)
    (d / "overrides.cfg").write_text(
        "[api]\ncloud_key = cloud-secret-2\n[hardware]\ngpio_pins = 0,1,2,3,4,5,6\n"
        "pin_modes = onoff\n[configs]\nled_config = grid.cfg,leaf.cfg\n")
    (d / "grid.cfg").write_text(led_text("matrix.led.cfg", sacn_address="10.9.8.7",
                                         matrix_pattern_type="CBARS"))
    (d / "leaf.cfg").write_text(led_text("nanoleaf.led.cfg", host="10.9.8.6", token="tok-secret-1",
                                         led_channel_configuration="MIRROR", leds=""))
    return tmp_path / "deploy"


@pytest.fixture
def config_dir(deploy):
    return str(deploy / "show" / "config")


def song(seconds=6.0, channels=7):
    """Channels light in turn, a beat each."""
    times = row_times(int(seconds * 40), 44100)
    levels = np.zeros((len(times), channels), dtype=np.float32)
    levels[np.arange(len(times)), (times / 0.5).astype(int) % channels] = 1.0
    return levels, times


def fingerprint(folder):
    return {f: (hashlib.sha1(open(os.path.join(folder, f), "rb").read()).hexdigest(),
                os.stat(os.path.join(folder, f)).st_mtime_ns) for f in sorted(os.listdir(folder))}


class TestSentFrames:

    def test_no_cap_sends_every_row(self):
        assert ledsim.sent_frames(np.array([0.0, 0.5]), 0) == [(0.0, 0), (0.5, 1)]

    def test_newest_row_wins_and_the_rate_holds(self):
        times = row_times(400, 44100)
        sent = ledsim.sent_frames(times, 30)
        at = np.array([s[0] for s in sent])
        rows = [s[1] for s in sent]
        assert np.diff(at).min() >= 1 / 30 - 1e-9
        assert rows == sorted(set(rows)) and rows[-1] == 399
        assert all(times[r] <= t + 1e-9 and (r == 399 or times[r + 1] > t) for t, r in sent)

    def test_slow_rows_go_out_as_they_come(self):
        times = np.arange(5) * 0.1
        assert ledsim.sent_frames(times, 30) == [(pytest.approx(t), i) for i, t in enumerate(times)]


class TestRender:

    def test_grid_and_strip(self, config_dir):
        levels, times = song()
        renders, warnings = ledsim.render(config_dir, ["grid.cfg", "leaf.cfg"], levels, times,
                                          {"leaf.cfg": {"leds": "90"}})
        grid, leaf = renders
        assert warnings == []
        assert (grid.kind, grid.pixels.shape[1:]) == ("matrix", (18, 27, 3))
        assert (leaf.kind, leaf.pixels.shape[1:]) == ("strip", (1, 90, 3))
        assert len(grid.times) == len(grid.pixels) and grid.pixels.any() and leaf.pixels.any()

    def test_same_input_same_frames(self, config_dir):
        levels, times = song()
        for setting in ({"matrix_pattern_type": "PINWHEEL"}, {"led_configuration": "STRIP",
                        "pattern_type": "GROUP", "group_mode": "CHASE", "strip_pixels": "60"}):
            a, b = (ledsim.render(config_dir, ["grid.cfg"], levels, times, {"grid.cfg": setting})[0][0]
                    for _ in range(2))
            np.testing.assert_array_equal(a.pixels, b.pixels)
            np.testing.assert_array_equal(a.times, b.times)

    def test_chase_follows_song_time(self, config_dir):
        """Bass hits every second move the lit member, however fast the render runs."""
        times = row_times(240, 44100)
        levels = np.zeros((240, 7), dtype=np.float32)
        levels[(times % 1.0) < 0.2] = 1.0
        render = ledsim.render(config_dir, ["grid.cfg"], levels, times, {"grid.cfg": {
            "led_configuration": "STRIP", "pattern_type": "GROUP", "group_mode": "CHASE",
            "group_size": "6", "group_pixels": "1", "strip_pixels": "6"}})[0][0]
        lit = [int(np.flatnonzero(render.pixels[np.searchsorted(render.times, s + 0.1), 0].any(axis=1))[0])
               for s in range(1, 5)]
        assert np.diff(lit).tolist() == [1, 1, 1]

    @pytest.mark.parametrize("wiring", [
        {}, {"matrix_start": "bottom_right", "matrix_direction": "columns", "matrix_zigzag": "False",
             "matrix_skip_pixels": "10"}])
    def test_wiring_does_not_change_the_picture(self, config_dir, wiring):
        levels, times = song(2)
        usual = ledsim.render(config_dir, ["grid.cfg"], levels, times)[0][0]
        other = ledsim.render(config_dir, ["grid.cfg"], levels, times, {"grid.cfg": wiring})[0][0]
        np.testing.assert_array_equal(usual.pixels, other.pixels)

    def test_a_clip_is_a_slice_of_the_song(self, config_dir):
        """MBARS scrolls: a clip must carry on from what came before it."""
        levels, times = song()
        setting = {"grid.cfg": {"matrix_pattern_type": "MBARS"}}
        full = ledsim.render(config_dir, ["grid.cfg"], levels, times, setting)[0][0]
        clip = ledsim.render(config_dir, ["grid.cfg"], levels, times, setting, (2.0, 4.0))[0][0]
        assert clip.times[0] == 2.0 and clip.times[-1] <= 4.0
        for t in (2.0, 2.51, 3.9):
            np.testing.assert_array_equal(
                clip.pixels[np.searchsorted(clip.times, t + 1e-4) - 1],
                full.pixels[np.searchsorted(full.times, t + 1e-4) - 1])

    def test_nanoleaf_without_a_count_is_skipped_with_a_reason(self, config_dir):
        renders, warnings = ledsim.render(config_dir, ["grid.cfg", "leaf.cfg"], *song(1))
        assert [r.name for r in renders] == ["grid.cfg"]
        assert len(warnings) == 1 and "set leds" in warnings[0]

    def test_extend_warns_about_the_columns(self, config_dir):
        renders, warnings = ledsim.render(
            config_dir, ["grid.cfg"], *song(1),
            {"grid.cfg": {"led_channel_configuration": "EXTEND", "led_channel_count": "4"}})
        assert "7 columns" in warnings[0] and "11 channels" in warnings[0]
        assert not renders[0].pixels.any()

    @pytest.mark.parametrize("setting,message", [
        ({"matrix_total_pixels": "100"}, "needs 486"), ({"matrix_start": "middle"}, "matrix_start"),
        ({"matrix_width": "9000"}, "more than the lab draws"), ({"max_brightness": "lots"}, "lots")])
    def test_bad_settings_are_explained(self, config_dir, setting, message):
        renders, warnings = ledsim.render(config_dir, ["grid.cfg"], *song(1), {"grid.cfg": setting})
        assert renders == [] and message in warnings[0]

    def test_a_crash_while_drawing_names_the_file(self, config_dir, monkeypatch):
        import led_matrix

        def crash(self, levels):
            raise IndexError("list index out of range")
        monkeypatch.setattr(led_matrix.SacnMatrixLed, "_draw_cbars", crash)
        renders, warnings = ledsim.render(config_dir, ["grid.cfg"], *song(1))
        assert renders == [] and warnings[0].startswith("grid.cfg: drawing fails at 0.0 s (IndexError")

    @pytest.mark.parametrize("names,overrides", [
        (["nope.cfg"], {}), (["../overrides.cfg"], {}),
        (["grid.cfg"], {"grid.cfg": {"sacn_address": "1.2.3.4"}}),
        (["grid.cfg"], {"grid.cfg": {"banner_text": "x\n[led]"}})])
    def test_refused(self, config_dir, names, overrides):
        with pytest.raises(ledsim.LedSimError):
            ledsim.render(config_dir, names, *song(1), overrides)

    def test_nothing_is_sent_or_written(self, config_dir, monkeypatch):
        import socket

        def no_network(*a, **k):
            raise AssertionError("the simulator opened a socket")
        before = fingerprint(config_dir), fingerprint_repo_config()
        monkeypatch.setattr(socket, "socket", no_network)
        ledsim.render(config_dir, ["grid.cfg", "leaf.cfg"], *song(1), {"leaf.cfg": {"leds": "20"}})
        assert (fingerprint(config_dir), fingerprint_repo_config()) == before


def fingerprint_repo_config():
    folder = os.path.join(REPO, "config")
    return {f: os.stat(os.path.join(folder, f)).st_mtime_ns for f in sorted(os.listdir(folder))}


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

def unpack(data):
    n = struct.unpack("<I", data[:4])[0]
    head, at = json.loads(data[4:4 + n]), 4 + n
    for led in head["leds"]:
        led["times"] = np.frombuffer(data, "<f4", led["frames"], at)
        at += 4 * led["frames"]
        shape = (led["frames"], led["height"], led["width"], 3)
        led["rgb"] = np.frombuffer(data, np.uint8, int(np.prod(shape)), at).reshape(shape)
        at += led["rgb"].size
    assert at == len(data)
    return head


@pytest.fixture
def lab(tmp_path, deploy):
    levels, _ = song()
    out = tmp_path / "out"
    for name in ("hits", "fft"):
        (out / "Carol" / "full" / name).mkdir(parents=True)
        csvio.write_csv(levels, str(out / "Carol" / "full" / name / "full.csv"))
    (out / "Carol" / "manifest.json").write_text(json.dumps({
        "song": "Carol.mp3", "channels": 7, "sample_rate": 44100, "timing_ms": 25,
        "brightness_range": 255, "clip_start_s": 2.0, "clip_seconds": 2.0, "dead_1based": [2],
        "variants": [{"name": "hits", "title": "Hits"}, {"name": "fft", "title": "FFT"}]}))
    (tmp_path / "music").mkdir()
    settings = tmp_path / "lab.local.json"

    def start():
        return TestClient(server.create_app(
            str(tmp_path / "music"), "http://pi.test", out_dir=str(out),
            local_patterns=str(tmp_path / "local.toml"), ratings_file=str(tmp_path / "r.jsonl"),
            layout_file=str(tmp_path / "layout.json"), token_file=str(tmp_path / "tok.json"),
            settings_file=str(settings), deploy_dir=str(deploy)))
    return start


class TestRoutes:

    def test_starts_on_the_pi_that_has_leds(self, lab, config_dir):
        info = lab().get("/api/led").json()
        assert info["config_dir"] == config_dir and info["active"] == ["grid.cfg", "leaf.cfg"]
        assert info["config_dirs"][-1] == store.REPO_CONFIG_DIR and len(info["config_dirs"]) == 3
        assert info["files"]["grid.cfg"]["values"]["matrix_width"] == "27"
        assert not info["files"]["grid.cfg"]["template"] and info["files"]["matrix.led.cfg"]["template"]

    def test_no_secrets_or_addresses(self, lab):
        c = lab()
        body = {"song": "Carol", "variant": "hits", "files": ["grid.cfg", "leaf.cfg"],
                "overrides": {"leaf.cfg": {"leds": "20"}}}
        replies = [c.get("/api/led").content, c.post("/api/led/render", json=body).content]
        assert not [s for s in SECRETS for r in replies if s.encode() in r]

    def test_render_clip_and_full(self, lab):
        c = lab()
        body = {"song": "Carol", "variant": "hits", "files": ["grid.cfg"]}
        clip = unpack(c.post("/api/led/render", json=body).content)["leds"][0]
        full = unpack(c.post("/api/led/render", json=dict(body, part="full")).content)["leds"][0]
        assert (clip["name"], clip["kind"], clip["width"], clip["height"]) == ("grid.cfg", "matrix", 27, 18)
        assert 2.0 <= clip["times"][0] and clip["times"][-1] <= 4.0 < full["times"][-1]
        assert clip["rgb"].any()

    def test_fft_variant_no_longer_warns_about_always_off_channels(self, lab):
        """The data covers always-off channels now (an override on the relay at show time),
        so the LEDs follow them as on the Pi: nothing to warn about."""
        r = lab().post("/api/led/render", json={"song": "Carol", "variant": "fft", "files": ["grid.cfg"]})
        assert not any("always-off" in w for w in unpack(r.content)["warnings"])

    @pytest.mark.parametrize("change,status", [
        ({"song": "../Carol"}, 404), ({"variant": "../hits"}, 404), ({"files": []}, 422),
        ({"files": ["nope.cfg"]}, 422), ({"part": "all"}, 422)])
    def test_bad_requests(self, lab, change, status):
        body = {"song": "Carol", "variant": "hits", "files": ["grid.cfg"]}
        assert lab().post("/api/led/render", json=dict(body, **change)).status_code == status

    def test_config_folder_is_remembered(self, lab, deploy, tmp_path):
        c = lab()
        other = str(deploy / "aclient" / "config")
        assert c.post("/api/led/config-dir", json={"path": other}).json()["config_dir"] == other
        assert lab().get("/api/led").json()["config_dir"] == other
        assert c.post("/api/led/config-dir", json={"path": str(tmp_path / "music")}).status_code == 404

    def test_page_loads_the_script(self, lab):
        c = lab()
        assert '<script src="/static/ledview.js">' in c.get("/").text
        r = c.get("/static/ledview.js")
        assert r.status_code == 200 and r.headers["cache-control"] == "no-cache"
