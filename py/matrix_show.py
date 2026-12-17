"""Matrix show files: pre-rendered animations for an LED grid, cued to song time.

The pattern lab (Mac) turns GIFs and a song's sections into one file per song,
``<sequences_dir>/<song stem>/matrix.json``, next to the song's variant CSVs.
The Pi only reads it: no image decoding and no audio analysis on show nights.

Format (version 1)::

    {
      "version": 1,
      "width": 27, "height": 18,
      "beats": [0.52, 0.93, ...],                 # seconds, ascending
      "animations": {"snow": ["<base64 RGB>", ...]},  # width*height*3 bytes each
      "cues": [
        {"start": 0.0, "end": 21.4, "section": "verse", "animation": "snow",
         "step": "beat", "beats_per_frame": 1, "fps": 8, "accent": 0.3}
      ]
    }

* ``step = "beat"`` moves to the next frame every ``beats_per_frame`` beats
  (fractions allowed); ``"fps"`` moves ``fps`` frames a second. Animations loop.
* ``accent`` (0-1) dims the frame by that much between beats and brings it back
  to full on each beat, fading out over most of the beat.

The frame depends only on the song time (:meth:`MatrixShow.frame_at`), so a
dropped or throttled frame can't make the animation drift. Outside every cue
``frame_at`` returns None and the LED config's normal pattern draws instead.

Imports only the standard library and numpy: the Pi has no Pillow or librosa.
"""
import base64
import bisect
import collections
import json
import logging
import math
import os

import numpy

log = logging.getLogger(__name__)

VERSION = 1
FILE_NAME = "matrix.json"
STEP_MODES = ("beat", "fps")

# Limits for a file that may arrive by upload
MAX_PIXELS = 4096          # width * height
MAX_FRAMES = 2000          # over all animations
MAX_CUES = 2000
MAX_BEATS = 50000
MAX_BYTES = 5 * 1024 * 1024
MAX_FPS = 120.0

# How long the beat accent takes to fade, as a share of the beat
ACCENT_FADE = 0.6
# Fade time when the beat length is unknown (no next beat), seconds
ACCENT_FADE_S = 0.3

#: Where the song is for one frame of lights. ``seconds`` is song time,
#: ``show`` the song's MatrixShow (or None). Sent with the levels in the same
#: output command, so the two can't get out of step.
SongPosition = collections.namedtuple("SongPosition", "seconds show")


class MatrixShowError(ValueError):
    """The file is not a usable matrix show."""


Cue = collections.namedtuple(
    "Cue", "start end section animation step beats_per_frame fps accent")


def encode_frame(frame):
    """An (height, width, 3) uint8 array -> base64 text for the file."""
    data = numpy.ascontiguousarray(frame, dtype=numpy.uint8).tobytes()
    return base64.b64encode(data).decode("ascii")


def build(width, height, beats, animations, cues):
    """The file's dict, from frames as arrays (used by the pattern lab).

    :param animations: ``{name: [(height, width, 3) uint8 arrays]}``
    :param cues: dicts with the cue keys described in the module docstring
    """
    return {
        "version": VERSION,
        "width": int(width),
        "height": int(height),
        "beats": [round(float(b), 4) for b in beats],
        "animations": {name: [encode_frame(f) for f in frames]
                       for name, frames in animations.items()},
        "cues": [dict(c) for c in cues],
    }


def _number(value, what, low=None, high=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise MatrixShowError("%s must be a number" % what)
    value = float(value)
    if not math.isfinite(value):
        raise MatrixShowError("%s must be finite" % what)
    if low is not None and value < low:
        raise MatrixShowError("%s must be at least %g" % (what, low))
    if high is not None and value > high:
        raise MatrixShowError("%s must be at most %g" % (what, high))
    return value


def _whole(value, what, low, high):
    if isinstance(value, bool) or not isinstance(value, int):
        raise MatrixShowError("%s must be a whole number" % what)
    if not low <= value <= high:
        raise MatrixShowError("%s must be %d to %d" % (what, low, high))
    return value


def parse(data):
    """Check a matrix show and return a :class:`MatrixShow`.

    :param data: the file's bytes or text, or the already-parsed dict
    :raises MatrixShowError: on anything the show couldn't play
    """
    if isinstance(data, (bytes, bytearray)):
        if len(data) > MAX_BYTES:
            raise MatrixShowError("file is larger than %d MB" % (MAX_BYTES // (1024 * 1024)))
        try:
            data = data.decode("utf-8")
        except UnicodeDecodeError:
            raise MatrixShowError("not UTF-8 text") from None
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except ValueError as err:
            raise MatrixShowError("not JSON (%s)" % err) from None
    if not isinstance(data, dict):
        raise MatrixShowError("must be a JSON object")

    if data.get("version") != VERSION:
        raise MatrixShowError("version must be %d" % VERSION)
    width = _whole(data.get("width"), "width", 1, MAX_PIXELS)
    height = _whole(data.get("height"), "height", 1, MAX_PIXELS)
    if width * height > MAX_PIXELS:
        raise MatrixShowError("grid is larger than %d pixels" % MAX_PIXELS)

    beats = data.get("beats", [])
    if not isinstance(beats, list) or len(beats) > MAX_BEATS:
        raise MatrixShowError("beats must be a list of up to %d times" % MAX_BEATS)
    beats = [_number(b, "beat time", low=0) for b in beats]
    if any(b2 <= b1 for b1, b2 in zip(beats, beats[1:])):
        raise MatrixShowError("beats must be in ascending order")

    animations = data.get("animations")
    if not isinstance(animations, dict):
        raise MatrixShowError("animations must be an object")
    size = width * height * 3
    frames = {}
    total = 0
    for name, encoded in animations.items():
        if not isinstance(encoded, list) or not encoded:
            raise MatrixShowError("animation %r needs at least one frame" % name)
        total += len(encoded)
        if total > MAX_FRAMES:
            raise MatrixShowError("more than %d frames in all" % MAX_FRAMES)
        decoded = []
        for i, text in enumerate(encoded):
            try:
                raw = base64.b64decode(text, validate=True)
            except (TypeError, ValueError):
                raise MatrixShowError("animation %r frame %d is not base64" % (name, i)) from None
            if len(raw) != size:
                raise MatrixShowError("animation %r frame %d has %d bytes, a %dx%d grid needs %d"
                                      % (name, i, len(raw), width, height, size))
            frame = numpy.frombuffer(raw, dtype=numpy.uint8).reshape(height, width, 3)
            decoded.append(frame)
        frames[name] = decoded

    cues = data.get("cues")
    if not isinstance(cues, list) or len(cues) > MAX_CUES:
        raise MatrixShowError("cues must be a list of up to %d cues" % MAX_CUES)
    parsed = []
    for i, cue in enumerate(cues):
        what = "cue %d" % i
        if not isinstance(cue, dict):
            raise MatrixShowError("%s must be an object" % what)
        start = _number(cue.get("start"), what + " start", low=0)
        end = _number(cue.get("end"), what + " end", low=0)
        if end <= start:
            raise MatrixShowError("%s ends before it starts" % what)
        animation = cue.get("animation")
        if animation not in frames:
            raise MatrixShowError("%s uses unknown animation %r" % (what, animation))
        step = cue.get("step", "beat")
        if step not in STEP_MODES:
            raise MatrixShowError("%s step must be one of %s" % (what, ", ".join(STEP_MODES)))
        per = _number(cue.get("beats_per_frame", 1), what + " beats_per_frame",
                      low=1.0 / 64, high=1024)
        fps = _number(cue.get("fps", 8), what + " fps", low=0.01, high=MAX_FPS)
        accent = _number(cue.get("accent", 0), what + " accent", low=0, high=1)
        section = cue.get("section", "")
        parsed.append(Cue(start, end, str(section)[:64], animation, step, per, fps, accent))
    parsed.sort(key=lambda c: c.start)
    for a, b in zip(parsed, parsed[1:]):
        if b.start < a.end:
            raise MatrixShowError("cues at %.2fs and %.2fs overlap" % (a.start, b.start))
    return MatrixShow(width, height, beats, frames, parsed)


class MatrixShow(object):
    """A parsed matrix show. Build it with :func:`parse` or :func:`load`."""

    def __init__(self, width, height, beats, animations, cues):
        self.width = width
        self.height = height
        self.beats = list(beats)
        self.animations = animations
        self.cues = list(cues)
        self._starts = [c.start for c in self.cues]

    def cue_at(self, seconds):
        """The cue playing at ``seconds``, or None."""
        i = bisect.bisect_right(self._starts, seconds) - 1
        if i >= 0 and seconds < self.cues[i].end:
            return self.cues[i]
        return None

    def beat_position(self, seconds):
        """Beats since the first beat, with the fraction to the next (0 before it)."""
        beats = self.beats
        if not beats or seconds <= beats[0]:
            return 0.0
        k = bisect.bisect_right(beats, seconds) - 1
        if k + 1 < len(beats):
            return k + (seconds - beats[k]) / (beats[k + 1] - beats[k])
        # after the last beat: carry on at the last beat length
        if len(beats) > 1:
            return k + (seconds - beats[k]) / (beats[k] - beats[k - 1])
        return float(k)

    def frame_index(self, cue, seconds):
        """Which of the cue's animation frames shows at ``seconds``."""
        count = len(self.animations[cue.animation])
        if cue.step == "beat" and len(self.beats) > 1:
            done = self.beat_position(seconds) - self.beat_position(cue.start)
            step = int(math.floor(done / cue.beats_per_frame + 1e-9))
        else:
            step = int(math.floor((seconds - cue.start) * cue.fps + 1e-9))
        return max(step, 0) % count

    def accent_level(self, cue, seconds):
        """Brightness 0-1 for the beat accent at ``seconds`` (1 with no accent)."""
        if cue.accent <= 0 or not self.beats:
            return 1.0
        k = bisect.bisect_right(self.beats, seconds) - 1
        if k < 0:
            return 1.0 - cue.accent
        if k + 1 < len(self.beats):
            fade = ACCENT_FADE * (self.beats[k + 1] - self.beats[k])
        else:
            fade = ACCENT_FADE_S
        pulse = max(0.0, 1.0 - (seconds - self.beats[k]) / fade) if fade > 0 else 0.0
        return 1.0 - cue.accent * (1.0 - pulse)

    def frame_at(self, seconds):
        """The (height, width, 3) uint8 picture at song time ``seconds``, or None."""
        cue = self.cue_at(seconds)
        if cue is None:
            return None
        frame = self.animations[cue.animation][self.frame_index(cue, seconds)]
        level = self.accent_level(cue, seconds)
        if level >= 1.0:
            return frame
        return (frame * level).astype(numpy.uint8)


def path_for_song(sequences_dir, song_path):
    """Where a song's matrix show lives."""
    import sequence_select
    return os.path.join(sequence_select.variant_dir(sequences_dir, song_path), FILE_NAME)


def load(path):
    """Read and check a matrix show file. Raises OSError or MatrixShowError."""
    size = os.path.getsize(path)
    if size > MAX_BYTES:
        raise MatrixShowError("file is larger than %d MB" % (MAX_BYTES // (1024 * 1024)))
    with open(path, "rb") as f:
        return parse(f.read())


def load_for_song(sequences_dir, song_path):
    """The song's MatrixShow, or None when it has none or it can't be used.

    Never raises: a bad file is logged and the normal patterns play.
    """
    if not sequences_dir or not song_path:
        return None
    path = path_for_song(sequences_dir, song_path)
    if not os.path.isfile(path):
        return None
    try:
        show = load(path)
    except (OSError, MatrixShowError) as err:
        log.warning("Matrix show %s not used: %s", path, err)
        return None
    log.info("Matrix show %s: %dx%d, %d cues, %d animations", path, show.width,
             show.height, len(show.cues), len(show.animations))
    return show
