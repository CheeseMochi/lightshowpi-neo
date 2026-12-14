"""Tests for the composer's band layer (research/lspcompose/spectrum.py, bandshow.py):
the Pi's own FFT bands, the calm band look, hits on the Pi's bands, and zoom.

numpy only (no librosa), so these run in CI.
"""

import dataclasses
import os
import sys
from types import SimpleNamespace

import numpy as np
import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "research"))

from lspcompose import bandshow, repeats, spectrum, strategies, timing  # noqa: E402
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


def test_pi_bands_follow_the_pis_frequency_range_and_custom_frequencies():
    import fft
    calc = fft.FFT(2048, SR, 7, 40, 10000, MAPPING, 0, 2, False)
    bands, band_of = spectrum.pi_bands(7, MAPPING, 40, 10000)
    assert np.allclose([bands[b] for b in band_of], calc.frequency_limits, rtol=1e-6)
    edges = [0, 150, 400, 1000, 3000, 9000]
    calc = fft.FFT(2048, SR, 7, 20, 15000, MAPPING, edges, 2, False)
    bands, band_of = spectrum.pi_bands(7, MAPPING, frequencies=edges)
    assert len(bands) == 5
    assert np.allclose([bands[b] for b in band_of], calc.frequency_limits)
    # too few edges for the bands: the Pi ignores them, and so do we
    assert spectrum.pi_bands(7, MAPPING, frequencies=[0, 100, 200])[0] == spectrum.pi_bands(7, MAPPING)[0]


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


def test_zoom_sweeps_a_descending_run_from_the_last_light_to_the_first():
    out, spans, times = _render(song(descending_scale(4)), zoom=True)
    assert len(spans) == 1
    run = (times >= spans[0].start) & (times < spans[0].end)
    centre = []
    for col in range(7):
        lit = out[run, col] > 0.5
        assert lit.any(), f"light {col + 1} never lit during the run"
        centre.append(times[run][lit].mean())
    # every light is its own step, even lights the FFT gives one band:
    # the high end lights first, the low end last
    assert all(a > b for a, b in zip(centre, centre[1:])), centre


def test_zoom_skips_always_off_lights_and_follows_the_given_order():
    audio = song(descending_scale(4))
    spec = spectrum.compute(audio, SR)
    bands, band_of = spectrum.pi_bands(7, MAPPING)
    rows = timing.row_count(audio.size, SR)
    active = [0, 2, 3, 4, 5, 6]                               # light 2 always off
    steps = [[c] for c in reversed(active)]                   # sweep order flipped
    out, overlay = bandshow.band_levels(spec, bands, band_of, active, BEATS, rows, SR, 7,
                                        opts=bandshow.BandOptions(min_on=0.05, min_off=0.05,
                                                                  zoom=True), steps=steps)
    times = timing.row_times(rows, SR)
    assert out[:, 1].sum() == 0
    run = (times >= overlay.spans[0].start) & (times < overlay.spans[0].end)
    centre = [times[run][out[run, c] > 0.5].mean() for c in active]
    assert all(a < b for a, b in zip(centre, centre[1:])), centre   # now light 1 is the top


def test_virtual_columns_in_a_step_light_with_their_light():
    ov, _, _ = _overlay(RUN_TIMES, RUN_UP, channels=9, steps=[[0, 7], [1], [2], [3, 8], [4]])
    assert ov.window.any()
    assert np.array_equal(ov.levels[:, 0], ov.levels[:, 7])
    assert np.array_equal(ov.levels[:, 3], ov.levels[:, 8])
    assert ov.levels[:, [5, 6]].sum() == 0                   # in no step: never lit


def test_calm_minimums_are_in_beats():
    out, _, _ = _render(song(descending_scale(4)), zoom=True)
    min_on = timing.seconds_to_rows(0.5 * 0.5, SR)          # half a 0.5 s beat
    for c in range(7):
        for start, end in strategies.safety.runs(out[:, c] > 0.5):
            assert end - start >= min_on or end == out.shape[0]


def test_a_zoom_starting_in_a_drop_waits_half_a_beat():
    audio = song(descending_scale(4))
    spec = spectrum.compute(audio, SR)
    bands, band_of = spectrum.pi_bands(7, MAPPING)
    rows = timing.row_count(audio.size, SR)
    dark = np.ones(spec.times.size, dtype=bool)
    opts = bandshow.BandOptions(min_on=0.05, min_off=0.05, zoom=True)
    lit, ov_lit = bandshow.band_levels(spec, bands, band_of, list(range(7)), BEATS, rows, SR, 7,
                                       opts=opts)
    out, ov = bandshow.band_levels(spec, bands, band_of, list(range(7)), BEATS, rows, SR, 7,
                                   opts=opts, dark_frames=dark)
    times = timing.row_times(rows, SR)
    start = ov_lit.spans[0].start
    first = (times >= start) & (times < start + 0.25)          # half a 0.5 s beat
    assert lit[first].sum() > 0 and out[first].sum() == 0
    assert out[(times >= start + 0.25) & (times < ov_lit.spans[0].end)].sum() > 0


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


def test_mel_centres_match_librosa():
    librosa = pytest.importorskip("librosa")
    for sr in (44100, 22050):
        fmax = min(15000, sr / 2)
        ours = spectrum.mel_centres(64, sr)
        theirs = librosa.mel_frequencies(n_mels=66, fmin=0.0, fmax=fmax)[1:-1]
        assert np.allclose(ours, theirs, rtol=1e-6)


def test_mel_groups_split_at_the_pis_band_edges():
    bands, _ = spectrum.pi_bands(7, MAPPING)
    groups = spectrum.mel_groups(64, SR, bands)
    centres = spectrum.mel_centres(64, SR)
    assert len(groups) == 5 and all(groups)
    for (lo, hi), g in zip(bands[1:], groups[1:]):
        assert all(lo <= centres[i] < hi for i in g)
    # bins in order, low band first, none in two bands (bar a borrowed nearest bin)
    flat = [i for g in groups[1:] for i in g]
    assert flat == sorted(flat) and len(set(flat)) == len(flat)
    # a band narrower than the mel spacing still gets its nearest bin
    assert spectrum.mel_groups(64, SR, [(100.0, 101.0)]) != [[]]


def test_group_flux_puts_narrow_and_wide_bands_on_one_scale():
    rng = np.random.default_rng(1)
    mel_db = rng.normal(-40, 3, (64, 4000))                  # noise: no band should dominate
    flux = strategies.group_flux(mel_db, [[0], list(range(1, 5)), list(range(5, 28))])
    p99 = np.percentile(flux, 99, axis=1)
    assert p99.max() / p99.min() < 2.0
    raw = strategies.band_flux(mel_db, 1)                     # the plain sum, for contrast
    assert raw.shape == (1, 4000)


def _mel_ctx(channels=7, dead=(), mapping=MAPPING):
    """A Context with synthetic mel features: hits in every mel bin in turn."""
    from lspcompose.variants import Context
    rng = np.random.default_rng(5)
    frames = 2600
    mel_times = np.arange(frames) * 512 / SR
    mel_db = rng.normal(-40, 2, (64, frames))
    for t in range(30, frames, 20):
        mel_db[(t // 20 * 7) % 64, t:t + 3] += 35
    beats = np.arange(0, mel_times[-1], 0.5)
    rows = timing.row_count(frames * 512, SR)
    feats = SimpleNamespace(beat_times=beats, mel_times=mel_times, mel_db=mel_db,
                            energy_times=mel_times, energy_db=np.full(frames, -20.0),
                            onset_times=None, note_times=None, note_pitch=None)
    bands, base_band = spectrum.pi_bands(channels, mapping)
    band_of = [None if c in dead else base_band[c] for c in range(channels)]
    return Context(feats, rows, SR, Layout(channels, list(dead)), 25, 0.05, 0.05,
                   np.zeros((rows, channels)), pi_bands=bands, band_of=band_of)


def test_mel_onset_patterns_light_through_the_channel_mapping():
    from lspcompose.variants import BY_NAME, pattern_variant
    ctx = _mel_ctx()
    levels = BY_NAME["onset_bands"].build(ctx)
    # MAPPING 1,2,2,3,4,5,4: lights 2+3 share band 2 and 5+7 share band 4
    assert np.array_equal(levels[:, 1], levels[:, 2]) and levels[:, 1].any()
    assert np.array_equal(levels[:, 4], levels[:, 6]) and levels[:, 4].any()
    # the old even split gives every light its own slice
    even = pattern_variant("even", {"base": "onset_bands", "bands": "mel_even"}).build(_mel_ctx())
    assert not np.array_equal(even[:, 1], even[:, 2])


def test_mel_onset_patterns_skip_dead_lights():
    from lspcompose.variants import BY_NAME
    ctx = _mel_ctx(dead=[1])                    # --dead: no light, no band
    levels = BY_NAME["onset_dynamic"].build(ctx)
    assert levels[:, 1].sum() == 0 and levels[:, 2].any()


@pytest.mark.parametrize("pattern", ["onset_bands", "onset_dynamic", "onset_pi", "bands_calm"])
def test_always_off_relays_keep_their_bands_data(pattern):
    """The Pi's always_off acts on the relay after the pattern, at show time; the CSV (and
    the LEDs on that channel) carry its band, so it matches the light sharing the band."""
    from lspcompose.variants import BY_NAME
    ctx = _mel_ctx()                            # overrides never reach the pattern's layout
    if pattern in ("onset_pi", "bands_calm"):
        ctx.spectrum = spectrum.compute(song(descending_scale(4)), SR)
        ctx.rows = timing.row_count(int(ctx.spectrum.times[-1] * SR), SR)
        ctx.fft_levels = np.zeros((ctx.rows, 7))
    levels = BY_NAME[pattern].build(ctx)
    assert np.array_equal(levels[:, 1], levels[:, 2]) and levels[:, 2].any()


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


def _overlay(note_times, note_pitch, sweep_runs=True, seconds=12.0, channels=7, steps=None,
             style="step"):
    rows = timing.row_count(int(SR * seconds), SR)
    spec = spectrum.compute(full_band(seconds).astype(np.float32), SR)
    bands, _ = spectrum.pi_bands(7, MAPPING)
    opts = bandshow.BandOptions(min_on=0.05, min_off=0.05, sweep_runs=sweep_runs,
                                sweep_style=style)
    steps = steps or [[c] for c in range(channels)]
    ov = bandshow.zoom_overlay(spec, bands, steps, BEATS, note_times, note_pitch, rows, SR,
                               channels, 25, opts)
    return ov, timing.row_times(rows, SR), steps


def test_a_rising_run_sweeps_from_the_first_light_to_the_last():
    ov, times, _ = _overlay(RUN_TIMES, RUN_UP)
    assert len(ov.runs) == 1 and ov.window.any()
    first_lit = [times[ov.levels[:, c] > 0.5].min() for c in range(7)]
    assert first_lit == sorted(first_lit) and first_lit[0] < first_lit[-1]
    assert ov.extra()["run_sweeps"] == 1


def test_a_falling_run_sweeps_the_other_way():
    ov, times, _ = _overlay(RUN_TIMES, RUN_UP[::-1])
    first_lit = [times[ov.levels[:, c] > 0.5].min() for c in range(7)]
    assert first_lit == sorted(first_lit, reverse=True)


def test_a_fill_sweep_keeps_each_light_on_until_the_run_ends():
    ov, times, _ = _overlay(RUN_TIMES, RUN_UP, style="fill")
    step, _, _ = _overlay(RUN_TIMES, RUN_UP)
    first_lit = [times[ov.levels[:, c] > 0.5].min() for c in range(7)]
    assert first_lit == sorted(first_lit) and first_lit[0] < first_lit[-1]
    for c in range(7):                                       # one switch on per light
        assert len(strategies.safety.runs(ov.levels[:, c] > 0.5)) == 1
    last = (times >= RUN_TIMES[-1]) & (times < RUN_TIMES[-1] + 0.05)
    assert ov.levels[last].min() == 1.0                      # the display is full at the end
    assert step.levels[last].sum() < ov.levels[last].sum()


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
                              "sweep_runs": True, "sweep_dark_beats": 0.5})
    levels = v.build(ctx)
    times = timing.row_times(ctx.rows, SR)
    in_run = (times >= RUN_TIMES[0]) & (times < RUN_TIMES[-1])
    assert levels[in_run].sum() > 0                          # the sweep shows in the drop
    first = (times >= RUN_TIMES[0]) & (times < RUN_TIMES[0] + 0.25)
    assert levels[first].sum() == 0                          # ...after half a beat of dark
    default = pattern_variant("d", {"base": "onset_bands", "bands": "pi", "drop_db": 10.0,
                                    "sweep_runs": True}).build(ctx)
    assert default[(times >= RUN_TIMES[0]) & (times < RUN_TIMES[0] + 0.05)].sum() > 0  # first note
    assert levels[(times > 6.6) & (times < seconds)].sum() == 0   # the rest stays cut
    assert ctx.extra["x"]["run_sweeps"] == 1
    plain = pattern_variant("y", {"base": "onset_bands", "bands": "pi", "drop_db": 10.0})
    assert plain.build(ctx)[in_run].sum() == 0               # without the sweep: cut dark


def _drop_ctx(back_at=None):
    """The descending-scale song's ctx with mel loud until 4.9 s, then a 40 dB drop
    (back at ``back_at`` with a hit there, if given)."""
    ctx = _ctx(song(descending_scale(4)))
    mel_times = ctx.spectrum.times
    mel_db = np.full((64, mel_times.size), -20.0)
    quiet = mel_times >= 4.9
    if back_at is not None:
        quiet &= mel_times < back_at
    mel_db[:, quiet] = -60.0
    onsets = np.array([back_at + 0.02]) if back_at is not None else np.array([])
    ctx.feats = SimpleNamespace(
        beat_times=BEATS, note_times=RUN_TIMES, note_pitch=RUN_UP, mel_times=mel_times,
        mel_db=mel_db, energy_times=mel_times, energy_db=np.full(mel_times.size, -20.0),
        onset_times=onsets)
    return ctx


def test_onset_runs_pattern_fills_on_the_fft_bands_and_shows_in_a_drop():
    from lspcompose.variants import BY_NAME
    ctx = _drop_ctx()
    levels = BY_NAME["onset_runs"].build(ctx)
    times = timing.row_times(ctx.rows, SR)
    # A run is the music coming back: it lights from its first note, even in a drop,
    # and its 8 notes are paced over the display so the last one fills it
    first = (times >= RUN_TIMES[0]) & (times < RUN_TIMES[0] + 0.05)
    assert levels[first].sum() > 0
    late = (times >= RUN_TIMES[-1]) & (times < RUN_TIMES[-1] + 0.05)
    assert levels[late].min() == 1.0
    walked = times >= RUN_TIMES[0]
    first_lit = [times[walked & (levels[:, c] > 0.5)].min() for c in range(levels.shape[1])]
    assert first_lit == sorted(first_lit)                    # lights fill one way
    assert ctx.extra["onset_runs"]["run_sweeps"] == 1


def test_flash_starts_lights_everything_on_the_first_hit_back():
    from lspcompose.variants import pattern_variant
    ctx = _drop_ctx(back_at=9.0)
    ctx.feats.note_times = ctx.feats.note_pitch = None
    opts = {"base": "onset_bands", "bands": "pi", "drop_db": 10.0, "dynamic": True}
    plain = pattern_variant("a", opts).build(ctx)
    flash = pattern_variant("b", {**opts, "flash_starts": True}).build(ctx)
    times = timing.row_times(ctx.rows, SR)
    hit = (times >= 9.03) & (times < 9.2)
    assert flash[hit].min() == 1.0                           # every light on the hit back
    assert plain[hit].min() < 1.0
    assert np.array_equal(flash[times < 8.5], plain[times < 8.5])


def test_legacy_onset_runs_base_keeps_its_sweeps_through_the_drop():
    from lspcompose.variants import pattern_variant
    ctx = _drop_ctx()
    ctx.feats.onset_times = np.array([])
    levels = pattern_variant("old", {"base": "onset_runs", "drop_db": 10.0}).build(ctx)
    times = timing.row_times(ctx.rows, SR)
    in_run = (times >= RUN_TIMES[0] + 0.25) & (times < RUN_TIMES[-1])
    assert levels[in_run].sum() > 0
    assert levels[(times >= RUN_TIMES[0]) & (times < RUN_TIMES[0] + 0.25)].sum() == 0


def test_sweep_style_is_checked():
    from lspcompose.variants import PatternError, pattern_variant
    ctx = _ctx(song(descending_scale(4)))
    with pytest.raises(PatternError, match="sweep_style"):
        pattern_variant("x", {"base": "onset_bands", "bands": "pi",
                              "sweep_style": "zigzag"}).build(ctx)


@pytest.mark.parametrize("name, kind", [
    ("fft", "FFT"),
    ("onset_dynamic", "hits · mel bands · dynamic"),
    ("onset_pi", "hits · FFT bands · dynamic · song hits · quiet limit · chase repeats"),
    ("onset_runs", "hits · FFT bands · dynamic · song hits · quiet limit · fill sweeps · "
                   "start flash · chase repeats"),
    ("bands_zoom", "FFT bands, calm · quiet limit · zoom · sweeps · chase repeats"),
    ("bands_voices", "FFT bands, calm · quiet limit · song bands · zoom · voices · sweeps · "
                     "chase repeats"),
    ("vu_meter", "VU meter"),
    ("test_alternate", "test"),
])
def test_pattern_chips_say_what_each_pattern_does(name, kind):
    from lspcompose.variants import kind_label, load_library
    assert kind_label(load_library(local=None).patterns[name]) == kind


# ---------------------------------------------------------------------------
# Walking sweeps, song-wide hits, quiet passages
# ---------------------------------------------------------------------------

def test_a_walk_moves_one_light_per_note_change_and_stops_at_the_ends():
    pitch = [60, 62, 62, 64, 59, 57, 65, 67, 69, 71, 72]
    assert list(bandshow.walk_positions(pitch, 4, 0)) == [0, 1, 1, 2, 1, 0, 1, 2, 3, 3, 3]
    assert list(bandshow.walk_positions([70, 60, 50], 4, 0)) == [0, 0, 0]   # no wrap at 0


def _switched_on(levels, t, at):
    """The lights that switch on at time ``at``."""
    r = int(np.searchsorted(t, at - 1e-9))
    return np.flatnonzero((levels[r] > 0.5) & (levels[r - 1] <= 0.5)).tolist()


def test_a_short_run_steps_to_the_next_light_instead_of_skipping():
    times = RUN_TIMES[:5]
    pitch = 60.0 + 2 * np.arange(5)                          # 5 notes on 7 lights
    walk, t, _ = _overlay(times, pitch)
    jump, _, _ = _overlay(times, pitch, style="pitch")
    assert [_switched_on(walk.levels, t, x) for x in times] == [[0], [1], [2], [3], [4]]
    # by place in the run's range, the same run skipped lights
    assert [_switched_on(jump.levels, t, x) for x in times] == [[0], [2], [3], [4], [6]]


def test_a_falling_run_right_after_a_rising_one_walks_back_from_where_it_stopped():
    up = np.round(np.arange(5.0, 5.0 + 5 * 0.12, 0.12), 3)            # 5 notes up
    down = np.round(np.arange(up[-1] + 0.4, up[-1] + 0.4 + 5 * 0.12, 0.12), 3)
    times = np.concatenate([up, down])
    pitch = np.concatenate([60.0 + 2 * np.arange(5), 70.0 - 2 * np.arange(5)])
    ov, t, _ = _overlay(times, pitch)
    assert len(ov.runs) == 2
    lit_at = [_switched_on(ov.levels, t, x) for x in times]
    assert lit_at[:5] == [[0], [1], [2], [3], [4]]
    assert lit_at[5:] == [[4], [3], [2], [1], [0]]           # carried on, not from light 7


def test_a_sweep_in_a_drop_walks_from_the_first_light_after_the_dark():
    from lspcompose.variants import pattern_variant
    ctx = _drop_ctx()
    levels = pattern_variant("x", {"base": "onset_bands", "bands": "pi", "drop_db": 10.0,
                                   "sweep_runs": True, "sweep_dark_beats": 0.5}).build(ctx)
    times = timing.row_times(ctx.rows, SR)
    after = (times >= RUN_TIMES[0] + 0.25) & (times < RUN_TIMES[-1])
    first_row = np.flatnonzero(after & (levels.max(axis=1) > 0.5))[0]
    assert np.flatnonzero(levels[first_row] > 0.5).tolist() == [0]


def _flux_with_solo_blips(frames=1000, seed=3):
    """5 bands: shared hits every 50 frames in every band, plus band 0 blipping alone."""
    rng = np.random.default_rng(seed)
    flux = 0.05 * rng.random((5, frames))
    flux[:, 25::50] += 1.0                                   # 20 song-wide hits
    flux[0, 10::50] += 0.3                                   # 20 small bass-only blips
    flux[4, 25::100] = 0.05                                  # band 4 sits out every other hit
    return flux, np.arange(frames) * 0.0116


def test_song_hits_fire_on_shared_hits_not_one_band_blipping():
    flux, ft = _flux_with_solo_blips()
    cols = [[0], [1], [2], [3], [4]]
    hits = strategies.song_hits(flux, ft, cols, 3.0, 0.15, 0.5, 43, 5)
    times = sorted({round(h[0], 4) for h in hits})
    assert len(times) == 20 and all(round(t / 0.0116) % 50 == 25 for t in times)
    per_band = {c: sum(1 for h in hits if h[2] == c) for c in range(5)}
    assert per_band[0] == per_band[1] == 20 and per_band[4] == 10   # band 4: half the hits


def test_song_hits_light_bands_together():
    from lspcompose.variants import pattern_variant
    ctx = _ctx(song(descending_scale(4)))
    spec = ctx.spectrum
    flux = bandshow.onset_flux(spec, ctx.pi_bands)
    ctx.feats = SimpleNamespace(beat_times=BEATS, note_times=None, note_pitch=None,
                                mel_times=spec.times, mel_db=np.full((64, spec.times.size), -20.0),
                                energy_times=spec.times,
                                energy_db=np.full(spec.times.size, -20.0))
    assert flux.shape[0] == 5
    for hits in ("band", "song"):
        levels = pattern_variant("x", {"base": "onset_bands", "bands": "pi",
                                       "hits": hits}).build(ctx)
        assert levels.shape == (ctx.rows, 7)
    with pytest.raises(Exception, match="hits"):
        pattern_variant("x", {"base": "onset_bands", "hits": "all"}).build(ctx)


def test_dynamic_bands_stop_a_faint_band_blipping_in_a_quiet_passage():
    # Loud full band, then 5 s where only a faint treble figure plays, then loud again.
    # The treble sits around its own song average all along, so the FFT look blips it
    # through the quiet passage too.
    t = np.arange(int(SR * 15)) / SR
    loud = ((t < 5) | (t >= 10)).astype(float)
    gate = (np.floor(t / 0.25) % 2 == 0).astype(float)      # on/off every quarter second
    audio = (loud * (tone(60, 15) + tone(500, 15) + tone(2000, 15))
             + 0.02 * gate * np.sin(2 * np.pi * 8000 * t)
             + 1e-3 * np.random.default_rng(9).standard_normal(t.size)).astype(np.float32)
    spec = spectrum.compute(audio, SR)
    bands, band_of = spectrum.pi_bands(7, MAPPING)
    rows = timing.row_count(audio.size, SR)
    times = timing.row_times(rows, SR)
    beats = np.arange(0, 15, 0.5)

    def lit(dynamic):
        out, _ = bandshow.band_levels(spec, bands, band_of, list(range(7)), beats, rows, SR, 7,
                                      opts=bandshow.BandOptions(min_on=0.05, min_off=0.05,
                                                                dynamic=dynamic, quiet_damp=0.5))
        return out.sum(axis=1)

    plain, damped = lit(False), lit(True)
    mid = (times > 5.5) & (times < 9.5)
    edge = (times > 1) & (times < 4)
    assert plain[mid].sum() > 0                              # the blips the FFT look shows
    assert damped[mid].sum() < 0.5 * plain[mid].sum()
    assert damped[edge].mean() >= 0.8 * plain[edge].mean()   # loud parts barely change


# ---------------------------------------------------------------------------
# Steady repetition (repeats.py) and the hit patterns' quiet limit
# ---------------------------------------------------------------------------

BEAT_ROWS = 16.0                                   # a 0.4 s beat at 25 ms rows
GRID = np.arange(0, 40) * BEAT_ROWS                 # 40 beats


def _pulses(cols, beats_from, beats_to, per_beat=2, rows=40 * 16, length=4, base=None):
    """0/1 levels with each column in ``cols`` pulsing ``per_beat`` times a beat."""
    out = np.zeros((rows, 7)) if base is None else base
    step = BEAT_ROWS / per_beat
    for k in range(int(beats_from * per_beat), int(beats_to * per_beat)):
        r = int(round(k * step))
        out[r:r + length, cols] = 1.0
    return out


def test_a_steady_8th_chug_is_found_and_a_held_note_ends_it():
    lv = _pulses([4], 0, 12)
    lv[int(12 * BEAT_ROWS):int(16 * BEAT_ROWS), 4] = 1.0     # then a held note
    found = repeats.find_repeats(lv, [4], GRID, min_beats=8)
    assert len(found) == 1 and len(found[0].pulses) == 24
    assert found[0].end <= int(12 * BEAT_ROWS)


def test_uneven_8ths_from_beat_snapping_still_count_but_short_runs_do_not():
    lv = np.zeros((40 * 16, 7))
    for k in range(24):                                      # 12 beats, off-beats 2 rows late
        r = int(k * 8 + (2 if k % 2 else 0))
        lv[r:r + 4, 3] = 1.0
    assert len(repeats.find_repeats(lv, [3], GRID, min_beats=8)) == 1
    assert repeats.find_repeats(_pulses([3], 0, 6), [3], GRID, min_beats=8) == []


def test_chase_moves_each_pulse_along_the_pulsing_lights_after_two_bars():
    lv = _pulses([4, 5, 6], 0, 16)
    out, n = repeats.vary_repeats(lv, [0, 2, 3, 4, 5, 6], GRID, "chase", 8)
    assert n == 1
    first = slice(0, int(8 * BEAT_ROWS))
    assert np.array_equal(out[first], lv[first])            # as-is for two bars
    lit = [np.flatnonzero(out[int(k * 8)] > 0.5).tolist() for k in range(16, 24)]
    assert lit == [[4], [5], [6], [4], [5], [6], [4], [5]]   # three lights cycle: none keeps the beat


def test_four_lights_bounce_end_to_end():
    lv = _pulses([3, 4, 5, 6], 0, 16)
    out, _ = repeats.vary_repeats(lv, [3, 4, 5, 6], GRID, "chase", 8)
    lit = [np.flatnonzero(out[int(k * 8)] > 0.5).tolist() for k in range(16, 22)]
    assert lit == [[3], [4], [5], [6], [5], [4]]


def test_a_lone_light_borrows_only_a_dark_neighbour_and_else_thins():
    lv = _pulses([4], 0, 16)
    lv[:, 5] = 1.0                                          # the next light is busy holding a note
    out, _ = repeats.vary_repeats(lv, [3, 4, 5], GRID, "chase", 8)
    assert np.array_equal(out[:, 5], lv[:, 5])              # left alone
    assert out[int(16 * 8), 3] == 1.0 and out[int(17 * 8), 4] == 1.0   # chases with light 3
    lv[:, 3] = 1.0                                          # both neighbours busy: thin instead
    out, _ = repeats.vary_repeats(lv, [3, 4, 5], GRID, "chase", 8)
    assert np.array_equal(out[:, [3, 5]], lv[:, [3, 5]])
    assert [out[int(k * 8), 4] for k in range(16, 20)] == [1.0, 0.0, 1.0, 0.0]


def test_chase_keeps_what_a_shorter_member_does_after_its_chug():
    lv = _pulses([4, 5], 0, 24)
    lv[int(12 * BEAT_ROWS):, 5] = 0.0
    lv[int(12 * BEAT_ROWS):int(16 * BEAT_ROWS), 5] = 1.0    # light 5 stops chugging, holds a note
    out, _ = repeats.vary_repeats(lv, [4, 5], GRID, "chase", 8)
    held = slice(int(12 * BEAT_ROWS) + 2, int(16 * BEAT_ROWS))
    assert out[held, 5].all()


def test_a_lone_pulsing_light_chases_with_its_neighbour():
    lv = _pulses([0], 0, 16, per_beat=1)
    out, _ = repeats.vary_repeats(lv, [0, 2, 3], GRID, "chase", 8)
    lit = [np.flatnonzero(out[int(k * BEAT_ROWS)] > 0.5).tolist() for k in range(8, 12)]
    assert lit == [[0], [2], [0], [2]]                      # light 2 is always off: skipped


def test_thin_drops_every_other_pulse_then_three_in_four():
    lv = _pulses([4], 0, 32, per_beat=1)
    out, _ = repeats.vary_repeats(lv, [3, 4, 5], GRID, "thin", 8)
    on = [bool(out[int(k * BEAT_ROWS), 4]) for k in range(32)]
    assert all(on[:8])
    assert on[8:16] == [True, False] * 4
    assert on[16:24] == [True, False, False, False] * 2


def test_repeats_leave_kept_rows_and_off_alone():
    lv = _pulses([4, 5], 0, 16)
    keep = np.zeros(lv.shape[0], dtype=bool)
    keep[int(8 * BEAT_ROWS):] = True                          # a sweep owns the rest
    assert np.array_equal(repeats.vary_repeats(lv, [4, 5], GRID, "chase", 8, keep=keep)[0], lv)
    assert np.array_equal(repeats.vary_repeats(lv, [4, 5], GRID, "off", 8)[0], lv)


def test_repeats_option_is_checked():
    from lspcompose.variants import PatternError, pattern_variant
    ctx = _ctx(song(descending_scale(4)))
    for base in ("bands", "onset_bands"):
        with pytest.raises(PatternError, match="repeats"):
            pattern_variant("x", {"base": base, "repeats": "shuffle"}).build(ctx)


def test_quiet_moments_need_bigger_song_hits():
    flux, ft = _flux_with_solo_blips()
    cols = [[0], [1], [2], [3], [4]]
    flux[:, 50:500:50] += 1.0                                # a busy loud first half
    flux[:, 525::50] *= 0.3                                  # the second half's hits are small
    plain = strategies.song_hits(flux, ft, cols, 3.0, 0.15, 0.3, 43, 5)
    # ...and it's quiet there: the most quiet_damp 0.5 can ask (floor + damp)
    need = np.where(np.arange(flux.shape[1]) >= 500, 0.65, 0.15)
    damped = strategies.song_hits(flux, ft, cols, 3.0, 0.15, 0.3, 43, 5, need)
    late = lambda hits: {round(h[0], 4) for h in hits if h[0] >= 500 * 0.0116}  # noqa: E731
    early = lambda hits: {round(h[0], 4) for h in hits if h[0] < 500 * 0.0116}  # noqa: E731
    assert late(plain) and not late(damped)
    assert early(plain) == early(damped)


# ---------------------------------------------------------------------------
# Quiet a cappella passages: flux floor, zoom when the bass drops out, song bands
# ---------------------------------------------------------------------------

def _voices_song():
    """5 s with a 60 Hz bass + mids, then 5 s of three voices (no bass) moving
    note to note across 200-2000 Hz, then the band again."""
    t = np.arange(int(SR * 15)) / SR
    band = ((t < 5) | (t >= 10)).astype(float)
    voices = np.zeros_like(t)
    for k, f in enumerate([220, 247, 262, 294, 330, 349, 392, 440, 494, 523]):
        m = (t >= 5 + k * 0.5) & (t < 5.5 + k * 0.5)
        voices += m * (np.sin(2 * np.pi * f * t) + 0.5 * np.sin(2 * np.pi * 3 * f * t)
                       + 0.3 * np.sin(2 * np.pi * 7 * f * t))
    audio = (band * (tone(60, 15) + tone(500, 15) + tone(2000, 15)) + 0.3 * voices
             + 1e-4 * np.random.default_rng(4).standard_normal(t.size)).astype(np.float32)
    return audio


def test_a_silent_band_adds_no_flux_with_the_floor():
    audio = _voices_song()
    spec = spectrum.compute(audio, SR)
    bands, _ = spectrum.pi_bands(7, MAPPING)
    mid = (spec.times > 5.5) & (spec.times < 9.5)            # the bass band is silent here
    plain = spec.bands_flux(bands)[0, mid].mean()
    floored = spec.bands_flux(bands, floor_db=45.0)[0, mid].mean()
    assert plain > 5 and floored < 0.05 * plain


def test_zoom_follows_the_voices_when_the_bass_drops_out():
    audio = _voices_song()
    spec = spectrum.compute(audio, SR)
    bands, _ = spectrum.pi_bands(7, MAPPING)
    beats = np.arange(0, 15, 0.5)
    plain = spectrum.find_zoom_spans(spec, bands, beats, spectrum.ZoomOptions(max_bands=1))
    voices = spectrum.find_zoom_spans(spec, bands, beats,
                                      spectrum.ZoomOptions(max_bands=1, bassless_db=30.0))
    covers = lambda spans: any(s.start <= 6 and s.end >= 9 for s in spans)  # noqa: E731
    assert not covers(plain) and covers(voices)
    span = next(s for s in voices if s.start <= 6 and s.end >= 9)
    assert 150 < span.lo_hz < 260 and span.hi_hz < 2500     # the voices' range, not the bands'
    assert not any(s.start < 4 for s in voices)               # never while the bass plays


def test_song_range_fits_the_notes_in_play():
    t = np.arange(int(SR * 6)) / SR
    audio = sum(np.sin(2 * np.pi * f * t) for f in (150, 300, 600, 1200, 2400)).astype(np.float32)
    audio += 1e-4 * np.random.default_rng(2).standard_normal(t.size).astype(np.float32)
    spec = spectrum.compute(audio, SR)
    lo, hi = spectrum.song_range(spec)
    assert 100 < lo < 170 and 2000 < hi < 3500
    bands = spectrum.song_bands(spec, 5)
    assert len(bands) == 5 and bands[0][0] == pytest.approx(lo) and bands[-1][1] == pytest.approx(hi)


def test_song_bands_are_used_and_checked():
    from lspcompose.variants import PatternError, pattern_variant
    ctx = _ctx(song(descending_scale(4)))
    pattern_variant("x", {"base": "bands", "band_range": "song"}).build(ctx)
    edges = ctx.extra["x"]["band_edges_hz"]
    assert len(edges) == len(ctx.pi_bands) + 1 and edges != [round(ctx.pi_bands[0][0])] + [
        round(b[1]) for b in ctx.pi_bands]
    for spec in ({"base": "bands"}, {"base": "onset_bands", "bands": "pi"}):
        with pytest.raises(PatternError, match="band_range"):
            pattern_variant("x", {**spec, "band_range": "mine"}).build(ctx)


def test_voices_spans_light_one_light_at_a_time_and_hold_it():
    audio = _voices_song()
    spec = spectrum.compute(audio, SR)
    bands, _ = spectrum.pi_bands(7, MAPPING)
    spans = spectrum.find_zoom_spans(spec, bands, np.arange(0, 15, 0.5),
                                     spectrum.ZoomOptions(max_bands=1, bassless_db=30.0))
    _, _, _, voice_frames = spectrum.narrow_frames(
        spec, bands, spectrum.ZoomOptions(max_bands=1, bassless_db=30.0))
    assert voice_frames[(spec.times > 5.5) & (spec.times < 9.5)].any()
    assert not voice_frames[spec.times < 4].any()            # never while the bass plays
    span = dataclasses.replace(next(s for s in spans if s.start <= 6 and s.end >= 9), voices=True)
    on = bandshow.follow_voice(spec, span, 6, 4.0, 1.0, 0.12)
    assert (on.sum(axis=0) == 1).all()                      # one light, always
    idx = on.argmax(axis=0)
    changes = np.flatnonzero(np.diff(idx)) + 1
    gaps = np.diff(np.concatenate([[0], changes])) * spec.hop
    assert len(changes) >= 2 and (gaps >= 1.0 - spec.hop).all()   # moves, but holds a second
    assert len(set(idx.tolist())) <= 4                       # an octave's tune: a few lights, not all


def test_dwell_holds_before_moving():
    assert bandshow.dwell(np.array([0, 1, 0, 2, 2, 2, 1, 1]), 3).tolist() == [0, 0, 0, 2, 2, 2, 1, 1]
    wide = bandshow.widen(spectrum.ZoomSpan(0, 1, (1, 2), 400.0, 500.0), 24)
    assert np.log2(wide.hi_hz / wide.lo_hz) == pytest.approx(2.0)


def test_long_runs_are_paced_over_the_lights_left():
    # 10 rising notes on 6 lights: the walk reaches the top on the last note, not the 6th
    pos = bandshow.walk_positions(60.0 + np.arange(10), 6, 0).tolist()
    assert pos[0] == 0 and pos[-1] == 5 and pos == sorted(pos)
    assert max(pos[:-1]) < 5                                 # not parked at the end early
    assert bandshow.walk_positions([60, 62, 64], 6, 0).tolist() == [0, 1, 2]   # short: per note


def test_run_notes_snap_onto_the_audio_onsets():
    snapped = bandshow.snap_notes([1.03, 2.5, 3.0], [1.0, 2.0, 3.02])
    assert snapped.tolist() == [1.0, 2.5, 3.02]              # 2.5 has no onset within 60 ms
