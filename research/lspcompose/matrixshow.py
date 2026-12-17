"""
Matrix shows in the pattern lab: name a song's sections, give each name an
animation, and compile it all into the file the Pi plays (py/matrix_show.py).

The authoring file, ``research/shows/<song>.json``, keeps what you chose::

    {
      "version": 1,
      "sections": [{"start": 0.0, "name": "intro", "own": null},
                   {"start": 12.4, "name": "verse", "own": null}, ...],
      "assign": {"verse": {"animation": "starters/snow.gif", "step": "beat",
                           "beats_per_frame": 1, "fps": 8, "accent": 0.3, "fit": "fit"}}
    }

Sections run from their start to the next one's (the last to the end of the
song). ``assign`` gives every section with that name the same animation; a
section's ``own`` replaces it for that section only (``{"animation": ""}``
means no animation there). Sections without an animation play the LED
config's normal matrix pattern on the Pi.

Animations are GIF or PNG files under ``research/animations/``. They are
scaled to the grid here, so the Pi does no image work.
"""

import json
import os
import string
import sys
from typing import Dict, List, Optional, Sequence

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
RESEARCH = os.path.dirname(HERE)
ANIMATIONS_DIR = os.path.join(RESEARCH, "animations")
SHOWS_DIR = os.path.join(RESEARCH, "shows")

VERSION = 1
IMAGE_TYPES = (".gif", ".png", ".webp")
FITS = ("fit", "crop", "stretch")
STEPS = ("beat", "fps")
MIN_SECTION_S = 0.5
MAX_SECTIONS = 200
MAX_SOURCE_FRAMES = 300
DEFAULT_CUE = {"animation": "", "step": "beat", "beats_per_frame": 1.0, "fps": 8.0,
               "accent": 0.0, "fit": "fit"}


class MatrixShowError(ValueError):
    """Something the page should show the user."""


def _show_module():
    """py/matrix_show.py, the format the Pi reads."""
    py = os.path.join(os.path.dirname(RESEARCH), "py")
    if py not in sys.path:
        sys.path.insert(0, py)
    import matrix_show
    return matrix_show


# ---------------------------------------------------------------------------
# Sections
# ---------------------------------------------------------------------------

def default_sections(seg_times: Sequence[float], seg_labels: Sequence[int],
                     duration: Optional[float] = None) -> List[dict]:
    """Sections from the analysis: repeats get the same name (A, B, C, ...).

    Sections shorter than MIN_SECTION_S are joined to the one before, so the
    result always passes :func:`check_doc`.
    """
    names: Dict[int, str] = {}
    out: List[dict] = []
    letters = string.ascii_uppercase
    last = (duration - MIN_SECTION_S) if duration else float("inf")
    for start, label in sorted(zip((float(t) for t in seg_times), (int(x) for x in seg_labels))):
        if out and (start - out[-1]["start"] < MIN_SECTION_S or start > last):
            continue
        if label not in names:
            n = len(names)
            names[label] = letters[n % 26] + (str(n // 26 + 1) if n >= 26 else "")
        start = 0.0 if not out else round(start, 3)
        out.append({"start": start, "name": names[label], "own": None})
        if len(out) >= MAX_SECTIONS:
            break
    if not out:
        out.append({"start": 0.0, "name": "A", "own": None})
    return out


def new_doc(seg_times, seg_labels, duration: Optional[float] = None) -> dict:
    return {"version": VERSION, "sections": default_sections(seg_times, seg_labels, duration),
            "assign": {}}


def snap(t: float, beats: Sequence[float], to: str = "beat") -> float:
    """``t`` moved to the nearest beat (``to = "beat"``) or half beat (``"half"``)."""
    beats = np.asarray(beats, dtype=float)
    if to == "off" or beats.size == 0:
        return round(float(t), 3)
    grid = beats
    if to == "half" and beats.size > 1:
        grid = np.sort(np.concatenate([beats, (beats[:-1] + beats[1:]) / 2]))
    return round(float(grid[np.abs(grid - t).argmin()]), 3)


def _ends(sections: List[dict], duration: float) -> List[float]:
    return [s["start"] for s in sections[1:]] + [duration]


def split(doc: dict, t: float, duration: float) -> int:
    """Split the section playing at ``t``; the new half keeps its name. Returns its index."""
    sections = doc["sections"]
    if len(sections) >= MAX_SECTIONS:
        raise MatrixShowError(f"at most {MAX_SECTIONS} sections")
    ends = _ends(sections, duration)
    for i, (s, end) in enumerate(zip(sections, ends)):
        if s["start"] <= t < end:
            if t - s["start"] < MIN_SECTION_S or end - t < MIN_SECTION_S:
                raise MatrixShowError(f"sections must be at least {MIN_SECTION_S:g} s long")
            sections.insert(i + 1, {"start": round(float(t), 3), "name": s["name"],
                                    "own": dict(s["own"]) if s.get("own") else None})
            return i + 1
    raise MatrixShowError("that time is outside the song")


def merge(doc: dict, index: int) -> None:
    """Join section ``index`` with the next one; the first keeps its name and settings."""
    sections = doc["sections"]
    if not 0 <= index < len(sections) - 1:
        raise MatrixShowError("there is no next section to merge with")
    del sections[index + 1]


def move(doc: dict, index: int, t: float, duration: float) -> float:
    """Move where section ``index`` starts (not the first), keeping both sides long enough."""
    sections = doc["sections"]
    if not 1 <= index < len(sections):
        raise MatrixShowError("the first section always starts at 0")
    low = sections[index - 1]["start"] + MIN_SECTION_S
    high = (sections[index + 1]["start"] if index + 1 < len(sections) else duration) - MIN_SECTION_S
    if high < low:
        raise MatrixShowError("no room to move that boundary")
    sections[index]["start"] = round(min(max(float(t), low), high), 3)
    return sections[index]["start"]


def rename(doc: dict, index: int, name: str, every: bool = False) -> None:
    """Rename section ``index``; with ``every``, all sections with its name, and
    their animation by name moves to the new name (unless it already has one)."""
    name = (name or "").strip()
    if not name or len(name) > 40:
        raise MatrixShowError("a section name needs 1 to 40 characters")
    if not 0 <= index < len(doc["sections"]):
        raise MatrixShowError("no such section")
    old = doc["sections"][index]["name"]
    if not every:
        doc["sections"][index]["name"] = name
        return
    for s in doc["sections"]:
        if s["name"] == old:
            s["name"] = name
    if old in doc["assign"]:
        moved = doc["assign"].pop(old)
        doc["assign"].setdefault(name, moved)


def _cue_options(raw: Optional[dict], what: str) -> dict:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise MatrixShowError(f"{what} must be an object")
    out = dict(DEFAULT_CUE)
    for key, value in raw.items():
        if key not in DEFAULT_CUE:
            raise MatrixShowError(f"{what}: unknown setting {key!r}")
        out[key] = value
    animation = out["animation"]
    if not isinstance(animation, str) or animation.startswith(("/", "\\")) or ".." in animation.split("/"):
        raise MatrixShowError(f"{what}: animation must be a file under research/animations")
    if out["step"] not in STEPS:
        raise MatrixShowError(f"{what}: step must be one of {', '.join(STEPS)}")
    if out["fit"] not in FITS:
        raise MatrixShowError(f"{what}: fit must be one of {', '.join(FITS)}")
    try:
        out["beats_per_frame"] = float(out["beats_per_frame"])
        out["fps"] = float(out["fps"])
        out["accent"] = float(out["accent"])
    except (TypeError, ValueError):
        raise MatrixShowError(f"{what}: beats_per_frame, fps and accent are numbers") from None
    if not 1 / 64 <= out["beats_per_frame"] <= 1024:
        raise MatrixShowError(f"{what}: beats_per_frame must be 1/64 to 1024")
    if not 0.01 <= out["fps"] <= 120:
        raise MatrixShowError(f"{what}: fps must be 0.01 to 120")
    if not 0 <= out["accent"] <= 1:
        raise MatrixShowError(f"{what}: accent must be 0 to 1")
    return out


def check_doc(doc: dict, duration: float) -> dict:
    """A clean copy of an authoring doc, or MatrixShowError."""
    if not isinstance(doc, dict) or doc.get("version") != VERSION:
        raise MatrixShowError(f"the show needs version {VERSION}")
    sections = doc.get("sections")
    if not isinstance(sections, list) or not sections or len(sections) > MAX_SECTIONS:
        raise MatrixShowError(f"the show needs 1 to {MAX_SECTIONS} sections")
    clean = []
    for i, s in enumerate(sections):
        if not isinstance(s, dict):
            raise MatrixShowError(f"section {i + 1} must be an object")
        try:
            start = float(s.get("start"))
        except (TypeError, ValueError):
            raise MatrixShowError(f"section {i + 1} needs a start time") from None
        name = str(s.get("name") or "").strip()
        if not name or len(name) > 40:
            raise MatrixShowError(f"section {i + 1} needs a name of 1 to 40 characters")
        clean.append({"start": round(start, 3), "name": name,
                      "own": _cue_options(s.get("own"), f"section {i + 1}")})
    if clean[0]["start"] != 0:
        raise MatrixShowError("the first section must start at 0")
    for a, b in zip(clean, clean[1:]):
        if b["start"] - a["start"] < MIN_SECTION_S - 1e-6:
            raise MatrixShowError("sections must be in order and at least "
                                  f"{MIN_SECTION_S:g} s long")
    if duration and clean[-1]["start"] > duration - MIN_SECTION_S + 1e-6:
        raise MatrixShowError("the last section starts too close to the end of the song")
    assign = doc.get("assign") or {}
    if not isinstance(assign, dict):
        raise MatrixShowError("assign must be an object")
    return {"version": VERSION, "sections": clean,
            "assign": {str(k): _cue_options(v, f"section name {k!r}") for k, v in assign.items()}}


def cues(doc: dict, duration: float) -> List[dict]:
    """The cues to play: one per section with an animation, with its settings."""
    out = []
    sections = doc["sections"]
    for s, end in zip(sections, _ends(sections, duration)):
        options = s.get("own") or doc["assign"].get(s["name"])
        if not options or not options.get("animation") or end <= s["start"]:
            continue
        out.append(dict(options, start=s["start"], end=round(float(end), 3), section=s["name"]))
    return out


# ---------------------------------------------------------------------------
# Animations
# ---------------------------------------------------------------------------

def list_animations(folder: str = ANIMATIONS_DIR) -> List[dict]:
    """Image files under ``folder`` (relative paths), with their size and frame count."""
    from PIL import Image
    found = []
    if not os.path.isdir(folder):
        return found
    for root, dirs, files in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for name in sorted(files):
            if not name.lower().endswith(IMAGE_TYPES) or name.startswith("."):
                continue
            path = os.path.join(root, name)
            rel = os.path.relpath(path, folder).replace(os.sep, "/")
            try:
                with Image.open(path) as im:
                    found.append({"name": rel, "width": im.width, "height": im.height,
                                  "frames": getattr(im, "n_frames", 1)})
            except Exception as e:      # a broken file shouldn't hide the rest
                found.append({"name": rel, "error": str(e)})
    return found


def animation_path(name: str, folder: str = ANIMATIONS_DIR) -> str:
    """The file for an animation name, refusing anything outside ``folder``."""
    root = os.path.realpath(folder)
    path = os.path.realpath(os.path.join(root, name))
    if not path.startswith(root + os.sep) or not name.lower().endswith(IMAGE_TYPES):
        raise MatrixShowError(f"{name!r} isn't an animation under research/animations")
    if not os.path.isfile(path):
        raise MatrixShowError(f"animation {name!r} not found")
    return path


def load_frames(path: str) -> list:
    """Every frame as a full RGB picture, transparency shown as black (lights off)."""
    from PIL import Image, ImageSequence
    frames = []
    with Image.open(path) as im:
        for frame in ImageSequence.Iterator(im):
            rgba = frame.convert("RGBA")       # Pillow applies GIF disposal when seeking
            black = Image.new("RGB", rgba.size, (0, 0, 0))
            black.paste(rgba, mask=rgba.getchannel("A"))
            frames.append(black)
            if len(frames) >= MAX_SOURCE_FRAMES:
                break
    if not frames:
        raise MatrixShowError(f"{os.path.basename(path)} has no frames")
    return frames


def fit_frame(image, width: int, height: int, fit: str = "fit") -> np.ndarray:
    """One picture scaled to the grid: ``fit`` (whole picture, black bars),
    ``crop`` (fill the grid, cut the edges) or ``stretch``."""
    from PIL import Image
    w, h = image.size
    # Pixel art that is already small stays sharp; photos are averaged down
    resample = Image.NEAREST if (w <= width and h <= height) else Image.LANCZOS
    if fit == "stretch":
        out = image.resize((width, height), resample)
    else:
        scale = (min if fit == "fit" else max)(width / w, height / h)
        size = (max(1, round(w * scale)), max(1, round(h * scale)))
        scaled = image.resize(size, resample)
        out = Image.new("RGB", (width, height), (0, 0, 0))
        out.paste(scaled, ((width - size[0]) // 2, (height - size[1]) // 2))
    return np.asarray(out.convert("RGB"), dtype=np.uint8).copy()


# ---------------------------------------------------------------------------
# Compile
# ---------------------------------------------------------------------------

def compile_show(doc: dict, beats: Sequence[float], duration: float, width: int, height: int,
                 folder: str = ANIMATIONS_DIR) -> dict:
    """The matrix show file (a dict) for the Pi, checked with the Pi's own parser."""
    ms = _show_module()
    doc = check_doc(doc, duration)
    animations: Dict[str, List[np.ndarray]] = {}
    keys: Dict[tuple, str] = {}
    out_cues = []
    for cue in cues(doc, duration):
        key = (cue["animation"], cue["fit"])
        if key not in keys:
            frames = load_frames(animation_path(cue["animation"], folder))
            name = f"a{len(keys) + 1}"
            keys[key] = name
            animations[name] = [fit_frame(f, width, height, cue["fit"]) for f in frames]
        out_cues.append({"start": cue["start"], "end": cue["end"], "section": cue["section"],
                         "animation": keys[key], "step": cue["step"],
                         "beats_per_frame": cue["beats_per_frame"], "fps": cue["fps"],
                         "accent": cue["accent"]})
    data = ms.build(width, height, beats, animations, out_cues)
    try:
        ms.parse(data)
    except ms.MatrixShowError as e:
        raise MatrixShowError(f"the Pi wouldn't accept this show: {e}") from None
    size = len(to_bytes(data))
    if size > ms.MAX_BYTES:
        raise MatrixShowError(f"the show is {size / 1e6:.1f} MB, more than the Pi accepts "
                              f"({ms.MAX_BYTES // (1024 * 1024)} MB): use shorter animations")
    return data


def to_bytes(data: dict) -> bytes:
    return json.dumps(data, separators=(",", ":")).encode()


# ---------------------------------------------------------------------------
# Saved authoring files
# ---------------------------------------------------------------------------

def doc_path(song: str, folder: str = SHOWS_DIR) -> str:
    if not song or "/" in song or "\\" in song or song.startswith("."):
        raise MatrixShowError(f"bad song name {song!r}")
    return os.path.join(folder, song + ".json")


def load_doc(song: str, folder: str = SHOWS_DIR) -> Optional[dict]:
    path = doc_path(song, folder)
    if not os.path.isfile(path):
        return None
    with open(path) as f:
        return json.load(f)


def save_doc(song: str, doc: dict, folder: str = SHOWS_DIR) -> str:
    """Write the authoring file atomically; returns its path."""
    os.makedirs(folder, exist_ok=True)
    path = doc_path(song, folder)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(doc, f, indent=1)
    os.replace(tmp, path)
    return path
