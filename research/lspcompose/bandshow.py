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
  finds (often in the short breaks between full-band hits) walks across the
  lights: each note one light up if it rises, one down if it falls.
Inside the overlay the lights follow it, and the drop cut doesn't apply.
"""

from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

import numpy as np

from . import repeats as repeats_mod, safety, strategies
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
    band_range: str = "pi"          # "pi": the Pi's bands; "song": the same number of bands
                                    # over this song's own range (spectrum.song_range)
    zoom: bool = False              # spread narrow stretches across every light
    zoom_bands: int = 2             # "narrow" = the notes sit in this many of the Pi's bands
    zoom_margin: float = 1.0        # ...and the other bands are this many std quieter
    zoom_seconds: float = 2.0       # shortest zoomed stretch
    zoom_lowest_hz: float = 200.0   # don't zoom bass-only stretches
    zoom_bassless_db: float = 0.0   # also zoom where the bass drops out (lowest band this many
                                    # dB under the loudest): lights follow the voices (0 = off)
    follow_db: float = 3.0          # zoom: also light bands whose loudest note is this close (dB)
    follow_smooth: float = 0.12     # zoom: smooth each band's loudest note over this long (s)
    voice_semitones: float = 4.0    # voices zoom (zoom_bassless_db): one light at a time, at
    voice_hold_beats: float = 1.0   # least this many semitones per light and held this long
    sweep_runs: bool = False        # light detected scale runs across the display
    sweep_style: str = "walk"       # "walk": one light per note, a light up when the note
                                    # rises, down when it falls; "fill": the same walk, but
                                    # lights stay on behind it; "pitch": each note's light
                                    # is its place in the run's pitch range
    zoom_hold_beats: float = 0.5    # zoom and sweeps: each light stays on at least this long
    zoom_dark_beats: float = 0.5    # a zoom starting in a drop stays dark this long first
    sweep_dark_beats: float = 0.0   # ...and a run sweep this long (0: a run is the music coming
                                    # back, so it lights from its first note)
    repeats: str = "off"            # steady pulsing (a chug) after repeat_beats: "chase"
                                    # moves each pulse along the pulsing lights, "thin"
                                    # drops off-beats then every other beat (repeats.py)
    repeat_beats: float = 8.0
    dynamic: bool = False           # quiet moments light fewer bands (see quiet_damp)
    quiet_damp: float = 0.3         # dynamic: at the song's quietest, each band's 0..1 level
                                    # is lowered by this much (none at its loudest)


# The option names zoom_overlay reads (OnsetOptions carries the same ones)
OVERLAY_KEYS = ("zoom", "zoom_bands", "zoom_margin", "zoom_seconds", "zoom_lowest_hz",
                "zoom_bassless_db",
                "follow_db", "follow_smooth", "voice_semitones", "voice_hold_beats",
                "sweep_runs", "sweep_style", "zoom_hold_beats",
                "zoom_dark_beats", "sweep_dark_beats", "quiet_db",
                "min_on", "min_off")


def zoom_options(opts) -> ZoomOptions:
    """ZoomOptions from a BandOptions/OnsetOptions-like object's zoom_* fields."""
    return ZoomOptions(max_bands=int(opts.zoom_bands), margin=float(opts.zoom_margin),
                       min_seconds=float(opts.zoom_seconds), quiet_db=float(opts.quiet_db),
                       lowest_hz=float(opts.zoom_lowest_hz),
                       bassless_db=float(opts.zoom_bassless_db))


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


def widen(span: ZoomSpan, semitones: float) -> ZoomSpan:
    """The span with its range widened (about its middle) to at least ``semitones``."""
    lo, hi = np.log2(span.lo_hz), np.log2(span.hi_hz)
    need = semitones / 12
    if hi - lo >= need:
        return span
    mid = (lo + hi) / 2
    return ZoomSpan(span.start, span.end, span.bands, float(2 ** (mid - need / 2)),
                    float(2 ** (mid + need / 2)), span.voices)


def dwell(idx: np.ndarray, min_frames: int) -> np.ndarray:
    """A light index per frame that stays put at least ``min_frames`` before moving on."""
    out = np.array(idx)
    if out.size == 0:
        return out
    cur, since = out[0], 0
    for i in range(out.size):
        if idx[i] != cur and i - since >= min_frames:
            cur, since = idx[i], i
        out[i] = cur
    return out


def follow_voice(spec: Spectrum, span: ZoomSpan, n: int, semitones: float, hold_s: float,
                 smooth_s: float) -> np.ndarray:
    """
    [n, span frames] 0/1 for a voices span: only the loudest note's light,
    the range at least ``semitones`` per light (a melody within an octave
    moves over a few lights, not all), each light held at least ``hold_s``.
    """
    span = widen(span, semitones * n)
    sl = _span_frames(spec, span)
    peak = band_peaks(spec, span.edges(n), sl)
    w = max(1, int(round(smooth_s / spec.hop)))
    peak = 10 * np.log10(np.maximum(_smooth(10 ** (peak / 10), w), 1e-12))
    idx = dwell(peak.argmax(axis=0), int(round(hold_s / spec.hop)))
    out = np.zeros_like(peak)
    out[idx, np.arange(idx.size)] = 1.0
    return out


def snap_notes(note_times, onset_times, reach: float = 0.06):
    """Note onsets moved onto the nearest audio onset within ``reach`` s (the
    note tracker hears attacks a little late); others stay put."""
    if note_times is None or onset_times is None or len(onset_times) == 0:
        return note_times
    t = np.asarray(note_times, dtype=float)
    on = np.sort(np.asarray(onset_times, dtype=float))
    i = np.clip(np.searchsorted(on, t), 1, max(on.size - 1, 1))
    prev, nxt = on[np.maximum(i - 1, 0)], on[np.minimum(i, on.size - 1)]
    best = np.where(np.abs(t - prev) <= np.abs(nxt - t), prev, nxt)
    return np.where(np.abs(best - t) <= reach, best, t)


def run_bands(run: "strategies.Run", n: int) -> np.ndarray:
    """The band each note of a run lands on: its place in the run's pitch range."""
    lo, hi = float(np.min(run.pitch)), float(np.max(run.pitch))
    return np.rint((np.asarray(run.pitch) - lo) / max(hi - lo, 1e-9) * (n - 1)).astype(int)


SWEEP_STYLES = ("walk", "fill", "pitch")


def walk_positions(pitch, n: int, start: int) -> np.ndarray:
    """
    The light each note of a run lands on, walking from ``start``: one light up
    when the note rises, one down when it falls, staying put on a repeat, and
    stopping at the ends (never wrapping or bouncing back). A run with more
    moves one way than lights left that way is paced: its moves are spread
    over the lights left, so it reaches the end on its last note instead of
    sitting there for the rest of the run.
    """
    pitch = np.asarray(pitch, dtype=float)
    pos = np.empty(pitch.size, dtype=int)
    p = int(np.clip(start, 0, n - 1))
    steps = np.sign(np.rint(np.diff(pitch))) if pitch.size > 1 else np.zeros(0)
    ups, downs = int((steps > 0).sum()), int((steps < 0).sum())
    one_way = (ups == 0) != (downs == 0)
    moves = ups + downs
    room = (n - 1 - p) if ups else p
    if one_way and moves > room > 0:
        direction = 1 if ups else -1
        k = 0
        pos[0] = p
        for i, step in enumerate(steps, start=1):
            k += bool(step)
            pos[i] = p + direction * (k * room // moves)
        return pos
    for i in range(pitch.size):
        if i:
            p = int(np.clip(p + steps[i - 1], 0, n - 1))
        pos[i] = p
    return pos


def walk_start(direction: int, n: int, carry: Optional[int]) -> int:
    """
    Where a run's walk starts: where the last run stopped (``carry``, when it
    ended just before) if there is room to move that way, else the end the run
    moves away from (the first light for a rising run, the last for a falling one).
    """
    if carry is not None:
        room = (n - 1 - carry) if direction > 0 else carry
        if room >= 2:
            return carry
    return 0 if direction > 0 else n - 1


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
    run_rows: Optional[np.ndarray] = None   # bool per row: rows a run sweep owns

    def apply(self, base: np.ndarray, active: Sequence[int]) -> np.ndarray:
        """The base look with the overlay's lights inside its window."""
        out = np.array(base, dtype=float)
        if self.window.any():
            cols = list(active)
            out[np.ix_(self.window, cols)] = self.levels[np.ix_(self.window, cols)]
        return out

    def delay_after_dark(self, dark_rows: np.ndarray, delay_rows: int,
                         run_delay_rows: Optional[int] = None) -> None:
        """
        A zoom that starts while the lights are cut dark (a drop) stays dark for
        its first ``delay_rows``: the drop reads first, then the zoom. A run
        sweep waits ``run_delay_rows`` instead (default: the same).
        """
        run_delay_rows = delay_rows if run_delay_rows is None else run_delay_rows
        if delay_rows <= 0 and run_delay_rows <= 0:
            return
        dark_rows = np.asarray(dark_rows, dtype=bool)
        for start, end in safety.runs(self.window):
            if starts_dark(dark_rows, start):
                is_run = self.run_rows is not None and bool(self.run_rows[start])
                stop = min(end, start + (run_delay_rows if is_run else delay_rows))
                self.window[start:stop] = False
                self.levels[start:stop] = 0.0

    def extra(self) -> dict:
        return {"zoom_spans": float(len(self.spans)),
                "zoom_seconds": float(sum(s.end - s.start for s in self.spans)),
                "run_sweeps": float(len(self.runs))}


def starts_dark(dark_rows: np.ndarray, row: int) -> bool:
    """Whether something starting at ``row`` starts in (or right out of) a drop cut."""
    return bool(dark_rows[min(row, dark_rows.size - 1)] or (row > 0 and dark_rows[row - 1]))


def zoom_overlay(spec: Spectrum, bands, steps: Sequence[Sequence[int]], beat_times, note_times,
                 note_pitch, rows: int, sample_rate: int, channels: int, timing_ms: int,
                 opts, dark_rows: Optional[np.ndarray] = None) -> Overlay:
    """
    Zoomed stretches and run sweeps as lights, for the band and hit patterns (see top).

    ``bands`` are the Pi's (zoom is detected on them); ``steps`` are the lights
    a sweep crosses, one end of the display to the other: each step a list of
    columns lit together (an on light and any virtual columns mirroring it).
    Lights that are always off in the show belong to no step.

    ``dark_rows`` (bool per row, the drop cut): a zoom or sweep starting in a
    drop stays dark for ``zoom_dark_beats``; a sweep's walk starts after that,
    so the drop doesn't eat its first steps.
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
            if span.voices:
                on = follow_voice(spec, span, n, opts.voice_semitones,
                                  opts.voice_hold_beats * period, opts.follow_smooth)
            else:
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

    dark = None if dark_rows is None else np.asarray(dark_rows, dtype=bool)
    delay_s = opts.zoom_dark_beats * period
    run_delay_s = getattr(opts, "sweep_dark_beats", opts.zoom_dark_beats) * period
    run_rows = np.zeros(rows, dtype=bool)
    if opts.sweep_runs and note_times is not None and note_pitch is not None:
        runs = strategies.find_runs(note_times, note_pitch)
        style = getattr(opts, "sweep_style", "walk")
        carry, carry_until = None, -np.inf
        notes_after = np.sort(np.asarray(note_times, dtype=float))
        for run in runs:
            # let go when the next note after the run sounds, or after the hold
            k = int(np.searchsorted(notes_after, run.end + 0.03))
            release = min(run.end + hold, notes_after[k]) if k < notes_after.size else run.end + hold
            release = max(release, run.end + opts.min_on)
            here = (times >= run.start - 1e-9) & (times < release)
            out[here] = 0.0
            window |= here
            run_rows |= here
            t, pitch = np.asarray(run.times), np.asarray(run.pitch)
            first_row = int(np.searchsorted(times, run.start - 1e-9))
            if (dark is not None and run_delay_s > 0 and first_row < rows
                    and starts_dark(dark, first_row)):
                keep = t >= run.start + run_delay_s - 1e-9  # walk from the first note after
                t, pitch = t[keep], pitch[keep]
            if t.size == 0:
                continue
            if style == "pitch":
                pos = run_bands(strategies.Run(run.start, run.end, t, pitch, run.direction), n)
            else:
                start = walk_start(run.direction, n, carry if t[0] <= carry_until else None)
                pos = walk_positions(pitch, n, start)
                carry, carry_until = int(pos[-1]), run.end + period
            ends = list(t[1:]) + [release]
            per_step = np.zeros((rows, n))
            for t0, t1, p in zip(t, ends, pos):
                if style == "fill":                 # everything walked so far stays on
                    lo, hi = sorted((int(pos[0]), int(p)))
                    per_step[(times >= t0 - 1e-9) & (times < release), lo:hi + 1] = 1.0
                else:
                    per_step[(times >= t0 - 1e-9) & (times < t1), p] = 1.0
            for b, cols in enumerate(lights):
                for c in cols:
                    out[here, c] = per_step[here, b]

    off_rows = seconds_to_rows(opts.min_off, sample_rate, timing_ms)
    held = safety.apply(out, seconds_to_rows(hold, sample_rate, timing_ms), off_rows)
    if run_rows.any():                      # a run's steps follow its notes: relay minimum only
        steps_only = safety.apply(out, seconds_to_rows(opts.min_on, sample_rate, timing_ms),
                                  off_rows)
        out = np.where(run_rows[:, None], steps_only, held)
    else:
        out = held
    out[~window] = 0.0
    overlay = Overlay(out, window, spans, runs, run_rows)
    if dark is not None:
        overlay.delay_after_dark(dark, seconds_to_rows(delay_s, sample_rate, timing_ms),
                                 seconds_to_rows(run_delay_s, sample_rate, timing_ms))
    return overlay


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


def loudness_level(spec: Spectrum, smooth_s: float = 1.0) -> np.ndarray:
    """
    0..1 per spectrum frame: how loud this moment is for the song, half its
    rank in the song and half how close it is to the song's loud level (within
    12 dB), as the dynamic hit patterns judge it. Smoothed over ``smooth_s``.
    """
    power = (10.0 ** (spec.db.astype(np.float64) / 10.0)).sum(axis=0)
    width = max(1, int(round(smooth_s / spec.hop)))
    power = np.convolve(power, np.ones(width) / width, mode="same")
    db = 10.0 * np.log10(np.maximum(power, 1e-12))
    loud = float(np.percentile(db, 95))
    return 0.5 * strategies.loudness_rank(db) + 0.5 * np.clip((db - (loud - 12.0)) / 12.0, 0, 1)


def musical_limits(min_on: float, min_off: float, on_beats: float, off_beats: float,
                   beat_period: float) -> Tuple[float, float]:
    """On/off minimums in seconds: the beat-based ones, never below the relay limits."""
    return max(min_on, on_beats * beat_period), max(min_off, off_beats * beat_period)


def band_levels(spec: Spectrum, bands, band_of: Sequence[Optional[int]], active: Sequence[int],
                beat_times, rows: int, sample_rate: int, channels: int, timing_ms: int = 25,
                opts: Optional[BandOptions] = None, dark_frames: Optional[np.ndarray] = None,
                note_times=None, note_pitch=None,
                steps: Optional[Sequence[Sequence[int]]] = None,
                band_cols: Optional[Sequence[int]] = None) -> Tuple[np.ndarray, Overlay]:
    """
    The FFT look on the Pi's bands, calmer, plus the zoom/sweep overlay when
    asked. Returns ([rows, channels] 0/1, the overlay).

    ``band_cols``: the columns that get their band's look (default ``active``),
    e.g. every column with a band, always-off relays included, since LEDs on
    them still show the data; the zoom/sweep overlay stays on ``active``.

    ``dark_frames`` (bool per spectrum frame) forces dark outside the overlay,
    after the relay pass (the drop cut).
    """
    opts = opts or BandOptions()
    out = np.zeros((rows, channels))
    lights = band_lights(band_of, active if band_cols is None else band_cols, len(bands))
    if rows == 0 or not any(lights) or spec.times.size < 3:
        return out, Overlay(out.copy(), np.zeros(rows, dtype=bool), [], [])

    band_db = spec.bands_db(bands)
    level = _pi_level(band_db, opts.sd_low, opts.sd_high)
    times = row_times(rows, sample_rate, timing_ms)
    frame = np.clip(np.searchsorted(spec.times, times), 0, spec.times.size - 1)
    if opts.dynamic:
        # Quiet moments light fewer bands: the FFT judges each band against its own
        # average, so a quiet band blips as much as a loud one. Push every band's
        # level down by how quiet the song is right now (smoothed, so no chatter):
        # in a quiet passage only a band well above its average still lights.
        level = level - opts.quiet_damp * (1.0 - loudness_level(spec))[None, :]
    on = hysteresis_rows(level[:, frame].T, opts.on_above, opts.off_below)
    for b, cols in enumerate(lights):
        for c in cols:
            out[:, c] = on[:, b]

    period = beat_period_of(beat_times)
    dark_rows = None if dark_frames is None else np.asarray(dark_frames, dtype=bool)[frame]
    overlay = zoom_overlay(spec, bands, steps if steps is not None else [[c] for c in active],
                           beat_times, note_times, note_pitch, rows, sample_rate, channels,
                           timing_ms, opts, dark_rows=dark_rows)
    out = overlay.apply(out, active)
    min_on, min_off = musical_limits(opts.min_on, opts.min_off, opts.min_on_beats,
                                     opts.min_off_beats, period)
    out = safety.apply(out, seconds_to_rows(min_on, sample_rate, timing_ms),
                       seconds_to_rows(min_off, sample_rate, timing_ms))
    if opts.repeats != "off":
        order = [s[0] for s in (steps if steps is not None else [[c] for c in active]) if s]
        beat_rows = np.asarray(beat_times, dtype=float) / (timing_ms / 1000.0)
        out, _ = repeats_mod.vary_repeats(out, order, beat_rows, opts.repeats,
                                          opts.repeat_beats, keep=overlay.window)
        out = safety.apply(out, seconds_to_rows(opts.min_on, sample_rate, timing_ms),
                           seconds_to_rows(opts.min_off, sample_rate, timing_ms))
    if dark_rows is not None:
        out = strategies.cut(out, dark_rows & ~overlay.window, seconds_to_rows(min_on, sample_rate, timing_ms),
                             seconds_to_rows(min_off, sample_rate, timing_ms))
    return out, overlay


def onset_flux(spec: Spectrum, bands, floor_db: float = 0.0) -> np.ndarray:
    """Positive spectral flux per Pi band, for onset_bands (``bands = "pi"``)."""
    return spec.bands_flux(bands, floor_db=floor_db)
