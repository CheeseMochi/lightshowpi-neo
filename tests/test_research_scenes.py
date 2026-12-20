"""Scene drawings for storyboarded matrix shows: the research/lspcompose/scenes/ package."""
import os
import sys

import numpy as np
import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for path in (os.path.join(REPO, "research"), os.path.join(REPO, "py")):
    if path not in sys.path:
        sys.path.insert(0, path)

from lspcompose import matrixshow, scenes  # noqa: E402
from lspcompose.scenes import core  # noqa: E402

pytestmark = pytest.mark.unit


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


def test_words_over_the_day_sky_get_a_dark_edge():
    f = scenes.text(28, 18, text="ITALY", background="hills", style="day", pulse=1)[0]
    sky = scenes.STYLES["day"]["sky"]
    spr = scenes.text_sprite("ITALY")
    x0, y0 = (28 - spr.shape[1]) // 2, (18 - spr.shape[0]) // 2 - 3
    # every lit letter pixel next to the sky would vanish: the row above the letters is off
    assert all(tuple(f[y0 - 1, x]) != sky for x in range(x0, x0 + spr.shape[1])
               if spr[0, x - x0, 3])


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


# ---------------------------------------------------------------------------
# The registry and your own (local) drawings
# ---------------------------------------------------------------------------

def test_every_scene_is_registered_under_its_function_name():
    for name, (fn, _) in scenes.SCENES.items():
        if fn.__module__.startswith("lspcompose.scenes.local."):
            continue                         # local drawings may pick their own names
        assert name == fn.__name__
        assert fn.__module__.startswith("lspcompose.scenes.")


def test_two_drawings_cannot_share_a_name():
    def trot(width, height):                 # a different drawing, same name as the donkey's
        return []
    with pytest.raises(ValueError, match="two scenes are named 'trot'"):
        core.scene()(trot)
    assert scenes.SCENES["trot"][0] is scenes.trot


def test_scene_registers_with_its_cue_defaults():
    def _zz_test_drawing(width, height):
        return [np.zeros((height, width, 3), np.uint8)]
    try:
        core.scene("zz_test", step="fps", fps=3)(_zz_test_drawing)
        assert scenes.SCENES["zz_test"] == (_zz_test_drawing, {"step": "fps", "fps": 3})
    finally:
        scenes.SCENES.pop("zz_test", None)


def test_local_modules_register_their_scenes(tmp_path):
    (tmp_path / "zz_mine.py").write_text(
        "from ..core import blank, finish, scene\n\n\n"
        "@scene(step=\"beat\", beats_per_frame=2)\n"
        "def zz_local(width, height):\n"
        "    return finish([blank(width, height)])\n")
    (tmp_path / "_skipped.py").write_text("raise RuntimeError('never imported')\n")
    (tmp_path / "notes.txt").write_text("not python")
    try:
        loaded = scenes.load_local(str(tmp_path))
        assert loaded == ["lspcompose.scenes.local.zz_mine"]
        fn, defaults = scenes.SCENES["zz_local"]
        assert defaults == {"step": "beat", "beats_per_frame": 2}
        assert fn(28, 18)[0].shape == (18, 28, 3)
        assert scenes.load_local(str(tmp_path)) == loaded          # a second load is a no-op
    finally:
        scenes.SCENES.pop("zz_local", None)
        sys.modules.pop("lspcompose.scenes.local.zz_mine", None)


def test_a_broken_local_module_names_its_file(tmp_path):
    (tmp_path / "zz_broken.py").write_text("this is not python\n")
    with pytest.raises(ImportError, match="zz_broken.py"):
        scenes.load_local(str(tmp_path))
    assert "lspcompose.scenes.local.zz_broken" not in sys.modules


def test_missing_local_folder_loads_nothing(tmp_path):
    assert scenes.load_local(str(tmp_path / "nope")) == []


# ---------------------------------------------------------------------------
# Reindeer
# ---------------------------------------------------------------------------

def _count(frame, c):
    return int((frame == np.array(scenes.color(c))).all(axis=2).sum())


def test_reindeer_nose_takes_its_colour_and_glow_lights_the_sky():
    plain = scenes.reindeer(28, 18, flakes=False, poses=["up"])[0]
    red = scenes.reindeer(28, 18, nose="red", flakes=False, poses=["up"])[0]
    lit = scenes.reindeer(28, 18, nose="red", glow=True, flakes=False, poses=["up"])[0]
    assert _count(plain, "red") == 0 and _count(red, "red") == 4          # a 2x2 nose
    reddish = lambda f: int(((f[..., 0].astype(int) - f[..., 2]) > 40).sum())  # noqa: E731
    assert reddish(lit) > reddish(red) + 10


def test_reindeer_hangs_its_head():
    up, down = (scenes.reindeer_sprite(p, nose="red") for p in ("up", "down"))
    nose_row = lambda s: int(np.where((s[..., :3] == scenes.color("red")).all(axis=2))[0].min())  # noqa: E731
    assert nose_row(down) == nose_row(up) + scenes.HEAD_DROP["down"]
    with pytest.raises(ValueError, match="unknown pose"):
        scenes.reindeer_sprite("sideways")


def test_reindeer_face_blinks_on_the_last_frame():
    frames = scenes.reindeer_face(28, 18)
    white = [_count(f, "white") for f in frames]
    assert len(frames) == 4 and white[3] < white[0]


def test_reindeer_row_fits_the_grid_and_bans_on_the_second_frame():
    antler = scenes.REINDEER_COLORS["A"]
    per_head = sum(row.count("A") for row in scenes.HEAD_FRONT)
    for width, heads in ((27, 3), (28, 3), (40, 4)):
        first = scenes.reindeer_row(width, 18)[0]
        assert _count(first, antler) == heads * per_head       # every head whole on the grid
    banned = scenes.reindeer_row(28, 18, ban=True)
    assert _count(banned[1], "red") > _count(banned[0], "red") + 20


def test_glow_is_the_nose_colour_and_small_without_rays():
    big = scenes.glow(28, 18, nose="red")[0]
    small = scenes.glow(28, 18, nose="red", radius=1, rays=False)[0]
    assert big.any(axis=2).sum() > small.any(axis=2).sum()
    assert (big[..., 0] >= big[..., 2]).all()


def test_flight_crosses_once_and_loops_in_place():
    cross = scenes.flight(28, 18, lead="red", cross=True)
    sleigh_red = scenes.REINDEER_COLORS["R"]
    assert _count(cross[0], sleigh_red) == 0 and _count(cross[-1], sleigh_red) == 0
    assert _count(cross[len(cross) // 2], "red") > 0
    loop = scenes.flight(28, 18)
    assert len(loop) == 28


def test_fog_loops_without_a_jump():
    frames = scenes.fog(28, 18)
    again = scenes.fog(28, 18, n=28)
    assert len(frames) == 28 and np.array_equal(frames[0], again[0])
    diff = np.abs(frames[-1].astype(int) - frames[0].astype(int)).mean()
    assert diff < 12                     # the last frame leads smoothly back to the first


# ---------------------------------------------------------------------------
# Groove, toys, the list and the night
# ---------------------------------------------------------------------------

def test_disco_ball_loops_and_throws_coloured_spots():
    frames = scenes.disco_ball(28, 18)
    assert len(frames) == 8
    pink = scenes.color("pink")
    assert all(_count(f, pink) >= 4 for f in frames)           # a 2x2 spot at least
    again = scenes.disco_ball(28, 18, n=8)
    assert np.array_equal(frames[0], again[0])


def test_stage_lights_chase_across_the_mics():
    frames = scenes.stage(28, 18, mics=4)
    lit = [int((f[:-3].sum(axis=2) > 0).sum()) for f in frames]
    assert lit[0] > lit[1] and lit[0] > lit[2] and lit[3] == lit[0]


def test_smiley_moods_and_ban():
    with pytest.raises(ValueError, match="unknown mood"):
        scenes.smiley(28, 18, mood="grumpy")
    cry = scenes.smiley(28, 18, mood="cry")
    tears = [int(((f == (60, 140, 255)).all(axis=2)).sum()) for f in cry]
    assert all(t > 0 for t in tears)
    banned = scenes.smiley(28, 18, mood="pout", ban=True)
    assert _count(banned[1], "red") > _count(banned[0], "red") + 20


def test_flip_words_one_word_a_frame():
    frames = scenes.flip_words(28, 18, words=["ONE", "MORE", "TIME"], colors=["gold"])
    assert len(frames) == 3
    gold = [_count(f, "gold") for f in frames]
    assert len(set(gold)) == 3 and all(gold)


def test_checklist_ticks_then_checks_again():
    frames = scenes.checklist(28, 18, lines=4)
    green = [_count(f, "green") for f in frames]
    gold = [_count(f, "gold") for f in frames]
    assert green[0] < green[3] and gold[3] == 0
    assert gold[4] > 0 and gold[7] > gold[4] and green[7] == 0


def test_sleeping_moon_or_sun():
    night = scenes.sleeping(28, 18)[0]
    day = scenes.sleeping(28, 18, awake=True)[0]
    assert _count(night, "gold") > 10 and _count(night, "yellow") == 0
    assert _count(day, "yellow") > 50


def test_toys_draw_and_the_parade_crosses():
    assert _count(scenes.toy_horn(28, 18)[0], (255, 170, 0)) > 20
    drum = scenes.toy_drum(28, 18)
    assert not np.array_equal(drum[0], drum[1])                 # the sticks take turns
    parade = scenes.toy_parade(28, 18)
    blue = scenes.TOY_PALETTE["B"]
    assert _count(parade[0], blue) == 0 and _count(parade[-1], blue) == 0
    assert max(_count(f, blue) for f in parade) > 10


@pytest.mark.parametrize("size", [(27, 18), (28, 18), (40, 24)])
def test_flight_never_repeats_a_frame(size):
    # a GIF drops a frame that repeats the one before, which shortens the loop
    frames = scenes.flight(*size, lead="red")
    assert all(not np.array_equal(a, b) for a, b in zip(frames, frames[1:] + frames[:1]))


def test_text_scale_falls_back_when_too_wide():
    big = scenes.text(28, 18, text="OK", scale=2, pulse=1)[0]
    wide = scenes.text(28, 18, text="WHY", scale=2, pulse=1)[0]
    plain = scenes.text(28, 18, text="WHY", pulse=1)[0]
    assert big.any(axis=2).sum() > 2 * scenes.text(28, 18, text="OK", pulse=1)[0].any(axis=2).sum()
    assert np.array_equal(wide, plain)


def test_dancer_poses_slide_and_turn():
    with pytest.raises(ValueError, match="unknown pose"):
        scenes.dancer(28, 18, poses=["moonwalk"])
    sing, point, turn, kick = scenes.dancer(28, 18, poses=["sing", "point", "turn", "kick"])
    skin = scenes.PERFORMER_PALETTE["S"]

    def cols(f):                                   # the trousers' columns: where the singer stands
        return np.where((f == scenes.PERFORMER_PALETTE["L"]).all(axis=2).any(axis=0))[0]
    assert cols(point).min() < cols(sing).min() and cols(kick).max() > cols(sing).max()
    face = slice(2, 5)                             # the face turns away mid-spin
    assert _count(turn[face], skin) < _count(sing[face], skin)


def test_bassist_fingers_move_but_the_hands_stay_put():
    frames = scenes.bassist(28, 18)
    assert len(frames) == 4
    assert not np.array_equal(frames[0], frames[1])
    body, skin = (scenes.BASSIST_PALETTE[k] for k in "BS")
    assert all(_count(f, body) > 50 for f in frames)             # the bass is big
    palms = [(f[14, 16:20] == skin).all() for f in frames]       # no sliding along the neck
    assert all(palms)
    assert _count(frames[0][:, 20:], skin) == 0 and _count(frames[1][:, 20:], skin) == 0


def test_watching_eyes_look_around_and_blink():
    left, right, blink = scenes.watching_eyes(28, 18, looks=["left", "right", "blink"])
    blue = (60, 140, 255)

    def pupil_x(f):
        return np.argwhere((f == blue).all(axis=2))[:, 1].mean()
    assert pupil_x(left) < pupil_x(right)
    assert _count(blink, blue) == 0 and _count(blink, "white") < _count(left, "white") // 4


def _lit(f):
    return int(f.any(axis=2).sum())


def test_train_enters_charges_and_leaves_whole():
    swoosh, tail_lamp = scenes.TRAIN_PALETTE["S"], scenes.TRAIN_PALETTE["R"]
    frames = scenes.train(28, 18, n=40, enter=True, leave=True)
    assert len(frames) == 40
    assert _count(frames[0], swoosh) < 5 < 20 < _count(frames[10], swoosh)
    assert any(_count(f, tail_lamp) for f in frames[-8:])       # its tail goes past last
    assert _count(frames[-1], swoosh) == 0
    assert _count(scenes.train(28, 18, plow=True)[0], (170, 195, 235)) > 5      # the drift


def test_train_front_jumps_closer_and_cuts_to_black_in_rhythm():
    lamp = np.array([_lit(f) for f in scenes.train_front(28, 18, sizes=[2, 4, 7], hold=2)])
    assert len(lamp) == 6 and lamp[0] < lamp[2] < lamp[4]
    for fn in (scenes.train_front, scenes.train_windows, scenes.train_sparks):
        frames = fn(28, 18, n=8, rhythm="--xx")
        assert [bool(f.any()) for f in frames] == [False, False, True, True] * 2
    faded = scenes.train_front(28, 18, sizes=[5], hold=4, dim=0.8)
    assert faded[3].mean() < faded[0].mean() * 0.6


def test_train_holds_still_and_the_snow_keeps_clear_of_it():
    frames = scenes.train(28, 18, n=16, storm=1.6)
    swoosh = scenes.TRAIN_PALETTE["S"]
    marks = [(f == swoosh).all(axis=2) for f in frames]
    # only the glint passes over the swoosh; it never moves
    assert all((m & ~marks[-1]).sum() == 0 or (marks[-1] & ~m).sum() <= 4 for m in marks)
    edges = {int(np.where(m.any(axis=0))[0].max()) for m in marks}
    assert len(edges) == 1
    for snow in (scenes.SNOW_NEAR, scenes.SNOW_FAR):
        for f, m in zip(frames, marks):
            assert not ((f == snow).all(axis=2) & (m | np.roll(m, 1, 0) | np.roll(m, -1, 0))).any()
    windscreen = {((f == scenes.TRAIN_PALETTE["C"]).all(axis=2)).tobytes()
                  for f in scenes.train_front(28, 18, n=8)}
    assert len(windscreen) == 1                                 # head-on it's steady too


def test_train_sparks_shower_either_side_and_cool():
    frames = scenes.train_sparks(28, 18, n=8, rhythm="xxxxxx--")

    def warm(f, cols):                                          # sparks: much more red than blue
        part = f[:, cols].astype(int)
        return int(((part[..., 0] > 60) & (part[..., 0] > part[..., 2] * 2)).sum())
    for cols in (slice(0, 8), slice(20, 28)):
        assert warm(frames[1], cols) > 8
    assert not frames[6].any() and not frames[7].any()


def test_train_windows_wrap_and_check_their_riders():
    hat = scenes.train_windows(28, 18, riders=["wizard"])[0]
    assert (hat == (95, 20, 225)).all(axis=2).any()
    with pytest.raises(ValueError, match="unknown rider"):
        scenes.train_windows(28, 18, riders=["yeti"])


def test_viaduct_train_crosses_once():
    swoosh = scenes.TRAIN_PALETTE["S"]
    lit = [_count(f, swoosh) for f in scenes.viaduct(28, 18, cross=True)]
    assert lit[0] == lit[-1] == 0 and max(lit) > 15


def test_climb_lights_one_crystal_a_note_after_its_rest():
    frames = scenes.climb(28, 18, notes=5, rest=1, tail=2)
    assert len(frames) == 2 + 5 * 2 + 2
    assert not frames[0].any() and not frames[1].any() and not frames[-1].any()
    lit = [_lit(f) for f in frames[2:12:2]]
    assert lit == sorted(lit) and len(set(lit)) == 5
    right = scenes.climb(28, 18, notes=5, rest=0, mirror=True)[0]
    assert np.where(right.any(axis=(0, 2)))[0].min() > 14       # starts at the right-hand end
    both = scenes.climb(28, 18, notes=4, rest=0, both=True)[0]
    assert both[:, 0].any() and both[:, -1].any()
    with pytest.raises(ValueError, match="climb shape"):
        scenes.climb(28, 18, shape="sideways")


@pytest.mark.parametrize("kind", ["bolt", "flake", "ring"])
def test_strike_is_brightest_on_the_hit_then_black(kind):
    frames = scenes.strike(28, 18, kind=kind, n=6)
    levels = [f.mean() for f in frames]
    assert levels[0] == max(levels) and levels[4] == levels[5] == 0
    double = [f.mean() for f in scenes.strike(28, 18, kind=kind, n=8, double=True)]
    assert double[0] > double[2] > double[3] and double[-1] == 0      # then a lighter echo
    with pytest.raises(ValueError, match="strike kind"):
        scenes.strike(28, 18, kind="thud")


def test_avalanche_buries_the_grid():
    frames = scenes.avalanche(28, 18)
    snow = (200, 212, 238)
    assert _count(frames[0], snow) < _count(frames[5], snow) < _count(frames[-1], snow)
    assert _lit(frames[-1]) > 0.9 * 28 * 18


def test_charge_swells_until_it_fills_the_grid_then_goes_dark():
    frames = scenes.charge(28, 18, n=24, dark=2)
    bloom = scenes.big_flake(28, 18, n=24, grow=True)
    assert bloom[0].mean() > bloom[6].mean()                    # it lands with a flash
    assert frames[21].mean() > 3 * frames[0].mean()
    assert _lit(frames[21]) == 28 * 18
    assert not frames[22].any() and not frames[23].any()


def test_whirlwind_flashes_only_on_its_hits():
    sky = (45, 25, 130)
    frames = scenes.whirlwind(28, 18, n=8, hits=[3])
    assert [_count(f, sky) > 50 for f in frames] == [i == 3 for i in range(8)]


def test_wizard_and_globe_check_their_options():
    assert all(len(scenes.wizard(28, 18, spell=s)) == 32 for s in ("bolt", "snow", "aurora"))
    with pytest.raises(ValueError, match="spell"):
        scenes.wizard(28, 18, spell="tea")
    with pytest.raises(ValueError, match="unknown pose"):
        scenes.snowglobe(28, 18, poses=["flip"])
