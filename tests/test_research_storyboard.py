"""Storyboarded matrix shows: research/lspcompose/storyboard.py (drawings: test_research_scenes.py)."""
import inspect
import os
import sys

import numpy as np
import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for path in (os.path.join(REPO, "research"), os.path.join(REPO, "py")):
    if path not in sys.path:
        sys.path.insert(0, path)

import matrix_show  # noqa: E402
from lspcompose import matrixshow, scenes, storyboard  # noqa: E402
from lspcompose.storyboard import OFF, StoryboardError  # noqa: E402

pytestmark = pytest.mark.unit

BEATS = [round(0.5 + 0.5 * i, 3) for i in range(40)]     # 0.5 .. 20.0
DURATION = 21.0
EXAMPLE = os.path.join(REPO, "research", "storyboards", "example.toml")


def board(**extra):
    b = {
        "song": "Test",
        "scenes": {"walk": {"draw": "trot"},
                   "words": {"draw": "scroll", "text": "HI"},
                   "flag": {"draw": "flag", "fps": 5}},
        "blocks": {"pair": {"cues": [[0, "flag"], [4, "walk"]]}},
        "cue": [{"at": 0, "scene": "walk"},
                {"beat": 4, "block": "pair", "note": "pair 1"},
                {"beat": 16, "scene": "words"}],
    }
    b.update(extra)
    return b


@pytest.mark.parametrize("change, message", [
    ({"song": ""}, "song"),
    ({"scenes": {"x": {"draw": "nope"}}}, "draw must be one of"),
    ({"scenes": {"x": {"draw": "flag", "wiggle": 1}}}, "no option 'wiggle'"),
    ({"scenes": {"off": {"draw": "flag"}}}, "reserved"),
    ({"blocks": {"pair": {"cues": [[0, "ghost"]]}}}, "known scene"),
    ({"cue": [{"at": 0, "beat": 1, "scene": "walk"}]}, "either beat or at"),
    ({"cue": [{"at": 0}]}, "either scene or block"),
    ({"cue": [{"at": 0, "scene": "ghost"}]}, "no scene"),
    ({"cue": []}, "no \\[\\[cue\\]\\]"),
])
def test_check_explains_mistakes(change, message):
    with pytest.raises(StoryboardError, match=message):
        storyboard.check(board(**change))


def test_example_storyboard_is_valid():
    b = storyboard.load(EXAMPLE)
    assert b["song"] == "MySong" and b["style"] in scenes.STYLES


def test_beat_time_interpolates_and_extends():
    assert storyboard.beat_time(BEATS, 0) == 0.5
    assert storyboard.beat_time(BEATS, 2.5) == pytest.approx(1.75)
    assert storyboard.beat_time(BEATS, 41) == pytest.approx(21.0)   # past the last beat
    with pytest.raises(StoryboardError):
        storyboard.beat_time(BEATS, -1)


def test_blocks_resolve_to_beats_and_same_scenes_merge():
    sections, warnings = storyboard.timeline(board(), BEATS, DURATION)
    got = [(s.start, s.scene) for s in sections]
    # walk at 0, the block's flag at beat 4 (2.5s), its walk at beat 8 (4.5s), words at beat 16
    assert got == [(0.0, "walk"), (2.5, "flag"), (4.5, "walk"), (8.5, "words")]
    assert sections[1].note == "pair 1"
    assert warnings == []


def test_later_cue_wins_a_tie():
    b = board()
    b["cue"].append({"beat": 8, "scene": "words"})        # replaces the block's walk
    sections, _ = storyboard.timeline(b, BEATS, DURATION)
    assert [(s.start, s.scene) for s in sections][2] == (4.5, "words")


def test_once_scenes_restart_but_loops_carry_on():
    b = board(cue=[{"at": 0, "scene": "walk"}, {"at": 2, "scene": "walk"},
                   {"at": 4, "scene": "words"}, {"at": 6, "scene": "words"}])
    sections, _ = storyboard.timeline(b, BEATS, DURATION)
    expected = [(0.0, "walk"), (4.0, "words"), (6.0, "words")]
    assert [(s.start, s.scene) for s in sections] == expected


def test_gap_before_first_cue_is_off_and_late_cues_drop():
    b = board(cue=[{"at": 3, "scene": "walk"}, {"at": 20.8, "scene": "flag"}])
    sections, warnings = storyboard.timeline(b, BEATS, DURATION)
    assert [(s.start, s.scene) for s in sections] == [(0.0, OFF), (3.0, "walk")]
    assert any("too close to the end" in w for w in warnings)


def test_too_short_sections_are_replaced():
    b = board(cue=[{"at": 0, "scene": "walk"}, {"at": 5, "scene": "flag"},
                   {"at": 5.2, "scene": "words"}])
    sections, warnings = storyboard.timeline(b, BEATS, DURATION)
    assert [(s.start, s.scene) for s in sections] == [(0.0, "walk"), (5.2, "words")]
    assert any("shorter than" in w for w in warnings)


def test_block_beats_before_the_song_are_skipped():
    b = board(blocks={"pair": {"cues": [[-2, "flag"], [0, "walk"]]}},
              cue=[{"beat": 1, "block": "pair"}])
    sections, warnings = storyboard.timeline(b, BEATS, DURATION)
    assert any("before the song" in w for w in warnings)


def test_build_writes_gifs_and_a_show_the_pi_accepts(tmp_path):
    anims, shows = str(tmp_path / "animations"), str(tmp_path / "shows")
    result = storyboard.build(board(), BEATS, DURATION, 28, 18, anims, shows)
    for name in ("walk", "words", "flag"):
        assert os.path.isfile(os.path.join(anims, "Test", f"{name}.gif"))
    assert result.doc == matrixshow.load_doc("Test", shows)
    assert result.doc["assign"]["flag"]["fps"] == 5            # storyboard overrides defaults
    # the once scene plays its frames exactly once over its section
    words = [s for s in result.doc["sections"] if s["name"] == "words"][0]
    assert words["own"]["fps"] == pytest.approx(result.frames["words"] / (DURATION - 8.5), abs=1e-3)
    data = matrixshow.compile_show(result.doc, BEATS, DURATION, 28, 18, anims)
    show = matrix_show.parse(data)
    assert show.frame_at(0.1) is not None
    first = matrixshow.fit_frame(matrixshow.load_frames(os.path.join(anims, "Test", "flag.gif"))[0],
                                 28, 18)
    assert np.array_equal(show.frame_at(2.5), first)           # the section starts on frame 0


def test_gif_keeps_held_and_black_frames(tmp_path):
    # Pillow folds repeated frames into one, which would run a blackout ahead of the music
    black = np.zeros((18, 28, 3), np.uint8)
    lit = black.copy()
    lit[4:9, 4:9] = 200
    white = np.full((18, 28, 3), 255, np.uint8)
    frames = [lit, black, black, black, lit, lit, black, white, white, white]
    path = str(tmp_path / "held.gif")
    storyboard.save_gif(frames, path)
    kept = [np.asarray(f).astype(int) for f in matrixshow.load_frames(path)]
    assert len(kept) == len(frames)
    assert all(np.abs(k - f.astype(int)).max() <= 1 for k, f in zip(kept, frames))


def test_build_marks_off_sections_as_no_animation(tmp_path):
    b = board(cue=[{"at": 3, "scene": "walk"}])
    result = storyboard.build(b, BEATS, DURATION, 28, 18, str(tmp_path), None)
    assert result.doc["sections"][0]["own"] == {**matrixshow.DEFAULT_CUE, "animation": ""}
    assert result.doc_path is None
    cues = matrixshow.cues(result.doc, DURATION)
    assert cues[0]["start"] == 3.0


def test_example_builds_within_the_pi_limits(tmp_path):
    beats = [round(0.5 + 0.5 * i, 3) for i in range(330)]     # 120 BPM, about 2:45
    board = storyboard.load(EXAMPLE)
    result = storyboard.build(board, beats, 166.0, 28, 18, str(tmp_path), str(tmp_path / "shows"))
    assert result.warnings == []
    assert result.total_frames <= matrix_show.MAX_FRAMES
    data = matrixshow.compile_show(result.doc, beats, 166.0, 28, 18, str(tmp_path))
    assert len(matrixshow.to_bytes(data)) <= matrix_show.MAX_BYTES
    names = [s["name"] for s in result.doc["sections"]]
    assert names.count("hoho") == 4 and names[-2:] == ["ending", OFF]
    for name, count in result.frames.items():                 # GIFs keep every drawn frame
        spec = board["scenes"][name]
        _, _, options = storyboard.scene_cue(spec)
        draw = scenes.SCENES[spec["draw"]][0]
        if "style" in inspect.signature(draw).parameters:       # as build does
            options.setdefault("style", board["style"])
        drawn = draw(28, 18, **options)
        assert count == len(drawn), name


def test_contact_sheet(tmp_path):
    result = storyboard.build(board(), BEATS, DURATION, 28, 18, str(tmp_path), None)
    out = tmp_path / "sheet.png"
    n = storyboard.contact_sheet(result.doc, BEATS, DURATION, 28, 18, str(out), str(tmp_path))
    assert out.is_file() and n == 2 * len(result.doc["sections"])


def test_grid_size_from_flag_or_config(tmp_path):
    assert storyboard.grid_size("30x20", None) == (30, 20)
    cfg = tmp_path / "grid.cfg"
    cfg.write_text("[led]\nled_configuration = MATRIX\nmatrix_width = 28\nmatrix_height = 18\n")
    assert storyboard.grid_size(None, str(cfg)) == (28, 18)
    with pytest.raises(StoryboardError):
        storyboard.grid_size("big", None)
    strip = tmp_path / "strip.cfg"
    strip.write_text("[led]\nled_configuration = STRIP\n")
    with pytest.raises(StoryboardError):
        storyboard.grid_size(None, str(strip))


def test_vocal_phrases_find_sung_stretches():
    times = np.arange(0, 10, 0.01)
    db = np.full(times.size, -80.0)
    db[(times > 1) & (times < 3)] = -20                    # a phrase ...
    db[(times > 3.2) & (times < 4)] = -20                  # ... with a short breath
    db[(times > 6) & (times < 7)] = -22                    # a second phrase
    phrases = storyboard.vocal_phrases(times, db)
    assert len(phrases) == 2
    assert phrases[0][0] == pytest.approx(1.0, abs=0.1) and phrases[0][1] == pytest.approx(4.0, abs=0.1)
    assert phrases[1][0] == pytest.approx(6.0, abs=0.1)


def test_song_source_needs_a_bundle(tmp_path):
    with pytest.raises(StoryboardError, match="no bundle"):
        storyboard.song_source("Nope", str(tmp_path), None)
    (tmp_path / "Song").mkdir()
    (tmp_path / "Song" / "manifest.json").write_text('{"song": "Song.m4a"}')
    path, manifest = storyboard.song_source("Song", str(tmp_path), str(tmp_path / "music"))
    assert path.endswith(os.path.join("Song", "audio", "full.wav"))


def test_storyboard_style_reaches_the_drawings(tmp_path):
    b = board(style="day")
    result = storyboard.build(b, BEATS, DURATION, 28, 18, str(tmp_path), None)
    walk = matrixshow.load_frames(os.path.join(str(tmp_path), "Test", "walk.gif"))[0]
    assert walk.getpixel((0, 0)) == scenes.STYLES["day"]["sky"]
    assert result.warnings == []
    with pytest.raises(StoryboardError, match="style"):
        storyboard.check(board(style="dusk"))
