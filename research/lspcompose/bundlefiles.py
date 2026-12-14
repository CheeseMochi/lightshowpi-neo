"""
A bundle's files on disk: one variant's CSVs and links, the preview page, and
adding a variant to a bundle that already exists (the lab's CSV editor).

Layout of ``<out_dir>/<song>/``::

    manifest.json
    preview.html
    audio/full.wav, audio/clip.wav
    full/<variant>/full.csv  (+ full.wav -> ../../audio/full.wav)
    clip/<variant>/clip.csv  (+ clip.wav -> ../../audio/clip.wav)

The clip CSV is rows ``k .. k + clip_rows`` of the full one, where ``k`` is
the clip's first row; ``manifest["clip_start_s"]`` is ``k * N / sr``.
"""

import json
import os
from typing import Dict, List, Optional

import numpy as np

from . import csvio, metrics, preview
from .preview import spans_by_channel
from .timing import frames_per_row

PARTS = ("full", "clip")


def link(target_rel: str, link_path: str) -> None:
    """A relative symlink, replacing whatever is there."""
    if os.path.lexists(link_path):
        os.remove(link_path)
    os.symlink(target_rel, link_path)


def write_variant_files(out: str, name: str, parts: Dict[str, np.ndarray],
                        brightness_range: int) -> None:
    """Write ``full/<name>/full.csv`` and ``clip/<name>/clip.csv`` with their wav links."""
    for part, lv in parts.items():
        d = os.path.join(out, part, name)
        os.makedirs(d)
        link(os.path.join("..", "..", "audio", f"{part}.wav"), os.path.join(d, f"{part}.wav"))
        csvio.write_csv(lv, os.path.join(d, f"{part}.csv"), brightness_range)


def subtitle(manifest: dict, variant_count: int, tempo: Optional[float] = None) -> str:
    """The line under the preview page's title (``tempo``: the unrounded BPM, if known)."""
    start = manifest["clip_start_s"]
    tempo = manifest["tempo_bpm"] if tempo is None else tempo
    fft = (manifest.get("fft") or {}).get("summary")
    return (f"{variant_count} variants · {fft or str(manifest['channels']) + ' channels'} · "
            f"{tempo:.0f} BPM · "
            f"clip {start:.0f}-{start + manifest['clip_seconds']:.0f} s · light_delay not applied")


def write_preview_page(out: str, stem: str, manifest: dict, summary: List[dict],
                       tempo: Optional[float] = None) -> None:
    """preview.html for the bundle; ``summary`` in the manifest's variant order (the
    lab's LED panel finds the variant by its button's position)."""
    dead = [c + 1 in manifest["dead_1based"] for c in range(manifest["channels"])]
    preview.write_bundle_preview(
        os.path.join(out, "preview.html"), stem, subtitle(manifest, len(summary), tempo),
        {"clip": "audio/clip.wav", "full": "audio/full.wav"}, dead, summary,
        lights=manifest.get("lights"))


def read_manifest(out: str) -> dict:
    with open(os.path.join(out, "manifest.json")) as f:
        return json.load(f)


def write_manifest(out: str, manifest: dict) -> None:
    tmp = os.path.join(out, "manifest.json.tmp")
    with open(tmp, "w") as f:
        json.dump(manifest, f, indent=2, default=float)
    os.replace(tmp, os.path.join(out, "manifest.json"))


def clip_rows(out: str, manifest: dict) -> tuple:
    """(first row, row count) of the bundle's clip, from an existing clip CSV."""
    sr, timing = manifest["sample_rate"], manifest.get("timing_ms", 25)
    k = int(round(manifest["clip_start_s"] * sr / frames_per_row(sr, timing)))
    for v in manifest["variants"]:
        path = os.path.join(out, "clip", v["name"], "clip.csv")
        if os.path.isfile(path):
            with open(path) as f:
                return k, sum(1 for _ in f)
    raise ValueError(f"{out} has no clip CSV to measure the clip from")


def summary_from_disk(out: str, manifest: dict) -> List[dict]:
    """The preview page's variant list, read back from every variant's CSVs."""
    sr, timing = manifest["sample_rate"], manifest.get("timing_ms", 25)
    rng = manifest.get("brightness_range", 255)
    summary = []
    for v in manifest["variants"]:
        spans = {}
        for part in PARTS:
            levels = csvio.read_csv(os.path.join(out, part, v["name"], f"{part}.csv"), rng)
            spans[part] = spans_by_channel(levels, sr, timing)
        summary.append({"name": v["name"], "title": v.get("title", v["name"]),
                        "description": v.get("description", ""), "labels": v.get("labels"),
                        "recipe": v.get("recipe"), "metrics": {"full": v.get("metrics", {})},
                        "spans": spans})
    return summary


def add_variant(out: str, name: str, levels: np.ndarray, title: str, description: str = "",
                recipe: Optional[dict] = None, feats=None, replace: bool = False) -> dict:
    """
    Add one variant (levels 0..1, [rows, channels]) to an existing bundle: its CSVs,
    its manifest entry (appended, or in place when replacing) and a new preview page.

    ``feats`` (audio.Features) gives it the same metrics as the built variants.
    Returns the manifest.
    """
    import shutil
    manifest = read_manifest(out)
    levels = np.asarray(levels, dtype=float)
    rows = int(round(manifest["duration_s"] * manifest["sample_rate"]
                     / frames_per_row(manifest["sample_rate"], manifest.get("timing_ms", 25))))
    if levels.ndim != 2 or levels.shape[1] != manifest["channels"]:
        raise ValueError(f"{name}: {levels.shape[1] if levels.ndim == 2 else '?'} channels, "
                         f"the bundle has {manifest['channels']}")
    if levels.shape[0] != rows:
        raise ValueError(f"{name}: {levels.shape[0]} rows, the bundle's song has {rows}")
    names = [v["name"] for v in manifest["variants"]]
    if name in names and not replace:
        raise ValueError(f"{name} is already in this bundle")
    k, count = clip_rows(out, manifest)
    for part in PARTS:
        shutil.rmtree(os.path.join(out, part, name), ignore_errors=True)
    write_variant_files(out, name, {"full": levels, "clip": levels[k:k + count]},
                        manifest.get("brightness_range", 255))
    m = {}
    if feats is not None:
        m = metrics.summarize(levels, manifest["sample_rate"], feats.beat_times,
                              feats.energy_times, feats.energy_db, manifest.get("timing_ms", 25),
                              manifest["min_on_s"], manifest["min_off_s"])
    entry = {"name": name, "title": title or name, "description": description, "labels": None,
             "recipe": recipe or {"base": "edit"}, "metrics": m}
    if name in names:
        manifest["variants"][names.index(name)] = entry
    else:
        manifest["variants"].append(entry)
    write_manifest(out, manifest)
    write_preview_page(out, os.path.basename(os.path.normpath(out)), manifest,
                       summary_from_disk(out, manifest))
    return manifest
