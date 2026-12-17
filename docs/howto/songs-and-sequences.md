# Songs, playlists and sequences

## Playlists

A playlist is a text file with one song per line: **title, a tab, the path**.

```
Carol of the Bells	$SYNCHRONIZED_LIGHTS_HOME/music/carol-of-the-bells.mp3
Wizards in Winter	/home/pi/lightshowpi/music/wizards-in-winter.m4a
```

- It must be a real tab, not spaces. End the file with a newline.
- `$SYNCHRONIZED_LIGHTS_HOME` is expanded.
- `python tools/playlist_generator.py` asks for a folder and writes `<folder>/.playlist` from the files' tags.
- Point `[lightshow] playlist_path` at it. `randomize_playlist = yes` shuffles.
- In the web UI's **Songs** page you can reorder songs, rename them, and disable or enable them without editing the file.

Formats: MP3, WAV, FLAC and OGG work; M4A/AAC need `ffmpeg` (`sudo apt install ffmpeg`). Songs are copied to the Pi by hand or with `rsync`. The web UI doesn't upload audio.

### One song per process

`py/synchronized_lights.py` plays **one song and exits**. `state.cfg`'s `song_to_play` moves to the next one. The loop that keeps the show going is:

- the API's **Start** button (or a web UI schedule), or
- `bin/start_music_and_lights`, which loops forever until `bin/stop_music_and_lights` runs. This is what cron uses.

`bin/play <file>…` plays specific files once. `--file song.mp3` on `synchronized_lights.py` plays one file.

## The `.sync` cache

On first play, each song is analysed with an FFT, and the result is saved next to it as `.<song.ext>.sync`. The settings used are saved in the `[fft]` section of `.<song.ext>.cfg`. Later plays reuse the cache if those settings still match. Changing `chunk_size`, the frequencies, the mapping or the channel count re-analyses automatically.

**Delete `.<song.ext>.sync`** if you replace an audio file with a new one under the same name, or the lights look wrong for one song only. To pre-build a cache without playing:

```bash
python py/synchronized_lights.py --file music/carol.mp3 --createcache
```

## How each song decides what the lights do

1. **FFT (default):** live frequency analysis. Tuned with the [`[lightshow]`/`[audio_processing]` settings](../configuration.md#lightshow).
2. **Legacy CSV:** a `<song stem>.csv` next to the audio (e.g. `carol.csv` for `carol.mp3`) is used automatically. One row per `[custom_sequences] timing` ms (default 25), one column per channel, values 0–`brightness_range` (255).
3. **Variants:** several CSVs per song in `music/sequences/<song stem>/<variant>.csv`, chosen with the per-song `sequence` setting.

The per-song `sequence` setting lives in `music/.<song.ext>.cfg`, or in the web UI's **Songs → Settings**:

```ini
[custom_lightshow]
sequence = rotate:onset_bands,stems,fft   # a different one each play
```

Values: `fft`, `csv`, `<variant>`, `rotate:a,b,…`, `random:a,b,…` (see [configuration](../configuration.md#per-song-config-songext-cfg)). A bad or missing variant falls back with a warning, and never stops the show.

### Column count must match

A CSV needs exactly one column per show channel: relays, then EXTEND LED channels, then virtual channels. If you add a relay or an LED config, regenerate your CSVs. The web upload rejects the wrong width. At play time a mismatched variant falls back to FFT, while a mismatched legacy `<song>.csv` stops the show with an error.

### Managing variants in the web UI (Songs page)

- **Upload** a variant CSV (5 MB max). Re-upload with *replace* to overwrite.
- **▶ Play now with <variant>** auditions it on the next play of that song, once, without changing the saved setting. A playlist show must be running. `[lightshow] allow_sequence_audition = False` turns this off.
- **Delete** a variant. A variant the song's `sequence` still uses can't be deleted.

Variants usually come from the [pattern lab](pattern-lab.md). CSVs exported from Vixen or xLights also work if they have the right column count and timing.

## Per-song overrides

Besides `sequence`, a song's `.cfg` can set its own `always_on_channels`/`always_off_channels`/`invert_channels`, `attenuate_pct`, pre/postshow, and frequency range. See [Per-song config](../configuration.md#per-song-config-songext-cfg).

## Other modes

| Mode | Use | Notes |
|---|---|---|
| `ambient` | Lights steady, no music (e.g. after the show) | `[ambient] channels`, `brightness` |
| `audio-in` | Lights follow a live input (USB sound card) | `audio_in_card`, `input_channels`, `input_sample_rate` |
| `stream-in` | Lights follow a command's audio (AirPlay via shairport-sync, internet radio, Spotify via librespot) | `stream_command_string`; set `input_channels = 2`, `input_sample_rate = 44100` |

Run one with `--mode ambient` on the CLI, pick it in the web UI's mode selector, or choose it per schedule.
