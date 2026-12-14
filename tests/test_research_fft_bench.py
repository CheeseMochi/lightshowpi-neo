"""The pattern lab's FFT must equal the show's: same cache (.sync), same brightness.

The reference is built with the engine's own pieces (synchronized_lights' decoder,
py/fft.py with the input channels setup_audio passes, Lightshow.save_cache and
Lightshow.update_lights), so a change on either side that splits them fails here.
"""

import importlib
import os
import shutil
import sys
import types
from types import SimpleNamespace

import numpy as np
import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "research"))

import fft  # noqa: E402  (py/fft.py, pytest pythonpath = py)
import fft_bench  # noqa: E402
from lspcompose import baseline  # noqa: E402
from lspcompose import layout as layout_mod  # noqa: E402

pytestmark = pytest.mark.unit
TONE = os.path.join(REPO, "tests", "fixtures", "test_tone.wav")
MAPPING = [1, 2, 2, 3, 4, 5, 4]          # production custom_channel_mapping


@pytest.fixture(scope="module")
def sl():
    """synchronized_lights, importable without ALSA (only setup_audio uses it)."""
    stubbed = "alsaaudio" not in sys.modules
    if stubbed:
        try:
            import alsaaudio  # noqa: F401
            stubbed = False
        except ImportError:
            sys.modules["alsaaudio"] = types.ModuleType("alsaaudio")
    try:
        yield importlib.import_module("synchronized_lights")
    except Exception as error:  # pragma: no cover - depends on the platform
        pytest.skip(f"synchronized_lights not importable: {error}")
    finally:
        if stubbed:
            sys.modules.pop("alsaaudio", None)


def show_cache(sl, song, channels, chunk_size, mapping):
    """The .sync the show writes for ``song`` (the --createcache loop, engine pieces)."""
    show = sl.Lightshow.__new__(sl.Lightshow)
    show.fft_channel_count = channels
    show.cache_filename = os.path.join(os.path.dirname(song), "." + os.path.basename(song) + ".sync")
    music = sl.decoder.open(song)
    show.fft_calc = fft.FFT(chunk_size, music.getframerate(), channels, 20, 15000,
                            list(mapping), 0, 2, False)          # setup_audio's arguments
    show.fft_calc.config_filename = show.cache_filename.replace(".sync", ".cfg")
    show.cache_matrix = np.empty(shape=[0, channels])
    data = music.readframes(chunk_size)
    while data != b"":
        show.cache_matrix = np.vstack([show.cache_matrix, show.fft_calc.calculate_levels(data)])
        data = music.readframes(chunk_size)
    assert show.save_cache()
    return show.cache_filename


def show_brightness(sl, matrix, mean, std, sd_low, sd_high, attenuate_pct, decay_factor):
    """Brightness per chunk from Lightshow.update_lights (caught at the terminal hook)."""
    show = sl.Lightshow.__new__(sl.Lightshow)
    show.sequence_type = "auto"
    show.mean, show.std = mean, std
    show.sd_low, show.sd_high = sd_low, sd_high
    show.attenuate_pct, show.decay_factor = attenuate_pct, decay_factor
    show.decay = np.zeros(matrix.shape[1], dtype="float32")
    out = []
    show.terminal = SimpleNamespace(curses_render=lambda b: out.append(np.array(b, dtype=float)))
    for row in matrix:
        show.update_lights(row)
    return np.array(out)


@pytest.fixture
def song(tmp_path):
    path = str(tmp_path / "test_tone.wav")
    shutil.copy(TONE, path)
    return path


def test_lab_cache_equals_the_shows(sl, song):
    sync = show_cache(sl, song, 7, 2048, MAPPING)
    r = fft_bench.compare(song, sync, layout_mod.FftSettings(chunk_size=2048, mapping=MAPPING), 7)
    assert r["match"], r
    assert r["chunks_lab"] == r["chunks_pi"] > 10 and r["channels_lab"] == 7
    assert r["max_level_diff"] == 0.0 and r["relay_agreement"] == 1.0


def test_bench_reads_the_settings_the_show_saved(sl, song):
    sync = show_cache(sl, song, 7, 2048, MAPPING)
    saved = fft_bench.sync_settings(sync)
    assert (saved["chunk_size"], saved["num_bins"], saved["mapping"]) == (2048, 7, MAPPING)
    assert fft_bench.main([song, "--sync", sync]) == 0


@pytest.mark.parametrize("attenuate_pct,decay_factor", [(0.0, 0.0), (20.0, 0.0), (0.0, 0.1)])
def test_lab_brightness_equals_update_lights(sl, song, attenuate_pct, decay_factor):
    matrix, mean, std = baseline.read_sync(show_cache(sl, song, 7, 2048, MAPPING))
    ours = baseline.pi_brightness(matrix, mean, std, 0.5, 0.75, attenuate_pct, decay_factor)
    theirs = show_brightness(sl, matrix, mean, std, 0.5, 0.75, attenuate_pct, decay_factor)
    assert np.allclose(ours, theirs, atol=1e-6)


def test_every_channel_has_data_whatever_the_relay_overrides(sl, song):
    """always_off is a relay override at show time: the cache has data for that channel."""
    matrix, _, _ = baseline.read_sync(show_cache(sl, song, 7, 2048, MAPPING))
    levels, _ = baseline.fft_levels(song, 7, 2048, MAPPING)
    assert levels.shape[1] == 7
    # lights 2 and 3 share band 2: identical, whichever of them the Pi keeps dark
    assert np.array_equal(matrix[:, 1], matrix[:, 2]) and np.array_equal(levels[:, 1], levels[:, 2])
