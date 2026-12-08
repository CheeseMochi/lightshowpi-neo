"""
Band patterns: the FFT show's frequency split, calmer, with zoom.

``band_levels`` is today's look (one of the Pi's bands per light, ON while
the band is loud for this song) without the flicker: hysteresis, and on/off
times in beats, not just relay limits. ``onset_flux`` gives the hit patterns
the same bands, so their lights separate the music the way the FFT does.

With zoom (spectrum.find_zoom_spans), stretches where the music narrows to
one or two bands are re-divided across every band, and lights follow the
loudest note there ("follow"), so a scale run travels end to end.
"""

from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

import numpy as np

from . import safety
from .spectrum import Spectrum, ZoomOptions, ZoomSpan, find_zoom_spans
from .timing import row_times, seconds_to_rows


@dataclass
class BandOptions:
    min_on: float = 0.20            # relay limits (s): from the relay preset
    min_off: float = 0.15
    on_above: float = 0.6           # hysteresis on the FFT show's 0..1 level
    off_below: float = 0.4
    sd_low: float = 0.5             # the Pi's SD_low / SD_high normalisation
    sd_high: float = 0.75
    min_on_beats: float = 0.5       # musical minimums: a light stays on at least half a beat...
    min_off_beats: float = 0.25     # ...and off at least a quarter beat (never below the relays')
    drop_db: Optional[float] = None  # cut to dark on sudden drops, as the hit patterns do
    quiet_db: float = 35.0
    zoom: bool = False              # spread narrow stretches across every light
    zoom_bands: int = 2             # "narrow" = the notes sit in this many of the Pi's bands
    zoom_margin: float = 1.0        # ...and the other bands are this many std quieter
    zoom_seconds: float = 2.0       # shortest zoomed stretch
    zoom_lowest_hz: float = 200.0   # don't zoom bass-only stretches
    zoom_style: str = "follow"      # follow: light the bands near the loudest note;
                                    # levels: the FFT look inside the zoomed range
    follow_db: float = 3.0          # follow: also light bands whose loudest note is this close (dB)
    follow_smooth: float = 0.12     # follow: smooth each band's loudest note over this long (s), so
                                    # the light moves with the notes, not every 12 ms frame


def zoom_options(opts) -> ZoomOptions:
    """ZoomOptions from a BandOptions/OnsetOptions-like object's zoom_* fields."""
    return ZoomOptions(max_bands=int(opts.zoom_bands), margin=float(opts.zoom_margin),
                       min_seconds=float(opts.zoom_seconds), quiet_db=float(opts.quiet_db),
                       lowest_hz=float(opts.zoom_lowest_hz))


def band_lights(band_of: Sequence[Optional[int]], active: Sequence[int], n_bands: int) -> List[List[int]]:
    """Lights (active columns) per band, from each column's band."""
    out: List[List[int]] = [[] for _ in range(n_bands)]
    for c in active:
        b = band_of[c] if c < len(band_of) else None
        if b is not None and 0 <= b < n_bands:
            out[b].append(c)
    return out


def _span_frames(spec: Spectrum, span: ZoomSpan) -> slice:
    a = int(np.searchsorted(spec.times, span.start))
    b = int(np.searchsorted(spec.times, span.end))
    return slice(a, max(a, b))


def zoomed_matrix(spec: Spectrum, bands, spans: List[ZoomSpan], kind: str = "db") -> np.ndarray:
    """[bands, frames] dB (or flux) on the Pi's bands, zoomed edges inside each span."""
    n = len(bands)
    get = spec.bands_db if kind == "db" else spec.bands_flux
    m = get(bands)
    for span in spans:
        sl = _span_frames(spec, span)
        if sl.stop > sl.start:
            if kind == "db":
                m[:, sl] = get(span.edges(n), sl)
            else:
                # flux needs the frame before the span to start cleanly
                lo = max(0, sl.start - 1)
                m[:, sl] = get(span.edges(n), slice(lo, sl.stop))[:, sl.start - lo:]
    return m


def _smooth(x: np.ndarray, width: int) -> np.ndarray:
    """Centred moving average along the last axis (rows of a 2-D array)."""
    if width <= 1:
        return x
    k = np.ones(width) / width
    return np.array([np.convolve(r, k, mode="same") for r in np.atleast_2d(x)])


def band_peaks(spec: Spectrum, band_edges, frames: slice) -> np.ndarray:
    """
    [bands, frames]: the loudest semitone bin (dB) in each band. Following the
    loudest *note* tracks a melody; summed band power doesn't (lower bands
    collect the overtones and the accompaniment).
    """
    centres = np.sqrt(spec.edges[:-1] * spec.edges[1:])
    db = spec.db[:, frames]
    out = np.full((len(band_edges), db.shape[1]), -120.0)
    for k, (lo, hi) in enumerate(band_edges):
        sel = (centres >= lo) & (centres < hi)
        if sel.any():
            out[k] = db[sel].max(axis=0)
    return out


def span_mask(times: np.ndarray, spans: List[ZoomSpan]) -> np.ndarray:
    """True where ``times`` fall inside a zoom span."""
    out = np.zeros(len(times), dtype=bool)
    for s in spans:
        out |= (times >= s.start) & (times < s.end)
    return out


def _pi_level(db: np.ndarray, sd_low: float, sd_high: float) -> np.ndarray:
    """py/fft.py's brightness: (x - mean + sd_low*std) / (std * (sd_low + sd_high)), per band."""
    mean = db.mean(axis=1, keepdims=True)
    std = db.std(axis=1, keepdims=True) + 1e-9
    return np.clip((db - mean + sd_low * std) / (std * (sd_low + sd_high)), 0.0, 1.0)


def hysteresis_rows(levels: np.ndarray, on_above: float, off_below: float) -> np.ndarray:
    """0/1 per column of [rows, cols]: on above ``on_above``, off below ``off_below``."""
    out = np.zeros_like(levels)
    if levels.size == 0:
        return out
    state = levels[0] > on_above
    for r in range(levels.shape[0]):
        state = np.where(levels[r] > on_above, True, np.where(levels[r] < off_below, False, state))
        out[r] = state
    return out


def musical_limits(min_on: float, min_off: float, on_beats: float, off_beats: float,
                   beat_period: float) -> Tuple[float, float]:
    """On/off minimums in seconds: the beat-based ones, never below the relay limits."""
    return max(min_on, on_beats * beat_period), max(min_off, off_beats * beat_period)


def beat_period_of(beat_times) -> float:
    beats = np.asarray(beat_times, dtype=float)
    return float(np.median(np.diff(beats))) if beats.size > 1 else 0.5


def band_levels(spec: Spectrum, bands, band_of: Sequence[Optional[int]], active: Sequence[int],
                beat_times, rows: int, sample_rate: int, channels: int, timing_ms: int = 25,
                opts: Optional[BandOptions] = None, dark_frames: Optional[np.ndarray] = None
                ) -> Tuple[np.ndarray, List[ZoomSpan]]:
    """
    The FFT look on the Pi's bands, calmer; with zoom, narrow stretches spread
    across every band. Returns ([rows, channels] 0/1, zoom spans used).

    ``dark_frames`` (bool per spectrum frame) forces dark outside zoom spans,
    after the relay pass (the drop cut).
    """
    opts = opts or BandOptions()
    out = np.zeros((rows, channels))
    n = len(bands)
    lights = band_lights(band_of, active, n)
    if rows == 0 or not any(lights) or spec.times.size < 3:
        return out, []
    spans = find_zoom_spans(spec, bands, beat_times, zoom_options(opts)) if opts.zoom else []
    db = zoomed_matrix(spec, bands, spans)

    # Normalise like the Pi, but each zoom span against itself (a quiet solo would
    # otherwise sit below the song-wide threshold the whole time)
    zoomed = span_mask(spec.times, spans)
    level = np.zeros_like(db)
    if (~zoomed).any():
        level[:, ~zoomed] = _pi_level(db[:, ~zoomed], opts.sd_low, opts.sd_high)
    for span in spans:
        sl = _span_frames(spec, span)
        if sl.stop <= sl.start:
            continue
        if opts.zoom_style == "follow":
            peak = band_peaks(spec, span.edges(n), sl)
            w = max(1, int(round(opts.follow_smooth / spec.hop)))
            peak = 10 * np.log10(np.maximum(_smooth(10 ** (peak / 10), w), 1e-12))
            level[:, sl] = (peak >= peak.max(axis=0, keepdims=True) - opts.follow_db).astype(float)
        else:
            level[:, sl] = _pi_level(db[:, sl], opts.sd_low, opts.sd_high)

    times = row_times(rows, sample_rate, timing_ms)
    frame = np.clip(np.searchsorted(spec.times, times), 0, spec.times.size - 1)
    on = hysteresis_rows(level[:, frame].T, opts.on_above, opts.off_below)
    for b, cols in enumerate(lights):
        for c in cols:
            out[:, c] = on[:, b]

    period = beat_period_of(beat_times)
    min_on, min_off = musical_limits(opts.min_on, opts.min_off, opts.min_on_beats,
                                     opts.min_off_beats, period)
    out = safety.apply(out, seconds_to_rows(min_on, sample_rate, timing_ms),
                       seconds_to_rows(min_off, sample_rate, timing_ms))
    if dark_frames is not None:
        dark_rows = np.asarray(dark_frames, dtype=bool)[frame] & ~span_mask(times, spans)
        out = cut_rows(out, dark_rows, seconds_to_rows(min_on, sample_rate, timing_ms),
                       seconds_to_rows(min_off, sample_rate, timing_ms))
    return out, spans


def cut_rows(levels: np.ndarray, dark: np.ndarray, min_on_rows: int, min_off_rows: int) -> np.ndarray:
    """strategies.cut (dark rows off, relay limits repaired); imported late: strategies imports us."""
    from .strategies import cut
    return cut(levels, dark, min_on_rows, min_off_rows)


def onset_flux(spec: Spectrum, bands, beat_times, opts) -> Tuple[np.ndarray, List[ZoomSpan]]:
    """
    Flux per Pi band for onset_bands (zoomed inside spans when ``opts.zoom``).

    A zoomed span is rescaled so its strongest band's 99th percentile matches
    the rest of the song's: a quiet solo's notes then clear the song-wide hit
    floor the way the loud parts' hits do.
    """
    spans = find_zoom_spans(spec, bands, beat_times, zoom_options(opts)) if opts.zoom else []
    flux = zoomed_matrix(spec, bands, spans, kind="flux")
    zoomed = span_mask(spec.times, spans)
    if spans and (~zoomed).any():
        ref = float(np.percentile(flux[:, ~zoomed], 99, axis=1).max())
        for span in spans:
            sl = _span_frames(spec, span)
            if sl.stop > sl.start:
                here = float(np.percentile(flux[:, sl], 99, axis=1).max())
                if here > 1e-9:
                    flux[:, sl] *= ref / here
    return flux, spans
