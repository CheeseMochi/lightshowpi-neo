"""
The show variants a bundle contains: patterns (a base strategy plus options)
and mixes (a pattern per light source or channel group).

Patterns are data: research/patterns.toml holds the built-in ones and
research/patterns.local.toml (git-ignored) Steve's own tweaks and additions,
so iterating on a look means editing options, not code. Each builder gets a
Context and returns [rows, channels] levels in 0..1 for the whole song;
bundle.py cuts the clip out of that, so clips keep musical context.
"""

import copy
import dataclasses
import os
import re
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np

from . import bandshow, spectrum, strategies
from . import repeats as repeats_mod
from .bandshow import BandOptions
from .strategies import ChaseOptions, Layout, OnsetOptions

try:                                    # Python 3.11+
    import tomllib
except ImportError:                     # pragma: no cover - 3.10 and older
    tomllib = None

RESEARCH_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILTIN_FILE = os.path.join(RESEARCH_DIR, "patterns.toml")
LOCAL_FILE = os.path.join(RESEARCH_DIR, "patterns.local.toml")
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")   # = sequence_select.VARIANT_RE


class PatternError(ValueError):
    """A pattern or mix definition that can't be used (message says why)."""


@dataclass
class Context:
    feats: object            # audio.Features
    rows: int
    sample_rate: int
    layout: Layout
    timing_ms: int
    min_on: float
    min_off: float
    fft_levels: np.ndarray   # today's FFT brightness on the CSV grid (0..1), dead columns off
    stems: Optional[object] = None   # stems.StemFeatures, when Demucs ran
    labels: Dict[str, List[str]] = field(default_factory=dict)  # variant -> label per channel
    order: Optional[List[int]] = None   # 0-based channels from one end of the display to the other
    extra: Dict[str, dict] = field(default_factory=dict)        # variant -> extra metrics
    spectrum: Optional[object] = None   # spectrum.Spectrum (semitone spectrogram) for band patterns
    pi_bands: Optional[List[Tuple[float, float]]] = None   # the Pi's FFT bands (Hz), low to high
    band_of: Optional[List[Optional[int]]] = None   # per column: which Pi band it shows (None: none)
    steps: Optional[List[List[int]]] = None   # sweep steps, one end of the display to the other:
                                              # a base column + the virtual columns mirroring it
    cache: Dict[object, object] = field(default_factory=dict)   # per-song work shared by variants


@dataclass
class Variant:
    name: str
    title: str
    description: str
    build: Callable[[Context], np.ndarray]
    needs_stems: bool = False
    spec: dict = field(default_factory=dict)   # what built it, for manifest.json


# ---------------------------------------------------------------------------
# Base strategies: options they accept and how they render
# ---------------------------------------------------------------------------

RELAY_KEYS = ("min_on", "min_off")


def _fields(cls, *drop):
    return {f.name: f for f in dataclasses.fields(cls) if f.name not in drop}


def _with_relays(ctx: Context, opts: dict) -> Tuple[float, float]:
    return float(opts.get("min_on", ctx.min_on)), float(opts.get("min_off", ctx.min_off))


def _onset_options(ctx: Context, opts: dict, **force) -> OnsetOptions:
    on, off = _with_relays(ctx, opts)
    kw = {k: v for k, v in opts.items() if k not in RELAY_KEYS}
    kw.update(force)
    return OnsetOptions(min_on=on, min_off=off, **kw)


def _chase_options(ctx: Context, opts: dict) -> ChaseOptions:
    on, off = _with_relays(ctx, opts)
    kw = {k: v for k, v in opts.items() if k not in RELAY_KEYS + ("every_beats",)}
    return ChaseOptions(min_on=on, min_off=off, **kw)


def _b_fft(ctx, opts, name):
    return ctx.fft_levels


def _b_fft_safe(ctx, opts, name):
    on, off = _with_relays(ctx, opts)
    return strategies.fft_safe(ctx.fft_levels, ctx.sample_rate, ctx.timing_ms, on, off,
                               on_above=float(opts.get("on_above", 0.6)),
                               off_below=float(opts.get("off_below", 0.4)))


def _need_bands(ctx, name):
    if ctx.spectrum is None or not ctx.pi_bands or ctx.band_of is None:
        raise PatternError(f"{name}: needs the band spectrum (bundle.py computes it)")


BAND_RANGES = ("pi", "song")


def _bands(ctx, o, name) -> List[Tuple[float, float]]:
    """The bands a band/hit pattern uses: the Pi's, or as many over the song's own range."""
    if o.band_range not in BAND_RANGES:
        raise PatternError(f"{name}: band_range must be one of {', '.join(BAND_RANGES)}")
    if o.band_range == "pi":
        return ctx.pi_bands
    key = ("song_bands", len(ctx.pi_bands))
    if key not in ctx.cache:
        ctx.cache[key] = spectrum.song_bands(ctx.spectrum, len(ctx.pi_bands))
    bands = ctx.cache[key]
    ctx.extra.setdefault(name, {})["band_edges_hz"] = [round(bands[0][0])] + [round(b[1]) for b in bands]
    return bands


def _steps(ctx) -> List[List[int]]:
    """The lights a zoom or sweep crosses, in order: on (active) lights only."""
    active = set(ctx.layout.active)
    steps = ctx.steps or [[c] for c in (ctx.order or ctx.layout.active)]
    return [s for s in ([c for c in step if c in active] for step in steps) if s]


def _notes(f):
    """Note onsets (snapped onto the audio's own onsets) and pitches, for run sweeps."""
    return (bandshow.snap_notes(getattr(f, "note_times", None), getattr(f, "onset_times", None)),
            getattr(f, "note_pitch", None))


def _b_onset(ctx, opts, name):
    f = ctx.feats
    o = _onset_options(ctx, opts)
    if o.bands not in BAND_MODES:
        raise PatternError(f"{name}: bands must be one of {', '.join(BAND_MODES)}")
    if (o.zoom or o.sweep_runs) and o.bands != "pi":
        raise PatternError(f"{name}: zoom and sweep_runs need bands = \"pi\"")
    if o.sweep_style not in bandshow.SWEEP_STYLES:
        raise PatternError(f"{name}: sweep_style must be one of {', '.join(bandshow.SWEEP_STYLES)}")
    if o.hits not in ("band", "song"):
        raise PatternError(f"{name}: hits must be \"band\" or \"song\"")
    if o.repeats not in repeats_mod.STYLES:
        raise PatternError(f"{name}: repeats must be one of {', '.join(repeats_mod.STYLES)}")
    levels = _onset_levels(ctx, o, name)
    if o.flash_starts and o.drop_db is not None:
        bp = bandshow.beat_period_of(f.beat_times)
        dark = strategies.dark_frames(f.mel_db, f.mel_times, o.drop_db, o.drop_sustain,
                                      o.drop_window, o.quiet_db, momentary_s=max(0.3, bp))
        times = strategies.row_times(ctx.rows, ctx.sample_rate, ctx.timing_ms)
        flash = strategies.start_flashes(dark, f.mel_times, getattr(f, "onset_times", None),
                                         times, max(o.min_on, 0.5 * bp))
        levels = levels.copy()
        lit = sorted(set(ctx.layout.active) | set(_band_cols(ctx) if ctx.band_of else []))
        levels[np.ix_(flash, lit)] = 1.0
        levels = strategies.relay_safe(levels, ctx.sample_rate, ctx.timing_ms, o.min_on, o.min_off)
    return levels


# "mel": the mel features split at the Pi's band edges, lit through its channel mapping
# (one even mel slice per light without the Pi's bands); "mel_even": one even mel slice
# per light whatever the mapping (the look before 2026-12-14); "pi": the semitone spectrum
BAND_MODES = ("mel", "mel_even", "pi")


def _band_cols(ctx) -> List[int]:
    """
    Columns that show their FFT band: every column with one, the Pi's
    always-off relays included (overrides act on the relays at show time, and
    LEDs on those channels still show the data). Only --dead columns have none.
    """
    return [c for c in range(ctx.layout.channels)
            if c < len(ctx.band_of) and ctx.band_of[c] is not None]


def _onset_per_band(ctx, o, flux, flux_times, n_bands, keep_rows=None):
    """
    Hits per band, scheduled with one column per band, then copied to every
    light showing that band: lights that share a band (custom_channel_mapping)
    always fire together, as on the Pi. Bands without a lit light drop out, so
    "at most half fire per beat" counts the bands in play. Lights here are every
    column with a band (_band_cols), always-off relays included.
    """
    f = ctx.feats
    cols = bandshow.band_lights(ctx.band_of, _band_cols(ctx), n_bands)
    live = [b for b in range(n_bands) if cols[b]]
    out = np.zeros((ctx.rows, ctx.layout.channels))
    if not live:
        return out
    per_band = strategies.onset_bands(
        f.mel_times, f.mel_db, f.beat_times, f.energy_times, f.energy_db, ctx.rows,
        ctx.sample_rate, strategies.Layout(len(live)), ctx.timing_ms, o,
        flux=np.asarray(flux)[live], flux_times=flux_times,
        band_cols=[[i] for i in range(len(live))], keep_rows=keep_rows)
    for i, b in enumerate(live):
        out[:, cols[b]] = per_band[:, [i]]
    return out


def _onset_levels(ctx, o, name):
    f = ctx.feats
    if o.bands == "mel" and ctx.pi_bands and ctx.band_of is not None:
        groups = spectrum.mel_groups(f.mel_db.shape[0], ctx.sample_rate, ctx.pi_bands)
        return _onset_per_band(ctx, o, strategies.group_flux(f.mel_db, groups), f.mel_times,
                               len(groups))
    if o.bands in ("mel", "mel_even"):
        return strategies.onset_bands(f.mel_times, f.mel_db, f.beat_times, f.energy_times,
                                      f.energy_db, ctx.rows, ctx.sample_rate, ctx.layout,
                                      ctx.timing_ms, o)
    _need_bands(ctx, name)
    active = ctx.layout.active
    dark = None
    if o.drop_db is not None and (o.zoom or o.sweep_runs):
        bp = bandshow.beat_period_of(f.beat_times)
        times = strategies.row_times(ctx.rows, ctx.sample_rate, ctx.timing_ms)
        dark = strategies.drop_dark_rows(f.mel_db, f.mel_times, times, o, bp)
    bands = _bands(ctx, o, name)
    overlay = bandshow.zoom_overlay(ctx.spectrum, bands, _steps(ctx), f.beat_times,
                                    *_notes(f), ctx.rows, ctx.sample_rate, ctx.layout.channels,
                                    ctx.timing_ms, o, dark_rows=dark)
    ctx.extra[name] = {**ctx.extra.get(name, {}), **overlay.extra()}
    levels = _onset_per_band(ctx, o, bandshow.onset_flux(ctx.spectrum, bands, o.flux_floor_db),
                             ctx.spectrum.times, len(bands), keep_rows=overlay.window)
    if not overlay.window.any():
        return levels
    return strategies.relay_safe(overlay.apply(levels, active), ctx.sample_rate, ctx.timing_ms,
                                 o.min_on, o.min_off)


def _band_options(ctx, opts) -> BandOptions:
    on, off = _with_relays(ctx, opts)
    kw = {k: v for k, v in opts.items() if k not in RELAY_KEYS}
    return BandOptions(min_on=on, min_off=off, **kw)


def _b_bands(ctx, opts, name):
    _need_bands(ctx, name)
    o = _band_options(ctx, opts)
    if o.sweep_style not in bandshow.SWEEP_STYLES:
        raise PatternError(f"{name}: sweep_style must be one of {', '.join(bandshow.SWEEP_STYLES)}")
    if o.repeats not in repeats_mod.STYLES:
        raise PatternError(f"{name}: repeats must be one of {', '.join(repeats_mod.STYLES)}")
    f = ctx.feats
    dark = None
    if o.drop_db is not None:
        bp = bandshow.beat_period_of(f.beat_times)
        dark_mel = strategies.dark_frames(f.mel_db, f.mel_times, o.drop_db, quiet_db=o.quiet_db,
                                          momentary_s=max(0.3, bp))
        dark = np.interp(ctx.spectrum.times, f.mel_times, dark_mel.astype(float)) > 0.5
    levels, overlay = bandshow.band_levels(ctx.spectrum, _bands(ctx, o, name), ctx.band_of,
                                           ctx.layout.active, f.beat_times, ctx.rows,
                                           ctx.sample_rate, ctx.layout.channels, ctx.timing_ms, o,
                                           dark_frames=dark, note_times=_notes(f)[0],
                                           note_pitch=_notes(f)[1], steps=_steps(ctx),
                                           band_cols=_band_cols(ctx))
    ctx.extra[name] = {**ctx.extra.get(name, {}), **overlay.extra()}
    return levels


def _b_runs(ctx, opts, name):
    drop_db = float(opts.get("drop_db") or 10.0)
    levels, n = strategies.onset_runs(
        ctx.feats, ctx.rows, ctx.sample_rate, ctx.layout, ctx.timing_ms,
        _onset_options(ctx, opts, dynamic=True, drop_db=drop_db), order=ctx.order,
        drop_db=drop_db)
    ctx.extra[name] = {"scale_runs": float(n)}
    return levels


def _b_stems(ctx, opts, name):
    from . import stems as stems_mod
    on, off = _with_relays(ctx, opts)
    levels, assignment = stems_mod.stems_show(
        ctx.stems, ctx.feats.mel_db, ctx.feats.mel_times, ctx.feats.beat_times, ctx.rows,
        ctx.sample_rate, ctx.layout, ctx.timing_ms, on, off,
        drop_db=opts.get("drop_db", 10.0))
    ctx.labels[name] = [stems_mod.voice_spec(assignment[c])[4] if c in assignment else "(unused)"
                        for c in range(ctx.layout.channels)]
    return levels


def _b_chase(ctx, opts, name):
    f = ctx.feats
    every = int(opts.get("every_beats", 1))
    if every < 1:
        raise PatternError(f"{name}: every_beats must be 1 or more")
    return strategies.beat_chase(f.beat_times[::every], f.energy_times, f.energy_db, ctx.rows,
                                 ctx.sample_rate, ctx.layout, ctx.timing_ms,
                                 _chase_options(ctx, opts))


def _b_sections(ctx, opts, name):
    f = ctx.feats
    return strategies.sections(f.seg_times, f.seg_labels, f.beat_times, f.energy_times,
                               f.energy_db, ctx.rows, ctx.sample_rate, ctx.layout,
                               ctx.timing_ms, _chase_options(ctx, opts))


def _b_alternate(ctx, opts, name):
    return strategies.alternate(ctx.rows, ctx.sample_rate, ctx.layout,
                                period=float(opts.get("period", 0.5)), timing_ms=ctx.timing_ms)


_RELAY_FIELDS = {k: float for k in RELAY_KEYS}
_ONSET = {k: f.type for k, f in _fields(OnsetOptions, *RELAY_KEYS).items()}
_CHASE = {k: f.type for k, f in _fields(ChaseOptions, *RELAY_KEYS).items()}
_BANDS = {k: f.type for k, f in _fields(BandOptions, *RELAY_KEYS).items()}

# base -> (renderer, {option: type}, defaults object for the GUI, needs stems)
BASES: Dict[str, tuple] = {
    "fft": (_b_fft, {}, None, False),
    "bands": (_b_bands, {**_BANDS, **_RELAY_FIELDS}, BandOptions(), False),
    "fft_safe": (_b_fft_safe, {"on_above": float, "off_below": float, **_RELAY_FIELDS},
                 {"on_above": 0.6, "off_below": 0.4}, False),
    "onset_bands": (_b_onset, {**_ONSET, **_RELAY_FIELDS}, OnsetOptions(), False),
    "onset_runs": (_b_runs, {**_ONSET, **_RELAY_FIELDS}, OnsetOptions(dynamic=True, drop_db=10.0),
                   False),
    "stems": (_b_stems, {"drop_db": float, **_RELAY_FIELDS}, {"drop_db": 10.0}, True),
    "beat_chase": (_b_chase, {**_CHASE, "every_beats": int, **_RELAY_FIELDS},
                   ChaseOptions(), False),
    "sections": (_b_sections, {**_CHASE, **_RELAY_FIELDS}, ChaseOptions(), False),
    "alternate": (_b_alternate, {"period": float}, {"period": 0.5}, False),
}
META_KEYS = ("title", "description", "base")


def option_types(base: str) -> Dict[str, object]:
    """Option name -> type annotation (as declared) for a base strategy."""
    return dict(BASES[base][1])


def option_defaults(base: str) -> Dict[str, object]:
    """Option name -> default value for a base strategy (for the GUI's forms)."""
    defaults = BASES[base][2]
    if defaults is None:
        return {}
    if isinstance(defaults, dict):
        return dict(defaults)
    return {k: getattr(defaults, k) for k in option_types(base) if hasattr(defaults, k)}


def _check_value(pattern: str, key: str, value, declared):
    text = str(declared)
    if isinstance(value, bool):
        ok = "bool" in text
    elif isinstance(value, (int, float)):
        ok = any(t in text for t in ("float", "int"))
        if "int" in text and "float" not in text and isinstance(value, float) and not value.is_integer():
            ok = False
    elif isinstance(value, str):
        ok = "str" in text
    else:
        ok = False
    if not ok:
        raise PatternError(f"{pattern}: option {key} = {value!r} has the wrong type ({text})")


def validate_pattern(name: str, spec: dict) -> dict:
    """Check one [patterns.<name>] table; returns a clean copy."""
    if not NAME_RE.match(name):
        raise PatternError(f"pattern name {name!r}: use letters, digits, '-' and '_' (max 64)")
    if "base" not in spec:
        raise PatternError(f"{name}: needs base = one of {', '.join(sorted(BASES))}")
    base = spec["base"]
    if base not in BASES:
        raise PatternError(f"{name}: unknown base {base!r} (one of {', '.join(sorted(BASES))})")
    types = option_types(base)
    for key, value in spec.items():
        if key in META_KEYS:
            continue
        if key not in types:
            raise PatternError(f"{name}: {base} has no option {key!r} "
                               f"(options: {', '.join(sorted(types)) or 'none'})")
        _check_value(name, key, value, types[key])
    return dict(spec)


def parse_channels(text: str, width: int) -> List[int]:
    """'1-7' / '1,3,5-6' (1-based) -> 0-based list, each < width."""
    out = []
    for part in str(text).split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            lo, hi = (int(x) for x in part.split("-", 1))
            out.extend(range(lo, hi + 1))
        else:
            out.append(int(part))
    bad = [c for c in out if c < 1 or c > width]
    if bad:
        raise PatternError(f"channels {text!r}: {bad} outside 1..{width}")
    return [c - 1 for c in dict.fromkeys(out)]


def validate_mix(name: str, spec: dict, patterns: Dict[str, dict]) -> dict:
    """Check one [mixes.<name>] table against the known patterns."""
    if not NAME_RE.match(name):
        raise PatternError(f"mix name {name!r}: use letters, digits, '-' and '_' (max 64)")
    groups = spec.get("groups")
    if not isinstance(groups, list) or not groups:
        raise PatternError(f"{name}: needs groups = [ {{channels = \"1-7\", pattern = \"...\"}} ]")
    for g in groups:
        if not isinstance(g, dict) or "channels" not in g or "pattern" not in g:
            raise PatternError(f"{name}: every group needs channels and pattern")
        if g["pattern"] not in patterns:
            raise PatternError(f"{name}: unknown pattern {g['pattern']!r}")
        if "relays" in g and g["relays"] not in strategies.RELAY_PRESETS:
            raise PatternError(f"{name}: relays must be one of {sorted(strategies.RELAY_PRESETS)}")
        extra = set(g) - {"channels", "pattern", "relays", "label"}
        if extra:
            raise PatternError(f"{name}: unknown group keys {sorted(extra)}")
    return dict(spec)


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------

@dataclass
class Library:
    patterns: Dict[str, dict]       # name -> spec (order kept)
    mixes: Dict[str, dict]
    sources: Dict[str, str]         # name -> "builtin" | "local"


def _read_toml(path: str) -> dict:
    if not os.path.exists(path):
        return {}
    if tomllib is None:                         # pragma: no cover
        raise PatternError("reading patterns needs Python 3.11+ (tomllib)")
    with open(path, "rb") as f:
        try:
            return tomllib.load(f)
        except tomllib.TOMLDecodeError as e:
            raise PatternError(f"{path}: {e}") from e


_KIND_BASE = {"fft": "FFT", "fft_safe": "FFT, hysteresis", "bands": "FFT bands, calm",
              "onset_bands": "hits", "onset_runs": "hits", "stems": "stems",
              "beat_chase": "chase", "sections": "sections", "alternate": "test"}


def kind_label(spec: dict) -> str:
    """
    A short label for what a pattern does, for the lab's chips: the base's kind
    plus the options that change the look (several patterns share a base).
    """
    base = spec.get("base", "")
    parts = [_KIND_BASE.get(base, base)]
    if base in ("onset_bands", "onset_runs"):
        parts.append({"pi": "FFT bands", "mel_even": "even mel split"}.get(spec.get("bands"),
                                                                           "mel bands"))
        if spec.get("dynamic") or base == "onset_runs":
            parts.append("dynamic")
        if spec.get("hits") == "song":
            parts.append("song hits")
    if (base == "bands" and spec.get("dynamic")) or spec.get("quiet_damp"):
        parts.append("quiet limit")
    if base == "beat_chase" and spec.get("pattern", "chase") != "chase":
        parts[0] = {"vu": "VU meter", "ab": "A/B", "all": "all-pulse",
                    "sparse": "sparse"}.get(spec["pattern"], spec["pattern"])
    if spec.get("band_range") == "song":
        parts.append("song bands")
    if spec.get("zoom"):
        parts.append("zoom")
    if spec.get("zoom") and spec.get("zoom_bassless_db"):
        parts.append("voices")
    if spec.get("sweep_runs") or base == "onset_runs":
        style = "fill" if base == "onset_runs" else spec.get("sweep_style", "walk")
        parts.append({"fill": "fill sweeps", "pitch": "pitch sweeps"}.get(style, "sweeps"))
    if spec.get("flash_starts") or base == "onset_runs":
        parts.append("start flash")
    if spec.get("repeats", "off") != "off":
        parts.append(f"{spec['repeats']} repeats")
    return " · ".join(parts)


def load_library(builtin: str = BUILTIN_FILE, local: Optional[str] = LOCAL_FILE) -> Library:
    """Built-in patterns, then local ones (same name replaces), then mixes."""
    patterns, mixes, sources = {}, {}, {}
    for path, source in ((builtin, "builtin"), (local, "local")):
        if not path:
            continue
        data = _read_toml(path)
        unknown = set(data) - {"patterns", "mixes"}
        if unknown:
            raise PatternError(f"{path}: unknown tables {sorted(unknown)} (use patterns / mixes)")
        for name, spec in data.get("patterns", {}).items():
            patterns[name] = validate_pattern(name, spec)
            sources[name] = source
        for name, spec in data.get("mixes", {}).items():
            mixes[name] = spec
            sources[name] = source
    clash = set(patterns) & set(mixes)
    if clash:
        raise PatternError(f"names used for both a pattern and a mix: {sorted(clash)}")
    for name, spec in mixes.items():
        validate_mix(name, spec, patterns)
    return Library(patterns, mixes, sources)


# ---------------------------------------------------------------------------
# Variants from patterns and mixes
# ---------------------------------------------------------------------------

def pattern_variant(name: str, spec: dict) -> Variant:
    renderer, _types, _defaults, needs_stems = BASES[spec["base"]]
    options = {k: v for k, v in spec.items() if k not in META_KEYS}

    def build(ctx: Context) -> np.ndarray:
        return renderer(ctx, options, name)

    return Variant(name, spec.get("title", name), spec.get("description", ""), build,
                   needs_stems, {"base": spec["base"], "options": options})


def _group_context(ctx: Context, channels: List[int], relays: Optional[str]) -> Context:
    sub = copy.copy(ctx)
    keep = set(channels) - set(ctx.layout.dead)
    sub.layout = Layout(ctx.layout.channels, [c for c in range(ctx.layout.channels) if c not in keep])
    if relays:
        sub.min_on, sub.min_off = strategies.RELAY_PRESETS[relays]
    if ctx.order:
        sub.order = [c for c in ctx.order if c in keep] or None
    sub.labels, sub.extra = {}, {}
    return sub


def mix_variant(name: str, spec: dict, patterns: Dict[str, dict]) -> Variant:
    groups = spec["groups"]
    members = [pattern_variant(g["pattern"], patterns[g["pattern"]]) for g in groups]

    def build(ctx: Context) -> np.ndarray:
        width = ctx.layout.channels
        out = np.zeros((ctx.rows, width))
        labels = ["(unused)"] * width
        for g, member in zip(groups, members):
            cols = parse_channels(g["channels"], width)
            sub = _group_context(ctx, cols, g.get("relays"))
            levels = member.build(sub)
            out[:, cols] = levels[:, cols]
            names = sub.labels.get(member.name)
            for c in cols:
                labels[c] = (g.get("label") or member.title) + (f": {names[c]}" if names else "")
        ctx.labels[name] = labels
        return out

    title = spec.get("title") or " + ".join(
        patterns[g["pattern"]].get("title", g["pattern"]) for g in groups)
    description = spec.get("description") or "; ".join(
        f"channels {g['channels']}: {patterns[g['pattern']].get('title', g['pattern'])}"
        + (f" ({g['relays']} relays)" if g.get("relays") else "") for g in groups)
    return Variant(name, title, description, build, any(m.needs_stems for m in members),
                   {"mix": [dict(g) for g in groups]})


def library_variants(library: Library) -> List[Variant]:
    """Every pattern, then every mix, as bundle variants."""
    return ([pattern_variant(n, s) for n, s in library.patterns.items()]
            + [mix_variant(n, s, library.patterns) for n, s in library.mixes.items()])


def builtin_variants() -> List[Variant]:
    """The built-in patterns only (no local file): stable for tests and docs."""
    return library_variants(load_library(BUILTIN_FILE, None))


VARIANTS: List[Variant] = builtin_variants()
BY_NAME = {v.name: v for v in VARIANTS}
