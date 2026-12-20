"""
Storyboards: a song's matrix show written as a small file and drawn by code.

The Matrix tab builds a show by hand: name the sections, give each name a GIF.
A storyboard does the same from a text file, so a show can be written from a
description and the lyrics (by you or by Claude) and rebuilt in a second
after any change. ``build`` draws every scene as a GIF in
``research/animations/<song>/`` and writes the Matrix tab's own file,
``research/shows/<song>.json``: open the song in the Matrix tab to preview it,
drag a boundary or swap an animation, and Send to Pi as usual.

``research/storyboards/<song>.toml``::

    song = "MySong"                # the lab's song name (its bundle in research/out)
    style = "day"                  # night (bright donkey on black) or day (dark on snow)

    [scenes.hoho]                  # a scene: one drawing from scenes.SCENES ...
    draw = "bells_words"
    beats_per_frame = 0.5          # ... cue settings (step, beats_per_frame, fps,
    words = ["HO", "HO"]           #     accent, fit, once) and the drawing's options

    [blocks.chorus]                # scenes at beat offsets from where the block starts
    cues = [[0, "hoho"], [4, "sleigh"], [8, "hoho"], [12, "joy"]]

    [[cue]]                        # the timeline
    beat = 12                      # a beat number from the song's analysis (0 = first beat)
    block = "chorus"               # or: scene = "hoho"; or: at = 6.85 (seconds)
    note = "chorus 1"

A cue starts a section that runs until the next cue. ``scene = "off"`` leaves
the grid to its normal pattern. When two cues start at the same time the
later one in the file wins, so a cue after a block can replace one of its
scenes. A scene with ``once = true`` plays its frames exactly once over each
section it's in (its fps is worked out per section): use it for scrolling
text and for things that cross the grid.

    python -m lspcompose.storyboard timing MySong --plot /tmp/vocals.png
    python -m lspcompose.storyboard build storyboards/MySong.toml --sheet /tmp/s.png

``research/storyboards/example.toml`` is a whole worked example. Your own
storyboards in ``research/storyboards/`` are gitignored (they belong to your
show, and git doesn't back them up), and so is ``research/lyrics/``.
"""

import argparse
import hashlib
import inspect
import json
import os
import sys
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from . import matrixshow, scenes
from .matrixshow import ANIMATIONS_DIR, MIN_SECTION_S, RESEARCH, SHOWS_DIR, MatrixShowError

try:
    import tomllib
except ImportError:                              # pragma: no cover - Python < 3.11
    tomllib = None

STORYBOARDS_DIR = os.path.join(RESEARCH, "storyboards")
OFF = "off"
CUE_KEYS = ("step", "beats_per_frame", "fps", "accent", "fit")
BOARD_KEYS = ("draw", "once") + CUE_KEYS


class StoryboardError(ValueError):
    """Something wrong in the storyboard file."""


@dataclass
class Section:
    start: float
    scene: str
    note: str = ""


@dataclass
class BuildResult:
    doc: dict
    sections: List[Section]
    frames: Dict[str, int]                      # scene -> frame count
    warnings: List[str] = field(default_factory=list)
    doc_path: Optional[str] = None

    @property
    def total_frames(self) -> int:
        return sum(self.frames.values())


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------

def load(path: str) -> dict:
    if tomllib is None:                          # pragma: no cover
        raise StoryboardError("reading storyboards needs Python 3.11+ (tomllib)")
    with open(path, "rb") as f:
        try:
            board = tomllib.load(f)
        except tomllib.TOMLDecodeError as e:
            raise StoryboardError(f"{os.path.basename(path)}: {e}") from None
    check(board)
    return board


def check(board: dict) -> None:
    """Raise StoryboardError for anything that can't be built."""
    if not isinstance(board.get("song"), str) or not board["song"]:
        raise StoryboardError("the storyboard needs song = \"<the lab's song name>\"")
    if "style" in board and board["style"] not in scenes.STYLES:
        raise StoryboardError(f"style must be one of {', '.join(scenes.STYLES)}")
    scene_defs = board.get("scenes") or {}
    if not scene_defs:
        raise StoryboardError("the storyboard has no [scenes.<name>]")
    for name, spec in scene_defs.items():
        if name == OFF:
            raise StoryboardError(f"{OFF!r} is reserved (it means no animation)")
        if not isinstance(spec, dict) or spec.get("draw") not in scenes.SCENES:
            raise StoryboardError(f"scene {name!r}: draw must be one of "
                                  f"{', '.join(sorted(scenes.SCENES))}")
        fn = scenes.SCENES[spec["draw"]][0]
        params = inspect.signature(fn).parameters
        for key in spec:
            if key not in BOARD_KEYS and key not in params:
                allowed = [p for p in params if p not in ("width", "height")]
                raise StoryboardError(f"scene {name!r}: {spec['draw']} has no option {key!r} "
                                      f"(it takes {', '.join(allowed) or 'none'})")
    known = set(scene_defs) | {OFF}
    blocks = board.get("blocks") or {}
    for name, block in blocks.items():
        items = block.get("cues") if isinstance(block, dict) else None
        if not isinstance(items, list) or not items:
            raise StoryboardError(f"block {name!r} needs cues = [[beats, \"scene\"], ...]")
        for item in items:
            if (not isinstance(item, list) or len(item) != 2
                    or not isinstance(item[0], (int, float)) or item[1] not in known):
                raise StoryboardError(f"block {name!r}: {item!r} isn't [beats, known scene]")
    timeline = board.get("cue") or []
    if not timeline:
        raise StoryboardError("the storyboard has no [[cue]] entries")
    for i, cue in enumerate(timeline, 1):
        if ("beat" in cue) == ("at" in cue):
            raise StoryboardError(f"cue {i}: give either beat or at")
        if ("scene" in cue) == ("block" in cue):
            raise StoryboardError(f"cue {i}: give either scene or block")
        if "scene" in cue and cue["scene"] not in known:
            raise StoryboardError(f"cue {i}: no scene {cue['scene']!r}")
        if "block" in cue and cue["block"] not in blocks:
            raise StoryboardError(f"cue {i}: no block {cue['block']!r}")


# ---------------------------------------------------------------------------
# Timeline
# ---------------------------------------------------------------------------

def beat_time(beats: Sequence[float], index: float) -> float:
    """Seconds at beat number ``index`` (fractions and beats past the end allowed)."""
    beats = np.asarray(beats, dtype=float)
    if beats.size == 0:
        raise StoryboardError("the song has no beats; use at = <seconds>")
    if index < 0:
        raise StoryboardError(f"beat {index:g} is before the first beat")
    if index <= beats.size - 1:
        return float(np.interp(index, np.arange(beats.size), beats))
    step = float(beats[-1] - beats[-2]) if beats.size > 1 else 0.5
    return float(beats[-1] + (index - (beats.size - 1)) * step)


def nearest_beat(beats: Sequence[float], t: float) -> int:
    beats = np.asarray(beats, dtype=float)
    return int(np.abs(beats - t).argmin()) if beats.size else 0


def timeline(board: dict, beats: Sequence[float], duration: float) -> Tuple[List[Section], List[str]]:
    """The storyboard's cues as sections in time order, with warnings for any dropped."""
    warnings: List[str] = []
    once = {name for name, spec in board["scenes"].items() if scene_cue(spec)[1]}
    raw: List[Tuple[float, int, str, str]] = []           # (start, order, scene, note)
    order = 0
    for cue in board["cue"]:
        note = str(cue.get("note", ""))
        if "beat" in cue:
            base = float(cue["beat"])
        else:
            base = None
        if "scene" in cue:
            t = beat_time(beats, base) if base is not None else float(cue["at"])
            raw.append((t, order, cue["scene"], note))
            order += 1
            continue
        if base is None:
            base = float(nearest_beat(beats, float(cue["at"])))
        for offset, scene in board["blocks"][cue["block"]]["cues"]:
            index = base + float(offset)
            if index < 0:
                warnings.append(f"{note or cue['block']}: beat {index:g} is before the song; "
                                f"skipped {scene}")
                continue
            raw.append((beat_time(beats, index), order, scene, note))
            order += 1
    raw.sort()
    by_start: Dict[float, Tuple[int, str, str]] = {}
    for t, o, scene, note in raw:                         # the later cue wins a tie
        by_start[round(t, 3)] = (o, scene, note)
    sections = [Section(t, scene, note) for t, (o, scene, note) in sorted(by_start.items())]
    last_ok = duration - MIN_SECTION_S
    kept = [s for s in sections if s.start <= last_ok + 1e-6]
    for s in sections[len(kept):]:
        warnings.append(f"{s.scene} at {s.start:.2f}s starts too close to the end; dropped")
    if not kept or kept[0].start > MIN_SECTION_S:
        kept.insert(0, Section(0.0, OFF, "before the first cue"))
    kept[0].start = 0.0
    out: List[Section] = []
    for s in kept:                                        # each section >= MIN_SECTION_S
        if out and s.start - out[-1].start < MIN_SECTION_S - 1e-6:
            warnings.append(f"{out[-1].scene} at {out[-1].start:.2f}s is shorter than "
                            f"{MIN_SECTION_S:g}s; {s.scene} replaces it")
            if len(out) == 1:                             # the first always starts at 0
                s = Section(0.0, s.scene, s.note)
            out.pop()
        if out and out[-1].scene == s.scene and s.scene not in once:
            continue                                      # same scene carries on
        out.append(s)
    return out, warnings


# ---------------------------------------------------------------------------
# Drawing and the Matrix tab's file
# ---------------------------------------------------------------------------

def scene_cue(spec: dict) -> Tuple[dict, bool, dict]:
    """(cue settings, once, drawing options) for one scene."""
    fn, defaults = scenes.SCENES[spec["draw"]]
    merged = dict(defaults)
    merged.update({k: v for k, v in spec.items() if k != "draw"})
    once = bool(merged.pop("once", False))
    cue = dict(matrixshow.DEFAULT_CUE)
    for key in CUE_KEYS:
        if key in merged:
            cue[key] = merged.pop(key)
    return cue, once, merged


def keep_repeats(frames: Sequence[np.ndarray]) -> List[np.ndarray]:
    """``frames`` with every one that repeats the frame before changed by one step of blue in
    the top-left corner (too little to see). Pillow folds repeated GIF frames into one, which
    would shorten a held picture or a blackout and run the rest ahead of the music."""
    out: List[np.ndarray] = []
    for f in frames:
        f = np.asarray(f, dtype=np.uint8)
        if out and np.array_equal(f, out[-1]):
            f = f.copy()
            f[0, 0, 2] = f[0, 0, 2] + 1 if f[0, 0, 2] < 255 else 254
        out.append(f)
    return out


def save_gif(frames: Sequence[np.ndarray], path: str, ms: int = 100) -> None:
    from PIL import Image
    os.makedirs(os.path.dirname(path), exist_ok=True)
    images = [Image.fromarray(f, "RGB") for f in keep_repeats(frames)]
    tmp = path + ".tmp.gif"
    images[0].save(tmp, save_all=True, append_images=images[1:], duration=ms, loop=0,
                   optimize=False, disposal=1)
    os.replace(tmp, path)


def build(board: dict, beats: Sequence[float], duration: float, width: int, height: int,
          animations_dir: str = ANIMATIONS_DIR, shows_dir: Optional[str] = SHOWS_DIR) -> BuildResult:
    """Draw the scenes, write the GIFs and (with ``shows_dir``) the Matrix tab's file."""
    check(board)
    song = board["song"]
    sections, warnings = timeline(board, beats, duration)
    used = sorted({s.scene for s in sections} - {OFF})
    assign: Dict[str, dict] = {}
    once: Dict[str, int] = {}
    frames: Dict[str, int] = {}
    for name in used:
        spec = board["scenes"][name]
        cue, is_once, options = scene_cue(spec)
        fn = scenes.SCENES[spec["draw"]][0]
        if board.get("style") and "style" in inspect.signature(fn).parameters:
            options.setdefault("style", board["style"])
        drawn = fn(width, height, **options)
        if not drawn:
            raise StoryboardError(f"scene {name!r} drew no frames")
        rel = f"{song}/{name}.gif"
        save_gif(drawn, os.path.join(animations_dir, rel))
        cue["animation"] = rel
        assign[name] = cue
        # count what the GIF holds (what the lab compiles), not what was drawn
        frames[name] = len(matrixshow.load_frames(os.path.join(animations_dir, rel)))
        if frames[name] != len(drawn):
            warnings.append(f"{name}: the GIF kept {frames[name]} of {len(drawn)} frames")
        if is_once:
            once[name] = frames[name]
    ends = [s.start for s in sections[1:]] + [duration]
    doc_sections = []
    for s, end in zip(sections, ends):
        own = None
        if s.scene == OFF:
            own = {"animation": ""}
        elif s.scene in once:
            fps = once[s.scene] / max(end - s.start, 1e-3)
            if fps > 120:
                warnings.append(f"{s.scene} at {s.start:.2f}s would need {fps:.0f} fps; "
                                "capped at 120 (it won't finish)")
            own = dict(assign[s.scene], step="fps", fps=round(min(max(fps, 0.01), 120), 3))
        doc_sections.append({"start": round(s.start, 3), "name": s.scene, "own": own})
    doc = {"version": matrixshow.VERSION, "sections": doc_sections, "assign": assign}
    try:
        doc = matrixshow.check_doc(doc, duration)
    except MatrixShowError as e:
        raise StoryboardError(f"the Matrix tab wouldn't accept this: {e}") from None
    show = matrixshow._show_module()
    if sum(frames.values()) > show.MAX_FRAMES:
        warnings.append(f"{sum(frames.values())} frames is more than the Pi takes "
                        f"({show.MAX_FRAMES}): shorten some scenes")
    result = BuildResult(doc, sections, frames, warnings)
    if shows_dir:
        result.doc_path = matrixshow.save_doc(song, doc, shows_dir)
    return result


def contact_sheet(doc: dict, beats, duration, width, height, path: str,
                  animations_dir: str = ANIMATIONS_DIR, scale: int = 6, per_row: int = 6) -> int:
    """A PNG of the compiled show: each section at its start and middle, labelled.
    Returns how many pictures it drew."""
    from PIL import Image, ImageDraw
    data = matrixshow.compile_show(doc, beats, duration, width, height, animations_dir)
    show = matrixshow._show_module().parse(data)
    sections = doc["sections"]
    ends = [s["start"] for s in sections[1:]] + [duration]
    shots = []
    for s, end in zip(sections, ends):
        for frac in (0.15, 0.6):
            t = s["start"] + (end - s["start"]) * frac
            frame = show.frame_at(t)
            shots.append((f"{t:6.2f}s {s['name']}",
                          frame if frame is not None else np.zeros((height, width, 3), np.uint8)))
    cw, ch = width * scale + 8, height * scale + 22
    rows = (len(shots) + per_row - 1) // per_row
    sheet = Image.new("RGB", (cw * per_row, ch * rows), (35, 35, 35))
    draw = ImageDraw.Draw(sheet)
    for i, (label, frame) in enumerate(shots):
        x, y = (i % per_row) * cw, (i // per_row) * ch
        big = Image.fromarray(np.asarray(frame, dtype=np.uint8)).resize(
            (width * scale, height * scale), Image.NEAREST)
        sheet.paste(big, (x + 4, y + 18))
        draw.text((x + 4, y + 3), label, fill=(230, 230, 230))
    sheet.save(path)
    return len(shots)


# ---------------------------------------------------------------------------
# The song: beats, duration, grid size
# ---------------------------------------------------------------------------

def _lab_settings() -> dict:
    path = os.path.join(RESEARCH, "lab.local.json")
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def song_source(song: str, out_dir: str, music_dir: Optional[str]) -> Tuple[str, dict]:
    """The song's audio file (as the lab picks it) and its bundle manifest."""
    manifest_path = os.path.join(out_dir, song, "manifest.json")
    if not os.path.isfile(manifest_path):
        raise StoryboardError(f"no bundle for {song!r} in {out_dir} (build the song first)")
    with open(manifest_path) as f:
        manifest = json.load(f)
    music_dir = music_dir or _lab_settings().get("music_dir")
    if music_dir:
        source = os.path.join(music_dir, manifest.get("song", ""))
        if os.path.isfile(source):
            return source, manifest
    return os.path.join(out_dir, song, "audio", "full.wav"), manifest


def song_analysis(song: str, out_dir: str, music_dir: Optional[str] = None):
    """(beats, duration, features, source) the same way the lab gets them."""
    from . import audio as audio_mod
    source, manifest = song_source(song, out_dir, music_dir)
    feats = audio_mod.analyze_cached(source, audio_mod.load(source), os.path.join(out_dir, ".cache"))
    duration = float(manifest.get("duration_s") or feats.energy_times[-1])
    return [round(float(b), 3) for b in feats.beat_times], duration, feats, source


def grid_size(size: Optional[str], config: Optional[str]) -> Tuple[int, int]:
    """``WxH``, or matrix_width/height from an LED config file, or the lab's first grid."""
    if size:
        try:
            w, h = (int(v) for v in size.lower().split("x"))
            return w, h
        except ValueError:
            raise StoryboardError(f"--size {size!r} isn't WIDTHxHEIGHT") from None
    import configparser
    files = []
    if config:
        files = [config]
    else:
        folder = _lab_settings().get("config_dir")
        if folder and os.path.isdir(folder):
            files = sorted(os.path.join(folder, f) for f in os.listdir(folder) if f.endswith(".cfg"))
    for path in files:
        parser = configparser.RawConfigParser(strict=False)
        try:
            parser.read(path)
            led = parser["led"]
            if led.get("led_configuration", "").strip().upper() == "MATRIX":
                return int(led["matrix_width"]), int(led["matrix_height"])
        except (KeyError, ValueError, configparser.Error):
            continue
    raise StoryboardError("no grid size: pass --size 28x18 or --config <led config>")


# ---------------------------------------------------------------------------
# Timing help for writing a storyboard
# ---------------------------------------------------------------------------

def vocal_energy(source: str, cache_dir: str):
    """(times, dB) of the Demucs vocals stem from the bundle's cache, or None."""
    from . import stems
    h = hashlib.sha1()
    with open(source, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    path = os.path.join(cache_dir, f"stems-{h.hexdigest()}-{stems.MODEL}-v{stems.STEMS_VERSION}.npz")
    if not os.path.isfile(path):
        return None
    d = np.load(path)
    if "mel_vocals" not in d.files:
        return None
    mel = d["mel_vocals"].astype(float)
    db = 10 * np.log10(np.mean(10 ** (mel / 10), axis=0) + 1e-12)
    return d["times"], db


def vocal_phrases(times, db, quiet_db: float = 25.0, gap_s: float = 0.35,
                  min_s: float = 0.25) -> List[Tuple[float, float]]:
    """(start, end) of sung stretches: louder than ``quiet_db`` below the song's loud
    vocals, joined across gaps shorter than ``gap_s``."""
    hop = float(times[1] - times[0]) if len(times) > 1 else 0.01
    k = max(1, int(0.1 / hop))
    smooth = np.convolve(db, np.ones(k) / k, "same")
    on = smooth > np.percentile(smooth, 95) - quiet_db
    runs, start = [], None
    for i, x in enumerate(on):
        if x and start is None:
            start = i
        elif not x and start is not None:
            runs.append([times[start], times[i]])
            start = None
    if start is not None:
        runs.append([times[start], times[-1]])
    merged: List[List[float]] = []
    for a, b in runs:
        if merged and a - merged[-1][1] < gap_s:
            merged[-1][1] = b
        else:
            merged.append([a, b])
    return [(float(a), float(b)) for a, b in merged if b - a >= min_s]


def timing_report(song: str, out_dir: str, music_dir: Optional[str] = None,
                  plot: Optional[str] = None) -> str:
    beats, duration, feats, source = song_analysis(song, out_dir, music_dir)
    lines = [f"{song}: {duration:.1f}s, {len(beats)} beats, about {feats.tempo:.0f} BPM",
             "", "Analysis sections (same letter = similar music):"]
    for t, label in zip(feats.seg_times, feats.seg_labels):
        lines.append(f"  {float(t):7.2f}s  beat {nearest_beat(beats, float(t)):4d}  "
                     f"{chr(65 + int(label) % 26)}")
    vocals = vocal_energy(source, os.path.join(out_dir, ".cache"))
    if vocals is None:
        lines += ["", "No Demucs vocals in the cache (build the bundle with stems first)."]
    else:
        lines += ["", "Sung stretches (vocals stem; a new line usually starts each one):"]
        for a, b in vocal_phrases(*vocals):
            lines.append(f"  {a:7.2f}s - {b:7.2f}s  beat {nearest_beat(beats, a):4d} - "
                         f"{nearest_beat(beats, b):4d}  ({b - a:4.1f}s)")
        if plot:
            _plot_vocals(vocals, beats, duration, plot)
            lines += ["", f"Plot: {plot} (red lines every 4 beats, from beat 0)"]
    return "\n".join(lines)


def _plot_vocals(vocals, beats, duration, path, span=40.0):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    times, db = vocals
    panels = int(np.ceil(duration / span))
    fig, axes = plt.subplots(panels, 1, figsize=(22, 3.4 * panels), squeeze=False)
    for i, ax in enumerate(axes[:, 0]):
        a, z = i * span, (i + 1) * span
        m = (times >= a) & (times < z)
        ax.plot(times[m], db[m], lw=0.8)
        for j, b in enumerate(beats):
            if a <= b < z:
                ax.axvline(b, color="r" if j % 4 == 0 else "0.85", lw=0.8 if j % 4 == 0 else 0.4)
                if j % 4 == 0:
                    ax.text(b, -16, str(j), fontsize=7, color="r")
        ax.set_xlim(a, z)
        ax.set_ylim(-75, -12)
        ax.set_xticks(np.arange(a, z, 1))
        ax.tick_params(labelsize=7)
    fig.tight_layout()
    fig.savefig(path, dpi=70)
    plt.close(fig)


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------

def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m lspcompose.storyboard",
                                     description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--out-dir", default=os.path.join(RESEARCH, "out"),
                        help="bundles folder (default research/out)")
    common.add_argument("--music", help="music folder (default: the lab's)")
    b = sub.add_parser("build", parents=[common], help="draw the scenes and write the show")
    b.add_argument("storyboard")
    b.add_argument("--size", help="grid WIDTHxHEIGHT (default: the lab's LED config)")
    b.add_argument("--config", help="LED config file to read the grid size from")
    b.add_argument("--animations", default=ANIMATIONS_DIR)
    b.add_argument("--shows", default=SHOWS_DIR)
    b.add_argument("--sheet", help="also write a PNG contact sheet of the show here")
    b.add_argument("--style", choices=sorted(scenes.STYLES),
                   help="override the storyboard's style for this build")
    t = sub.add_parser("timing", parents=[common], help="beats, sections and sung phrases")
    t.add_argument("song")
    t.add_argument("--plot", help="write a PNG of the vocals with beat numbers here")
    args = parser.parse_args(argv)
    try:
        if args.command == "timing":
            print(timing_report(args.song, args.out_dir, args.music, args.plot))
            return 0
        board = load(args.storyboard)
        if args.style:
            board["style"] = args.style
        width, height = grid_size(args.size, args.config)
        beats, duration, _, _ = song_analysis(board["song"], args.out_dir, args.music)
        result = build(board, beats, duration, width, height, args.animations, args.shows)
    except (StoryboardError, MatrixShowError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(f"{board['song']}: {len(result.sections)} sections, {len(result.frames)} scenes, "
          f"{result.total_frames} frames on a {width}x{height} grid")
    ends = [s.start for s in result.sections[1:]] + [duration]
    for s, end in zip(result.sections, ends):
        print(f"  {s.start:7.2f}s  beat {nearest_beat(beats, s.start):4d}  {end - s.start:5.2f}s  "
              f"{s.scene:12s} {s.note}")
    for w in result.warnings:
        print(f"  ! {w}")
    print(f"GIFs:  {os.path.join(args.animations, board['song'])}/")
    print(f"Show:  {result.doc_path}  (open the song in the lab's Matrix tab)")
    if args.sheet:
        n = contact_sheet(result.doc, beats, duration, width, height, args.sheet, args.animations)
        print(f"Sheet: {args.sheet} ({n} pictures)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
