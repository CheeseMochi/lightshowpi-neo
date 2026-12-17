"""Matrix shows in the pattern lab: research/lspcompose/matrixshow.py, starters and the Matrix routes."""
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

import matrix_show  # noqa: E402
from lspcompose import csvio, ledsim, matrixshow, starters  # noqa: E402
from lspcompose.matrixshow import MatrixShowError  # noqa: E402
from research.lab import server  # noqa: E402
from tests.test_research_ledsim import config_dir, deploy, song, unpack  # noqa: E402,F401

pytestmark = pytest.mark.unit

BEATS = [round(0.5 * i, 3) for i in range(1, 12)]      # 0.5 .. 5.5
DURATION = 6.0


@pytest.fixture
def anims(tmp_path):
    folder = tmp_path / "animations"
    starters.write_all(str(folder / "starters"), 27, 18)
    return folder


def doc(**assign):
    d = matrixshow.new_doc([0.0, 2.0, 4.0], [0, 1, 0])
    d["assign"] = assign
    return d


class TestSections:

    def test_repeats_share_a_name(self):
        d = matrixshow.new_doc([0.0, 10.0, 20.0, 30.0], [3, 1, 3, 2])
        assert [(s["start"], s["name"]) for s in d["sections"]] == \
            [(0.0, "A"), (10.0, "B"), (20.0, "A"), (30.0, "C")]

    def test_short_sections_are_joined(self):
        d = matrixshow.new_doc([0.0, 0.2, 5.0, 9.8], [0, 1, 2, 3], 10.0)
        assert [(s["start"], s["name"]) for s in d["sections"]] == [(0.0, "A"), (5.0, "B")]
        assert matrixshow.check_doc(d, 10.0)

    def test_rename_every_moves_the_animation(self):
        d = doc(A={"animation": "x.gif"})
        matrixshow.rename(d, 2, "verse", every=True)
        assert [s["name"] for s in d["sections"]] == ["verse", "B", "verse"]
        assert d["assign"] == {"verse": {"animation": "x.gif"}}
        matrixshow.rename(d, 0, "intro")
        assert [s["name"] for s in d["sections"]] == ["intro", "B", "verse"]

    def test_first_section_starts_at_zero(self):
        d = matrixshow.new_doc([1.2, 5.0], [0, 1])
        assert d["sections"][0]["start"] == 0.0

    def test_snap(self):
        assert matrixshow.snap(1.6, BEATS) == 1.5
        assert matrixshow.snap(1.6, BEATS, "half") == 1.5
        assert matrixshow.snap(1.7, BEATS, "half") == 1.75
        assert matrixshow.snap(1.66, BEATS, "off") == 1.66
        assert matrixshow.snap(1.66, [], "beat") == 1.66

    def test_split_merge_move_rename(self):
        d = doc()
        assert matrixshow.split(d, 1.0, DURATION) == 1
        assert [s["start"] for s in d["sections"]] == [0.0, 1.0, 2.0, 4.0]
        assert d["sections"][1]["name"] == "A"
        matrixshow.rename(d, 1, "drop")
        assert d["sections"][1]["name"] == "drop"
        assert matrixshow.move(d, 2, 1.2, DURATION) == 1.5          # kept 0.5 s from the last
        assert matrixshow.move(d, 3, 9.0, DURATION) == 5.5
        matrixshow.merge(d, 0)
        assert [s["start"] for s in d["sections"]] == [0.0, 1.5, 5.5]

    @pytest.mark.parametrize("op", [
        lambda d: matrixshow.split(d, 1.9, DURATION),            # too short
        lambda d: matrixshow.split(d, 7.0, DURATION),            # past the end
        lambda d: matrixshow.merge(d, 2),                        # nothing after the last
        lambda d: matrixshow.move(d, 0, 1.0, DURATION),          # first starts at 0
        lambda d: matrixshow.rename(d, 0, " "),
    ])
    def test_bad_edits(self, op):
        with pytest.raises(MatrixShowError):
            op(doc())

    def test_split_copies_own_settings(self):
        d = doc()
        d["sections"][0]["own"] = {"animation": "x.gif"}
        matrixshow.split(d, 1.0, DURATION)
        assert d["sections"][1]["own"] == {"animation": "x.gif"}
        assert d["sections"][1]["own"] is not d["sections"][0]["own"]


class TestCues:

    def test_assign_by_name_and_own_override(self):
        d = doc(A={"animation": "starters/snow.gif", "accent": 0.3})
        d["sections"][2]["own"] = {"animation": ""}               # this A plays the pattern
        d["sections"][1]["own"] = {"animation": "starters/candy.gif", "step": "fps", "fps": 4}
        d = matrixshow.check_doc(d, DURATION)
        got = matrixshow.cues(d, DURATION)
        assert [(c["start"], c["end"], c["section"], c["animation"]) for c in got] == [
            (0.0, 2.0, "A", "starters/snow.gif"), (2.0, 4.0, "B", "starters/candy.gif")]
        assert got[0]["accent"] == 0.3 and got[1]["step"] == "fps"

    @pytest.mark.parametrize("change, message", [
        (lambda d: d.update(version=3), "version"),
        (lambda d: d["sections"][0].update(start=1.0), "start at 0"),
        (lambda d: d["sections"][2].update(start=2.1), "at least"),
        (lambda d: d["sections"][1].update(name=""), "name"),
        (lambda d: d["assign"].update(A={"animation": "../x.gif"}), "research/animations"),
        (lambda d: d["assign"].update(A={"animation": "a.gif", "fit": "zoom"}), "fit"),
        (lambda d: d["assign"].update(A={"animation": "a.gif", "accent": 3}), "accent"),
        (lambda d: d["assign"].update(A={"animation": "a.gif", "colour": 1}), "unknown"),
        (lambda d: d["sections"].append({"start": 5.8, "name": "Z"}), "too close"),
    ])
    def test_check_doc_rejects(self, change, message):
        d = doc()
        change(d)
        with pytest.raises(MatrixShowError, match=message):
            matrixshow.check_doc(d, DURATION)


class TestAnimations:

    def test_starters_round_trip(self, anims):
        listed = matrixshow.list_animations(str(anims))
        assert [a["name"] for a in listed] == [f"starters/{n}.gif" for n in
                                               ("candy", "rings", "snow", "twinkle")]
        frames = matrixshow.load_frames(str(anims / "starters" / "snow.gif"))
        drawn = starters.snow(27, 18)
        assert len(frames) == len(drawn)
        for got, want in zip(frames, drawn):
            np.testing.assert_array_equal(np.asarray(got), want.astype(np.uint8))

    def test_transparency_is_black(self, tmp_path):
        from PIL import Image
        im = Image.new("RGBA", (4, 2), (255, 0, 0, 0))
        im.putpixel((1, 1), (0, 255, 0, 255))
        im.save(tmp_path / "a.png")
        frame = np.asarray(matrixshow.load_frames(str(tmp_path / "a.png"))[0])
        assert frame[0, 0].tolist() == [0, 0, 0] and frame[1, 1].tolist() == [0, 255, 0]

    def test_fit_crop_stretch(self):
        from PIL import Image
        wide = Image.new("RGB", (40, 10), (200, 100, 50))
        fit = matrixshow.fit_frame(wide, 20, 20, "fit")
        assert fit.shape == (20, 20, 3)
        assert not fit[0].any() and fit[10].all()                # black bars top and bottom
        assert matrixshow.fit_frame(wide, 20, 20, "crop").all()
        assert matrixshow.fit_frame(wide, 20, 20, "stretch").all()

    def test_paths_stay_in_the_folder(self, anims):
        for bad in ("../x.gif", "/etc/passwd", "starters/snow.txt", "starters/none.gif"):
            with pytest.raises(MatrixShowError):
                matrixshow.animation_path(bad, str(anims))


class TestCompile:

    def test_pi_parses_it_and_frames_are_shared(self, anims):
        d = doc(A={"animation": "starters/snow.gif"}, B={"animation": "starters/snow.gif"})
        data = matrixshow.compile_show(d, BEATS, DURATION, 27, 18, str(anims))
        show = matrix_show.parse(matrixshow.to_bytes(data))
        assert (show.width, show.height) == (27, 18)
        assert len(show.animations) == 1 and len(show.cues) == 3
        assert [c.section for c in show.cues] == ["A", "B", "A"]

    def test_other_grid_size(self, anims):
        d = doc(A={"animation": "starters/rings.gif", "fit": "stretch"})
        show = matrix_show.parse(matrixshow.compile_show(d, BEATS, DURATION, 16, 16, str(anims)))
        assert show.frame_at(0.5).shape == (16, 16, 3)

    def test_too_big_for_the_pi(self, anims, monkeypatch):
        monkeypatch.setattr(matrix_show, "MAX_BYTES", 1000)
        with pytest.raises(MatrixShowError, match="more than the Pi accepts"):
            matrixshow.compile_show(doc(A={"animation": "starters/snow.gif"}), BEATS, DURATION,
                                    27, 18, str(anims))

    def test_missing_animation(self, anims):
        with pytest.raises(MatrixShowError, match="not found"):
            matrixshow.compile_show(doc(A={"animation": "gone.gif"}), BEATS, DURATION, 27, 18,
                                    str(anims))

    def test_saved_docs(self, tmp_path):
        d = doc()
        matrixshow.save_doc("Carol", d, str(tmp_path))
        assert matrixshow.load_doc("Carol", str(tmp_path)) == d
        assert matrixshow.load_doc("Other", str(tmp_path)) is None
        with pytest.raises(MatrixShowError):
            matrixshow.doc_path("../x", str(tmp_path))


class TestSimulator:

    def test_simulator_frames_are_the_show_frames(self, config_dir, anims):
        """The lab draws what the Pi would: the show's picture at each row's song time."""
        levels, times = song(DURATION)
        d = doc(A={"animation": "starters/candy.gif", "accent": 0.5})
        show = matrix_show.parse(matrixshow.compile_show(d, BEATS, DURATION, 27, 18, str(anims)))
        renders, warnings = ledsim.render(config_dir, ["grid.cfg"], levels, times,
                                          {"grid.cfg": {"matrix_show": "True", "update_throttle": "0",
                                                        "max_brightness": "100", "max_fps": "0"}},
                                          None, show)
        grid = renders[0]
        assert len(grid.times) == len(times)        # uncapped: one frame per row
        in_cue = [i for i, t in enumerate(times) if show.frame_at(float(t)) is not None]
        assert len(in_cue) > 50
        for i in in_cue:
            np.testing.assert_array_equal(grid.pixels[i], show.frame_at(float(times[i])))

    def test_matrix_show_off_draws_the_pattern(self, config_dir, anims):
        levels, times = song(DURATION)
        show = matrix_show.parse(matrixshow.compile_show(
            doc(A={"animation": "starters/candy.gif"}), BEATS, DURATION, 27, 18, str(anims)))
        with_show, _ = ledsim.render(config_dir, ["grid.cfg"], levels, times, {}, None, show)
        without, _ = ledsim.render(config_dir, ["grid.cfg"], levels, times, {}, None, None)
        np.testing.assert_array_equal(with_show[0].pixels, without[0].pixels)


def fake_analyzer(path, out_dir):
    return SimpleNamespace(beat_times=np.array(BEATS), tempo=120.0,
                           energy_times=np.linspace(0, DURATION, 50),
                           energy_db=np.linspace(-40, -10, 50),
                           seg_times=np.array([0.0, 2.0, 4.0]), seg_labels=np.array([0, 1, 0]))


@pytest.fixture
def lab(tmp_path, deploy, anims):
    levels, _ = song(DURATION)
    out = tmp_path / "out"
    (out / "Carol" / "full" / "hits").mkdir(parents=True)
    csvio.write_csv(levels, str(out / "Carol" / "full" / "hits" / "full.csv"))
    (out / "Carol" / "manifest.json").write_text(json.dumps({
        "song": "Carol.mp3", "channels": 7, "sample_rate": 44100, "timing_ms": 25,
        "brightness_range": 255, "duration_s": DURATION, "variants": [{"name": "hits"}]}))
    (tmp_path / "music").mkdir()
    uploads = []

    class Pi:
        def __init__(self, *a, **kw):
            pass

        def find_song(self, name, songs=None):
            return [{"index": 3, "name": "Carol", "path": "music/Carol.mp3"}]

        def upload_matrix_show(self, index, data):
            uploads.append((index, data))
            return {"exists": True}

    app = server.create_app(
        str(tmp_path / "music"), "http://pi.test", out_dir=str(out),
        local_patterns=str(tmp_path / "local.toml"), ratings_file=str(tmp_path / "r.jsonl"),
        layout_file=str(tmp_path / "layout.json"), token_file=str(tmp_path / "tok.json"),
        settings_file=str(tmp_path / "lab.local.json"), deploy_dir=str(deploy),
        shows_dir=str(tmp_path / "shows"), animations_dir=str(anims), analyzer=fake_analyzer)
    client = TestClient(app)
    client.uploads = uploads
    client.shows = tmp_path / "shows"
    client.pi_class = Pi
    return client


ASSIGN = {"A": {"animation": "starters/snow.gif", "step": "beat", "beats_per_frame": 1,
                "fps": 8, "accent": 0.2, "fit": "fit"}}


class TestRoutes:

    def test_state_starts_from_the_analysis(self, lab):
        body = lab.get("/api/matrix/Carol").json()
        assert body["saved"] is False
        assert [s["name"] for s in body["doc"]["sections"]] == ["A", "B", "A"]
        assert body["analysis"]["beats"] == BEATS and body["analysis"]["duration"] == DURATION
        assert body["grids"][0] == {"file": "grid.cfg", "width": 27, "height": 18, "active": True,
                                    "template": False, "matrix_show": "False"}
        assert [a["name"] for a in body["animations"]][0] == "starters/candy.gif"
        assert body["audio"] == "/bundles/Carol/audio/full.wav" and body["variants"] == ["hits"]

    def test_unknown_song(self, lab):
        assert lab.get("/api/matrix/Nope").status_code == 404

    def test_save_and_edit(self, lab):
        d = lab.get("/api/matrix/Carol").json()["doc"]
        d["assign"] = ASSIGN
        assert lab.put("/api/matrix/Carol", json={"doc": d}).json()["saved"] is True
        r = lab.post("/api/matrix/Carol/edit", json={"op": "split", "time": 1.1})
        assert [s["start"] for s in r.json()["doc"]["sections"]] == [0.0, 1.0, 2.0, 4.0]
        r = lab.post("/api/matrix/Carol/edit", json={"op": "rename", "index": 1, "name": "hook",
                                                        "every": False})
        assert r.json()["doc"]["sections"][1]["name"] == "hook"
        assert r.json()["doc"]["assign"] == ASSIGN
        saved = json.loads((lab.shows / "Carol.json").read_text())
        assert saved["sections"][1]["name"] == "hook"
        r = lab.post("/api/matrix/Carol/edit", json={"op": "split", "time": 1.9, "snap": "off"})
        assert r.status_code == 422
        r = lab.post("/api/matrix/Carol/edit", json={"op": "reset"})
        assert [s["name"] for s in r.json()["doc"]["sections"]] == ["A", "B", "A"]

    def test_rename_every_by_default(self, lab):
        d = lab.get("/api/matrix/Carol").json()["doc"]
        d["assign"] = ASSIGN
        lab.put("/api/matrix/Carol", json={"doc": d})
        r = lab.post("/api/matrix/Carol/edit", json={"op": "rename", "index": 2, "name": "verse"})
        body = r.json()["doc"]
        assert [s["name"] for s in body["sections"]] == ["verse", "B", "verse"]
        assert list(body["assign"]) == ["verse"]

    def test_broken_saved_file_is_kept(self, lab):
        lab.shows.mkdir()
        path = lab.shows / "Carol.json"
        path.write_text('{"version": 1, "sections": []}')
        r = lab.get("/api/matrix/Carol")
        assert r.status_code == 422 and "Carol.json" in r.json()["detail"]
        assert lab.post("/api/matrix/Carol/edit", json={"op": "split", "time": 1.0}).status_code == 422
        assert path.read_text() == '{"version": 1, "sections": []}'
        r = lab.post("/api/matrix/Carol/edit", json={"op": "reset"})
        assert r.status_code == 200 and json.loads(path.read_text())["sections"]

    def test_bad_doc_is_422(self, lab):
        d = lab.get("/api/matrix/Carol").json()["doc"]
        d["sections"][0]["start"] = 1.0
        assert lab.put("/api/matrix/Carol", json={"doc": d}).status_code == 422
        assert not (lab.shows / "Carol.json").exists()

    def test_preview_draws_the_show(self, lab, anims):
        d = lab.get("/api/matrix/Carol").json()["doc"]
        d["assign"] = {"A": dict(ASSIGN["A"], accent=0)}
        lab.put("/api/matrix/Carol", json={"doc": d})
        r = lab.post("/api/matrix/Carol/preview", json={
            "file": "grid.cfg", "variant": "hits", "overrides": {"max_brightness": "100"}})
        assert r.status_code == 200, r.text
        led = unpack(r.content)["leds"][0]
        assert (led["width"], led["height"]) == (27, 18)
        first = matrixshow.fit_frame(matrixshow.load_frames(
            str(anims / "starters" / "snow.gif"))[0], 27, 18)
        assert any(np.array_equal(f, first) for f in led["rgb"])

    def test_preview_without_animations_warns(self, lab):
        r = lab.post("/api/matrix/Carol/preview", json={"file": "grid.cfg", "variant": "hits"})
        assert "no section has an animation" in unpack(r.content)["warnings"][-1]

    def test_preview_needs_a_grid(self, lab):
        r = lab.post("/api/matrix/Carol/preview", json={"file": "leaf.cfg", "variant": "hits"})
        assert r.status_code == 404

    def test_compare_panel_draws_a_saved_show_when_matrix_show_is_on(self, lab):
        d = lab.get("/api/matrix/Carol").json()["doc"]
        d["assign"] = ASSIGN
        lab.put("/api/matrix/Carol", json={"doc": d})
        body = {"song": "Carol", "variant": "hits", "files": ["grid.cfg"], "part": "full"}
        off = unpack(lab.post("/api/led/render", json=body).content)["leds"][0]
        on = unpack(lab.post("/api/led/render", json=dict(
            body, overrides={"grid.cfg": {"matrix_show": "True"}})).content)["leds"][0]
        assert not np.array_equal(on["rgb"], off["rgb"])

    def test_push(self, lab, monkeypatch):
        monkeypatch.setattr(server, "PiClient", lab.pi_class)
        d = lab.get("/api/matrix/Carol").json()["doc"]
        d["assign"] = ASSIGN
        lab.put("/api/matrix/Carol", json={"doc": d})
        r = lab.post("/api/pi/matrix-show", json={"song": "Carol", "file": "grid.cfg"})
        assert r.status_code == 200, r.text
        index, data = lab.uploads[0]
        assert index == 3
        show = matrix_show.parse(data)
        assert len(show.cues) == 2 and (show.width, show.height) == (27, 18)
