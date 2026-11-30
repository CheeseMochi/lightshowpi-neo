# Use the pattern lab

The pattern lab composes light sequences offline, on a Mac. It analyses each song (beats, onsets per frequency band, loudness, sections, and optionally instrument stems with Demucs), then writes CSV **variants** the Pi plays exactly. The Pi only plays the CSVs; nothing heavy runs on show night.

More detail: [research/README.md](../../research/README.md), [docs/research/ROADMAP.md](../research/ROADMAP.md), [docs/research/ALGORITHMS.md](../research/ALGORITHMS.md).

## Set up (Mac, once)

```bash
make lab-env       # conda env lightshowpi-neo-lab: librosa, Demucs/torch, … (~2 GB)
```

## Run the lab GUI

```bash
make lab MUSIC=~/Music/Christmas      # http://127.0.0.1:8765
```

Optional environment variables:

- `LSP_PI=http://<pi>:8000`: the Pi's API. Use the LAN address, because tunnel logins need a CAPTCHA.
- `LSP_PI_PASSWORD`: the admin password.
- `LSP_RELAYS=ssr`: if your relays are solid-state. The default is `mechanical`.

## The loop

1. **Pi tab:** log in and **Fetch layout**. Builds then use the Pi's real channel count and outputs.
2. **Build tab:** pick songs, patterns, mixes, the relay preset and a clip length, then **Build**.
3. **Compare & rate:** preview each variant against the clip or the full song, and star them. Ratings go to `research/ratings.jsonl`.
4. **Audition on lights:** the Pi plays that song next with that variant, once. A playlist show must be running.
5. **Push** the keepers (or "Push rated ★4+"), then set the song to rotate through them. That writes `sequence = rotate:…` on the Pi.
6. **Tweak:** the Patterns and Mixes tabs save to `research/patterns.local.toml` (git-ignored). A local pattern with a built-in's name overrides it.

## Patterns

| Pattern | What it does |
|---|---|
| `fft` | Simulates the Pi's live FFT show, for comparison. |
| `fft_safe` | FFT levels with hysteresis and minimum on/off times (relay-friendly). |
| `onset_bands` | One light per frequency band, flashing on that band's hits, snapped to beats. |
| `onset_dynamic` | `onset_bands`, with more lights as the music gets louder, and a cut to dark on a sudden ≥10 dB drop. |
| `onset_smooth` | `onset_dynamic` with longer holds. |
| `onset_sensitive` | Catches softer hits; cuts on 6 dB drops. |
| `onset_runs` | Hits plus end-to-end sweeps on fast runs (set the physical order with `--order`), and a full flash on the first hit after a stop. |
| `stems` | Demucs splits the song into instruments; each light follows one (kick, snare/hats, bass, voices, guitar, piano, other). Slow to build; stems are cached. |
| `beat_chase`, `beat_chase_calm` | A group of lights steps on each beat and bounces. |
| `vu_meter` | Bar graph from channel 1, on the beat. |
| `beat_ab` | Odd/even swap on the beat. |
| `sections` | A different look per song section, with blackout/flash into louder sections. |
| `test_alternate` | Odd/even every 0.5 s: a sync check. |

**Mixes** assign different patterns to groups of channels, e.g. `onset_bands` on the relays and `stems` on an LED block. Relay presets enforce minimum on/off times: `mechanical` is 0.20/0.15 s and `ssr` is 0.05/0.05 s.

## Command-line alternative

```bash
conda activate lightshowpi-neo-lab
python research/bundle.py ~/Music/carol.mp3 --channels 7 --relays ssr \
    --patterns onset_bands,onset_dynamic,stems
# output: research/out/carol/ (preview.html, full/<variant>/full.csv, clip/…)

python -m research.lab pi login
python -m research.lab pi push carol --variants onset_bands,stems
python -m research.lab pi set carol --sequence "rotate:onset_bands,stems"
```

`--channels` must equal the Pi's show channel count (relays + EXTEND LED channels + virtual channels). `--dead 2` keeps 1-based channel 2 dark.

### Offline install (no API)

Copy the bundle to the Pi, then install it:

```bash
rsync -av --exclude .cache research/out/carol pi@<pi>:lightshowpi/research/out/
# on the Pi
python tools/install_sequences.py research/out/carol --channels 7
```

`install_sequences.py` copies the variants to `music/sequences/carol/` and prints a suggested `sequence = rotate:…` line for `music/.carol.mp3.cfg`. Use `--dry-run` to preview. Variants named `fft`, `csv`, `rotate` or `random` get a `research_` prefix.

## Lab tests

```bash
make lab-test
```
