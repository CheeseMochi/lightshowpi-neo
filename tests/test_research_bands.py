"""Tests for the composer's band layer (research/lspcompose/spectrum.py, bandshow.py):
the Pi's own FFT bands, the calm band look, hits on the Pi's bands, and zoom.

numpy only (no librosa), so these run in CI.
"""

import os
import sys
from types import SimpleNamespace

import numpy as np
import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "research"))

from lspcompose import bandshow, spectrum, strategies, timing  # noqa: E402
from lspcompose.strategies import Layout, OnsetOptions  # noqa: E402

pytestmark = pytest.mark.unit
SR = 44100
MAPPING = [1, 2, 2, 3, 4, 5, 4]          # production custom_channel_mapping


def tone(freq, seconds, amp=0.3):
    t = np.arange(int(SR * seconds)) / SR
    return amp * np.sin(2 * np.pi * freq * t)


def full_band(seconds, seed=0):
    """Noise plus a bass note: every band busy."""
    rng = np.random.default_rng(seed)
    return 0.1 * rng.standard_normal(int(SR * seconds)) + tone(60, seconds, 0.3)


def descending_scale(seconds, top_midi=88, bottom_midi=69, notes=16):
    """A descending run of sine notes (E6 down to A4: the Pi's bands 3 and 4 only)."""
    each = seconds / notes
    midis = np.linspace(top_midi, bottom_midi, notes).round()
    fade = np.hanning(2 * int(0.005 * SR))          # 5 ms in and out: no clicks between notes
    out = []
    for m in midis:
        note = tone(440 * 2 ** ((m - 69) / 12), each)
        note[:fade.size // 2] *= fade[:fade.size // 2]
        note[-(fade.size // 2):] *= fade[fade.size // 2:]
        out.append(note)
    return np.concatenate(out)


def song(middle):
    """Full band, ``middle``, full band; with a -60 dBFS noise floor like a real recording."""
    y = np.concatenate([full_band(4, 1), middle, full_band(4, 2)])
    return (y + 1e-3 * np.random.default_rng(9).standard_normal(y.size)).astype(np.float32)


BEATS = np.arange(0, 12, 0.5)            # 120 BPM


# ---------------------------------------------------------------------------
# The spectrum and the Pi's bands
# ---------------------------------------------------------------------------

def test_pi_bands_match_the_pis_fft():
    import fft                                         # py/fft.py (pytest pythonpath = py)
    calc = fft.FFT(2048, SR, 7, 20, 15000, MAPPING, 0, 2, False)
    bands, band_of = spectrum.pi_bands(7, MAPPING)
    assert len(bands) == 5
    ours = [bands[b] for b in band_of]
    assert np.allclose(np.array(ours), np.array(calc.frequency_limits), rtol=1e-6)


def test_pi_bands_without_a_mapping_is_one_band_per_channel():
    bands, band_of = spectrum.pi_bands(7, None)
    assert band_of == list(range(7)) and len(bands) == 7
    assert bands[0][0] == pytest.approx(20) and 14000 < bands[-1][1] <= 15000


def test_spectrum_puts_a_tone_in_its_semitone_and_keeps_its_power():
    spec = spectrum.compute(tone(1000, 2.0).astype(np.float32), SR)
    centres = np.sqrt(spec.edges[:-1] * spec.edges[1:])
    peak = centres[np.argmax(spec.db[:, spec.times.size // 2])]
    assert abs(12 * np.log2(peak / 1000)) <= 1.0
    # all power is in one 2-octave band around the tone
    inside = spec.bands_power([(500, 2000)])[0, 20:-20]
    total = spec.bands_power([(20, 15000)])[0, 20:-20]
    assert np.all(inside > 0.99 * total)


def test_spectrum_cache_round_trips(tmp_path):
    path = tmp_path / "song.raw"
    path.write_bytes(b"not really audio, only hashed")
    samples = tone(440, 1.0).astype(np.float32)
    a = spectrum.compute_cached(str(path), samples, SR, str(tmp_path / "cache"))
    b = spectrum.compute_cached(str(path), None, SR, str(tmp_path / "cache"))   # from the cache
    assert np.allclose(a.db, b.db, atol=0.05) and np.array_equal(a.times, b.times)


# ---------------------------------------------------------------------------
# Zoom detection
# ---------------------------------------------------------------------------

def test_zoom_finds_a_run_that_sits_in_two_bands():
    spec = spectrum.compute(song(descending_scale(4)), SR)
    bands, _ = spectrum.pi_bands(7, MAPPING)
    spans = spectrum.find_zoom_spans(spec, bands, BEATS)
    assert len(spans) == 1
    s = spans[0]
    assert 3.5 <= s.start <= 4.5 and 7.5 <= s.end <= 8.5
    # the zoomed range follows the notes (A4 440 Hz .. E6 1319 Hz), not the whole bands
    assert 380 <= s.lo_hz <= 470 and 1240 <= s.hi_hz <= 1450


def test_zoom_ignores_full_band_music():
    spec = spectrum.compute(np.concatenate([full_band(6, 1), full_band(6, 2)]).astype(np.float32), SR)
    bands, _ = spectrum.pi_bands(7, MAPPING)
    assert spectrum.find_zoom_spans(spec, bands, BEATS) == []


def test_zoom_skips_bass_only_stretches_unless_asked():
    bass = tone(50, 4, 0.3) + tone(110, 4, 0.2)
    spec = spectrum.compute(song(bass), SR)
    bands, _ = spectrum.pi_bands(7, MAPPING)
    assert spectrum.find_zoom_spans(spec, bands, BEATS) == []
    opts = spectrum.ZoomOptions(lowest_hz=0.0)
    assert len(spectrum.find_zoom_spans(spec, bands, BEATS, opts)) == 1


def test_zoom_needs_the_stretch_to_last():
    spec = spectrum.compute(song(descending_scale(1.0)), SR)      # 1 s run: too short
    bands, _ = spectrum.pi_bands(7, MAPPING)
    assert spectrum.find_zoom_spans(spec, bands, BEATS) == []


# ---------------------------------------------------------------------------
# The calm band look, with and without zoom
# ---------------------------------------------------------------------------

def _render(audio, zoom, **kw):
    spec = spectrum.compute(audio, SR)
    bands, band_of = spectrum.pi_bands(7, MAPPING)
    rows = timing.row_count(audio.size, SR)
    opts = bandshow.BandOptions(min_on=0.05, min_off=0.05, zoom=zoom, **kw)
    out, overlay = bandshow.band_levels(spec, bands, band_of, list(range(7)), BEATS, rows, SR, 7,
                                        opts=opts)
    return out, overlay.spans, timing.row_times(rows, SR)


def test_without_zoom_a_run_only_lights_its_own_bands():
    out, spans, times = _render(song(descending_scale(4)), zoom=False)
    run = (times > 4.5) & (times < 7.5)
    assert spans == []
    assert out[run][:, [0, 1, 2]].sum() == 0          # bands 1-2 (lights 1-3) stay dark
    assert out[run][:, [3, 4, 6]].sum() > 0           # the run is on lights 4, 5 and 7


def test_zoom_sweeps_a_descending_run_from_the_top_band_to_the_bottom():
    out, spans, times = _render(song(descending_scale(4)), zoom=True)
    assert len(spans) == 1
    run = (times >= spans[0].start) & (times < spans[0].end)
    _, band_of = spectrum.pi_bands(7, MAPPING)
    centre = []
    for b in range(5):
        col = band_of.index(b)
        lit = out[run, col] > 0.5
        assert lit.any(), f"band {b} never lit during the run"
        centre.append(times[run][lit].mean())
    # high bands light first, low bands last
    assert all(a > b for a, b in zip(centre, centre[1:])), centre


def test_lights_that_share_a_band_stay_together():
    out, _, _ = _render(song(descending_scale(4)), zoom=True)
    assert np.array_equal(out[:, 1], out[:, 2]) and np.array_equal(out[:, 4], out[:, 6])


def test_calm_minimums_are_in_beats():
    out, _, _ = _render(song(descending_scale(4)), zoom=True)
    min_on = timing.seconds_to_rows(0.5 * 0.5, SR)          # half a 0.5 s beat
    for c in range(7):
        for start, end in strategies.safety.runs(out[:, c] > 0.5):
            assert end - start >= min_on or end == out.shape[0]


def test_dark_frames_cut_outside_zoom_but_not_inside():
    audio = song(descending_scale(4))
    spec = spectrum.compute(audio, SR)
    bands, band_of = spectrum.pi_bands(7, MAPPING)
    rows = timing.row_count(audio.size, SR)
    dark = np.ones(spec.times.size, dtype=bool)               # everything a "drop"
    out, overlay = bandshow.band_levels(spec, bands, band_of, list(range(7)), BEATS, rows, SR, 7,
                                        opts=bandshow.BandOptions(zoom=True), dark_frames=dark)
    inside = overlay.window
    assert out[~inside].sum() == 0 and out[inside].sum() > 0


# ---------------------------------------------------------------------------
# Hits on the Pi's bands, bridging
# ---------------------------------------------------------------------------

def test_onset_bands_default_path_is_unchanged_by_explicit_mel_flux():
    rng = np.random.default_rng(3)
    frames = 1500
    mel_times = np.arange(frames) * 512 / SR
    mel_db = rng.normal(-40, 3, (64, frames))
    for t in range(40, frames, 43):
        mel_db[(t // 43) % 64, t] += 30                      # hits in different bands
    beats = np.arange(0, mel_times[-1], 0.5)
    energy_t, energy_db = mel_times, np.full(frames, -20.0)
    rows = timing.row_count(frames * 512, SR)
    layout = Layout(7, [2])
    opts = OnsetOptions(dynamic=True, drop_db=10.0)
    a = strategies.onset_bands(mel_times, mel_db, beats, energy_t, energy_db, rows, SR, layout,
                               25, opts)
    b = strategies.onset_bands(mel_times, mel_db, beats, energy_t, energy_db, rows, SR, layout,
                               25, opts, flux=strategies.band_flux(mel_db, 6),
                               flux_times=mel_times, band_cols=[[c] for c in layout.active])
    assert np.array_equal(a, b)


def test_bridge_fills_short_gaps_only():
    levels = np.zeros((40, 1))
    levels[0:5, 0] = 1
    levels[8:12, 0] = 1        # gap of 3 rows: bridged
    levels[20:25, 0] = 1       # gap of 8 rows: kept
    out = strategies.bridge_gaps(levels, 3)
    assert out[0:12, 0].all() and not out[12:20, 0].any() and out[20:25, 0].all()
    assert np.array_equal(strategies.bridge_gaps(levels, 0), levels)


# ---------------------------------------------------------------------------
# Patterns: the new bases and options through variants.py
# ---------------------------------------------------------------------------

def _ctx(audio, channels=7, dead=()):
    from lspcompose.variants import Context
    spec = spectrum.compute(audio, SR)
    bands, base_band = spectrum.pi_bands(channels, MAPPING)
    rows = timing.row_count(audio.size, SR)
    feats = SimpleNamespace(beat_times=BEATS, note_times=None, note_pitch=None)
    layout = Layout(channels, list(dead))
    band_of = [None if c in dead else base_band[c] for c in range(channels)]
    return Context(feats, rows, SR, layout, 25, 0.05, 0.05, np.zeros((rows, channels)),
                   spectrum=spec, pi_bands=bands, band_of=band_of)


def test_band_patterns_build_and_report_zoom():
    from lspcompose.variants import BY_NAME
    ctx = _ctx(song(descending_scale(4)), dead=[1])
    levels = BY_NAME["bands_zoom"].build(ctx)
    assert levels.shape == (ctx.rows, 7) and levels[:, 1].sum() == 0     # dead column dark
    assert ctx.extra["bands_zoom"]["zoom_spans"] == 1
    calm = BY_NAME["bands_calm"].build(ctx)
    assert ctx.extra["bands_calm"]["zoom_spans"] == 0
    assert not np.array_equal(levels, calm)


def test_band_patterns_need_the_spectrum():
    from lspcompose.variants import BY_NAME, PatternError
    ctx = _ctx(song(descending_scale(4)))
    ctx.spectrum = None
    with pytest.raises(PatternError, match="spectrum"):
        BY_NAME["bands_calm"].build(ctx)


@pytest.mark.parametrize("option", ["zoom", "sweep_runs"])
def test_zoom_and_sweeps_need_pi_bands_on_onset_patterns(option):
    from lspcompose.variants import PatternError, pattern_variant
    ctx = _ctx(song(descending_scale(4)))
    v = pattern_variant("x", {"base": "onset_bands", option: True})
    with pytest.raises(PatternError, match="bands"):
        v.build(ctx)


# ---------------------------------------------------------------------------
# Run sweeps: a detected scale run lights one band per note, end to end
# ---------------------------------------------------------------------------

RUN_TIMES = np.round(np.arange(5.0, 5.0 + 8 * 0.12, 0.12), 3)    # 8 fast notes from 5.0 s
RUN_UP = 60.0 + 2 * np.arange(8)                                # C4 up a whole-tone scale


def _overlay(note_times, note_pitch, sweep_runs=True, seconds=12.0):
    rows = timing.row_count(int(SR * seconds), SR)
    spec = spectrum.compute(full_band(seconds).astype(np.float32), SR)
    bands, band_of = spectrum.pi_bands(7, MAPPING)
    opts = bandshow.BandOptions(min_on=0.05, min_off=0.05, sweep_runs=sweep_runs)
    ov = bandshow.zoom_overlay(spec, bands, band_of, list(range(7)), BEATS, note_times,
                               note_pitch, rows, SR, 7, 25, opts)
    return ov, timing.row_times(rows, SR), band_of


def test_a_rising_run_sweeps_from_the_lowest_band_to_the_highest():
    ov, times, band_of = _overlay(RUN_TIMES, RUN_UP)
    assert len(ov.runs) == 1 and ov.window.any()
    first_lit = [times[ov.levels[:, band_of.index(b)] > 0.5].min() for b in range(5)]
    assert first_lit == sorted(first_lit) and first_lit[0] < first_lit[-1]
    assert ov.extra()["run_sweeps"] == 1


def test_a_falling_run_sweeps_the_other_way():
    ov, times, band_of = _overlay(RUN_TIMES, RUN_UP[::-1])
    first_lit = [times[ov.levels[:, band_of.index(b)] > 0.5].min() for b in range(5)]
    assert first_lit == sorted(first_lit, reverse=True)


def test_no_sweeps_unless_asked_or_without_notes():
    ov, _, _ = _overlay(RUN_TIMES, RUN_UP, sweep_runs=False)
    assert not ov.window.any() and ov.runs == []
    ov, _, _ = _overlay(None, None)
    assert not ov.window.any()


def test_overlay_replaces_the_base_only_inside_its_window():
    ov, _, _ = _overlay(RUN_TIMES, RUN_UP)
    base = np.ones_like(ov.levels)
    out = ov.apply(base, list(range(7)))
    assert np.array_equal(out[~ov.window], base[~ov.window])
    assert np.array_equal(out[ov.window], ov.levels[ov.window])


def test_sweeps_survive_the_drop_cut_in_hit_patterns():
    from lspcompose.variants import pattern_variant
    seconds = 12.0
    audio = song(descending_scale(4))
    ctx = _ctx(audio)
    frames = ctx.spectrum.times.size
    mel_times = ctx.spectrum.times
    mel_db = np.full((64, frames), -20.0)
    mel_db[:, mel_times >= 4.9] = -60.0                      # the music drops 40 dB at 4.9 s
    ctx.feats = SimpleNamespace(
        beat_times=BEATS, note_times=RUN_TIMES, note_pitch=RUN_UP, mel_times=mel_times,
        mel_db=mel_db, energy_times=mel_times, energy_db=np.full(frames, -20.0))
    v = pattern_variant("x", {"base": "onset_bands", "bands": "pi", "drop_db": 10.0,
                              "sweep_runs": True})
    levels = v.build(ctx)
    times = timing.row_times(ctx.rows, SR)
    in_run = (times >= RUN_TIMES[0]) & (times < RUN_TIMES[-1])
    assert levels[in_run].sum() > 0                          # the sweep shows in the drop
    assert levels[(times > 6.6) & (times < seconds)].sum() == 0   # the rest stays cut
    assert ctx.extra["x"]["run_sweeps"] == 1
    plain = pattern_variant("y", {"base": "onset_bands", "bands": "pi", "drop_db": 10.0})
    assert plain.build(ctx)[in_run].sum() == 0               # without the sweep: cut dark
