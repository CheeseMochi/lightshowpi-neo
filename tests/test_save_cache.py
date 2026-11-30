"""Lightshow.save_cache when the .sync cache can't be written.

Regression: a root run (cron or the bin scripts) left root-owned
music/.<song>.sync files; the API runs the show as its own user, so
np.savetxt raised PermissionError at the end of every song, the process died
and the postshow never ran.
"""

import importlib
import sys
import types
from types import SimpleNamespace

import numpy as np
import pytest

pytestmark = pytest.mark.unit


@pytest.fixture(scope="module")
def sl():
    """synchronized_lights, importable without ALSA (only setup_audio uses it)."""
    stubbed = False
    try:
        import alsaaudio  # noqa: F401
    except ImportError:
        sys.modules["alsaaudio"] = types.ModuleType("alsaaudio")
        stubbed = True
    had_module = "synchronized_lights" in sys.modules
    try:
        module = importlib.import_module("synchronized_lights")
    except Exception as error:  # pragma: no cover - depends on the platform
        module = None
        reason = str(error)
    try:
        if module is None:
            pytest.skip(f"synchronized_lights not importable: {reason}")
        yield module
    finally:
        if stubbed:
            sys.modules.pop("alsaaudio", None)
            if not had_module:
                sys.modules.pop("synchronized_lights", None)


def _show(sl, cache_filename, saved):
    show = sl.Lightshow.__new__(sl.Lightshow)
    show.fft_channel_count = 2
    show.cache_matrix = np.array([[0.5, 1.0], [0.25, 0.75]], dtype="float32")
    show.cache_filename = str(cache_filename)
    show.fft_calc = SimpleNamespace(save_config=lambda: saved.append(True),
                                    config_filename=str(cache_filename) + ".cfg")
    return show


def test_unwritable_cache_is_logged_not_raised(sl, tmp_path, monkeypatch, caplog):
    def denied(*args, **kwargs):
        raise PermissionError(13, "Permission denied", args[0])

    monkeypatch.setattr(sl.np, "savetxt", denied)
    saved = []
    show = _show(sl, tmp_path / ".song.m4a.sync", saved)

    with caplog.at_level("WARNING"):
        assert show.save_cache() is False
    assert "Could not write cached sync data" in caplog.text
    assert saved == []  # the fft config isn't written without its cache


def test_writable_cache_is_saved(sl, tmp_path):
    saved = []
    cache = tmp_path / ".song.m4a.sync"
    show = _show(sl, cache, saved)

    assert show.save_cache() is True
    rows = np.loadtxt(cache)
    assert rows.shape == (4, 2)  # std and mean rows on top of the 2 data rows
    assert saved == [True]
