"""
The pattern lab's local web GUI (FastAPI). Run with `python -m research.lab serve`.

Binds 127.0.0.1 only. Requests must name localhost in the Host header (so a
web page can't reach it through DNS rebinding) and writes must be JSON (so a
cross-site form can't post to it). Builds run one at a time in a background
thread; the page polls /api/jobs/<id>.
"""

import contextlib
import io
import json
import os
import re
import struct
import threading
import time
import traceback
import uuid
from typing import Dict, List, Literal, Optional
from urllib.parse import quote

import numpy as np
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import store
from .grid import GridError, GridLink
from .pi import NeedLogin, PiClient, PiError, pi_variant_name

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
BUNDLE_KEYS = ("song", "channels", "variants", "built_at", "relays", "clip_start_s",
               "clip_seconds", "tempo_bpm")
LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]", "testserver"}
#: An sACN receiver typed into the real-grid panel: IPv4 or a host name
_HOST = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?")


class LightNames(BaseModel):
    names: Dict[int, str]                  # 0-based channel -> the light's name


class BuildRequest(BaseModel):
    songs: List[str]                       # paths relative to the music folder
    variants: List[str] = []               # empty = all
    relays: str = "ssr"
    clip_start: Optional[float] = None
    clip_seconds: float = 30.0
    channels: Optional[int] = None         # default: saved layout, else 7
    order: str = ""
    no_stems: bool = False


class PatternBody(BaseModel):
    base: str
    title: str = ""
    description: str = ""
    options: Dict[str, object] = {}


class MixBody(BaseModel):
    title: str = ""
    description: str = ""
    groups: List[Dict[str, object]]


class MusicDirBody(BaseModel):
    path: str


class ConfigDirBody(BaseModel):
    path: str


class LedRenderBody(BaseModel):
    song: str                              # bundle name
    variant: str
    part: Literal["clip", "full"] = "clip"
    files: List[str]                       # LED configs, in led_config order
    overrides: Dict[str, Dict[str, str]] = {}


class EditValuesBody(BaseModel):
    values: str                            # base64 uint8, rows x channels, row by row


class EditSaveBody(BaseModel):
    name: str
    title: str = ""
    description: str = ""
    source: str = ""                       # the variant or edit it started from
    values: str
    replace: bool = False


class MatrixDocBody(BaseModel):
    doc: Dict[str, object]


class MatrixEditBody(BaseModel):
    op: Literal["split", "merge", "move", "rename", "reset"]
    index: int = 0
    time: float = 0.0
    name: str = ""
    every: bool = True                     # rename: every section with that name
    snap: Literal["beat", "half", "off"] = "beat"


class MatrixPreviewBody(BaseModel):
    file: str                              # the grid's LED config
    variant: str                           # what the normal pattern follows between cues
    overrides: Dict[str, str] = {}         # the LED panel's tried settings for that file


class MatrixPushBody(BaseModel):
    song: str
    file: str
    as_song: Optional[str] = None


class GridModeBody(BaseModel):
    mode: Literal["off", "mirror", "check", "idle"]
    file: Optional[str] = None             # the grid's LED config (else the connected one)
    overrides: Dict[str, str] = {}         # the LED panel's tried settings for that file
    ip: str = ""                           # blank = the config's sacn_address


class GridFrameBody(BaseModel):
    rgb: str                               # base64, height x width x 3, upright


class RateBody(BaseModel):
    song: str
    variant: str
    stars: int
    note: str = ""


class LoginBody(BaseModel):
    url: Optional[str] = None
    username: str = "admin"
    password: str


class PushBody(BaseModel):
    song: str
    variants: List[str] = []
    as_song: Optional[str] = None
    replace: bool = False


class PlayBody(BaseModel):
    song: str
    variant: Optional[str] = None
    as_song: Optional[str] = None


class SetBody(BaseModel):
    song: str
    sequence: str
    as_song: Optional[str] = None


class Jobs:
    """At most one build at a time; output captured for the page."""

    def __init__(self):
        self.jobs: Dict[str, dict] = {}
        self.lock = threading.Lock()

    def busy(self) -> bool:
        return any(j["state"] == "running" for j in self.jobs.values())

    def start(self, argv: List[str], runner) -> str:
        with self.lock:
            if self.busy():
                raise HTTPException(409, "a build is already running")
            job_id = uuid.uuid4().hex[:8]
            job = {"id": job_id, "state": "running", "log": "", "argv": argv,
                   "started": time.time(), "code": None}
            self.jobs[job_id] = job

        def run():
            buf = io.StringIO()
            state = "failed"
            try:
                with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                    code = runner(argv)
                job["code"] = code
                state = "done" if code == 0 else "failed"
            except SystemExit as e:
                job["code"] = e.code
                state = "failed" if e.code else "done"
            except Exception:
                buf.write(traceback.format_exc())
            finally:
                job["log"] = buf.getvalue()
                job["finished"] = time.time()
                # Last, so a poller that sees the job end also sees its log
                job["state"] = state

        threading.Thread(target=run, daemon=True).start()
        return job_id


def _bundle_main(argv):
    import bundle
    return bundle.main(argv)


def _analyze_song(path: str, out_dir: str):
    """Beats and sections for a song, with the bundle builder's cache."""
    from lspcompose import audio as audio_mod
    audio = audio_mod.load(path)
    return audio_mod.analyze_cached(path, audio, os.path.join(out_dir, ".cache"))


def _parse_show(data: dict):
    """A compiled matrix show as the Pi's MatrixShow."""
    from lspcompose.matrixshow import _show_module
    return _show_module().parse(data)


def pack_renders(renders, warnings: List[str]) -> bytes:
    """
    LED frames for the page: a uint32 length, that many bytes of JSON
    ({warnings, leds: [{name, kind, frames, width, height}]}), then for each LED
    its float32 frame times and its RGB bytes. Little endian.
    """
    leds = [{"name": r.name, "kind": r.kind, "frames": len(r.times),
             "height": r.pixels.shape[1], "width": r.pixels.shape[2]} for r in renders]
    header = json.dumps({"warnings": warnings, "leds": leds}).encode()
    parts = [struct.pack("<I", len(header)), header]
    for r in renders:
        parts += [r.times.astype("<f4").tobytes(), r.pixels.tobytes()]
    return b"".join(parts)


def create_app(music_dir: str, pi_url: str, out_dir: str = store.OUT_DIR,
               local_patterns: Optional[str] = None, ratings_file: str = store.RATINGS_FILE,
               layout_file: str = store.LAYOUT_FILE, token_file: Optional[str] = None,
               build_runner=_bundle_main, pi_opener=None,
               settings_file: str = store.SETTINGS_FILE,
               deploy_dir: str = store.DEPLOY_DIR,
               shows_dir: Optional[str] = None, animations_dir: Optional[str] = None,
               analyzer=None, edits_dir: Optional[str] = None) -> FastAPI:
    from lspcompose import csvio, edits, ledsim, matrixshow, strategies, variants
    from lspcompose.timing import frames_per_row, row_times

    shows_dir = shows_dir or matrixshow.SHOWS_DIR
    animations_dir = animations_dir or matrixshow.ANIMATIONS_DIR
    analyzer = analyzer or _analyze_song
    edits_dir = edits_dir or edits.EDITS_DIR

    local_patterns = local_patterns or variants.LOCAL_FILE
    app = FastAPI(title="Pattern lab", docs_url=None, redoc_url=None)
    jobs = Jobs()
    state = {"pi_url": pi_url, "music_dir": os.path.abspath(music_dir),
             "config_dir": store.initial_config_dir(settings_file, deploy_dir)}

    def client() -> PiClient:
        kw = {"opener": pi_opener} if pi_opener else {}
        if token_file:
            kw["token_file"] = token_file
        return PiClient(state["pi_url"], **kw)

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        host = (request.headers.get("host") or "").rsplit(":", 1)[0]
        if host not in LOCAL_HOSTS:
            return JSONResponse({"detail": "the lab only answers on localhost"}, 403)
        if request.method in ("POST", "PUT", "DELETE") and \
                "application/json" not in request.headers.get("content-type", ""):
            if request.method != "DELETE":
                return JSONResponse({"detail": "send JSON"}, 415)
        response = await call_next(request)
        path = request.url.path
        if path == "/" or path.startswith("/static/") or \
                (path.startswith("/bundles/") and path.endswith((".html", ".json"))):
            # Check for a newer page and scripts after a git pull
            response.headers["Cache-Control"] = "no-cache"
        return response

    def pi_errors(fn):
        try:
            return fn()
        except NeedLogin as e:
            raise HTTPException(401, e.detail)
        except PiError as e:
            raise HTTPException(502 if e.status in (0, 500) else e.status, e.detail)

    # -- state ------------------------------------------------------------
    def library():
        try:
            return variants.load_library(variants.BUILTIN_FILE, local_patterns)
        except variants.PatternError as e:
            raise HTTPException(422, str(e))

    def layout_info():
        from lspcompose import layout as layout_mod
        if os.path.exists(layout_file):
            try:
                L = layout_mod.load(layout_file)
            except (ValueError, OSError) as e:
                return {"error": str(e)}
            return L.to_dict() | lights_info(L)
        return None

    def lights_info(L) -> dict:
        """Per channel: its name, whether it's a relay (nameable), and what it shows."""
        from lspcompose import layout as layout_mod
        from lspcompose import spectrum
        fft, warnings = layout_mod.resolve_fft(L)
        base = L.base_count
        bands, band_of = spectrum.pi_bands(base, fft.mapping, fft.min_frequency,
                                           fft.max_frequency, fft.frequencies)
        relays = {c for g in L.groups if g.kind == "relays" for c in g.channels}
        lights = []
        for c in range(L.gpio_len):
            if c in L.always_on:
                note = "always on"
            elif c in L.always_off:
                note = "always off"
            else:
                b = band_of[c if c < base else L.mirror_source(c)]
                note = f"band {b + 1} · {bands[b][0]:.0f}–{bands[b][1]:.0f} Hz"
            lights.append({"channel": c, "name": L.names.get(c, ""), "relay": c in relays,
                           "note": note})
        return {"lights": lights, "fft_summary": layout_mod.describe_fft(fft, base),
                "fft_warnings": warnings}

    @app.get("/api/state")
    def get_state():
        lib = library()
        bases = {b: {"types": {k: str(t) for k, t in variants.option_types(b).items()},
                     "defaults": variants.option_defaults(b), "needs_stems": variants.BASES[b][3]}
                 for b in variants.BASES}
        music = state["music_dir"]
        songs, truncated = store.scan_music(music) if os.path.isdir(music) else ([], False)
        settings = store.load_settings(settings_file)
        return {
            "music_dir": music,
            "music_dir_ok": os.path.isdir(music),
            "recent_music_dirs": settings.get("recent_music_dirs", []),
            "songs": songs,
            "songs_truncated": truncated,
            "songs_limit": store.MAX_SONGS,
            "bundles": {k: {kk: v[kk] for kk in BUNDLE_KEYS if kk in v}
                        for k, v in store.bundles(out_dir).items()},
            "patterns": [{"name": n, "source": lib.sources[n], "kind": variants.kind_label(s), **s}
                         for n, s in lib.patterns.items()],
            "mixes": [{"name": n, "source": lib.sources[n], **s} for n, s in lib.mixes.items()],
            "bases": bases,
            "relay_presets": {k: list(v) for k, v in strategies.RELAY_PRESETS.items()},
            "chase_patterns": sorted(strategies.PATTERNS),
            "layout": layout_info(),
            "ratings": store.ratings(path=ratings_file),
            "pi": {"url": state["pi_url"], "logged_in": bool(client().token)},
            "busy": jobs.busy(),
        }

    # -- music folder -------------------------------------------------------
    @app.post("/api/music-dir")
    def post_music_dir(body: MusicDirBody):
        try:
            path = store.resolve_music_dir(body.path)
        except ValueError as e:
            raise HTTPException(404, str(e))
        state["music_dir"] = path
        store.remember_music_dir(path, settings_file)
        songs, truncated = store.scan_music(path)
        return {"music_dir": path, "songs": len(songs), "truncated": truncated}

    # -- builds -----------------------------------------------------------
    @app.post("/api/build")
    def post_build(body: BuildRequest):
        if not body.songs:
            raise HTTPException(422, "pick at least one song")
        root = state["music_dir"]
        argv = [os.path.normpath(os.path.join(root, s)) for s in body.songs]
        for path in argv:
            if os.path.commonpath([root, path]) != root:
                raise HTTPException(422, f"{path} is outside the music folder")
        for path in argv:
            if not os.path.isfile(path):
                raise HTTPException(404, f"no such song: {path}")
        if body.channels:
            argv += ["--channels", str(body.channels)]
        elif os.path.exists(layout_file):
            argv += ["--layout", layout_file]
        else:
            argv += ["--channels", "7"]
        if body.variants:
            argv += ["--variants", ",".join(body.variants)]
        argv += ["--relays", body.relays, "--clip-seconds", str(body.clip_seconds),
                 "--out-dir", out_dir, "--local-patterns", local_patterns]
        if body.clip_start is not None:
            argv += ["--clip-start", str(body.clip_start)]
        if body.order:
            argv += ["--order", body.order]
        if body.no_stems:
            argv += ["--no-stems"]
        return {"job": jobs.start(argv, build_runner)}

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str):
        if job_id not in jobs.jobs:
            raise HTTPException(404, "no such job")
        return jobs.jobs[job_id]

    # -- patterns and mixes -------------------------------------------------
    def _write(patterns, mixes):
        try:
            store.save_local(None, patterns, mixes, local_patterns)
        except variants.PatternError as e:
            raise HTTPException(422, str(e))

    @app.put("/api/patterns/{name}")
    def put_pattern(name: str, body: PatternBody):
        patterns, mixes = store.local_entries(local_patterns)
        spec = {"title": body.title or name, "description": body.description, "base": body.base}
        spec.update(body.options)
        if name in mixes:
            raise HTTPException(409, f"{name} is already a mix")
        patterns[name] = spec
        _write(patterns, mixes)
        return {"saved": name}

    @app.delete("/api/patterns/{name}")
    def delete_pattern(name: str):
        patterns, mixes = store.local_entries(local_patterns)
        if name not in patterns:
            raise HTTPException(404, f"{name} isn't one of your patterns (built-ins can't be deleted)")
        del patterns[name]
        _write(patterns, mixes)
        return {"deleted": name}

    @app.put("/api/mixes/{name}")
    def put_mix(name: str, body: MixBody):
        patterns, mixes = store.local_entries(local_patterns)
        if name in patterns or name in variants.load_library(variants.BUILTIN_FILE, None).patterns:
            raise HTTPException(409, f"{name} is already a pattern")
        spec = {"title": body.title or name}
        if body.description:
            spec["description"] = body.description
        spec["groups"] = [{k: v for k, v in g.items() if v not in (None, "")} for g in body.groups]
        mixes[name] = spec
        _write(patterns, mixes)
        return {"saved": name}

    @app.delete("/api/mixes/{name}")
    def delete_mix(name: str):
        patterns, mixes = store.local_entries(local_patterns)
        if name not in mixes:
            raise HTTPException(404, f"no mix {name}")
        del mixes[name]
        _write(patterns, mixes)
        return {"deleted": name}

    # -- LED simulator ------------------------------------------------------
    def led_info():
        try:
            return {"config_dir": state["config_dir"],
                    "config_dirs": store.config_dirs(deploy_dir),
                    **ledsim.describe(state["config_dir"])}
        except ledsim.LedSimError as e:
            raise HTTPException(422, str(e))

    @app.get("/api/led")
    def get_led():
        return led_info()

    @app.post("/api/led/config-dir")
    def post_config_dir(body: ConfigDirBody):
        try:
            path = store.resolve_config_dir(body.path)
        except ValueError as e:
            raise HTTPException(404, str(e))
        state["config_dir"] = path
        store.remember_config_dir(path, settings_file)
        return led_info()

    def compare_show(body: LedRenderBody):
        """The song's matrix show for the first chosen grid with matrix_show on, if
        the song has one saved in the Matrix tab (as the Pi would play it)."""
        if not os.path.isfile(matrixshow.doc_path(body.song, shows_dir)):
            return None, []
        by_file = {g["file"]: g for g in grids()}
        for name in body.files:
            g = by_file.get(name)
            tried = body.overrides.get(name, {})
            if g is None or str(tried.get("matrix_show", g["matrix_show"])).strip().lower() != "true":
                continue
            try:
                width = int(tried.get("matrix_width") or g["width"])
                height = int(tried.get("matrix_height") or g["height"])
                return _parse_show(compiled(body.song, width, height)), []
            except (HTTPException, ValueError) as e:
                return None, [f"matrix show not drawn: {getattr(e, 'detail', e)}"]
        return None, []

    @app.post("/api/led/render")
    def post_led_render(body: LedRenderBody):
        manifest = store.bundles(out_dir).get(body.song)
        if manifest is None:
            raise HTTPException(404, f"no bundle for {body.song!r}")
        if body.variant not in [v["name"] for v in manifest["variants"]]:
            raise HTTPException(404, f"{body.variant!r} isn't in this bundle")
        if not body.files:
            raise HTTPException(422, "pick at least one LED config")
        window = None
        if body.part == "clip":
            start = manifest.get("clip_start_s", 0.0)
            window = (start, start + manifest.get("clip_seconds", 30.0))
        try:
            levels = csvio.read_csv(os.path.join(out_dir, body.song, "full", body.variant, "full.csv"),
                                    manifest.get("brightness_range", 255))
            times = row_times(len(levels), manifest.get("sample_rate", 44100),
                              manifest.get("timing_ms", 25))
            show, show_warnings = compare_show(body)
            renders, warnings = ledsim.render(state["config_dir"], body.files, levels, times,
                                              body.overrides, window, show)
            warnings = show_warnings + warnings
        except OSError as e:
            raise HTTPException(404, str(e))
        except ValueError as e:                 # LedSimError, or a CSV that doesn't parse
            raise HTTPException(422, str(e))
        if body.variant == "fft" and manifest.get("dead_1based"):
            off = ", ".join(map(str, manifest["dead_1based"]))
            warnings.append(f"the fft variant leaves always-off channels ({off}) dark; "
                            "in an FFT show the LEDs still follow them")
        return Response(pack_renders(renders, warnings), media_type="application/octet-stream")

    # -- matrix shows -----------------------------------------------------
    analyses: Dict[str, dict] = {}

    def bundle(song: str) -> dict:
        manifest = store.bundles(out_dir).get(song)
        if manifest is None:
            raise HTTPException(404, f"no bundle for {song!r}")
        return manifest

    def song_analysis(song: str) -> dict:
        """Beats, sections and a loudness curve for drawing (cached per song)."""
        manifest = bundle(song)
        if song not in analyses:
            source = os.path.join(state["music_dir"], manifest.get("song", ""))
            if not os.path.isfile(source):
                source = os.path.join(out_dir, song, "audio", "full.wav")
            try:
                feats = analyzer(source, out_dir)
            except Exception as e:
                raise HTTPException(422, f"can't analyse {song}: {e}")
            step = max(1, len(feats.energy_times) // 1500)
            analyses[song] = {
                "beats": [round(float(b), 3) for b in feats.beat_times],
                "tempo": round(float(feats.tempo), 1),
                "duration": float(manifest.get("duration_s") or feats.energy_times[-1]),
                "seg_times": [float(t) for t in feats.seg_times],
                "seg_labels": [int(x) for x in feats.seg_labels],
                "energy": {"times": [round(float(t), 3) for t in feats.energy_times[::step]],
                           "db": [round(float(d), 1) for d in feats.energy_db[::step]]},
                "features": feats}
        return analyses[song]

    def fresh_doc(info: dict) -> dict:
        return matrixshow.new_doc(info["seg_times"], info["seg_labels"], info["duration"])

    def current_doc(song: str, info: dict) -> dict:
        """The saved doc, else one from the analysis. A saved file that can't be
        used is a 422 and stays as it is: git doesn't back research/shows up."""
        path = matrixshow.doc_path(song, shows_dir)
        try:
            doc = matrixshow.load_doc(song, shows_dir)
            if doc is None:
                return fresh_doc(info)
            return matrixshow.check_doc(doc, info["duration"])
        except (ValueError, OSError) as e:      # MatrixShowError is a ValueError
            raise HTTPException(422, f"{path} can't be used ({e}). Fix or move it, or "
                                     "start over from the analysis.")

    def grids() -> List[dict]:
        try:
            described = ledsim.describe(state["config_dir"])
        except ledsim.LedSimError:
            return []
        out = []
        for name, f in described["files"].items():
            values = f["values"]
            if values.get("led_configuration", "").upper() != "MATRIX":
                continue
            try:
                width, height = int(values["matrix_width"]), int(values["matrix_height"])
            except (KeyError, ValueError):
                continue
            out.append({"file": name, "width": width, "height": height,
                        "active": name in described["active"], "template": f["template"],
                        "matrix_show": values.get("matrix_show", "")})
        out.sort(key=lambda g: (not g["active"], g["template"], g["file"]))
        return out

    def grid_size(file: str):
        for g in grids():
            if g["file"] == file:
                return g["width"], g["height"]
        raise HTTPException(404, f"{file!r} isn't a MATRIX LED config in {state['config_dir']}")

    def compiled(song: str, width: int, height: int, doc: Optional[dict] = None) -> dict:
        info = song_analysis(song)
        doc = doc if doc is not None else current_doc(song, info)
        try:
            return matrixshow.compile_show(doc, info["beats"], info["duration"], width, height,
                                           animations_dir)
        except matrixshow.MatrixShowError as e:
            raise HTTPException(422, str(e))

    def matrix_state(song: str, doc: Optional[dict] = None) -> dict:
        info = song_analysis(song)
        saved = os.path.isfile(matrixshow.doc_path(song, shows_dir))
        return {"song": song, "saved": saved, "doc": doc or current_doc(song, info),
                "analysis": {k: info[k] for k in ("beats", "tempo", "duration", "energy")},
                "animations": matrixshow.list_animations(animations_dir),
                "grids": grids(), "audio": f"/bundles/{song}/audio/full.wav",
                "variants": [v["name"] for v in bundle(song)["variants"]]}

    @app.get("/api/matrix/{song}")
    def get_matrix(song: str):
        return matrix_state(song)

    @app.put("/api/matrix/{song}")
    def put_matrix(song: str, body: MatrixDocBody):
        info = song_analysis(song)
        try:
            doc = matrixshow.check_doc(body.doc, info["duration"])
            matrixshow.save_doc(song, doc, shows_dir)
        except matrixshow.MatrixShowError as e:
            raise HTTPException(422, str(e))
        return matrix_state(song, doc)

    @app.post("/api/matrix/{song}/edit")
    def edit_matrix(song: str, body: MatrixEditBody):
        info = song_analysis(song)
        # "reset" is how to get past a saved file that can't be used
        doc = fresh_doc(info) if body.op == "reset" else current_doc(song, info)
        t = matrixshow.snap(body.time, info["beats"], body.snap)
        try:
            if body.op == "split":
                matrixshow.split(doc, t, info["duration"])
            elif body.op == "merge":
                matrixshow.merge(doc, body.index)
            elif body.op == "move":
                matrixshow.move(doc, body.index, t, info["duration"])
            elif body.op == "rename":
                matrixshow.rename(doc, body.index, body.name, body.every)
            matrixshow.save_doc(song, doc, shows_dir)
        except matrixshow.MatrixShowError as e:
            raise HTTPException(422, str(e))
        return matrix_state(song, doc)

    @app.post("/api/matrix/{song}/preview")
    def preview_matrix(song: str, body: MatrixPreviewBody):
        manifest = bundle(song)
        if body.variant not in [v["name"] for v in manifest["variants"]]:
            raise HTTPException(404, f"{body.variant!r} isn't in this bundle")
        width, height = grid_size(body.file)
        tried = dict(body.overrides)
        for key in ("matrix_width", "matrix_height"):
            tried.pop(key, None)        # the show is drawn at the file's size
        tried["matrix_show"] = "True"
        show = _parse_show(compiled(song, width, height))
        try:
            levels = csvio.read_csv(os.path.join(out_dir, song, "full", body.variant, "full.csv"),
                                    manifest.get("brightness_range", 255))
            times = row_times(len(levels), manifest.get("sample_rate", 44100),
                              manifest.get("timing_ms", 25))
            renders, warnings = ledsim.render(state["config_dir"], [body.file], levels, times,
                                              {body.file: tried}, None, show)
        except OSError as e:
            raise HTTPException(404, str(e))
        except ValueError as e:
            raise HTTPException(422, str(e))
        if not show.cues:
            warnings.append("no section has an animation yet: the grid plays its normal pattern")
        return Response(pack_renders(renders, warnings), media_type="application/octet-stream")

    @app.post("/api/pi/matrix-show")
    def pi_matrix_show(body: MatrixPushBody):
        width, height = grid_size(body.file)
        data = matrixshow.to_bytes(compiled(body.song, width, height))

        def go():
            c = client()
            target = store.resolve_pi_song(c, body.song, body.as_song)
            info = c.upload_matrix_show(target["index"], data)
            return {"song": target["name"], "size": len(data), "info": info}
        return pi_errors(go)

    # -- the real grid (lab/grid.py) ---------------------------------------
    grid = GridLink()
    app.router.on_shutdown.append(grid.disconnect)

    def build_grid(file: str, overrides: Dict[str, str], ip: str):
        """The grid's driver with a real sACN sender, from the config folder and tried settings."""
        import led_module
        if ip and not _HOST.fullmatch(ip):
            raise HTTPException(422, f"{ip!r} is not an IP address or host name")
        try:
            _, entries, problems = ledsim.load_leds(state["config_dir"], [file], {file: overrides})
        except ledsim.LedSimError as e:
            raise HTTPException(422, str(e))
        if not entries:
            raise HTTPException(422, "; ".join(problems) or f"{file} has no LEDs")
        settings = entries[0]["settings"]
        if settings.led_configuration != "MATRIX":
            raise HTTPException(422, f"{file} is not led_configuration = MATRIX")
        if settings.led_connection != "SACN":
            raise HTTPException(422, f"{file}: the lab drives sACN grids only "
                                     f"(led_connection = {settings.led_connection})")
        if ip:
            settings.sacn_address = ip
        try:
            led = led_module.Led(settings)
        except (ValueError, OSError) as e:
            raise HTTPException(422, f"{file}: {e}")
        # The address stays out of the page unless it was typed there
        return led, {"file": file, "address": ip or "sacn_address in the config",
                     "width": led.w, "height": led.h}

    @app.get("/api/grid")
    def get_grid():
        return grid.status()

    @app.post("/api/grid/mode")
    def post_grid_mode(body: GridModeBody):
        if body.file and body.mode != "off":
            path = ledsim.led_files(state["config_dir"]).get(body.file)
            # The file's mtime: an edit (a fixed sacn_address) rebuilds the driver
            target = (state["config_dir"], body.file, path and os.stat(path).st_mtime_ns,
                      json.dumps(body.overrides, sort_keys=True), body.ip.strip())
            if target != grid.target:
                led, info = build_grid(body.file, body.overrides, body.ip.strip())
                grid.connect(led, target, info)
        try:
            grid.set_mode(body.mode)
        except GridError as e:
            raise HTTPException(422, str(e))
        return grid.status()

    @app.post("/api/grid/frame")
    def post_grid_frame(body: GridFrameBody):
        import base64
        try:
            raw = base64.b64decode(body.rgb, validate=True)
        except ValueError:
            raise HTTPException(422, "rgb must be base64")
        try:
            sent = grid.frame(raw)
        except GridError as e:
            raise HTTPException(422, str(e))
        return {"sent": sent, "mode": grid.mode}

    # -- CSV editor -------------------------------------------------------
    def edit_manifest(song: str) -> dict:
        manifest = bundle(song)
        if manifest.get("brightness_range", 255) > 255:
            raise HTTPException(422, "the editor handles brightness_range up to 255")
        return manifest

    def decode_values(text: str, manifest: dict, rows: int):
        import base64
        try:
            raw = base64.b64decode(text, validate=True)
        except ValueError:
            raise HTTPException(422, "values must be base64")
        channels = manifest["channels"]
        if len(raw) != rows * channels:
            raise HTTPException(422, f"values must be {rows} rows x {channels} channels")
        values = np.frombuffer(raw, dtype=np.uint8).reshape(rows, channels).astype(np.int32)
        return np.minimum(values, manifest.get("brightness_range", 255))

    def song_rows(song: str, manifest: dict) -> int:
        path = os.path.join(out_dir, song, "full", manifest["variants"][0]["name"], "full.csv")
        with open(path) as f:
            return sum(1 for _ in f)

    def taken_names(manifest: dict) -> List[str]:
        names = [v.name for v in variants.library_variants(library())]
        return names + [v["name"] for v in manifest["variants"]
                        if (v.get("recipe") or {}).get("base") != "edit"]

    def sections_for(song: str, info: dict) -> List[dict]:
        """The Matrix tab's sections when saved and usable, else the analysed ones."""
        try:
            doc = matrixshow.load_doc(song, shows_dir)
            if doc is not None:
                doc = matrixshow.check_doc(doc, info["duration"])
        except (ValueError, OSError):
            doc = None
        doc = doc or matrixshow.new_doc(info["seg_times"], info["seg_labels"], info["duration"])
        return [{"start": s["start"], "name": s["name"]} for s in doc["sections"]]

    @app.get("/api/edit/{song}")
    def get_edit(song: str, source: str = "", blank: bool = False):
        """A sequence to edit: a built variant, a saved edit, or blank; with its timing,
        channels, relay limits and the song's beats and sections."""
        import base64
        manifest = edit_manifest(song)
        rng = manifest.get("brightness_range", 255)
        rows = song_rows(song, manifest)
        mine = {e["name"] for e in edits.list_edits(song, edits_dir)}
        built = [v["name"] for v in manifest["variants"]
                 if (v.get("recipe") or {}).get("base") != "edit"]
        if blank:
            values, source = np.zeros((rows, manifest["channels"]), dtype=np.int32), ""
        else:
            source = source or built[0]
            try:
                if source in mine:
                    values, _ = edits.load(song, source, rng, edits_dir)
                elif source in built:
                    values = edits.read_values(
                        os.path.join(out_dir, song, "full", source, "full.csv"), rng)
                else:
                    raise HTTPException(404, f"no variant or edit called {source!r}")
            except edits.EditError as e:
                raise HTTPException(422, str(e))
            if values.shape != (rows, manifest["channels"]):
                raise HTTPException(422, f"{source} is {values.shape[0]} x {values.shape[1]}, "
                                         f"the song needs {rows} x {manifest['channels']}")
        info = song_analysis(song)
        relays = edits.relay_channels(manifest)
        dead = {d - 1 for d in manifest.get("dead_1based", [])}
        group_of = {}
        for g in (manifest.get("layout") or {}).get("groups") or []:
            for c in g.get("channels", []):
                group_of.setdefault(c, g)
        lights = manifest.get("lights") or []
        on = {c - 1 for c in manifest.get("always_on_1based", [])}
        channels = [{"index": c, "group": group_of.get(c, {}).get("label", ""),
                     "kind": group_of.get(c, {}).get("kind", "relays"),
                     "dimmable": c not in relays, "dead": c in dead, "always_on": c in on,
                     "name": lights[c]["name"] if c < len(lights) else "",
                     "note": lights[c]["note"] if c < len(lights) else ""}
                    for c in range(manifest["channels"])]
        min_on, min_off = edits.relay_limits(manifest)
        sr, timing = manifest["sample_rate"], manifest.get("timing_ms", 25)
        return {
            "song": song, "source": source, "rows": rows, "channels": channels,
            "row_s": frames_per_row(sr, timing) / sr, "brightness_range": rng,
            "values": base64.b64encode(values.astype(np.uint8).tobytes()).decode(),
            "min_on": min_on, "min_off": min_off, "relays": manifest.get("relays", ""),
            "beats": info["beats"], "sections": sections_for(song, info),
            "energy": info["energy"], "duration": info["duration"],
            "audio": f"/bundles/{quote(song)}/audio/full.wav",
            "built": built, "edits": edits.list_edits(song, edits_dir)}

    @app.post("/api/edit/{song}/check")
    def check_edit(song: str, body: EditValuesBody):
        manifest = edit_manifest(song)
        values = decode_values(body.values, manifest, song_rows(song, manifest))
        min_on, min_off = edits.relay_limits(manifest)
        return {"problems": edits.problems(values, edits.relay_channels(manifest), min_on,
                                           min_off, manifest.get("brightness_range", 255))}

    @app.post("/api/edit/{song}/fix")
    def fix_edit(song: str, body: EditValuesBody):
        import base64
        manifest = edit_manifest(song)
        values = decode_values(body.values, manifest, song_rows(song, manifest))
        min_on, min_off = edits.relay_limits(manifest)
        fixed, changed = edits.fix(values, edits.relay_channels(manifest), min_on, min_off,
                                   manifest.get("brightness_range", 255))
        return {"values": base64.b64encode(fixed.astype(np.uint8).tobytes()).decode(),
                "changed": changed}

    @app.post("/api/edit/{song}/save")
    def save_edit(song: str, body: EditSaveBody):
        manifest = edit_manifest(song)
        values = decode_values(body.values, manifest, song_rows(song, manifest))
        try:
            name = edits.check_name(body.name.strip(), taken_names(manifest))
            meta = {"title": body.title.strip() or name, "description": body.description.strip(),
                    "source": body.source}
            try:
                edits.save(song, name, values, meta, body.replace, edits_dir)
            except edits.EditError as e:
                raise HTTPException(409, str(e))
            feats = song_analysis(song).get("features")
            edits.add_to_bundle(os.path.join(out_dir, song), song, name, values, meta, feats)
        except (edits.EditError, ValueError) as e:
            raise HTTPException(422, str(e))
        return {"name": name, "saved": os.path.join(edits_dir, song, name + ".csv"),
                "edits": edits.list_edits(song, edits_dir)}

    # -- ratings ----------------------------------------------------------
    @app.post("/api/rate")
    def post_rate(body: RateBody):
        try:
            return store.rate(body.song, body.variant, body.stars, body.note, path=ratings_file)
        except ValueError as e:
            raise HTTPException(422, str(e))

    # -- Pi -----------------------------------------------------------------
    @app.post("/api/pi/login")
    def pi_login(body: LoginBody):
        if body.url:
            state["pi_url"] = body.url.rstrip("/")
        pi_errors(lambda: client().login(body.username, body.password))
        return {"url": state["pi_url"], "logged_in": True}

    @app.post("/api/pi/logout")
    def pi_logout():
        client().logout()
        return {"logged_in": False}

    @app.get("/api/pi/songs")
    def pi_songs():
        return pi_errors(lambda: client().songs())

    @app.post("/api/pi/layout")
    def pi_layout():
        data = pi_errors(lambda: client().layout())
        with open(layout_file, "w") as f:
            json.dump(data, f, indent=2)
        return {"saved": layout_file, "layout": layout_info()}

    @app.post("/api/pi/lights")
    def pi_name_lights(body: LightNames):
        """Name the lights (the Pi's relay devices), then save the Pi's layout again so
        builds and the Edit tab show the names."""
        renamed = pi_errors(lambda: client().name_lights(body.names))
        data = pi_errors(lambda: client().layout())
        with open(layout_file, "w") as f:
            json.dump(data, f, indent=2)
        return {"renamed": renamed, "layout": layout_info()}

    @app.post("/api/pi/push")
    def pi_push(body: PushBody):
        try:
            return pi_errors(lambda: store.push(client(), body.song, body.variants or None,
                                                body.as_song, body.replace, out_dir=out_dir))
        except FileNotFoundError as e:
            raise HTTPException(404, str(e))

    @app.post("/api/pi/play")
    def pi_play(body: PlayBody):
        def go():
            c = client()
            target = store.resolve_pi_song(c, body.song, body.as_song)
            c.play(target["index"], pi_variant_name(body.variant) if body.variant else None)
            return {"playing": target["name"], "variant": body.variant}
        return pi_errors(go)

    @app.post("/api/pi/set")
    def pi_set(body: SetBody):
        def go():
            c = client()
            target = store.resolve_pi_song(c, body.song, body.as_song)
            c.set_sequence(target["index"], body.sequence)
            return {"song": target["name"], "sequence": body.sequence}
        return pi_errors(go)

    # -- files ------------------------------------------------------------
    os.makedirs(out_dir, exist_ok=True)
    app.mount("/bundles", StaticFiles(directory=out_dir, follow_symlink=True), name="bundles")

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/")
    def index():
        return FileResponse(os.path.join(STATIC_DIR, "index.html"))

    return app
