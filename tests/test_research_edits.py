"""The lab's CSV editor: research/lspcompose/edits.py, bundlefiles.py and the /api/edit routes."""
import base64
import json
import os
import sys
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for path in (REPO, os.path.join(REPO, "research"), os.path.join(REPO, "py")):
    if path not in sys.path:
        sys.path.insert(0, path)

import sequence_select  # noqa: E402
from lspcompose import bundlefiles, edits  # noqa: E402
from lspcompose.edits import EditError  # noqa: E402
from lspcompose.timing import frames_per_row  # noqa: E402
from research.lab import server  # noqa: E402
from tests.test_research_ledsim import deploy  # noqa: E402,F401

pytestmark = pytest.mark.unit

SR, ROWS, CH = 44100, 400, 4          # 400 rows = 9.995 s
CLIP_K, CLIP_ROWS = 100, 120


def song_values(seed=1):
    rng = np.random.default_rng(seed)
    v = np.zeros((ROWS, CH), dtype=np.int32)
    for c in range(CH):
        for start in range(0, ROWS, 40):
            on = rng.integers(5, 30)
            v[start:start + on, c] = 255
    v[:, 3] = rng.integers(0, 256, ROWS)            # a dimmable LED channel
    return v


def make_bundle(out, layout=None):
    """A bundle like bundle_one writes: two built variants, clip rows 100..220."""
    stem = os.path.basename(out)
    os.makedirs(os.path.join(out, "audio"))
    for part in ("full", "clip"):
        open(os.path.join(out, "audio", f"{part}.wav"), "wb").close()
    n = frames_per_row(SR, 25)
    manifest = {
        "version": 2, "song": stem + ".mp3", "sample_rate": SR, "channels": CH, "dead_1based": [3],
        "timing_ms": 25, "brightness_range": 255, "clip_start_s": round(CLIP_K * n / SR, 3),
        "clip_seconds": round(CLIP_ROWS * n / SR, 3), "relays": "ssr", "min_on_s": 0.1,
        "min_off_s": 0.1, "tempo_bpm": 120.0, "duration_s": round(ROWS * n / SR, 3),
        "layout": layout or {"gpio_len": CH, "base_count": CH, "virtual_source": [],
                             "always_off": [2], "groups": [
                                 {"label": "Relays", "channels": [0, 1, 2], "kind": "relays"},
                                 {"label": "led:strip.cfg", "channels": [3], "kind": "led"}]},
        "variants": []}
    for i, name in enumerate(("hits", "fft")):
        levels = song_values(i + 1) / 255.0
        bundlefiles.write_variant_files(out, name, {"full": levels,
                                                    "clip": levels[CLIP_K:CLIP_K + CLIP_ROWS]}, 255)
        manifest["variants"].append({"name": name, "title": name.title(), "description": "",
                                     "labels": None, "recipe": {"base": name}, "metrics": {}})
    bundlefiles.write_manifest(out, manifest)
    bundlefiles.write_preview_page(out, stem, manifest, bundlefiles.summary_from_disk(out, manifest))
    return manifest


def feats():
    return SimpleNamespace(beat_times=np.arange(0.5, 10, 0.5), tempo=120.0,
                           energy_times=np.linspace(0, 10, 50), energy_db=np.linspace(-40, -10, 50),
                           seg_times=np.array([0.0, 4.0, 8.0]), seg_labels=np.array([0, 1, 0]))


def preview_data(out):
    text = open(os.path.join(out, "preview.html")).read()
    start = text.index("const D = ") + len("const D = ")
    return json.loads(text[start:text.index(";\n", start)])


class TestBundleFiles:

    def test_add_variant_files_manifest_and_preview(self, tmp_path):
        out = str(tmp_path / "Carol")
        make_bundle(out)
        mine = song_values(9)
        bundlefiles.add_variant(out, "mine", mine / 255.0, "Mine", feats=feats())
        manifest = bundlefiles.read_manifest(out)
        assert [v["name"] for v in manifest["variants"]] == ["hits", "fft", "mine"]
        assert manifest["variants"][2]["metrics"]["on_beat_fraction"] >= 0
        full = edits.read_values(os.path.join(out, "full", "mine", "full.csv"))
        clip = edits.read_values(os.path.join(out, "clip", "mine", "clip.csv"))
        np.testing.assert_array_equal(full, mine)
        np.testing.assert_array_equal(clip, mine[CLIP_K:CLIP_K + CLIP_ROWS])
        assert os.readlink(os.path.join(out, "full", "mine", "full.wav")) == "../../audio/full.wav"
        # the preview page lists variants in the manifest's order (the LED panel relies on it)
        page = preview_data(out)
        assert [v["name"] for v in page["variants"]] == ["hits", "fft", "mine"]
        assert len(page["variants"][2]["spans"]["full"]) == CH

    def test_replace_keeps_the_position(self, tmp_path):
        out = str(tmp_path / "Carol")
        make_bundle(out)
        bundlefiles.add_variant(out, "mine", song_values(9) / 255.0, "Mine")
        with pytest.raises(ValueError, match="already"):
            bundlefiles.add_variant(out, "mine", song_values(8) / 255.0, "Mine")
        bundlefiles.add_variant(out, "mine", song_values(8) / 255.0, "Mine 2", replace=True)
        names = [v["name"] for v in bundlefiles.read_manifest(out)["variants"]]
        assert names == ["hits", "fft", "mine"]
        np.testing.assert_array_equal(
            edits.read_values(os.path.join(out, "full", "mine", "full.csv")), song_values(8))

    def test_every_level_survives(self, tmp_path):
        out = str(tmp_path / "Carol")
        make_bundle(out)
        v = np.zeros((ROWS, CH), dtype=np.int32)
        v[:256, 3] = np.arange(256)
        bundlefiles.add_variant(out, "levels", v / 255.0, "Levels")
        path = os.path.join(out, "full", "levels", "full.csv")
        np.testing.assert_array_equal(edits.read_values(path), v)
        assert sequence_select.check_csv(path, CH, full=True) is None    # the file a push sends

    @pytest.mark.parametrize("shape", [(ROWS - 1, CH), (ROWS, CH + 1)])
    def test_wrong_shape(self, tmp_path, shape):
        out = str(tmp_path / "Carol")
        make_bundle(out)
        with pytest.raises(ValueError):
            bundlefiles.add_variant(out, "mine", np.zeros(shape), "Mine")


class TestEdits:

    def test_names(self):
        assert edits.check_name("my_take-2", ["hits"]) == "my_take-2"
        for bad in ("fft", "CSV", "-x", "a.b", "a" * 65, ""):
            with pytest.raises(EditError):
                edits.check_name(bad, [])
        with pytest.raises(EditError, match="built pattern"):
            edits.check_name("hits", ["hits"])
        assert sequence_select.is_valid_variant_name("my_take-2")

    def test_save_load_and_no_silent_replace(self, tmp_path):
        v = song_values()
        edits.save("Carol", "mine", v, {"title": "Mine", "source": "hits"}, folder=str(tmp_path))
        got, meta = edits.load("Carol", "mine", folder=str(tmp_path))
        np.testing.assert_array_equal(got, v)
        assert meta["source"] == "hits" and meta["rows"] == ROWS
        with pytest.raises(EditError, match="replace"):
            edits.save("Carol", "mine", v, {}, folder=str(tmp_path))
        edits.save("Carol", "mine", v * 0, {}, replace=True, folder=str(tmp_path))
        assert [e["name"] for e in edits.list_edits("Carol", str(tmp_path))] == ["mine"]
        assert not [f for f in os.listdir(tmp_path / "Carol") if f.endswith(".tmp")]

    def test_untouched_variant_saves_identical_bytes(self, tmp_path):
        out = str(tmp_path / "out" / "Carol")
        make_bundle(out)
        src = os.path.join(out, "full", "hits", "full.csv")
        values = edits.read_values(src)
        path = edits.save("Carol", "same", values, {}, folder=str(tmp_path / "edits"))
        assert open(path, "rb").read() == open(src, "rb").read()

    def test_saved_csv_passes_the_pis_check(self, tmp_path):
        path = edits.save("Carol", "mine", song_values(), {}, folder=str(tmp_path))
        assert sequence_select.check_csv(path, CH, full=True) is None

    def test_readd_after_rebuild_and_mismatch_kept(self, tmp_path):
        out = str(tmp_path / "out" / "Carol")
        make_bundle(out)
        folder = str(tmp_path / "edits")
        edits.save("Carol", "mine", song_values(5), {"title": "Mine"}, folder=folder)
        edits.save("Carol", "old", np.zeros((ROWS, CH - 1), int), {}, folder=folder)
        edits.save("Carol", "hits", np.zeros((ROWS, CH), int), {}, folder=folder)
        warnings = edits.readd(out, "Carol", folder)
        assert [v["name"] for v in bundlefiles.read_manifest(out)["variants"]] == \
            ["hits", "fft", "mine"]
        assert any("'old' not added" in w for w in warnings)
        assert any("'hits' has the name" in w for w in warnings)
        assert os.path.isfile(os.path.join(folder, "Carol", "old.csv"))


class TestRelayChecks:

    @pytest.mark.parametrize("seed", range(20))
    def test_fix_leaves_no_problems(self, seed):
        rng = np.random.default_rng(seed)
        v = np.where(rng.random((300, 3)) < rng.uniform(0.05, 0.6), 255, 0)
        v[:, 2] = rng.integers(0, 256, 300)
        fixed, _ = edits.fix(v, [0, 1], 5, 3)
        assert edits.problems(fixed, [0, 1], 5, 3) == []
        np.testing.assert_array_equal(fixed[:, 2], v[:, 2])

    def test_limits_in_rows_like_the_builder(self):
        assert edits.relay_limits({"sample_rate": SR, "timing_ms": 25, "min_on_s": 0.1,
                                   "min_off_s": 0.05}) == (5, 3)

    def test_relay_channels_from_the_layout(self, tmp_path):
        assert edits.relay_channels(make_bundle(str(tmp_path / "C"))) == [0, 1, 2]
        assert edits.relay_channels({"channels": 3}) == [0, 1, 2]

    def test_problems_and_fix(self):
        v = np.zeros((40, 2), dtype=np.int32)
        v[2:4, 0] = 255           # ON 2 rows < 5
        v[10:20, 0] = 255
        v[21:30, 0] = 255         # OFF gap of 1 < 3
        v[38:40, 0] = 255         # short, but cut off by the end: fine
        v[5:6, 1] = 100           # channel 1 isn't a relay here
        found = edits.problems(v, [0], 5, 3)
        assert {(p["kind"], p["start"], p["end"]) for p in found} == {
            ("short_on", 2, 4), ("short_off", 20, 21)}
        fixed, changed = edits.fix(v, [0], 5, 3)
        assert edits.problems(fixed, [0], 5, 3) == []
        assert changed > 0
        np.testing.assert_array_equal(fixed[:, 1], v[:, 1])     # untouched
        assert set(np.unique(fixed[:, 0])) <= {0, 255}


def enc(values):
    return base64.b64encode(np.asarray(values, dtype=np.uint8).tobytes()).decode()


def dec(text):
    return np.frombuffer(base64.b64decode(text), dtype=np.uint8).reshape(ROWS, CH)


@pytest.fixture
def lab(tmp_path, deploy):  # noqa: F811
    out = tmp_path / "out"
    make_bundle(str(out / "Carol"))
    (tmp_path / "music").mkdir()
    client = TestClient(server.create_app(
        str(tmp_path / "music"), "http://pi.test", out_dir=str(out),
        local_patterns=str(tmp_path / "local.toml"), ratings_file=str(tmp_path / "r.jsonl"),
        layout_file=str(tmp_path / "layout.json"), token_file=str(tmp_path / "tok.json"),
        settings_file=str(tmp_path / "lab.local.json"), deploy_dir=str(deploy),
        shows_dir=str(tmp_path / "shows"), analyzer=lambda path, out_dir: feats(),
        edits_dir=str(tmp_path / "edits")))
    client.out = out
    client.edits = tmp_path / "edits"
    return client


class TestRoutes:

    def test_load_a_variant(self, lab):
        body = lab.get("/api/edit/Carol?source=fft").json()
        assert body["rows"] == ROWS and body["source"] == "fft"
        np.testing.assert_array_equal(dec(body["values"]), song_values(2))
        assert body["row_s"] == pytest.approx(1102 / 44100)
        assert [c["dimmable"] for c in body["channels"]] == [False, False, False, True]
        assert [c["dead"] for c in body["channels"]] == [False, False, True, False]
        assert body["channels"][3]["group"] == "led:strip.cfg"
        assert (body["min_on"], body["min_off"]) == (5, 5)
        assert [s["name"] for s in body["sections"]] == ["A", "B", "A"]
        assert body["built"] == ["hits", "fft"] and body["edits"] == []

    def test_blank_and_unknown(self, lab):
        assert not dec(lab.get("/api/edit/Carol?blank=true").json()["values"]).any()
        assert lab.get("/api/edit/Carol?source=nope").status_code == 404
        assert lab.get("/api/edit/Nope").status_code == 404

    def test_check_and_fix(self, lab):
        v = np.zeros((ROWS, CH), dtype=np.uint8)
        v[10:12, 0] = 255
        probs = lab.post("/api/edit/Carol/check", json={"values": enc(v)}).json()["problems"]
        assert probs == [{"channel": 0, "start": 10, "end": 12, "kind": "short_on"}]
        r = lab.post("/api/edit/Carol/fix", json={"values": enc(v)}).json()
        assert r["changed"] == 3 and dec(r["values"])[10:15, 0].tolist() == [255] * 5
        assert lab.post("/api/edit/Carol/check", json={"values": "AAAA"}).status_code == 422

    def test_save_appears_in_the_bundle_and_reloads(self, lab):
        v = song_values(7).astype(np.uint8)
        r = lab.post("/api/edit/Carol/save", json={"name": "mine", "title": "Mine",
                                                   "source": "hits", "values": enc(v)})
        assert r.status_code == 200, r.text
        manifest = json.loads((lab.out / "Carol" / "manifest.json").read_text())
        assert [x["name"] for x in manifest["variants"]] == ["hits", "fft", "mine"]
        assert (lab.edits / "Carol" / "mine.csv").is_file()
        body = lab.get("/api/edit/Carol?source=mine").json()
        np.testing.assert_array_equal(dec(body["values"]), v)
        assert [e["name"] for e in body["edits"]] == ["mine"]
        assert body["built"] == ["hits", "fft"]                  # edits are listed once
        state = lab.get("/api/state").json()
        assert "mine" in [x["name"] for x in state["bundles"]["Carol"]["variants"]]

    def test_save_refuses_built_names_and_asks_before_replacing(self, lab):
        v = enc(song_values(7))
        assert lab.post("/api/edit/Carol/save", json={"name": "hits", "values": v}).status_code == 422
        assert lab.post("/api/edit/Carol/save", json={"name": "onset_bands", "values": v}).status_code == 422
        assert lab.post("/api/edit/Carol/save", json={"name": "fft", "values": v}).status_code == 422
        assert lab.post("/api/edit/Carol/save", json={"name": "mine", "values": v}).status_code == 200
        assert lab.post("/api/edit/Carol/save", json={"name": "mine", "values": v}).status_code == 409
        assert lab.post("/api/edit/Carol/save", json={"name": "mine", "values": v,
                                                      "replace": True}).status_code == 200

    def test_audio_can_seek(self, lab):
        (lab.out / "Carol" / "audio" / "full.wav").write_bytes(b"RIFF" + bytes(2000))
        r = lab.get("/bundles/Carol/audio/full.wav", headers={"Range": "bytes=100-199"})
        assert r.status_code == 206 and len(r.content) == 100

    def test_bundle_pages_are_not_cached(self, lab):
        r = lab.get("/bundles/Carol/preview.html")
        assert r.headers.get("cache-control") == "no-cache"
