"""
Band patterns: the FFT show's frequency split, calmer, with zoom.

``band_levels`` is today's look (one of the Pi's bands per light, ON while
the band is loud for this song) without the flicker: hysteresis, and on/off
times in beats, not just relay limits. ``onset_flux`` gives the hit patterns
the same bands, so their lights separate the music the way the FFT does.

``zoom_overlay`` makes runs travel across every light, on top of either look:
- zoom (spectrum.find_zoom_spans): where the notes sit in one or two of the
  Pi's bands for a while (a piano run on its own, a solo), that range is
  re-divided over every band and the lights follow the loudest note;
- run sweeps (strategies.find_runs): each fast scale run the note tracker
  finds (often in the short breaks between full-band hits) lights one band
  per note, from one end of the display to the other.
Inside the overlay the lights follow it, and the drop cut doesn't apply.
"""

from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

import numpy as np

from . import safety, strategies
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
    follow_db: float = 3.0          # zoom: also light bands whose loudest note is this close (dB)
    follow_smooth: float = 0.12     # zoom: smooth each band's loudest note over this long (s)
    sweep_runs: bool = False        # light detected scale runs one light per note, end to end
    sweep_style: str = "step"       # "step": one light per note; "fill": lights stay on as
                                    # the run passes, so the display fills end to end
    zoom_hold_beats: float = 0.5    # zoom and sweeps: each light stays on at least this long
    zoom_dark_beats: float = 0.5    # a zoom or sweep starting in a drop stays dark this long first


# The option names zoom_overlay reads (OnsetOptions carries the same ones)
OVERLAY_KEYS = ("zoom", "zoom_bands", "zoom_margin", "zoom_seconds", "zoom_lowest_hz",
                "follow_db", "follow_smooth", "sweep_runs", "sweep_style", "zoom_hold_beats",
                "zoom_dark_beats", "quiet_db",
                "min_on", "min_off")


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


def follow(spec: Spectrum, span: ZoomSpan, n: int, follow_db: float, smooth_s: float) -> np.ndarray:
    """[n, span frames] 0/1: the zoomed bands at (or within ``follow_db`` of) the loudest note."""
    sl = _span_frames(spec, span)
    peak = band_peaks(spec, span.edges(n), sl)
    w = max(1, int(round(smooth_s / spec.hop)))
    peak = 10 * np.log10(np.maximum(_smooth(10 ** (peak / 10), w), 1e-12))
    return (peak >= peak.max(axis=0, keepdims=True) - follow_db).astype(float)


def run_bands(run: "strategies.Run", n: int) -> np.ndarray:
    """The band each note of a run lands on: its place in the run's pitch range."""
    lo, hi = float(np.min(run.pitch)), float(np.max(run.pitch))
    return np.rint((np.asarray(run.pitch) - lo) / max(hi - lo, 1e-9) * (n - 1)).astype(int)


def span_mask(times: np.ndarray, spans: List[ZoomSpan]) -> np.ndarray:
    """True where ``times`` fall inside a zoom span."""
    out = np.zeros(len(times), dtype=bool)
    for s in spans:
        out |= (times >= s.start) & (times < s.end)
    return out


def beat_period_of(beat_times) -> float:
    beats = np.asarray(beat_times, dtype=float)
    return float(np.median(np.diff(beats))) if beats.size > 1 else 0.5


@dataclass
class Overlay:
    levels: np.ndarray            # [rows, channels] 0/1, relay-safe on its own
    window: np.ndarray            # bool per row: where the overlay replaces the base look
    spans: List[ZoomSpan]
    runs: list                    # strategies.Run

    def apply(self, base: np.ndarray, active: Sequence[int]) -> np.ndarray:
        """The base look with the overlay's lights inside its window."""
        out = np.array(base, dtype=float)
        if self.window.any():
            cols = list(active)
            out[np.ix_(self.window, cols)] = self.levels[np.ix_(self.window, cols)]
        return out

    def delay_after_dark(self, dark_rows: np.ndarray, delay_rows: int) -> None:
        """
        A zoom or sweep that starts while the lights are cut dark (a drop) stays
        dark for its first ``delay_rows``: the drop reads first, then the run.
        """
        if delay_rows <= 0:
            return
        dark_rows = np.asarray(dark_rows, dtype=bool)
        for start, end in safety.runs(self.window):
            if dark_rows[start] or (start > 0 and dark_rows[start - 1]):
                stop = min(end, start + delay_rows)
                self.window[start:stop] = False
                self.levels[start:stop] = 0.0

    def extra(self) -> dict:
        return {"zoom_spans": float(len(self.spans)),
                "zoom_seconds": float(sum(s.end - s.start for s in self.spans)),
                "run_sweeps": float(len(self.runs))}


def zoom_overlay(spec: Spectrum, bands, steps: Sequence[Sequence[int]], beat_times, note_times,
                 note_pitch, rows: int, sample_rate: int, channels: int, timing_ms: int,
                 opts) -> Overlay:
    """
    Zoomed stretches and run sweeps as lights, for the band and hit patterns (see top).

    ``bands`` are the Pi's (zoom is detected on them); ``steps`` are the lights
    a sweep crosses, one end of the display to the other: each step a list of
    columns lit together (an on light and any virtual columns mirroring it).
    Lights that are always off in the show belong to no step.
    """
    lights = [list(s) for s in steps if s]
    n = len(lights)
    times = row_times(rows, sample_rate, timing_ms)
    out = np.zeros((rows, channels))
    window = np.zeros(rows, dtype=bool)
    period = beat_period_of(beat_times)
    hold = max(opts.min_on, opts.zoom_hold_beats * period)
    spans: List[ZoomSpan] = []
    runs: list = []
    if rows == 0 or n < 2:
        return Overlay(out, window, spans, runs)

    if opts.zoom and spec.times.size > 2:
        spans = find_zoom_spans(spec, bands, beat_times, zoom_options(opts))
        for span in spans:
            on = follow(spec, span, n, opts.follow_db, opts.follow_smooth)
            sl = _span_frames(spec, span)
            if on.shape[1] == 0:
                continue
            here = (times >= span.start) & (times < span.end)
            frame = np.clip(np.searchsorted(spec.times[sl], times[here]), 0, on.shape[1] - 1)
            for b, cols in enumerate(lights):
                for c in cols:
                    out[here, c] = on[b, frame]
            window |= here

    if opts.sweep_runs and note_times is not None and note_pitch is not None:
        runs = strategies.find_runs(note_times, note_pitch)
        fill = getattr(opts, "sweep_style", "step") == "fill"
        for run in runs:
            here = (times >= run.start - 1e-9) & (times < run.end + hold)
            out[here] = 0.0
            per_step = np.zeros((rows, n))
            if fill:
                strategies.sweep(run, list(range(n)), times, per_step, hold)
            else:
                ends = list(run.times[1:]) + [run.end + hold]
                for t0, t1, b in zip(run.times, ends, run_bands(run, n)):
                    per_step[(times >= t0 - 1e-9) & (times < t1), b] = 1.0
            for b, cols in enumerate(lights):
                for c in cols:
                    out[here, c] = per_step[here, b]
            window |= here

    out = safety.apply(out, seconds_to_rows(hold, sample_rate, timing_ms),
                       seconds_to_rows(opts.min_off, sample_rate, timing_ms))
    out[~window] = 0.0
    return Overlay(out, window, spans, runs)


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


def band_levels(spec: Spectrum, bands, band_of: Sequence[Optional[int]], active: Sequence[int],
                beat_times, rows: int, sample_rate: int, channels: int, timing_ms: int = 25,
                opts: Optional[BandOptions] = None, dark_frames: Optional[np.ndarray] = None,
                note_times=None, note_pitch=None,
                steps: Optional[Sequence[Sequence[int]]] = None) -> Tuple[np.ndarray, Overlay]:
    """
    The FFT look on the Pi's bands, calmer, plus the zoom/sweep overlay when
    asked. Returns ([rows, channels] 0/1, the overlay).

    ``dark_frames`` (bool per spectrum frame) forces dark outside the overlay,
    after the relay pass (the drop cut).
    """
    opts = opts or BandOptions()
    out = np.zeros((rows, channels))
    lights = band_lights(band_of, active, len(bands))
    if rows == 0 or not any(lights) or spec.times.size < 3:
        return out, Overlay(out.copy(), np.zeros(rows, dtype=bool), [], [])

    level = _pi_level(spec.bands_db(bands), opts.sd_low, opts.sd_high)
    times = row_times(rows, sample_rate, timing_ms)
    frame = np.clip(np.searchsorted(spec.times, times), 0, spec.times.size - 1)
    on = hysteresis_rows(level[:, frame].T, opts.on_above, opts.off_below)
    for b, cols in enumerate(lights):
        for c in cols:
            out[:, c] = on[:, b]

    overlay = zoom_overlay(spec, bands, steps if steps is not None else [[c] for c in active],
                           beat_times, note_times, note_pitch, rows, sample_rate, channels,
                           timing_ms, opts)
    period = beat_period_of(beat_times)
    dark_rows = None if dark_frames is None else np.asarray(dark_frames, dtype=bool)[frame]
    if dark_rows is not None:
        overlay.delay_after_dark(dark_rows, seconds_to_rows(opts.zoom_dark_beats * period,
                                                            sample_rate, timing_ms))
    out = overlay.apply(out, active)
    min_on, min_off = musical_limits(opts.min_on, opts.min_off, opts.min_on_beats,
                                     opts.min_off_beats, period)
    out = safety.apply(out, seconds_to_rows(min_on, sample_rate, timing_ms),
                       seconds_to_rows(min_off, sample_rate, timing_ms))
    if dark_rows is not None:
        out = strategies.cut(out, dark_rows & ~overlay.window, seconds_to_rows(min_on, sample_rate, timing_ms),
                             seconds_to_rows(min_off, sample_rate, timing_ms))
    return out, overlay


def onset_flux(spec: Spectrum, bands) -> np.ndarray:
    """Positive spectral flux per Pi band, for onset_bands (``bands = "pi"``)."""
    return spec.bands_flux(bands)
