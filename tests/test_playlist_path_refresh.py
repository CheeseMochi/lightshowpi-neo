"""A new [lightshow] playlist_path applies without an API restart.

The API loads the config once at startup. Before this, the Songs page, the
public page and show starts kept using the playlist from startup, and
restart() reused the running playlist even after overrides.cfg changed.
"""
import time
from types import SimpleNamespace

import pytest

from api.core.config import refresh_playlist_path
from api.routers import public, songs
from api.services.lightshow_manager import LightshowManager
from configuration_manager import Configuration

pytestmark = pytest.mark.unit


def write_overrides(path, playlist):
    path.write_text("[lightshow]\nplaylist_path = %s\n" % playlist)


@pytest.fixture
def overrides(tmp_path):
    path = tmp_path / "overrides.cfg"
    write_overrides(path, tmp_path / "old.playlist")
    return path


@pytest.fixture
def cm(overrides):
    return Configuration(param_config=str(overrides))


# --- Configuration.refresh_playlist_path -------------------------------------

def test_refresh_picks_up_a_new_playlist(cm, overrides, tmp_path):
    assert cm.lightshow.playlist_path == str(tmp_path / "old.playlist")
    write_overrides(overrides, tmp_path / "new.playlist")

    assert cm.refresh_playlist_path() == str(tmp_path / "new.playlist")
    assert cm.lightshow.playlist_path == str(tmp_path / "new.playlist")
    assert cm.lightshow.config["playlist_path"] == str(tmp_path / "new.playlist")


def test_refresh_expands_home(cm, overrides, monkeypatch):
    write_overrides(overrides, "$SYNCHRONIZED_LIGHTS_HOME/music/new.playlist")
    assert cm.refresh_playlist_path() == cm.home_dir + "/music/new.playlist"


def test_refresh_keeps_old_value_when_overrides_do_not_parse(cm, overrides, tmp_path):
    overrides.write_text("[lightshow\nplaylist_path = half-written\n")
    assert cm.refresh_playlist_path() == str(tmp_path / "old.playlist")
    assert cm.lightshow.playlist_path == str(tmp_path / "old.playlist")


def test_refresh_leaves_other_settings_alone(cm, overrides, tmp_path):
    mode = cm.lightshow.mode
    overrides.write_text("[lightshow]\nplaylist_path = %s\nmode = audio-in\n"
                         % (tmp_path / "new.playlist"))
    cm.refresh_playlist_path()
    assert cm.lightshow.mode == mode


# --- api.core.config.refresh_playlist_path -----------------------------------

def test_api_helper_rereads_a_real_configuration(cm, overrides, tmp_path):
    api_config = SimpleNamespace(cm=cm, lightshow=cm.lightshow)
    write_overrides(overrides, tmp_path / "new.playlist")
    assert refresh_playlist_path(api_config) == str(tmp_path / "new.playlist")
    # APIConfig.lightshow is the same Section, so it sees the new value too
    assert api_config.lightshow.playlist_path == str(tmp_path / "new.playlist")


def test_api_helper_with_a_stand_in_config():
    stand_in = SimpleNamespace(lightshow=SimpleNamespace(playlist_path="/x.playlist"))
    assert refresh_playlist_path(stand_in) == "/x.playlist"
    assert refresh_playlist_path(SimpleNamespace()) == ""


# --- Songs page and public page ----------------------------------------------

def test_songs_library_follows_the_new_playlist(cm, overrides, tmp_path, monkeypatch):
    monkeypatch.setattr(songs, "_config", SimpleNamespace(cm=cm, lightshow=cm.lightshow))
    assert songs.get_library({}).playlist_path == str(tmp_path / "old.playlist")
    write_overrides(overrides, tmp_path / "new.playlist")
    assert songs.get_library({}).playlist_path == str(tmp_path / "new.playlist")


def test_public_playlist_follows_the_new_playlist(cm, overrides, tmp_path):
    (tmp_path / "old.playlist").write_text("Old Song\t/x/old.mp3\n")
    (tmp_path / "new.playlist").write_text("New Song\t/x/new.mp3\n")
    api_config = SimpleNamespace(cm=cm, lightshow=cm.lightshow)
    assert public.read_playlist_entries(api_config)[0][0] == "Old Song"
    write_overrides(overrides, tmp_path / "new.playlist")
    assert public.read_playlist_entries(api_config)[0][0] == "New Song"


# --- LightshowManager start and restart --------------------------------------

SONG = """import sys, time, os
with open(os.environ["RUNS_LOG"], "a") as f:
    f.write(" ".join(sys.argv[1:]) + "\\n")
time.sleep(0.3)
"""


class FakeConfig:
    """Stand-in config whose playlist_path a test can change, as an overrides edit would."""

    def __init__(self, playlist):
        self.lightshow = SimpleNamespace(playlist_path=str(playlist))

    def reload_state(self):
        pass

    def get_state(self, key, default=""):
        return default


@pytest.fixture
def show(tmp_path, monkeypatch):
    script = tmp_path / "fake_show.py"
    script.write_text(SONG)
    for name in ("old", "new", "chosen"):
        (tmp_path / ("%s.playlist" % name)).write_text("Song\t/x.m4a\n")
    runs_log = tmp_path / "runs.txt"
    monkeypatch.setenv("SYNCHRONIZED_LIGHTS_HOME", str(tmp_path))
    monkeypatch.setenv("RUNS_LOG", str(runs_log))
    m = LightshowManager(FakeConfig(tmp_path / "old.playlist"))
    m.synchronized_lights_script = str(script)
    m.startup_check_seconds = 0.05
    m.min_run_seconds = 0.2
    m.fast_failure_pause = 0.05
    m.runs = lambda: runs_log.read_text().splitlines() if runs_log.exists() else []
    yield m
    m.stop()


def wait_for(cond, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


def test_restart_uses_the_newly_configured_playlist(show, tmp_path):
    assert show.start() is True
    assert show.current_playlist == str(tmp_path / "old.playlist")

    show.config.lightshow.playlist_path = str(tmp_path / "new.playlist")
    assert show.restart() is True
    assert show.current_playlist == str(tmp_path / "new.playlist")
    assert wait_for(lambda: any("new.playlist" in run for run in show.runs()))


def test_restart_keeps_an_explicitly_chosen_playlist(show, tmp_path):
    chosen = str(tmp_path / "chosen.playlist")
    assert show.start(playlist=chosen) is True

    show.config.lightshow.playlist_path = str(tmp_path / "new.playlist")
    assert show.restart() is True
    assert show.current_playlist == chosen
