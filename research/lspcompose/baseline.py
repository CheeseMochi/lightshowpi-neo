"""
Today's FFT show for the same song, for comparing metrics.

Runs the Pi's own py/fft.py on the same decoded audio with the Pi's settings,
the way the show builds its .sync cache (pi_cache), then the show's brightness
maths with the cached mean/std, what a second play uses (pi_brightness).
research/fft_bench.py checks the result against a .sync from the Pi, and
tests/test_research_fft_bench.py against the engine's own code. Every channel
gets data: always_off/always_on act on the relays at show time, not here. The
result is resampled onto the CSV row grid so metrics compare like for like.
"""

import os
import sys
from typing import Optional, Sequence

import numpy as np

from .timing import row_times

_PY_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "py")


def _pcm16(path: str):
    """Interleaved int16 PCM, sample rate and channel count (audioread, else soundfile)."""
    try:
        import audioread
        with audioread.audio_open(path) as f:
            return np.frombuffer(b"".join(f.read_data()), dtype="<i2"), f.samplerate, f.channels
    except Exception:
        import soundfile
        data, sr = soundfile.read(path, dtype="int16", always_2d=True)
        return data.reshape(-1), sr, data.shape[1]


def _fft_module():
    if _PY_DIR not in sys.path:
        sys.path.insert(0, _PY_DIR)
    import fft
    return fft


def pi_cache(path: str, channels: int, chunk_size: int = 2048,
             mapping: Optional[Sequence[int]] = None, min_frequency: float = 20,
             max_frequency: float = 15000, frequencies: Optional[Sequence[float]] = None):
    """
    The FFT show's ``.sync`` cache for this song, computed as the Pi computes
    it: (matrix [chunks, channels], mean, std, sample_rate). Same decoder
    (audioread), same py/fft.py, ``chunk_size`` frames per chunk, and the 2
    input channels synchronized_lights.setup_audio always passes (fft.py then
    uses every other sample: the left channel of a stereo file). mean/std are
    Lightshow.save_cache's: per channel over the levels above 0, as float32.
    """
    fft = _fft_module()
    pcm, sr, nch = _pcm16(path)
    calc = fft.FFT(chunk_size, sr, channels, min_frequency, max_frequency,
                   list(mapping) if mapping else 0, list(frequencies) if frequencies else 0,
                   2, False)
    step = chunk_size * nch
    rows = [calc.calculate_levels(pcm[i:i + step].tobytes()) for i in range(0, len(pcm), step)]
    matrix = np.array(rows, dtype=np.float64).reshape(len(rows), -1)
    mean = np.empty(matrix.shape[1], dtype="float32")
    std = np.empty(matrix.shape[1], dtype="float32")
    with np.errstate(invalid="ignore", divide="ignore"):
        for pin in range(matrix.shape[1]):
            above = [item for item in matrix[:, pin] if item > 0]
            std[pin] = np.std(above) if above else np.nan      # the Pi: nan (a silent channel)
            mean[pin] = np.mean(above) if above else np.nan
    return matrix, mean.astype(np.float64), std.astype(np.float64), sr


def pi_brightness(matrix: np.ndarray, mean: np.ndarray, std: np.ndarray, sd_low: float = 0.5,
                  sd_high: float = 0.75, attenuate_pct: float = 0.0,
                  decay_factor: float = 0.0) -> np.ndarray:
    """Per-chunk brightness from a cache, as Lightshow.update_lights computes it (auto mode)."""
    with np.errstate(invalid="ignore", divide="ignore"):
        b = (np.asarray(matrix, dtype=float) - mean + std * sd_low) / (std * (sd_low + sd_high))
        b = b * (1.0 - attenuate_pct / 100.0)
    b = np.nan_to_num(np.clip(b, 0.0, 1.0))
    if decay_factor > 0:
        decay = np.zeros(b.shape[1])
        for i in range(b.shape[0]):
            row = b[i]
            decay = np.where(decay <= row, row, decay)
            b[i] = np.where(decay <= row, row, decay)
            decay = np.where(decay - decay_factor > 0, decay - decay_factor, 0)
    return b


def fft_levels(path: str, channels: int, chunk_size: int = 2048,
               mapping: Optional[Sequence[int]] = None, min_frequency: float = 20,
               max_frequency: float = 15000, sd_low: float = 0.5, sd_high: float = 0.75,
               frequencies: Optional[Sequence[float]] = None, attenuate_pct: float = 0.0,
               decay_factor: float = 0.0):
    """Per-chunk brightness (0..1) as the FFT show computes it, plus the sample rate."""
    matrix, mean, std, sr = pi_cache(path, channels, chunk_size, mapping, min_frequency,
                                     max_frequency, frequencies)
    return pi_brightness(matrix, mean, std, sd_low, sd_high, attenuate_pct, decay_factor), sr


def on_csv_grid(levels: np.ndarray, sample_rate: int, chunk_size: int, rows: int,
                timing_ms: int = 25, dead: Sequence[int] = ()) -> np.ndarray:
    """Relay view (0/1) of chunk levels, sampled at each CSV row; dead columns off."""
    chunk_idx = np.minimum((row_times(rows, sample_rate, timing_ms) * sample_rate // chunk_size)
                           .astype(int), len(levels) - 1)
    out = (levels[chunk_idx] > 0.5).astype(float)
    for c in dead:
        out[:, c] = 0.0
    return out


def levels_on_csv_grid(levels: np.ndarray, sample_rate: int, chunk_size: int, rows: int,
                       timing_ms: int = 25, dead: Sequence[int] = ()) -> np.ndarray:
    """Continuous FFT brightness (0..1) sampled at each CSV row; dead columns off."""
    chunk_idx = np.minimum((row_times(rows, sample_rate, timing_ms) * sample_rate // chunk_size)
                           .astype(int), len(levels) - 1)
    out = np.array(levels[chunk_idx], dtype=float)
    for c in dead:
        out[:, c] = 0.0
    return out


def read_sync(path: str):
    """A Pi ``.sync`` cache: (matrix, mean, std). Row 0 is std, row 1 mean (save_cache)."""
    data = np.loadtxt(path, ndmin=2)
    return data[2:], data[1], data[0]
