"""Predicting the next song for the LED grid's "up next" screen (py/up_next.py)."""
import shutil
import time
from types import SimpleNamespace

import numpy as np
import pytest

import configuration_manager
import matrix_idle
import up_next
from outputs.led import LedOutput
from outputs.threaded import ThreadedOutput
from prepostshow import PrePostShow
from tests.test_get_song_sequence import FIXTURE, env, sl  # noqa: F401  (fixtures)
from tests.test_led_wiring import make_led
from tests.test_prepostshow_leds import make_hc

pytestmark = pytest.mark.unit


def write_state(path, **values):
    path.write_text("[main]\n" + "".join("%s = %s\n" % kv for kv in values.items()))


@pytest.fixture
def files(tmp_path):
    playlist = tmp_path / ".playlist"
    playlist.write_text("One\t/m/1.mp3\nTwo\t/m/2.mp3\nThree\t/m/3.mp3\n")
    state = tmp_path / "state.cfg"
    write_state(state, song_to_play=1, current_song=0)
    cm = SimpleNamespace(state_file=str(state), state_section="main",
                         lightshow=SimpleNamespace(randomize_playlist=False,
                                                   playlist_path=str(playlist)))
    return SimpleNamespace(cm=cm, playlist=playlist, state=state)


def test_postshow_names_the_next_in_line(files):
    assert up_next.NextSong(files.cm, str(files.playlist))() == "Two"


def test_preshow_names_the_song_about_to_play(files):
    assert up_next.NextSong(files.cm, str(files.playlist), preshow=True)() == "One"


def test_random_playlist_is_unknown_but_its_preshow_is_not(files):
    files.cm.lightshow.randomize_playlist = True
    assert up_next.NextSong(files.cm, str(files.playlist))() is None
    assert up_next.NextSong(files.cm, str(files.playlist), preshow=True)() == "One"


def test_follows_changes_to_both_files(files):
    song = up_next.NextSong(files.cm, str(files.playlist))
    assert song() == "Two"
    write_state(files.state, song_to_play=2, current_song=10)
    assert song() == "Three"
    files.playlist.write_text("Only\t/m/1.mp3\n")
    assert song() == "Only"


def test_missing_files_never_raise(files):
    assert up_next.NextSong(files.cm, "")() is None                  # --file
    assert up_next.NextSong(files.cm, "/nowhere/.playlist")() is None
    song = up_next.NextSong(files.cm, str(files.playlist))
    assert song() == "Two"
    files.playlist.unlink()
    assert song() == "Two"                                          # keeps the last name


@pytest.mark.parametrize("position", ["0", "1", "2", "3", "9"])
@pytest.mark.parametrize("votes", [("", "", ""), ("\ta,b", "\tc", ""), ("\ta", "\tb", "")])
def test_agrees_with_get_song(env, sl, monkeypatch, position, votes):  # noqa: F811
    """The prediction is the song get_song then plays."""
    lines = []
    for n, vote in enumerate(votes):
        song = env.music / ("song%d.wav" % n)
        shutil.copy(FIXTURE, song)
        lines.append("Song %d\t%s%s\n" % (n, song, vote))
    playlist = env.music / ".playlist"
    playlist.write_text("".join(lines))
    env.cm.lightshow.randomize_playlist = False
    env.cm.get_playlist = configuration_manager.read_playlist
    env.cm.write_playlist = lambda songs, path: None
    env.cm.state["song_to_play"] = position
    monkeypatch.setattr(sl, "args", SimpleNamespace(file=None, playlist=str(playlist)))
    state = env.music / "state.cfg"
    write_state(state, song_to_play=position)
    cm = SimpleNamespace(state_file=str(state), state_section="main",
                         lightshow=env.cm.lightshow)

    predicted = up_next.NextSong(cm, str(playlist))()
    env.show.get_song()
    played = int(env.cm.state["current_song"])
    assert predicted == "Song %d" % played


def test_postshow_puts_the_name_on_the_grid(files, monkeypatch, tmp_path):
    """PrePostShow -> Hardware ticker -> ThreadedOutput -> the grid's pixels."""
    (tmp_path / "led").mkdir()
    led, sender = make_led(tmp_path / "led", idle_screens="next")
    output = ThreadedOutput(LedOutput(led, "MIRROR", 0, 3))
    hc = make_hc(monkeypatch, [output], lightshow={
        "postshow": {"transitions": [{"type": "on", "duration": 0.6}]},
        "playlist_path": str(files.playlist), "randomize_playlist": False})
    hc.cm.state_file, hc.cm.state_section = files.cm.state_file, "main"
    hc.cm.load_state = lambda: None
    hc.cm.get_state = lambda name, default="": default
    names = []
    real = led.write_idle
    led.write_idle = lambda now: (names.append(led.idle_show.screens[0].title), real(now))
    output.start()
    try:
        PrePostShow("postshow", hc).execute()
    finally:
        output.close()
    assert "TWO" in names
    assert any(np.any(f) for f in sender.frames) and not np.any(sender.frames[-1])


def test_renders(files):
    show = matrix_idle.IdleShow(27, 18, [matrix_idle.UpNextScreen()])
    show.set_next_song(up_next.NextSong(files.cm, str(files.playlist))())
    assert show.frame_at(time.time()).any()
