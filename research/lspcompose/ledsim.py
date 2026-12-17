"""
What the show's LEDs would do for a sequence, drawn by the show's own code.

The configs are read the way the Pi reads them: the repo's defaults.cfg with a
config folder (deploy/local/<pi>/config) on top, plus settings to try. All of
it is combined in a private temp folder that is deleted again, so neither the
repo nor the config folder changes. Then every CSV row goes through the real
LedOutput and led_module / led_matrix drivers with a sender that records the
pixels instead of sending them.

Time is song time, never the clock on the wall: max_fps, update_throttle and
the CHASE beat detector see the same timing as on the Pi, and rendering the
same thing twice gives the same frames. light_delay is not applied, as in the
rest of the lab.
"""

import configparser
import os
import sys
import tempfile
from typing import Dict, List, NamedTuple, Optional, Sequence, Tuple

import numpy as np

REPO_DIR = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
REPO_CONFIG = os.path.join(REPO_DIR, "config")
MAX_PIXELS = 20000          # a typo in matrix_width shouldn't take the Mac's memory


class LedSimError(ValueError):
    """Settings the simulator (and usually the show) can't use."""


def _show_modules():
    """Import the show's modules (they need SYNCHRONIZED_LIGHTS_HOME and py/ on the path)."""
    os.environ.setdefault("SYNCHRONIZED_LIGHTS_HOME", REPO_DIR)
    py_dir = os.path.join(REPO_DIR, "py")
    if py_dir not in sys.path:
        sys.path.insert(0, py_dir)
    import configuration_manager
    import led_module
    from outputs.led import LedOutput
    return configuration_manager, led_module, LedOutput


# ---------------------------------------------------------------------------
# Settings the lab may show and change. Anything not listed here (addresses,
# tokens, passwords) never leaves the config files.
# ---------------------------------------------------------------------------

def _setting(key, kind, when="all", section="led", choices=None, hint=""):
    return {"key": key, "type": kind, "when": when, "section": section,
            "choices": choices or [], "hint": hint}


def settings_schema() -> List[dict]:
    """The LED settings in form order. ``when`` is all, strip, matrix, group or nanoleaf."""
    _show_modules()
    import led_matrix
    from led_color_maps import lspi_color_maps
    maps = ["MONO", "FREQ1", "FREQ1A", "MAP1", "MAP1A", "MAP2", "MAP2A"] + sorted(lspi_color_maps.map)
    return [
        _setting("led_configuration", "choice", choices=["STRIP", "MATRIX"]),
        _setting("led_channel_configuration", "choice", choices=["MIRROR", "EXTEND", "LEDONLY"]),
        _setting("led_channel_count", "int"),
        _setting("max_brightness", "int", hint="1-100"),
        _setting("max_fps", "float", hint="0 = no cap"),
        _setting("update_throttle", "int", hint="frames skipped between draws"),
        _setting("pattern_type", "choice", "strip", choices=["CBARS", "FULL", "LBARS", "GROUP"]),
        _setting("pattern_color_map", "choice", "strip", choices=maps),
        _setting("pattern_color", "text", "strip", hint="r,g,b"),
        _setting("per_channel", "int", "strip"),
        _setting("custom_per_channel", "text", "strip", hint="2,4,2,8"),
        _setting("group_size", "int", "group"),
        _setting("group_pixels", "int", "group"),
        _setting("group_mode", "choice", "group", choices=["FREQ", "CHASE"]),
        _setting("group_colors", "text", "group", hint="red / white / green"),
        _setting("group_min_step", "float", "group", hint="seconds"),
        _setting("strip_pixels", "int", "group", hint="sACN only"),
        _setting("matrix_width", "int", "matrix"),
        _setting("matrix_height", "int", "matrix"),
        _setting("matrix_pattern_type", "text", "matrix", hint=",".join(led_matrix.PATTERNS)),
        _setting("beats", "int", "matrix", hint="pattern change threshold"),
        _setting("image_path", "text", "matrix"),
        _setting("banner_text", "text", "matrix"),
        _setting("matrix_start", "choice", "matrix", choices=list(led_matrix.START_CORNERS)),
        _setting("matrix_direction", "choice", "matrix", choices=list(led_matrix.DIRECTIONS)),
        _setting("matrix_zigzag", "choice", "matrix", choices=["True", "False"]),
        _setting("matrix_skip_pixels", "int", "matrix"),
        _setting("matrix_total_pixels", "int", "matrix"),
        _setting("matrix_show", "choice", "matrix", choices=["True", "False"],
                 hint="play the song's matrix show (Matrix tab)"),
        _setting("leds", "int", "nanoleaf", "nanoleaf", hint="LEDs on the device"),
        _setting("reverse", "choice", "nanoleaf", "nanoleaf", choices=["True", "False"]),
    ]


# ---------------------------------------------------------------------------
# Config files
# ---------------------------------------------------------------------------

def _read(path: str) -> configparser.RawConfigParser:
    parser = configparser.RawConfigParser(allow_no_value=True)
    try:
        with open(path) as f:
            parser.read_file(f)
    except (configparser.Error, UnicodeDecodeError) as e:
        raise LedSimError(f"{os.path.basename(path)}: {e}") from None
    return parser


def led_files(config_dir: str) -> Dict[str, str]:
    """
    LED config name -> path: the folder's own, the repo's config/ files and the
    contrib templates (a template lets you try lights you don't have yet).
    """
    found = {}
    for folder in (os.path.join(REPO_CONFIG, "contrib"), REPO_CONFIG, config_dir):
        if not os.path.isdir(folder):
            continue
        for name in sorted(os.listdir(folder)):
            path = os.path.join(folder, name)
            if not name.endswith(".cfg") or not os.path.isfile(path):
                continue
            try:
                if _read(path).has_section("led"):
                    found[name] = path
            except LedSimError:
                continue
    return found


def active_files(config_dir: str) -> List[str]:
    """The LED configs the show in this folder uses (``[configs] led_config``)."""
    path = os.path.join(config_dir, "overrides.cfg")
    if not os.path.isfile(path):
        return []
    value = _read(path).get("configs", "led_config", fallback="") or ""
    return [n.strip() for n in value.split(",") if n.strip()]


def describe(config_dir: str) -> dict:
    """Every LED config in reach with its listed settings, and which ones the show uses."""
    schema = settings_schema()
    files = {}
    for name, path in led_files(config_dir).items():
        parser = _read(path)
        files[name] = {
            "connection": (parser.get("led", "led_connection", fallback="") or "").upper(),
            "template": os.path.dirname(path) != os.path.abspath(config_dir),
            "values": {s["key"]: (parser.get(s["section"], s["key"], fallback="") or "").strip()
                       for s in schema}}
    return {"schema": schema, "files": files, "active": active_files(config_dir)}


def _apply(parser, overrides: Dict[str, object], schema: Dict[str, dict], name: str) -> None:
    for key, value in overrides.items():
        if key not in schema:
            raise LedSimError(f"{name}: {key} can't be changed here")
        text = str(value).strip()
        if "\n" in text or "\r" in text:
            raise LedSimError(f"{name}: {key} must be one line")
        section = schema[key]["section"]
        if not parser.has_section(section):
            parser.add_section(section)
        parser.set(section, key, text)


def load_leds(config_dir: str, names: Sequence[str], overrides: Dict[str, Dict[str, object]]):
    """
    Parse LED configs as the Pi would, with ``overrides`` ({file: {key: value}}).

    Returns (configuration, LED entries, problems); see
    configuration_manager.load_channel_config.
    """
    configuration_manager, _, _ = _show_modules()
    schema = {s["key"]: s for s in settings_schema()}
    paths = led_files(config_dir)
    unknown = [n for n in names if n not in paths]
    if unknown:
        raise LedSimError(f"no LED config named {', '.join(unknown)}")

    # Only the sections that decide the channels: [api] and friends hold secrets
    own = os.path.join(config_dir, "overrides.cfg")
    main = _read(own) if os.path.isfile(own) else configparser.RawConfigParser(allow_no_value=True)
    for section in main.sections():
        if section not in ("hardware", "configs"):
            main.remove_section(section)
    if not main.has_section("configs"):
        main.add_section("configs")
    main.set("configs", "led_config", ",".join(names))

    with tempfile.TemporaryDirectory(prefix="lsp-ledsim-") as tmp:      # mode 0700
        with open(os.path.join(REPO_CONFIG, "defaults.cfg")) as src, \
                open(os.path.join(tmp, "defaults.cfg"), "w") as dst:
            dst.write(src.read())
        with open(os.path.join(tmp, "overrides.cfg"), "w") as f:
            main.write(f)
        for name in names:
            parser = _read(paths[name])
            if parser.has_section("nanoleaf"):
                parser.remove_option("nanoleaf", "token")
                parser.remove_option("nanoleaf", "token_file")
            _apply(parser, overrides.get(name, {}), schema, name)
            with open(os.path.join(tmp, name), "w") as f:
                parser.write(f)
        try:
            return configuration_manager.load_channel_config(tmp, home_dir=REPO_DIR)
        except (ValueError, configparser.Error) as e:
            raise LedSimError(str(e)) from None


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------

class Recorder:
    """A sender that keeps the last frame instead of sending it."""

    def __init__(self):
        self.frame: Optional[bytes] = None

    def send(self, data):
        self.frame = bytes(data)

    def take(self) -> Optional[bytes]:
        frame, self.frame = self.frame, None
        return frame

    def describe(self):
        return "the pattern lab"

    def close(self):
        pass


class Render(NamedTuple):
    """One LED config's frames: ``pixels`` is uint8 [frames, height, width, 3]."""
    name: str
    kind: str                       # "strip" or "matrix"
    times: np.ndarray               # seconds into the song, one per frame
    pixels: np.ndarray


def sent_frames(times: np.ndarray, max_fps: float) -> List[Tuple[float, int]]:
    """
    (send time, row) for rows arriving at ``times``, as ThreadedOutput sends
    them: at most ``max_fps`` a second, and the newest row wins.
    """
    if not max_fps:
        return [(float(t), i) for i, t in enumerate(times)]
    interval, out, i, last = 1.0 / max_fps, [], 0, -np.inf
    while i < len(times):
        at = max(float(times[i]), last + interval)
        newest = max(i, int(np.searchsorted(times, at + 1e-9, side="right")) - 1)
        out.append((at, newest))
        last, i = at, newest + 1
    return out


def _pixel_count(settings) -> int:
    if settings.led_configuration == "MATRIX":
        return settings.matrix_width * settings.matrix_height
    if settings.custom_per_channel:
        return sum(settings.custom_per_channel)
    return settings.led_count * settings.per_channel


def _whole(value, what) -> int:
    try:
        return int(str(value or "0").strip() or 0)
    except ValueError:
        raise LedSimError(f"{what} = {value!r} is not a whole number") from None


def render_led(entry: dict, levels: np.ndarray, times: np.ndarray,
               window: Tuple[float, float], show=None) -> Render:
    """
    Draw one LED config. Every frame from the start of the song is drawn, since
    patterns such as MBARS and PINWHEEL build on earlier frames; only those
    inside ``window`` (start, end seconds) are kept, plus the one showing as it opens.

    ``show`` is a song's ``matrix_show.MatrixShow``: each row then carries its
    song position, as on the Pi, and grids with ``matrix_show = True`` play it.
    """
    _, led_module, LedOutput = _show_modules()
    import driver_nanoleaf

    settings, name = entry["settings"], entry["name"]
    if settings.led_connection not in led_module.NATIVE_CONNECTIONS:
        raise LedSimError(f"{name}: led_connection = {settings.led_connection} can't run on Neo")
    nanoleaf = settings.led_connection == "NANOLEAF"
    device_leds = _whole(settings.nanoleaf.get("leds"), "leds") if nanoleaf else 0
    if nanoleaf and device_leds < 1:
        raise LedSimError(f"{name}: set leds (the show asks the Nanoleaf how many it has; "
                          "the lab can't)")
    sizes = [_pixel_count(settings), device_leds, _whole(settings.strip_pixels, "strip_pixels"),
             _whole(settings.matrix_total_pixels, "matrix_total_pixels"),
             _whole(settings.matrix_skip_pixels, "matrix_skip_pixels"),
             _whole(settings.group_size, "group_size") * _whole(settings.group_pixels or 1,
                                                                "group_pixels")]
    if max(sizes) > MAX_PIXELS:
        raise LedSimError(f"{name}: {max(sizes)} pixels is more than the lab draws ({MAX_PIXELS})")

    sender = Recorder()
    try:
        led = led_module.Led(settings, sender=sender)
    except (ValueError, ZeroDivisionError, IndexError) as e:
        raise LedSimError(f"{name}: {e}") from None
    output = LedOutput(led, entry["channel_configuration"], entry["physical_gpio_len"],
                       entry["gpio_len"], name=name, start=entry["channel_start"],
                       end=entry["channel_end"])
    now = [0.0]
    if getattr(led, "group", None) is not None:
        led.group.beats.clock = lambda: now[0]

    matrix = settings.led_configuration == "MATRIX"
    import matrix_show
    position = matrix_show.SongPosition

    def seen(data):
        """The pixels as you would see them: grid upright, strip from its first LED."""
        if nanoleaf:
            string = np.frombuffer(data, dtype=np.uint8).reshape(-1, 3)
            string = driver_nanoleaf.fit_pixels(string, device_leds, led.fit)
            if driver_nanoleaf.parse_bool(settings.nanoleaf.get("reverse")):
                string = string[::-1]
            if not matrix:
                return string[None]
            lit = np.zeros((max(led.wiring.total, device_leds), 3), dtype=np.uint8)
            lit[:device_leds] = string
            return led.wiring.to_grid(lit.tobytes())
        if matrix:
            return led.wiring.to_grid(data)
        return np.frombuffer(data, dtype=np.uint8).reshape(1, -1, 3)

    start, end = window
    max_fps = settings.max_fps if (nanoleaf or settings.threaded) else 0
    kept_times, kept, before = [], [], None
    for at, row in sent_frames(times, max_fps):
        if at >= end:
            break
        now[0] = at
        try:
            if show is None:
                output.write_frame(levels[row])
            else:
                output.write_frame(levels[row], position(float(times[row]), show))
        except Exception as e:      # the show logs it and the LEDs stay as they were
            raise LedSimError(f"{name}: drawing fails at {at:.1f} s "
                              f"({type(e).__name__}: {e})") from e
        data = sender.take()
        if data is None:                        # skipped by update_throttle
            continue
        if at < start:
            before = data
            continue
        if not kept and before is not None and at > start:
            kept_times.append(start)
            kept.append(seen(before))
        kept_times.append(at)
        kept.append(seen(data))
    if not kept and before is not None:
        kept_times, kept = [start], [seen(before)]
    if not kept:
        raise LedSimError(f"{name}: nothing is drawn in this part of the song")
    return Render(name, "matrix" if matrix else "strip",
                  np.asarray(kept_times, dtype=np.float32), np.stack(kept))


def render(config_dir: str, names: Sequence[str], levels: np.ndarray, times: np.ndarray,
           overrides: Optional[Dict[str, Dict[str, object]]] = None,
           window: Optional[Tuple[float, float]] = None,
           show=None) -> Tuple[List[Render], List[str]]:
    """
    Frames for each LED config in ``names`` (in led_config order), and warnings.

    ``levels`` is [rows, show channels] in 0..1 and ``times`` each row's start.
    A config that can't be drawn becomes a warning, as the show skips it and
    carries on. ``show`` is the song's matrix show, if any (see render_led).
    """
    levels = np.asarray(levels, dtype=np.float32)
    config, entries, problems = load_leds(config_dir, names, overrides or {})
    warnings = list(problems)
    channels = config.hardware.gpio_len
    if levels.shape[1] != channels:
        warnings.append(f"this sequence has {levels.shape[1]} columns, but the show would have "
                        f"{channels} channels with these settings and refuse the CSV. "
                        + ("Missing channels are dark here." if levels.shape[1] < channels
                           else "Extra columns are ignored here."))
        fitted = np.zeros((len(levels), channels), dtype=np.float32)
        keep = min(channels, levels.shape[1])
        fitted[:, :keep] = levels[:, :keep]
        levels = fitted
    renders = []
    for entry in entries:
        try:
            renders.append(render_led(entry, levels, times, window or (0.0, np.inf), show))
        except LedSimError as e:
            warnings.append(str(e))
    return renders, warnings
