"""
Song library service: the playlist, disabled songs and per-song settings.

Kept small and local on purpose. It never calls ``Configuration.get_playlist``
(which ``sys.exit``s on a missing file) or ``write_playlist`` (which truncates
before it locks, so a show starting mid-write could read an empty playlist).

Files:
- The playlist (``[lightshow] playlist_path``): tab-separated
  ``name<TAB>path[<TAB>votes...]`` lines, the format the show reads. It is
  rewritten in place on the same inode under ``fcntl.lockf(LOCK_EX)``, the
  lock the show takes (shared) to read it, with a ``.bak`` copy first.
- ``<playlist>.disabled``: songs taken out of the show, same format. The show
  never reads it, so disabling a song is the same as removing its line.
- ``.<song-file>.cfg`` beside the audio: ``[custom_lightshow]`` settings the
  show reads at song start. Written atomically (temp file + rename) with a
  ``.bak`` copy; other sections (``[fft]``, ``[custom_audio_processing]``)
  are kept.
- ``<sequences_dir>/<song stem>/<variant>.csv``: variant light sequences
  (see py/sequence_select.py). Uploads are checked with the show's own CSV
  check against the channel count the show will use, written to a temp file
  in the same folder and renamed into place.
- ``<sequences_dir>/<song stem>/matrix.json``: the song's LED grid animations
  (py/matrix_show.py), checked with the show's own parser and written the
  same way.
"""

import configparser
import csv
import fcntl
import io
import json
import logging
import os
import re
import shutil
import tempfile
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Dict, List, Optional

import matrix_show
import sequence_select

log = logging.getLogger(__name__)

SECTION = 'custom_lightshow'

CHANNEL_KEYS = ('always_on_channels', 'always_off_channels', 'invert_channels',
                'network_always_on', 'network_always_off', 'network_invert')
SHOW_PAIRS = (('preshow_configuration', 'preshow_script'),
              ('postshow_configuration', 'postshow_script'))
SETTINGS_KEYS = (('sequence',) + CHANNEL_KEYS + ('attenuate_pct',)
                 + tuple(k for pair in SHOW_PAIRS for k in pair))

_CHANNELS_RE = re.compile(r'^-?\d+(,-?\d+)*$')

# Largest variant CSV accepted by an upload
MAX_VARIANT_BYTES = 5 * 1024 * 1024
_COPY_CHUNK = 64 * 1024

# fcntl locks are per process: serialize this process's own writers too
_write_lock = threading.Lock()

_duration_cache: Dict[tuple, Optional[float]] = {}


class SongError(Exception):
    """A request the library can't satisfy; ``status`` is the HTTP code."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


@dataclass
class SongLibrary:
    """Paths and limits the song endpoints work against."""

    playlist_path: str
    home_dir: str
    sequences_dir: str
    # Columns a sequence CSV needs (the show's gpio_len; see expected_channels)
    gpio_len: Optional[int] = None
    # [lightshow] allow_sequence_audition: "play now with variant" allowed
    allow_audition: bool = True

    @property
    def disabled_path(self) -> str:
        return self.playlist_path + '.disabled'

    # ------------------------------------------------------------------
    # paths
    # ------------------------------------------------------------------

    def resolve(self, song_path: str) -> str:
        """Absolute audio path for a playlist entry (as the show resolves it)."""
        path = song_path.replace('$SYNCHRONIZED_LIGHTS_HOME', self.home_dir or '')
        if not os.path.isabs(path):
            path = os.path.join(self.home_dir or '', path)
        return os.path.abspath(path)

    def display_path(self, song_path: str) -> str:
        """Path relative to the repo when it lives inside it."""
        path = self.resolve(song_path)
        home = os.path.abspath(self.home_dir or '/')
        if path.startswith(home + os.sep):
            return os.path.relpath(path, home)
        return path

    @staticmethod
    def cfg_path(abs_song: str) -> str:
        """The per-song config beside the audio (same rule as the show)."""
        return os.path.join(os.path.dirname(abs_song), '.' + os.path.basename(abs_song) + '.cfg')

    # ------------------------------------------------------------------
    # playlist
    # ------------------------------------------------------------------

    def read(self) -> Dict[str, List[List[str]]]:
        """Active and disabled rows, read under shared locks."""
        return {'active': _read_rows(self.playlist_path, missing_ok=False),
                'disabled': _read_rows(self.disabled_path, missing_ok=True)}

    def describe(self, row: List[str], index: int, enabled: bool) -> dict:
        """API view of one playlist row."""
        abs_path = self.resolve(row[1])
        exists = os.path.isfile(abs_path)
        cfg = self.cfg_path(abs_path)
        settings = read_settings(cfg)
        legacy = sequence_select.legacy_csv_path(abs_path)
        return {
            'index': index,
            'enabled': enabled,
            'name': row[0],
            'path': self.display_path(row[1]),
            'exists': exists,
            'has_config': os.path.isfile(cfg),
            'sequence': settings.get('sequence') or None,
            'variants': sequence_select.list_variants(self.sequences_dir, abs_path),
            'legacy_csv': os.path.isfile(legacy),
            'duration': _duration(abs_path) if exists else None,
            'votes': len([v for v in row[2].split(',') if v]) if len(row) > 2 else 0,
        }

    def list(self) -> dict:
        """Every song in the playlist, then the disabled ones."""
        rows = self.read()
        return {
            'playlist_path': self.playlist_path,
            'sequences_dir': self.sequences_dir,
            'songs': [self.describe(r, i, True) for i, r in enumerate(rows['active'])],
            'disabled': [self.describe(r, i, False) for i, r in enumerate(rows['disabled'])],
        }

    def row(self, index: int, enabled: bool = True) -> List[str]:
        rows = self.read()['active' if enabled else 'disabled']
        if not 0 <= index < len(rows):
            raise SongError('No song at index %d' % index, 404)
        return rows[index]

    def reorder(self, order: List[int]) -> None:
        """Rewrite the playlist in ``order`` (a permutation of current indices)."""
        def apply(active, disabled):
            if sorted(order) != list(range(len(active))):
                raise SongError('order must list every song index once '
                                '(the playlist has %d songs; reload and retry)' % len(active), 409)
            active[:] = [active[i] for i in order]
        self._modify(apply)

    def update(self, index: int, enabled_list: bool, name: Optional[str] = None,
               enabled: Optional[bool] = None) -> None:
        """Rename a song and/or move it between the playlist and the disabled list."""
        if name is not None:
            name = _clean_name(name)

        def apply(active, disabled):
            rows = active if enabled_list else disabled
            if not 0 <= index < len(rows):
                raise SongError('No song at index %d' % index, 404)
            if name is not None:
                rows[index][0] = name
            if enabled is not None and enabled != enabled_list:
                if not enabled and len(active) <= 1:
                    raise SongError("Can't disable the last song in the playlist", 409)
                row = rows.pop(index)
                (active if enabled else disabled).append(row)
        self._modify(apply)

    def _modify(self, apply) -> None:
        """Run ``apply(active, disabled)`` and rewrite both files, all under lock."""
        with _write_lock:
            if not os.path.isfile(self.playlist_path):
                raise SongError('Playlist not found: %s' % self.playlist_path, 404)
            try:
                self._modify_locked(apply)
            except PermissionError as error:
                raise SongError('No permission to change the playlist (%s); check the owner '
                                'of %s and its folder' % (error, self.playlist_path), 403)

    def _modify_locked(self, apply) -> None:
        """Body of _modify: both files locked, read, changed and rewritten in place."""
        with open(self.playlist_path, 'r+') as pfp, \
                open(self.disabled_path, 'a+') as dfp:
            fcntl.lockf(pfp, fcntl.LOCK_EX)
            fcntl.lockf(dfp, fcntl.LOCK_EX)
            try:
                pfp.seek(0)
                dfp.seek(0)
                p_text = pfp.read()
                active = _parse_rows(p_text)
                disabled = _parse_rows(dfp.read())
                before = (_format_rows(active), _format_rows(disabled))
                apply(active, disabled)
                after = (_format_rows(active), _format_rows(disabled))
                if after[0] != before[0]:
                    _atomic_copy_text(self.playlist_path + '.bak', p_text)
                    _rewrite(pfp, after[0])
                if after[1] != before[1]:
                    _rewrite(dfp, after[1])
            finally:
                fcntl.lockf(dfp, fcntl.LOCK_UN)
                fcntl.lockf(pfp, fcntl.LOCK_UN)

    # ------------------------------------------------------------------
    # per-song settings
    # ------------------------------------------------------------------

    def get_settings(self, index: int) -> dict:
        abs_path = self.resolve(self.row(index)[1])
        cfg = self.cfg_path(abs_path)
        values = read_settings(cfg)
        return {
            'index': index,
            'config_path': self.display_path(cfg),
            'exists': os.path.isfile(cfg),
            'settings': {k: values.get(k, '') for k in SETTINGS_KEYS},
            'variants': sequence_select.list_variants(self.sequences_dir, abs_path),
            'legacy_csv': os.path.isfile(sequence_select.legacy_csv_path(abs_path)),
        }

    def put_settings(self, index: int, changes: Dict[str, Optional[str]]) -> dict:
        abs_path = self.resolve(self.row(index)[1])
        if not os.path.isdir(os.path.dirname(abs_path)):
            raise SongError('Song folder not found for %s' % abs_path, 404)
        variants = sequence_select.list_variants(self.sequences_dir, abs_path)
        clean = {k: validate_setting(k, v, variants, self.home_dir) for k, v in changes.items()}
        with _write_lock:
            write_settings(self.cfg_path(abs_path), clean)
        return self.get_settings(index)

    # ------------------------------------------------------------------
    # variant sequence CSVs
    # ------------------------------------------------------------------

    def song_path(self, index: int) -> str:
        """Absolute audio path of the playlist song at ``index``."""
        return self.resolve(self.row(index)[1])

    def _channels(self) -> int:
        if not self.gpio_len:
            raise SongError('Channel count (gpio_len) unknown; check [hardware] gpio_pins', 503)
        return self.gpio_len

    def list_variant_info(self, index: int) -> dict:
        """Every variant CSV of a song with its size, rows, columns and problem."""
        abs_path = self.song_path(index)
        names = sequence_select.list_variants(self.sequences_dir, abs_path)
        return {
            'index': index,
            'gpio_len': self.gpio_len,
            'folder': self.display_path(sequence_select.variant_dir(self.sequences_dir, abs_path)),
            'variants': [self.variant_info(abs_path, n) for n in names],
        }

    def variant_info(self, abs_path: str, name: str) -> dict:
        """One variant: name, size, rows, columns, mtime and problem (None = usable)."""
        path = sequence_select.variant_path(self.sequences_dir, abs_path, name)
        st = os.stat(path)
        rows, columns = _csv_shape(path)
        problem = (sequence_select.check_csv(path, self.gpio_len, full=True)
                   if self.gpio_len else None)
        return {'name': name, 'size': st.st_size, 'rows': rows, 'columns': columns,
                'mtime': st.st_mtime, 'problem': problem}

    def check_variant_name(self, name: str) -> str:
        """Return ``name`` if it can be a variant file name, else SongError 422."""
        if not sequence_select.is_valid_variant_name(name) or \
                name.lower() in sequence_select.RESERVED:
            raise SongError("Invalid variant name '%s': use letters, digits, '_' or '-' "
                            "(up to 64, starting with a letter or digit), not fft, csv, "
                            "rotate or random" % name, 422)
        return name

    def save_variant(self, index: int, name: str, source, replace: bool = False) -> dict:
        """Write an uploaded variant CSV from the file object ``source``.

        Copies at most MAX_VARIANT_BYTES into a temp file in the song's variant
        folder, checks every row like the show does, then renames it into
        place. An existing variant needs ``replace``. Returns the variant info.
        """
        self.check_variant_name(name)
        channels = self._channels()
        abs_path = self.song_path(index)
        folder = sequence_select.variant_dir(self.sequences_dir, abs_path)
        target = sequence_select.variant_path(self.sequences_dir, abs_path, name)
        if os.path.exists(target) and not replace:
            raise SongError("Variant '%s' already exists; replace it?" % name, 409)

        def check(tmp):
            problem = sequence_select.check_csv(tmp, channels, full=True)
            if problem:
                raise SongError('Not a usable sequence CSV: %s' % problem, 422)

        def exists_error():
            return SongError("Variant '%s' already exists; replace it?" % name, 409)

        replaced = write_upload(folder, target, source, MAX_VARIANT_BYTES, check,
                                replace, exists_error)
        return dict(self.variant_info(abs_path, name), replaced=replaced)

    def delete_variant(self, index: int, name: str) -> None:
        """Delete a variant CSV unless the song's saved ``sequence`` uses it (409)."""
        self.check_variant_name(name)
        abs_path = self.song_path(index)
        target = sequence_select.variant_path(self.sequences_dir, abs_path, name)
        if not os.path.isfile(target):
            raise SongError("No variant '%s' for this song" % name, 404)
        setting = read_settings(self.cfg_path(abs_path)).get('sequence') or ''
        try:
            used = name in sequence_select.parse_spec(setting).choices
        except ValueError:
            used = False
        if used:
            raise SongError("Variant '%s' is in this song's sequence setting (%s); "
                            "change the setting first" % (name, setting), 409)
        try:
            with _write_lock:
                os.unlink(target)
        except PermissionError as error:
            raise SongError('No permission to delete %s (%s)' % (target, error), 403)

    # -- matrix show files (py/matrix_show.py) -----------------------------

    def matrix_show_path(self, index: int) -> str:
        return matrix_show.path_for_song(self.sequences_dir, self.song_path(index))

    def matrix_show_info(self, index: int) -> dict:
        """The song's matrix show: whether it exists, its size, grid and cues."""
        path = self.matrix_show_path(index)
        info = {'index': index, 'exists': os.path.isfile(path),
                'folder': self.display_path(os.path.dirname(path))}
        if not info['exists']:
            return info
        st = os.stat(path)
        info.update(size=st.st_size, mtime=st.st_mtime)
        try:
            show = matrix_show.load(path)
        except (OSError, matrix_show.MatrixShowError) as error:
            info['problem'] = str(error)
            return info
        info.update(problem=None, width=show.width, height=show.height,
                    cues=len(show.cues), animations=sorted(show.animations),
                    sections=sorted({c.section for c in show.cues if c.section}))
        return info

    def save_matrix_show(self, index: int, source) -> dict:
        """Write an uploaded matrix show (replacing the song's old one) after
        checking it like the show will. Returns the new info with ``replaced``."""
        path = self.matrix_show_path(index)

        def check(tmp):
            try:
                matrix_show.load(tmp)
            except (OSError, matrix_show.MatrixShowError) as error:
                raise SongError('Not a usable matrix show: %s' % error, 422)

        replaced = write_upload(os.path.dirname(path), path, source, matrix_show.MAX_BYTES,
                                check, replace=True)
        return dict(self.matrix_show_info(index), replaced=replaced)

    def delete_matrix_show(self, index: int) -> None:
        """Delete the song's matrix show (404 when it has none)."""
        path = self.matrix_show_path(index)
        if not os.path.isfile(path):
            raise SongError('This song has no matrix show', 404)
        try:
            with _write_lock:
                os.unlink(path)
        except PermissionError as error:
            raise SongError('No permission to delete %s (%s)' % (path, error), 403)

    def audition_value(self, index: int, name: str) -> str:
        """Check a variant can be auditioned; return the ``sequence_once`` state value."""
        if not self.allow_audition:
            raise SongError('Auditions are off ([lightshow] allow_sequence_audition = False)', 409)
        self.check_variant_name(name)
        channels = self._channels()
        abs_path = self.song_path(index)
        path = sequence_select.variant_path(self.sequences_dir, abs_path, name)
        problem = sequence_select.check_csv(path, channels, full=True)
        if problem == 'not found':
            raise SongError("No variant '%s' for this song" % name, 404)
        if problem:
            raise SongError("Variant '%s' isn't usable: %s" % (name, problem), 422)
        return sequence_select.once_value(abs_path, name)


# ----------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------


def write_upload(folder: str, target: str, source, max_bytes: int, check, replace: bool,
                 exists_error=None) -> bool:
    """Copy an upload into ``target`` safely; return whether it replaced a file.

    Copies at most ``max_bytes`` from the file object ``source`` into a temp
    file in ``folder``, fsyncs it, calls ``check(tmp_path)`` (which raises
    SongError when the file is unusable), then renames it into place, so the
    show never reads a half-written file. With ``replace`` False an existing
    target raises ``exists_error()``. The temp file is always removed.
    """
    try:
        os.makedirs(folder, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=folder, prefix='.tmp-', suffix='.part')
    except PermissionError as error:
        raise SongError('No permission to write in %s (%s)' % (folder, error), 403)
    try:
        size = 0
        with os.fdopen(fd, 'wb') as out:
            while True:
                chunk = source.read(_COPY_CHUNK)
                if not chunk:
                    break
                size += len(chunk)
                if size > max_bytes:
                    raise SongError('File is larger than %d MB'
                                    % (max_bytes // (1024 * 1024)), 422)
                out.write(chunk)
            out.flush()
            os.fsync(out.fileno())
        check(tmp)
        os.chmod(tmp, 0o644)
        with _write_lock:
            replaced = os.path.exists(target)
            if replaced and not replace:
                raise (exists_error() if exists_error else
                       SongError('%s already exists' % os.path.basename(target), 409))
            os.replace(tmp, target)
    except PermissionError as error:
        raise SongError('No permission to write %s (%s)' % (target, error), 403)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return replaced

def _csv_shape(path: str):
    """(rows, columns of the first row) of a sequence CSV; (0, 0) if unreadable."""
    rows = columns = 0
    try:
        with open(path) as f:
            for line in f:
                if rows == 0:
                    columns = len(line.rstrip().split(','))
                rows += 1
    except (OSError, UnicodeDecodeError):
        return 0, 0
    return rows, columns


def expected_channels(cm) -> Optional[int]:
    """Columns the show expects in a sequence CSV (its final ``gpio_len``).

    The show starts from ``[hardware] gpio_pins`` and, when it loads each LED
    config in ``[configs] led_config`` (Hardware._add_led -> set_led), an
    SPI/SERIAL/SACN/NANOLEAF LED config with ``led_channel_configuration`` EXTEND adds
    ``led_channel_count`` channels and LEDONLY replaces the count with it
    (MIRROR keeps it). This mirrors that arithmetic read-only; set_led itself
    mutates the Configuration, so it is never called here. Virtual channels
    (``[hardware] virtual_channels``) are appended after all of those, as
    Hardware.add_virtual_channels does. Limitation: if the
    show can't import led_module it skips the LED configs and uses plain
    gpio_pins. Any error reading an LED config falls back to gpio_pins.
    """
    try:
        count = int(cm.hardware.gpio_len)
    except (AttributeError, TypeError, ValueError):
        return None
    base = count
    try:
        for name in (getattr(getattr(cm, 'configs', None), 'led', None) or []):
            name = name.strip()
            if not name:
                continue
            led = configparser.RawConfigParser(allow_no_value=True)
            with open(os.path.join(cm.config_dir, name)) as f:
                led.read_file(f)
            if led.get('led', 'led_connection').strip().upper() not in ('SERIAL', 'SPI', 'SACN', 'NANOLEAF') \
                    or not (led.get('led', 'led_configuration') or '').strip():
                continue
            mode = led.get('led', 'led_channel_configuration').strip().upper()
            leds = led.getint('led', 'led_channel_count')
            if mode == 'EXTEND':
                count += leds
            elif mode == 'LEDONLY':
                count = leds
    except Exception as error:
        log.warning("Could not work out LED channels (%s); using gpio_pins (%d)", error, base)
        count = base
    return count + _virtual_channel_count(cm)


def _virtual_channel_count(cm) -> int:
    """``[hardware] virtual_channels`` as the show parses it (0 if unset or invalid)."""
    try:
        import virtual_channels
        return virtual_channels.parse_count(cm.config.get('hardware', 'virtual_channels',
                                                          fallback=''))
    except Exception as error:
        log.warning("Could not read virtual_channels (%s); assuming 0", error)
        return 0


def _parse_rows(text: str) -> List[List[str]]:
    """Playlist rows the way the show accepts them (2-4 fields), as strings."""
    rows = []
    for row in csv.reader(io.StringIO(text), delimiter='\t'):
        if 2 <= len(row) <= 4:
            rows.append(row)
    return rows


def _format_rows(rows: List[List[str]]) -> str:
    out = io.StringIO()
    csv.writer(out, delimiter='\t', lineterminator='\n').writerows(rows)
    return out.getvalue()


def _read_rows(path: str, missing_ok: bool) -> List[List[str]]:
    if not os.path.isfile(path):
        if missing_ok:
            return []
        raise SongError('Playlist not found: %s' % path, 404)
    with open(path) as fp:
        fcntl.lockf(fp, fcntl.LOCK_SH)
        try:
            return _parse_rows(fp.read())
        finally:
            fcntl.lockf(fp, fcntl.LOCK_UN)


def _rewrite(fp, text: str) -> None:
    fp.seek(0)
    fp.truncate()
    fp.write(text)
    fp.flush()
    os.fsync(fp.fileno())


def _atomic_copy_text(path: str, text: str) -> None:
    """Write ``text`` to ``path`` via a temp file and rename (keeps the old mode)."""
    folder = os.path.dirname(os.path.abspath(path))
    try:
        mode = os.stat(path).st_mode & 0o777
    except OSError:
        mode = 0o644
    fd, tmp = tempfile.mkstemp(dir=folder, prefix='.tmp-')
    try:
        with os.fdopen(fd, 'w') as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except Exception:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _clean_name(name: str) -> str:
    name = name.strip()
    if not name or len(name) > 200 or any(c in name for c in '\t\r\n'):
        raise SongError('Song name must be 1-200 characters with no tabs or newlines', 422)
    return name


def _duration(abs_path: str) -> Optional[float]:
    """Song length in seconds from its tags, cached by mtime; None if unknown."""
    try:
        key = (abs_path, os.stat(abs_path).st_mtime_ns)
    except OSError:
        return None
    if key not in _duration_cache:
        value = None
        try:
            import mutagen
            meta = mutagen.File(abs_path)
            if meta is not None and getattr(meta, 'info', None) is not None:
                value = round(float(meta.info.length), 2)
        except Exception:
            value = None
        _duration_cache[key] = value
    return _duration_cache[key]


def read_settings(cfg_path: str) -> Dict[str, str]:
    """``[custom_lightshow]`` values from a per-song cfg ('' for valueless keys)."""
    if not os.path.isfile(cfg_path):
        return {}
    config = configparser.RawConfigParser(allow_no_value=True)
    try:
        with open(cfg_path) as f:
            config.read_file(f)
    except (configparser.Error, OSError, UnicodeDecodeError) as error:
        log.warning("Could not read %s: %s", cfg_path, error)
        return {}
    if not config.has_section(SECTION):
        return {}
    return {k: (v or '') for k, v in config.items(SECTION)}


def validate_setting(key: str, value: Optional[str], variants: List[str],
                     home_dir: str = '') -> str:
    """Normalize one setting; '' means remove. Raises SongError (422) if invalid.

    The show crashes on some values a form produces naturally (an empty
    channel list, a non-number), so everything is checked here. Pre/postshow
    scripts are Python the show imports and runs as root, so a script must be
    an existing ``.py`` file inside the LightShowPi folder (``home_dir``).
    """
    if key not in SETTINGS_KEYS:
        raise SongError('Unknown setting: %s' % key, 422)
    text = (value or '').strip()
    if not text:
        return ''
    if '\n' in text or '\r' in text:
        raise SongError('%s must be a single line' % key, 422)

    if key == 'sequence':
        try:
            spec = sequence_select.parse_spec(text)
        except ValueError as error:
            raise SongError('sequence: %s' % error, 422)
        missing = [c for c in spec.choices if c not in (sequence_select.FFT, sequence_select.LEGACY)
                   and c not in variants]
        if missing:
            raise SongError('sequence: no CSV for %s in the sequences folder' % ', '.join(missing), 422)
        choices = ','.join(spec.choices)
        return choices if spec.mode == 'single' else '%s:%s' % (spec.mode, choices)

    if key in CHANNEL_KEYS:
        compact = text.replace(' ', '')
        if not _CHANNELS_RE.match(compact):
            raise SongError('%s must be comma-separated channel numbers' % key, 422)
        return compact

    if key == 'attenuate_pct':
        try:
            number = float(text)
        except ValueError:
            raise SongError('attenuate_pct must be a number', 422)
        if not 0 <= number <= 100:
            raise SongError('attenuate_pct must be between 0 and 100', 422)
        return text

    if key.endswith('_configuration'):
        try:
            json.loads(text)
        except ValueError as error:
            raise SongError('%s must be JSON: %s' % (key, error), 422)
        return text

    # *_script: the show uses the path as-is (no $SYNCHRONIZED_LIGHTS_HOME expansion)
    home = os.path.realpath(home_dir) if home_dir else ''
    real = os.path.realpath(text)
    if not (os.path.isabs(text) and text.endswith('.py') and os.path.isfile(real)
            and home and real.startswith(home + os.sep)):
        raise SongError('%s must be the absolute path of an existing .py file inside %s'
                        % (key, home_dir or 'the LightShowPi folder'), 422)
    return text


def write_settings(cfg_path: str, changes: Dict[str, str]) -> None:
    """Apply validated ``[custom_lightshow]`` changes ('' removes a key).

    Keeps the other sections, writes a ``.bak`` first and replaces the file
    atomically. A pre/postshow pair is written whole: the show reads
    ``postshow_configuration`` and ``postshow_script`` together and crashes
    if only one of them is present.
    """
    config = configparser.RawConfigParser(allow_no_value=True)
    if os.path.isfile(cfg_path):
        try:
            with open(cfg_path) as f:
                config.read_file(f)
        except (configparser.Error, UnicodeDecodeError) as error:
            raise SongError("Can't parse %s (%s); fix or remove it first" % (cfg_path, error), 409)
        except PermissionError as error:
            raise SongError('No permission to read %s (%s)' % (cfg_path, error), 403)
    if not config.has_section(SECTION):
        config.add_section(SECTION)

    for key, value in changes.items():
        if value:
            config.set(SECTION, key, value)
        else:
            config.remove_option(SECTION, key)

    for pair in SHOW_PAIRS:
        present = [k for k in pair if (config.get(SECTION, k, fallback='') or '').strip()]
        for k in pair:
            if present:
                if not config.has_option(SECTION, k) or config.get(SECTION, k) is None:
                    config.set(SECTION, k, '')
            else:
                config.remove_option(SECTION, k)

    out = io.StringIO()
    config.write(out)
    try:
        if os.path.isfile(cfg_path):
            shutil.copy2(cfg_path, cfg_path + '.bak')
        _atomic_copy_text(cfg_path, out.getvalue())
    except PermissionError as error:
        raise SongError('No permission to write %s (%s); check the file owner '
                        '(the show runs as root)' % (cfg_path, error), 403)
