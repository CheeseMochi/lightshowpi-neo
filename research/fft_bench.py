#!/usr/bin/env python3
"""
Benchmark the pattern lab's FFT against the Pi's: does the lab compute the same
FFT show for a song as the show itself?

The Pi caches each song's FFT next to it: ``music/.<song>.sync`` (std and mean
rows, then one row of levels per chunk) and ``music/.<song>.cfg`` (the settings
it used, under [fft]). Copy both from the Pi, then:

    python research/fft_bench.py music/WizardsInWinter.m4a \\
        --sync ~/Downloads/.WizardsInWinter.m4a.sync

The lab recomputes the cache with the same settings (read from the .cfg next to
the .sync; SD_low/SD_high, attenuate_pct and decay_factor from --layout, else
defaults.cfg's) and compares the levels, mean and std, the brightness each chunk
gets, and whether each relay is on (> 0.5). Exit status 0 when they match.

What this can't see: the lights on the Pi lag the audio by ``light_delay`` chunks
(it compensates the sound card's delay), and the lab's ``fft`` variant is this
brightness resampled onto the CSV's 25 ms rows.
"""

import argparse
import configparser
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from lspcompose import baseline  # noqa: E402
from lspcompose import layout as layout_mod  # noqa: E402


def sync_settings(sync_path: str) -> dict:
    """The [fft] settings the Pi saved next to its .sync (``.<song>.cfg``), or {}."""
    cfg = sync_path[:-len(".sync")] + ".cfg" if sync_path.endswith(".sync") else ""
    if not cfg or not os.path.isfile(cfg):
        return {}
    parser = configparser.RawConfigParser(allow_no_value=True)
    parser.read(cfg)
    if not parser.has_section("fft"):
        return {}

    def numbers(key, kind):
        values = [kind(x) for x in parser.get("fft", key, fallback="0").split(",") if x.strip()]
        return None if values in ([], [0]) else values

    return {"chunk_size": parser.getint("fft", "chunk_size"),
            "sample_rate": parser.getint("fft", "sample_rate"),
            "num_bins": parser.getint("fft", "num_bins"),
            "min_frequency": parser.getfloat("fft", "min_frequency"),
            "max_frequency": parser.getfloat("fft", "max_frequency"),
            "mapping": numbers("custom_channel_mapping", int),
            "frequencies": numbers("custom_channel_frequencies", float),
            "input_channels": parser.getint("fft", "input_channels", fallback=2)}


def compare(song: str, sync_path: str, fft: layout_mod.FftSettings, channels: int,
            tolerance: float = 1e-4) -> dict:
    """Recompute the cache for ``song`` and compare it with the Pi's ``sync_path``."""
    pi_matrix, pi_mean, pi_std = baseline.read_sync(sync_path)
    matrix, mean, std, sr = baseline.pi_cache(song, channels, fft.chunk_size, fft.mapping,
                                              fft.min_frequency, fft.max_frequency,
                                              fft.frequencies)
    args = (fft.sd_low, fft.sd_high, fft.attenuate_pct, fft.decay_factor)
    rows = min(len(pi_matrix), len(matrix))
    ours_b = baseline.pi_brightness(matrix, mean, std, *args)[:rows]
    pi_b = baseline.pi_brightness(pi_matrix, pi_mean, pi_std, *args)[:rows]

    def gap(a, b):
        a, b = np.nan_to_num(np.asarray(a, dtype=float)), np.nan_to_num(np.asarray(b, dtype=float))
        return float(np.max(np.abs(a - b))) if a.size else 0.0

    result = {
        "sample_rate": sr, "chunks_lab": len(matrix), "chunks_pi": len(pi_matrix),
        "channels_lab": matrix.shape[1], "channels_pi": pi_matrix.shape[1],
        "max_level_diff": gap(matrix[:rows], pi_matrix[:rows]),
        "max_mean_diff": gap(mean, pi_mean), "max_std_diff": gap(std, pi_std),
        "max_brightness_diff": gap(ours_b, pi_b),
        "relay_agreement": float(np.mean((ours_b > 0.5) == (pi_b > 0.5))) if rows else 1.0,
    }
    result["match"] = (result["chunks_lab"] == result["chunks_pi"]
                       and result["channels_lab"] == result["channels_pi"]
                       and max(result["max_level_diff"], result["max_mean_diff"],
                               result["max_std_diff"], result["max_brightness_diff"]) <= tolerance)
    return result


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("song", help="the same audio file the Pi played")
    p.add_argument("--sync", required=True, help="the Pi's .<song>.sync (its .cfg next to it)")
    p.add_argument("--layout", default=None,
                   help="the Pi's saved layout (research/layout.json) for SD_low/SD_high, "
                        "attenuate_pct and decay_factor")
    p.add_argument("--tolerance", type=float, default=1e-4)
    args = p.parse_args(argv)

    pi_layout = layout_mod.load(args.layout) if args.layout else None
    fft = layout_mod.FftSettings(**vars(pi_layout.fft)) if pi_layout and pi_layout.fft \
        else layout_mod.FftSettings()
    saved = sync_settings(args.sync)
    if saved:
        fft.chunk_size, fft.min_frequency, fft.max_frequency = (
            saved["chunk_size"], saved["min_frequency"], saved["max_frequency"])
        fft.mapping, fft.frequencies = saved["mapping"], saved["frequencies"]
        channels = saved["num_bins"]
        print(f"Settings from {os.path.basename(args.sync)[:-5]}.cfg: chunk {fft.chunk_size}, "
              f"{channels} channels, mapping {fft.mapping or 'none'}")
    else:
        channels = pi_layout.base_count if pi_layout else len(baseline.read_sync(args.sync)[1])
        print("No .cfg next to the .sync: using --layout's settings (or defaults.cfg's)")
    r = compare(args.song, args.sync, fft, channels, args.tolerance)
    print(f"chunks: lab {r['chunks_lab']}, Pi {r['chunks_pi']}; "
          f"channels: lab {r['channels_lab']}, Pi {r['channels_pi']}")
    print(f"largest difference: levels {r['max_level_diff']:.2e}, mean {r['max_mean_diff']:.2e}, "
          f"std {r['max_std_diff']:.2e}, brightness {r['max_brightness_diff']:.2e}")
    print(f"relays on/off the same: {100 * r['relay_agreement']:.2f}% of chunks")
    print("MATCH" if r["match"] else "DIFFERENT")
    return 0 if r["match"] else 1


if __name__ == "__main__":
    sys.exit(main())
