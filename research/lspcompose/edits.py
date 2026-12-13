"""
Hand-edited sequences from the lab's Edit tab.

Each edit is saved as ``research/edits/<song>/<name>.csv`` (the Pi's CSV
format, integers 0..brightness_range) with ``<name>.json`` beside it (title,
description, the variant it started from). Saving never overwrites a
generated variant: an edit gets its own name, and is then added to the song's
bundle like a built variant, so Compare, ratings and push see it. Bundles are
rebuilt from scratch, so the builder adds the saved edits back afterwards
(:func:`readd`).

Relay checks reuse the composer's own rules (``safety``): a relay channel's ON
runs and OFF gaps must last ``min_on``/``min_off`` (the bundle's relay preset).
"""

import json
import os
import sys
import time
from typing import Dict, Iterable, List, Sequence, Tuple

import numpy as np

from . import bundlefiles, safety
from .timing import seconds_to_rows

HERE = os.path.dirname(os.path.abspath(__file__))
RESEARCH = os.path.dirname(HERE)
EDITS_DIR = os.path.join(RESEARCH, "edits")


class EditError(ValueError):
    """Something the page should show the user."""


def _sequence_select():
    py = os.path.join(os.path.dirname(RESEARCH), "py")
    if py not in sys.path:
        sys.path.insert(0, py)
    import sequence_select
    return sequence_select


def _song_dir(song: str, folder: str) -> str:
    if not song or "/" in song or "\\" in song or song.startswith("."):
        raise EditError(f"bad song name {song!r}")
    return os.path.join(folder, song)


def check_name(name: str, taken: Iterable[str]) -> str:
    """A usable edit name: a valid Pi variant name, not reserved, not one of ``taken``
    (the pattern library's names and the bundle's built variants)."""
    ss = _sequence_select()
    if not ss.is_valid_variant_name(name) or name.lower() in ss.RESERVED:
        raise EditError(f"{name!r} can't be a variant name: use letters, digits, '_' or '-' "
                        "(up to 64, starting with a letter or digit), not fft, csv, rotate or random")
    if name in set(taken):
        raise EditError(f"{name!r} is the name of a built pattern: pick another, so a rebuild "
                        "can't replace your edit")
    return name


# ---------------------------------------------------------------------------
# Values <-> CSV text (integers, exactly what the Pi reads)
# ---------------------------------------------------------------------------

def to_csv_text(values: np.ndarray) -> str:
    values = np.asarray(values)
    return "".join(",".join(map(str, row)) + "\n" for row in values.astype(int).tolist())


def read_values(path: str, brightness_range: int = 255) -> np.ndarray:
    """A sequence CSV as integers (rows, channels), checked like the Pi would."""
    with open(path) as f:
        rows = [line.strip().split(",") for line in f]
    width = len(rows[0]) if rows else 0
    try:
        values = np.array([[float(x) for x in r] for r in rows], dtype=float)
    except ValueError as e:
        raise EditError(f"{os.path.basename(path)}: {e}") from None
    if any(len(r) != width for r in rows) or not width:
        raise EditError(f"{os.path.basename(path)}: rows have different lengths")
    return np.clip(np.rint(values), 0, brightness_range).astype(np.int32)


# ---------------------------------------------------------------------------
# Saved edits
# ---------------------------------------------------------------------------

def list_edits(song: str, folder: str = EDITS_DIR) -> List[dict]:
    d = _song_dir(song, folder)
    if not os.path.isdir(d):
        return []
    out = []
    for entry in sorted(os.listdir(d)):
        stem, ext = os.path.splitext(entry)
        if ext != ".csv" or entry.startswith("."):
            continue
        meta = {}
        try:
            with open(os.path.join(d, stem + ".json")) as f:
                meta = json.load(f)
        except (OSError, ValueError):
            pass
        out.append(dict(meta, name=stem))
    return out


def save(song: str, name: str, values: np.ndarray, meta: Dict[str, object],
         replace: bool = False, folder: str = EDITS_DIR) -> str:
    """Write the edit's CSV and JSON atomically; returns the CSV path."""
    d = _song_dir(song, folder)
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, name + ".csv")
    if os.path.exists(path) and not replace:
        raise EditError(f"you already have an edit called {name!r}: replace it?")
    values = np.asarray(values)
    meta = dict(meta, rows=int(values.shape[0]), channels=int(values.shape[1]),
                saved_at=time.strftime("%Y-%m-%d %H:%M:%S"))
    for target, text in ((path, to_csv_text(values)),
                         (os.path.join(d, name + ".json"), json.dumps(meta, indent=1))):
        tmp = target + ".tmp"
        with open(tmp, "w", newline="\n") as f:
            f.write(text)
        os.replace(tmp, target)
    return path


def load(song: str, name: str, brightness_range: int = 255,
         folder: str = EDITS_DIR) -> Tuple[np.ndarray, dict]:
    d = _song_dir(song, folder)
    path = os.path.join(d, name + ".csv")
    if not os.path.isfile(path):
        raise EditError(f"no edit called {name!r}")
    meta = {}
    try:
        with open(os.path.join(d, name + ".json")) as f:
            meta = json.load(f)
    except (OSError, ValueError):
        pass
    return read_values(path, brightness_range), meta


def add_to_bundle(out: str, song: str, name: str, values: np.ndarray, meta: dict,
                  feats=None) -> dict:
    """Put a saved edit into the bundle (replacing an older copy of the same edit)."""
    manifest = bundlefiles.read_manifest(out)
    rng = manifest.get("brightness_range", 255)
    return bundlefiles.add_variant(
        out, name, np.asarray(values, dtype=float) / rng, meta.get("title") or name,
        meta.get("description") or f"Edited by hand from {meta.get('source') or 'blank'}.",
        recipe={"base": "edit", "source": meta.get("source")}, feats=feats, replace=True)


def readd(out: str, song: str, folder: str = EDITS_DIR, feats=None) -> List[str]:
    """After a rebuild: add every saved edit of ``song`` back. Returns warnings for
    edits that no longer fit (other row or channel count); their files are kept."""
    warnings = []
    manifest = bundlefiles.read_manifest(out)
    built = {v["name"] for v in manifest["variants"]}
    for e in list_edits(song, folder):
        name = e["name"]
        if name in built:
            warnings.append(f"edit {name!r} has the name of a built pattern; not added")
            continue
        try:
            values, meta = load(song, name, manifest.get("brightness_range", 255), folder)
            add_to_bundle(out, song, name, values, meta, feats)
        except (EditError, ValueError) as err:
            warnings.append(f"edit {name!r} not added ({err}); it is kept in "
                            f"{os.path.join(_song_dir(song, folder), name + '.csv')}")
    return warnings


# ---------------------------------------------------------------------------
# Relay checks
# ---------------------------------------------------------------------------

def relay_limits(manifest: dict) -> Tuple[int, int]:
    """(min_on, min_off) in rows, converted as the builder does."""
    sr, timing = manifest["sample_rate"], manifest.get("timing_ms", 25)
    return (seconds_to_rows(manifest["min_on_s"], sr, timing),
            seconds_to_rows(manifest["min_off_s"], sr, timing))


def relay_channels(manifest: dict) -> List[int]:
    """Columns that drive relays (from the Pi layout; all of them without one)."""
    layout = manifest.get("layout") or {}
    groups = layout.get("groups") or []
    if not groups:
        return list(range(manifest["channels"]))
    return sorted({c for g in groups if g.get("kind", "relays") == "relays"
                   for c in g.get("channels", []) if c < manifest["channels"]})


def problems(values: np.ndarray, channels: Sequence[int], min_on: int, min_off: int,
             brightness_range: int = 255) -> List[dict]:
    """Relay-limit violations as spans: {channel, start, end, kind} (rows, end exclusive).
    ``short_on``: an ON run shorter than min_on (except one cut off by the song's end);
    ``short_off``: an OFF gap between two ON runs shorter than min_off."""
    values = np.asarray(values)
    total = values.shape[0]
    out = []
    for c in channels:
        on_runs = safety.runs(values[:, c] > brightness_range / 2)
        for i, (start, end) in enumerate(on_runs):
            if end - start < min_on and end != total:
                out.append({"channel": c, "start": start, "end": end, "kind": "short_on"})
            if i and start - on_runs[i - 1][1] < min_off:
                out.append({"channel": c, "start": on_runs[i - 1][1], "end": start,
                            "kind": "short_off"})
    return out


def fix(values: np.ndarray, channels: Sequence[int], min_on: int, min_off: int,
        brightness_range: int = 255) -> Tuple[np.ndarray, int]:
    """safety.apply on the relay ``channels`` only (they become fully on or off).
    Returns the new values and how many cells switched on or off."""
    values = np.asarray(values)
    out = values.copy()
    channels = list(channels)
    if channels:
        safe = safety.apply(values[:, channels] > brightness_range / 2, min_on, min_off)
        out[:, channels] = np.where(safe > 0.5, brightness_range, 0)
    half = brightness_range / 2
    return out, int(((out > half) != (values > half)).sum())
