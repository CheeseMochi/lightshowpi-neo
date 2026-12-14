"""
The band layer: a semitone spectrogram, the Pi's own frequency bands, and zoom.

The Pi's FFT show (py/fft.py) splits min..max frequency into log-spaced bands
and maps them onto lights (``custom_channel_mapping``; production uses
``1,2,2,3,4,5,4``: 5 bands on 7 lights). The band patterns use the same split
here, so their channels separate the music the way the FFT show does. The
spectrogram is computed once per song at semitone resolution, so any band
edges (the Pi's, or zoomed ones) are a cheap weighted sum.

Zoom: when the music narrows to one or two of the Pi's bands (a piano run on
its own, a solo), those frequencies are re-divided across every band for that
stretch, so the run travels across all the lights instead of flickering one.

numpy only (no librosa), so it runs in CI and tests.
"""

import hashlib
import os
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

import numpy as np

SPECTRUM_VERSION = 1
FMIN, FMAX = 20.0, 15000.0      # the Pi's defaults.cfg min/max_frequency
N_FFT, HOP = 4096, 512          # 10.8 Hz bins at 44.1 kHz; 11.6 ms frames (= the mel frames)
BINS_PER_OCTAVE = 12


@dataclass
class Spectrum:
    times: np.ndarray      # seconds, the centre of each frame
    db: np.ndarray         # [bins, frames] power in dB per log-frequency bin (float32)
    edges: np.ndarray      # Hz, bins + 1 (log-spaced)

    @property
    def hop(self) -> float:
        return float(np.median(np.diff(self.times))) if self.times.size > 1 else HOP / 44100

    def weights(self, lo: float, hi: float) -> np.ndarray:
        """Each bin's overlap with [lo, hi) Hz, as a fraction of the bin (log-frequency)."""
        a, b = np.log(self.edges[:-1]), np.log(self.edges[1:])
        overlap = np.clip(np.minimum(b, np.log(hi)) - np.maximum(a, np.log(lo)), 0, None)
        return overlap / (b - a)

    def bands_power(self, band_edges: Sequence[Tuple[float, float]],
                    frames: Optional[slice] = None) -> np.ndarray:
        """Linear power per band: [bands, frames]."""
        w = np.array([self.weights(lo, hi) for lo, hi in band_edges])
        db = self.db if frames is None else self.db[:, frames]
        return w @ (10.0 ** (db.astype(np.float64) / 10.0))

    def bands_db(self, band_edges, frames: Optional[slice] = None) -> np.ndarray:
        """Power per band in dB: [bands, frames]."""
        return 10.0 * np.log10(np.maximum(self.bands_power(band_edges, frames), 1e-12))

    def bands_flux(self, band_edges, frames: Optional[slice] = None,
                   floor_db: float = 0.0) -> np.ndarray:
        """
        Positive spectral flux per band (dB rises summed over the band's bins).
        ``floor_db`` > 0: bins are floored that far below the song's loud level
        first, so a silent band's noise (whose dB wobbles as much as a loud
        note's) adds nothing.
        """
        db = self.db if frames is None else self.db[:, frames]
        if floor_db > 0:
            ref = float(np.percentile(self.db.max(axis=0), 95))
            db = np.maximum(db, ref - floor_db)
        rise = np.maximum(0.0, np.diff(db.astype(np.float64), axis=1, prepend=db[:, :1]))
        w = np.array([self.weights(lo, hi) for lo, hi in band_edges])
        return w @ rise


def log_edges(lo: float, hi: float, n: int) -> List[Tuple[float, float]]:
    """n log-spaced bands from lo to hi Hz, as fft.py splits min..max frequency."""
    e = lo * (hi / lo) ** (np.arange(n + 1) / n)
    return [(float(a), float(b)) for a, b in zip(e[:-1], e[1:])]


def pi_bands(channels: int, mapping: Optional[Sequence[int]] = None, fmin: float = FMIN,
             fmax: float = FMAX, frequencies: Optional[Sequence[float]] = None
             ) -> Tuple[List[Tuple[float, float]], List[int]]:
    """
    The Pi's bands and which band each base channel shows, as py/fft.py does:
    with a custom mapping of the right length there are max(mapping) bands and
    channel c shows band mapping[c] - 1; otherwise one band per channel.
    ``frequencies`` (custom_channel_frequencies) replaces the edges when it has
    at least bands + 1 values, as on the Pi.
    """
    custom = bool(mapping) and len(mapping) == channels
    n = max(mapping) if custom else channels
    if frequencies and len(frequencies) >= n + 1:
        e = np.asarray(frequencies[:n + 1], dtype=float)
    else:
        # fft.py steps by 10 ** (0.3 * octaves per band) (~2 ** octaves), so its top
        # edge lands a little under max_frequency; match it exactly
        step = 10 ** (0.3 * np.log2(fmax / fmin) / n)
        e = fmin * step ** np.arange(n + 1)
    bands = [(float(x), float(y)) for x, y in zip(e[:-1], e[1:])]
    return bands, ([int(m) - 1 for m in mapping] if custom else list(range(channels)))


def _hz_to_mel(hz):
    """Slaney mel scale (librosa's default): linear to 1 kHz, log above."""
    hz = np.asarray(hz, dtype=float)
    lin = hz / (200.0 / 3)
    return np.where(hz >= 1000.0, 15.0 + np.log(np.maximum(hz, 1e-9) / 1000.0) / (np.log(6.4) / 27),
                    lin)


def _mel_to_hz(mel):
    mel = np.asarray(mel, dtype=float)
    return np.where(mel >= 15.0, 1000.0 * np.exp((np.log(6.4) / 27) * (mel - 15.0)),
                    mel * (200.0 / 3))


def mel_centres(n_mels: int, sample_rate: int, fmax: float = FMAX) -> np.ndarray:
    """Centre (Hz) of each bin of librosa's melspectrogram(n_mels, fmin=0,
    fmax=min(fmax, sr/2)), as audio.analyze computes the mel features."""
    top = _hz_to_mel(min(fmax, sample_rate / 2))
    return _mel_to_hz(np.linspace(0.0, float(top), n_mels + 2))[1:-1]


def mel_groups(n_mels: int, sample_rate: int,
               bands: Sequence[Tuple[float, float]]) -> List[List[int]]:
    """
    The mel bins in each band (by bin centre), low to high, so mel features
    split the music at the Pi's band edges. A band too narrow to hold a centre
    gets its nearest bin.
    """
    centres = mel_centres(n_mels, sample_rate)
    out = []
    for lo, hi in bands:
        idx = np.flatnonzero((centres >= lo) & (centres < hi))
        if idx.size == 0:
            idx = np.array([int(np.argmin(np.abs(np.log(centres + 1e-9) - np.log(np.sqrt(lo * hi)))))])
        out.append([int(i) for i in idx])
    return out


def song_range(spec: "Spectrum", low_q: float = 0.03, high_q: float = 0.97,
               within_db: float = 30.0, alive_db: float = 35.0) -> Tuple[float, float]:
    """
    The song's own range (Hz): where its notes are in play. A bin is in play in
    a frame when it's within ``within_db`` of that frame's loudest bin (frames
    within ``alive_db`` of the song's loud level, quiet passages included); the
    range spans ``low_q``..``high_q`` of all in-play bins.
    """
    top = spec.db.max(axis=0)
    alive = top >= np.percentile(top, 95) - alive_db
    if not alive.any():
        return FMIN, FMAX
    rel = spec.db[:, alive] - top[alive]
    occ = (rel > -within_db).sum(axis=1).astype(float)
    cum = np.cumsum(occ) / max(occ.sum(), 1.0)
    centres = np.sqrt(spec.edges[:-1] * spec.edges[1:])
    lo = float(centres[min(np.searchsorted(cum, low_q), centres.size - 1)])
    hi = float(centres[min(np.searchsorted(cum, high_q), centres.size - 1)])
    return max(lo, FMIN), min(max(hi, lo * 4), FMAX)


def song_bands(spec: "Spectrum", n: int) -> List[Tuple[float, float]]:
    """n log-spaced bands over the song's own range (song_range), low to high."""
    return log_edges(*song_range(spec), n)


def _weight_matrix(freqs: np.ndarray, edges: np.ndarray) -> np.ndarray:
    """[bins, fft bins]: how much of each FFT bin's power falls in each log bin.

    An FFT bin covers freq +- df/2 (linear); its power is split by overlap, so
    low log bins narrower than one FFT bin share it instead of being empty, and
    every FFT bin inside the range is counted exactly once.
    """
    df = freqs[1] - freqs[0]
    a, b = freqs - df / 2, freqs + df / 2
    lo, hi = edges[:-1, None], edges[1:, None]
    overlap = np.clip(np.minimum(b[None, :], hi) - np.maximum(a[None, :], lo), 0, None)
    return (overlap / df).astype(np.float32)


def compute(samples: np.ndarray, sample_rate: int, fmin: float = FMIN, fmax: float = FMAX,
            n_fft: int = N_FFT, hop: int = HOP) -> Spectrum:
    """Semitone spectrogram of mono float samples (hann window, centred frames)."""
    fmax = min(fmax, sample_rate / 2 * 0.999)
    nb = int(np.ceil(BINS_PER_OCTAVE * np.log2(fmax / fmin)))
    edges = fmin * 2.0 ** (np.arange(nb + 1) / BINS_PER_OCTAVE)
    edges[-1] = min(edges[-1], sample_rate / 2)
    y = np.pad(np.asarray(samples, dtype=np.float32), n_fft // 2, mode="reflect")
    frames = max(1, 1 + (y.size - n_fft) // hop)
    window = np.hanning(n_fft).astype(np.float32)
    freqs = np.fft.rfftfreq(n_fft, 1.0 / sample_rate)
    w = _weight_matrix(freqs, edges)
    out = np.empty((nb, frames), dtype=np.float32)
    block = 512
    for f0 in range(0, frames, block):
        idx = np.arange(f0, min(frames, f0 + block))
        segs = np.lib.stride_tricks.sliding_window_view(y, n_fft)[idx * hop] * window
        power = np.abs(np.fft.rfft(segs, axis=1)) ** 2
        out[:, idx] = 10.0 * np.log10(np.maximum(w @ power.T.astype(np.float32), 1e-12))
    times = np.arange(frames) * hop / sample_rate
    return Spectrum(times, out, edges)


def compute_cached(path: str, samples: np.ndarray, sample_rate: int, cache_dir: str) -> Spectrum:
    """compute() with an .npz cache keyed by file hash and SPECTRUM_VERSION."""
    os.makedirs(cache_dir, exist_ok=True)
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    cache = os.path.join(cache_dir, f"spectrum-{h.hexdigest()}-v{SPECTRUM_VERSION}.npz")
    if os.path.exists(cache):
        d = np.load(cache)
        return Spectrum(d["times"], d["db"].astype(np.float32), d["edges"])
    spec = compute(samples, sample_rate)
    np.savez_compressed(cache, times=spec.times, db=spec.db.astype(np.float16), edges=spec.edges)
    return spec


# ---------------------------------------------------------------------------
# Zoom: find stretches where the music sits in one or two of the Pi's bands
# ---------------------------------------------------------------------------

@dataclass
class ZoomOptions:
    max_bands: int = 2          # narrow = the music fits in this many of the Pi's bands
    margin: float = 1.0         # ...and every other band is this many std below the top one
    min_seconds: float = 2.0    # shortest zoomed stretch
    smooth: float = 0.5         # seconds of smoothing before judging (no flip-flopping)
    bridge: float = 0.75        # merge narrow stretches less than this far apart (s)
    quiet_db: float = 35.0      # never zoom near-silence (dB below the song's loud level)
    min_semitones: float = 12.0  # zoomed range is at least this wide
    notes_below_hz: float = 4200.0  # judge only bands centred below this (the top of a piano):
                                    # above it is harmonics and cymbals, not notes
    bassless_db: float = 0.0    # also zoom where the bass drops out (everything under
                                # bassless_hz this many dB under the loudest band), however many
                                # bands the rest use: a cappella voices, a solo over bells (0 = off)
    bassless_hz: float = 75.0   # "bass" = kick, beatbox and bass guitar (the Pi's lowest band),
                                # judged the same whatever the bands, so a bass singer isn't it
    lowest_hz: float = 200.0    # don't zoom stretches carried by the bass alone (narrow bands
                                # centred below this): that's drums and bass, not a run


@dataclass
class ZoomSpan:
    start: float                # seconds (snapped to a beat when one is close)
    end: float
    bands: Tuple[int, int]      # the Pi bands (first, last) the music sat in
    lo_hz: float                # the zoomed range, spread over every band
    hi_hz: float
    voices: bool = False        # found because the bass dropped out (bassless_db), not narrow:
                                # followed calmer (bandshow.zoom_overlay)

    def edges(self, n: int) -> List[Tuple[float, float]]:
        return log_edges(self.lo_hz, self.hi_hz, n)


def _smooth_rows(x: np.ndarray, width: int) -> np.ndarray:
    if width <= 1:
        return x
    k = np.ones(width) / width
    return np.array([np.convolve(r, k, mode="same") for r in x])


def _runs(mask: np.ndarray) -> List[Tuple[int, int]]:
    padded = np.concatenate([[False], np.asarray(mask, dtype=bool), [False]])
    e = np.flatnonzero(padded[1:] != padded[:-1])
    return list(zip(e[0::2].tolist(), e[1::2].tolist()))


def _snap(t: float, beats: np.ndarray, reach: float) -> float:
    if beats.size == 0:
        return t
    j = int(np.argmin(np.abs(beats - t)))
    return float(beats[j]) if abs(beats[j] - t) <= reach else t


def narrow_frames(spec: Spectrum, bands: List[Tuple[float, float]],
                  opts: ZoomOptions) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """
    Per frame: is the music narrow, which bands (first, last) carry it, and is
    it zoomable only because the bass dropped out (voices).

    Each band is scored like the FFT show does: its level against its own
    song-wide mean and spread (z). A frame is narrow when the bands within
    ``margin`` of the top band are at most ``max_bands`` adjacent bands and
    the frame isn't near-silent.
    """
    width = max(1, int(round(opts.smooth / spec.hop)))
    judged = [b for b in bands if np.sqrt(b[0] * b[1]) < opts.notes_below_hz] or list(bands)
    power = _smooth_rows(spec.bands_power(judged), width)
    db = 10 * np.log10(np.maximum(power, 1e-12))
    z = (db - db.mean(axis=1, keepdims=True)) / (db.std(axis=1, keepdims=True) + 1e-9)
    total = 10 * np.log10(np.maximum(power.sum(axis=0), 1e-12))
    loud = total >= np.percentile(total, 95) - opts.quiet_db
    active = z >= z.max(axis=0, keepdims=True) - opts.margin
    first = active.argmax(axis=0)
    last = active.shape[0] - 1 - active[::-1].argmax(axis=0)
    contiguous = active.sum(axis=0) == last - first + 1
    narrow = loud & contiguous & (last - first + 1 <= opts.max_bands)
    voices = np.zeros_like(narrow)
    if opts.bassless_db > 0:
        sub = _smooth_rows(spec.bands_power([(FMIN, opts.bassless_hz)]), width)[0]
        sub_db = 10 * np.log10(np.maximum(sub, 1e-12))
        voices = loud & (db.max(axis=0) - sub_db >= opts.bassless_db) & ~narrow
        narrow = narrow | voices
    return narrow, first, last, voices


def find_zoom_spans(spec: Spectrum, bands: List[Tuple[float, float]], beat_times=(),
                    opts: Optional[ZoomOptions] = None) -> List[ZoomSpan]:
    """
    Stretches where the music narrows to at most ``max_bands`` of the Pi's
    bands, and the frequency range to spread over every band for each.

    The range follows where the loudest note goes (5th..95th percentile of the
    per-frame peak inside the narrow bands), so a scale run's notes land on
    different lights; it's at least ``min_semitones`` wide.
    """
    opts = opts or ZoomOptions()
    if len(bands) < 2 or spec.times.size < 3:
        return []
    narrow, first, last, voice_frames = narrow_frames(spec, bands, opts)
    hop = spec.hop
    gap = int(round(opts.bridge / hop))
    runs = _runs(narrow)
    merged: List[List[int]] = []
    for s, e in runs:
        if merged and s - merged[-1][1] <= gap:
            merged[-1][1] = e
        else:
            merged.append([s, e])
    beats = np.asarray(beat_times, dtype=float)
    period = float(np.median(np.diff(beats))) if beats.size > 1 else 0.5
    centres = np.sqrt(spec.edges[:-1] * spec.edges[1:])
    spans = []
    for s, e in merged:
        if (e - s) * hop < opts.min_seconds:
            continue
        inside = narrow[s:e]
        # the bands the music sat in for most of the stretch
        used = np.zeros(len(bands))
        for f, l in zip(first[s:e][inside], last[s:e][inside]):
            used[f:l + 1] += 1
        keep = np.flatnonzero(used >= 0.2 * inside.sum())
        b0, b1 = int(keep.min()), int(keep.max())
        lo, hi = bands[b0][0], bands[b1][1]
        if np.sqrt(lo * hi) < opts.lowest_hz:
            continue
        sel = (centres >= lo) & (centres < hi)
        peaks = centres[sel][np.argmax(spec.db[sel, s:e], axis=0)]
        p_lo, p_hi = np.percentile(np.log2(peaks), [5, 95])
        p_lo, p_hi = p_lo - 1 / 12, p_hi + 1 / 12          # half a semitone either side of the bins
        need = opts.min_semitones / 12
        if p_hi - p_lo < need:
            mid = (p_hi + p_lo) / 2
            p_lo, p_hi = mid - need / 2, mid + need / 2
        start = _snap(float(spec.times[s]), beats, period / 2)
        end = _snap(float(spec.times[min(e, spec.times.size - 1)]), beats, period / 2)
        if end - start >= opts.min_seconds * 0.75:
            spans.append(ZoomSpan(start, end, (b0, b1), float(2 ** p_lo), float(2 ** p_hi),
                                  voices=bool(voice_frames[s:e].mean() > 0.5)))
    return spans
