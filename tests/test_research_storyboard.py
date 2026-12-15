"""Storyboarded matrix shows: research/lspcompose/storyboard.py and scenes.py."""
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


# ---------------------------------------------------------------------------
# Scenes
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("size", [(27, 18), (28, 18), (40, 24)])
@pytest.mark.parametrize("name", sorted(scenes.SCENES))
def test_every_scene_draws_grid_frames(name, size):
    width, height = size
    fn, defaults = scenes.SCENES[name]
    frames = fn(width, height)
    assert frames
    for f in frames:
        assert f.shape == (height, width, 3) and f.dtype == np.uint8
    assert any(f.any() for f in frames), "a scene that draws nothing"
    assert defaults.get("step", "beat") in matrixshow.STEPS


def test_looping_scenes_wrap_without_a_jump():
    # the trot's hills roll one pixel a frame and repeat every width frames
    frames = scenes.trot(28, 18, flakes=False)
    assert len(frames) == 28
    first, after_last = scenes.hills(28, 18, shift=0), scenes.hills(28, 18, shift=28)
    assert np.array_equal(first, after_last)


def test_text_uses_the_bold_font_and_rejects_missing_glyphs():
    spr = scenes.text_sprite("HEE", ["green"])
    assert spr.shape[:2] == (7, scenes.text_width("HEE"))
    assert (spr[..., 3] > 0).any()
    with pytest.raises(ValueError, match="no"):
        scenes.text_sprite("H~E")


def test_scroll_enters_and_leaves_the_grid():
    frames = scenes.scroll(28, 18, text="HI")
    assert len(frames) == 28 + scenes.text_width("HI")
    assert not frames[0].any() and frames[len(frames) // 2].any()


def test_unknown_colour_is_an_error():
    with pytest.raises(ValueError, match="unknown colour"):
        scenes.color("chartreuse-ish")


# ---------------------------------------------------------------------------
# Checking the file
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# Timeline
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# Building
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# Grid size and timing help
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# Styles and the donkey's place on the grid
# ---------------------------------------------------------------------------

def test_styles_set_the_background():
    night = scenes.trot(28, 18, style="night")[0]
    day = scenes.trot(28, 18, style="day")[0]
    assert tuple(night[0, 0]) == (0, 0, 0)
    assert tuple(day[0, 0]) == scenes.STYLES["day"]["sky"]
    with pytest.raises(ValueError, match="unknown style"):
        scenes.trot(28, 18, style="dusk")


def test_road_is_one_row_of_snow_and_one_of_grass():
    for style, st in scenes.STYLES.items():
        f = scenes.hills(28, 18, style=style)
        assert all(tuple(p) == st["road"] for p in f[16])
        assert all(tuple(p) == st["grass"] for p in f[17])


def test_donkey_stands_on_the_road_with_one_row_free_for_the_bob():
    frames = scenes.trot(28, 18, flakes=False)
    donkey_rgb = {tuple(v) for v in scenes.STYLES["night"]["donkey"].values()} - {(0, 0, 0)}

    def rows_with_donkey(f):
        return [y for y in range(18) if any(tuple(p) in donkey_rgb for p in f[y])]

    still, bobbed = rows_with_donkey(frames[0]), rows_with_donkey(frames[1])
    assert still[0] == 1 and still[-1] == 15          # row 0 free, hooves on the road
    assert bobbed[0] == 0                             # the bob uses the free row


def test_storyboard_style_reaches_the_drawings(tmp_path):
    b = board(style="day")
    result = storyboard.build(b, BEATS, DURATION, 28, 18, str(tmp_path), None)
    walk = matrixshow.load_frames(os.path.join(str(tmp_path), "Test", "walk.gif"))[0]
    assert walk.getpixel((0, 0)) == scenes.STYLES["day"]["sky"]
    assert result.warnings == []
    with pytest.raises(StoryboardError, match="style"):
        storyboard.check(board(style="dusk"))


def test_words_over_the_day_sky_get_a_dark_edge():
    f = scenes.text(28, 18, text="ITALY", background="hills", style="day", pulse=1)[0]
    sky = scenes.STYLES["day"]["sky"]
    spr = scenes.text_sprite("ITALY")
    x0, y0 = (28 - spr.shape[1]) // 2, (18 - spr.shape[0]) // 2 - 3
    # every lit letter pixel next to the sky would vanish: the row above the letters is off
    assert all(tuple(f[y0 - 1, x]) != sky for x in range(x0, x0 + spr.shape[1])
               if spr[0, x - x0, 3])


# ---------------------------------------------------------------------------
# The grump, his dog and friends
# ---------------------------------------------------------------------------

def test_grump_draws_one_frame_per_pose_and_rejects_unknown_poses():
    frames = scenes.grump(28, 18, poses=["sneer", "grin", "left", "right", "blink"])
    assert len(frames) == 5
    assert len({f.tobytes() for f in frames}) == 5          # every pose looks different
    with pytest.raises(ValueError, match="pose"):
        scenes.grump(28, 18, poses=["wink"])


def test_grump_fits_the_grid_with_and_without_the_hat():
    assert scenes.grump_sprite(hat=True).shape[:2] == (18, scenes.GRUMP_W)
    assert scenes.grump_sprite(hat=False).shape[:2] == (14, scenes.GRUMP_W)
    eyes_only = scenes.grump_sprite("sneer", hat=False, face=False)
    green = np.array(scenes.GRUMP_PALETTE["G"])
    assert not (eyes_only[..., :3] == green).all(axis=2).any()


def test_grump_alarm_flashes_a_red_border_every_other_frame():
    frames = scenes.grump(28, 18, poses=["left", "right"], hat=False, alarm=True)
    red = np.array(scenes.COLORS["red"])
    assert not (frames[0][0] == red).all(axis=1).any()
    assert (frames[1][0] == red).all()


def test_text_scale_doubles_the_letters():
    one = scenes.text(28, 18, text="25", colors=["red"], pulse=1)[0]
    two = scenes.text(28, 18, text="25", colors=["red"], pulse=1, scale=2)[0]
    assert two.any(axis=2).sum() == 4 * one.any(axis=2).sum()


def test_sled_loops_in_place_or_crosses_once():
    loop = scenes.sled(28, 18, flakes=False)
    assert len(loop) == 28
    cross = scenes.sled(28, 18, cross=True, flakes=False)
    assert len(cross) > 28
    sled_rgb = np.array(scenes.SLED_PALETTE["S"])
    has_sled = [bool((f == sled_rgb).all(axis=2).any()) for f in cross]
    assert not has_sled[0] and has_sled[len(cross) // 2] and not has_sled[-1]


def test_tree_lights_go_out_until_the_tree_is_dark():
    frames = scenes.tree(28, 18, lights_out=True)
    lights = {scenes.color(c) for c in scenes.LIGHT_COLORS} - {scenes.COLORS["green"]}

    def lit(f):
        return sum(tuple(int(v) for v in px) in lights for px in f.reshape(-1, 3))
    counts = [lit(f) for f in frames]
    assert counts[0] > 0 and counts[-1] == 0
    assert counts == sorted(counts, reverse=True)


def test_heartbreak_splits_the_heart_apart():
    frames = scenes.heartbreak(28, 18)
    assert len(frames) == 5
    first, last = frames[0].any(axis=2), frames[-1].any(axis=2)
    middle = 28 // 2
    assert first[:, middle].any() and not last[:, middle - 1:middle + 1].any()


def test_ban_sign_marks_every_other_frame():
    red = np.array(scenes.COLORS["red"])
    for frames in (scenes.town(28, 18, ban=True), scenes.nogift(28, 18)):
        reds = [int((f == red).all(axis=2).sum()) for f in frames]
        assert reds[1] > reds[0] + 20


def test_calendar_falls_back_to_small_digits_when_2x_does_not_fit():
    big = scenes.calendar(28, 18, number="25")[0]
    narrow = scenes.calendar(16, 18, number="25")[0]
    red = np.array(scenes.COLORS["red"])
    assert (big[3:] == red).all(axis=2).sum() > 3 * (narrow[3:] == red).all(axis=2).sum()


def test_sparkle_keeps_off_the_word():
    word = scenes.sparkle(28, 18, n=1, text="ICE")[0]          # glints on frame 0 only
    plain = scenes.text(28, 18, text="ICE", colors=[(120, 200, 255)], pulse=1)[0]
    letters = plain.any(axis=2)
    assert (word[letters] == plain[letters]).all()


def test_siren_turns_once_per_colour():
    frames = scenes.siren(28, 18, colors=["red", "blue"])
    assert len(frames) == 8
    left, front, right, back = (f[:-3].any(axis=2).sum(axis=0) for f in frames[:4])  # above the base
    middle = 28 // 2
    assert left[:middle - 5].sum() > 0 and left[middle + 6:].sum() == 0
    assert right[middle + 6:].sum() > 0 and right[:middle - 5].sum() == 0
    assert back[:middle - 6].sum() == 0 and back[middle + 7:].sum() == 0
    assert front[:middle - 5].sum() > 0 and front[middle + 6:].sum() > 0
    blue = np.array(scenes.COLORS["blue"])
    assert (frames[4] == blue).all(axis=2).any() and not (frames[0] == blue).all(axis=2).any()
