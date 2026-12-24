# Pattern lab: compose, compare and push light patterns (research)

The Mac analyses a song and writes light sequences (headerless CSVs, one row per 25 ms) that
the show Pi plays per song from `music/sequences/<song>/<variant>.csv`. Composing needs
librosa (and Demucs for `stems`), so it stays on the Mac. The Pi only plays the CSVs.
Background and design: [docs/research/ALGORITHMS.md](../docs/research/ALGORITHMS.md).
What to try next: [docs/research/ROADMAP.md](../docs/research/ROADMAP.md).

## Quick start: the lab GUI

The composer has its own conda env, `lightshowpi-neo-lab` (`environment-lab.yml`: librosa,
Demucs/torch, FastAPI for the GUI). It's Mac only and kept apart from `lightshowpi-neo-dev`
(`environment-dev.yml`), which mirrors the Pi and CI.

```bash
make lab-env                     # once (and after environment-lab.yml changes); ~2 GB with Demucs
export LSP_RELAYS=ssr            # your props are on solid-state relays (put it in ~/.zshrc)
make lab                         # then open http://127.0.0.1:8765
make lab MUSIC=~/Music/Christmas # start with your own songs (the repo only has test tracks)
```

Your songs can live anywhere. Set the **Music folder** on the Build tab (with Load, plus recent
folders), `MUSIC=` for `make lab`, or `$LSP_MUSIC_DIR`. The lab remembers the last folder in
`research/lab.local.json` (git-ignored). It lists up to 3,000 songs, so point it at your
Christmas folder rather than all of `~/Music`.

Or activate the env and run the lab directly:
`conda activate lightshowpi-neo-lab && python -m research.lab serve`.

**The loop:**
1. **Pi tab:** log in (`http://piserver-neo.local:8000`, your admin user), then **Fetch layout**.
   Builds then use the Pi's exact column count and light sources (GPIO relays, Nanoleaf, …),
   its FFT settings (`custom_channel_mapping`, frequencies, chunk size, `SD_low`/`SD_high`,
   `attenuate_pct`, `decay_factor`) and its `always_on`/`always_off`/`invert_channels`. Like
   the Pi, the lab applies those to the relays after the pattern, never to the pattern: every
   pattern composes every channel (the LEDs on an always-off channel still show it), and only
   the preview's relay bulbs are forced off/on, then inverted. **Lights** lists each channel
   with the band it shows and its relay overrides; name the relays there (**Save names to the Pi**: they're the Pi's relay
   device names, also on its Devices page) and builds, the preview and the Edit tab show them.
2. **Build:** choose your music folder, pick songs, patterns and mixes, the relay preset and
   clip, then **Build**.
3. **Compare & rate:** play the 30 s clip or the full song in the preview, switch variants, and
   star them. Notes are kept with the stars (`research/ratings.jsonl`).
   The **LEDs** panel under the preview shows what the show's LED strips, Nanoleaf and grid do
   at the same moment. See [LEDs](#leds).
4. **Audition on lights:** plays that song next on the Pi with that variant, once. Its saved
   setting doesn't change. The show must be running a playlist.
5. **Push** the keepers (or **Push rated ★4+**), then **Set the song to rotate through ★4+**.
   That writes `sequence = rotate:…` on the Pi.
6. **Tweak:**
   - **Patterns tab:** change any option (drop threshold, hold, sensitivity, relay limits …)
     and save it under a new name.
   - **Mixes tab:** give each light source or channel group its own pattern.

   Rebuild, compare, repeat.

**Patterns are data:**
- Built-ins live in `research/patterns.toml`.
- Yours go in `research/patterns.local.toml` (git-ignored, written by the Patterns and Mixes
  tabs; you can hand-edit it too). A local pattern with a built-in's name replaces it.
- Every bundle records each variant's recipe in `manifest.json`, so a look can be rebuilt
  later.

**Mixes** combine patterns per light source or channel group, e.g. hits on the relays while
Nanoleaf alternates:

```toml
[mixes.hits_nanoleaf_alt]
title = "Hits on relays, Nanoleaf alternating"
groups = [ {channels = "1-7", pattern = "onset_dynamic", relays = "ssr"},
           {channels = "8-13", pattern = "test_alternate"} ]
```

Giving Nanoleaf columns of its own needs `[hardware] virtual_channels` on the Pi (e.g. 6, with
`[output:nanoleaf] channels = 7,8,9,10,11,12`). Without it, Nanoleaf mirrors relay channels and
a mix can only split the relay channels themselves.

**The same from the command line** (scripts, or without the GUI):

```bash
conda activate lightshowpi-neo-lab
LAB="python -m research.lab"
$LAB pi login                       # once; the token is cached in ~/.config/lightshowpi/
$LAB pi layout --save               # research/layout.json, used by builds via --layout
$LAB build music/WizardsInWinter.mp3 --layout research/layout.json --variants onset_dynamic,onset_runs
$LAB rate WizardsInWinter onset_runs 5 --note "sweeps land"
$LAB pi push WizardsInWinter --variants onset_runs          # --as "<Pi song name>" if it differs
$LAB pi play WizardsInWinter --variant onset_runs           # audition once on the lights
$LAB pi set WizardsInWinter --sequence "rotate:onset_runs,onset_dynamic"
$LAB patterns                                               # list patterns and mixes
```

`--pi URL` or `$LSP_PI` points at another Pi.

**Needs on the Pi** (merged and deployed): the variant upload/audition API (`sequence-upload`).
For per-output mixes it also needs `virtual_channels` and `/api/layout` (`output-channels`).
Over the Cloudflare tunnel, the login needs Turnstile, so use the LAN address.

**Alternative without the API:** `research/testbed.py` on the Pi (below) plays bundles over
ssh. That's useful for 30 s A/B clips back to back.

### LEDs

The LEDs panel on the Compare tab draws each LED config with the show's own LED code, in time
with the preview.

- **Config folder:** the lab reads `deploy/local/<pi>/config` (pick another folder if you
  like) and draws the files in `led_config`. It never changes them. Tick a template such as
  `matrix.led.cfg` to try lights you don't have yet.
- **Try other settings:** open a file's form and change anything: strip or matrix, grid size,
  pattern, colours, brightness. Tick **also show the show's own settings** to see both. Your
  changes stay in this browser; copy the snippet into the LED config to use them in the show.
- **Nanoleaf:** type the device's LED count in `leds` once. The show asks the device for it.
- **What you see:** the frames the Pi would send, including `max_fps` and `update_throttle`,
  brightened for a screen the way LEDs look to the eye. `light_delay` is not applied.
- **Matrix shows:** a grid with `matrix_show = True` (in the file or tried here) plays the
  song's matrix show from the Matrix tab, if it has one.

### The real grid

The **Real grid** panel (under the LED panel on the Compare tab, and under the preview on the
Matrix tab) drives the actual LED grid over sACN from this Mac. Pick the grid's LED config (a
MATRIX over SACN from the config folder) and, if its `sacn_address` isn't right for this
network, type the controller's IP.

- **Mirror the preview:** every frame the panel draws goes to the grid, so the lights follow
  the player: play, pause and scrubbing. The frames are the show's own, with the settings you
  tried (brightness included). Changing a tried setting, such as `matrix_start` or
  `max_brightness`, rebuilds the grid's driver, so you can fix the wiring by eye.
- **Wiring check:** a colour in each corner, an upright F, each row from the top, then the
  pattern, then off (as `tools/led_matrix_check.py`).
- **Idle screens:** the clock and countdown the pre/postshow shows between songs (the config's
  `idle_screens`, or both when blank). `next` shows a sample song name.
- **Off** turns the grid off. Closing the lab does too.

Only one sender should drive the grid: if the Pi's show also does, stop it first. The lab skips
the show's own timing (`light_delay`, the pre/postshow), so check those with a show on the Pi.

### Matrix shows

The **Matrix** tab puts your own animations on the LED grid, one per song section, stepping on
the beat. Build the song first.

1. **Sections:** the lab finds the song's sections and gives repeats the same name (A, B, …).
   Click one to rename it (`verse`, `chorus`), drag a boundary to move it (it snaps to the beat),
   or split and merge at the playhead.
2. **Animations:** each section name gets an animation, a GIF or PNG from
   `research/animations/`. A few starters are in `research/animations/starters/`
   (`python -m lspcompose.starters` from `research/` redraws them); put your own next to them.
   Pick how it steps (every N beats, or a fixed fps), a beat accent and how it fits the grid.
   Tick **its own animation** to change one section only. Sections without an animation play
   the grid's normal pattern.
3. **Preview:** draws the whole song with the show's own LED code, for the grid's LED config
   from the Compare tab's folder (with the settings you tried there).
4. **Send to the Pi:** saves it as `<sequences_dir>/<song>/matrix.json` on the Pi. It plays where
   the grid's LED config has `matrix_show = True`. Send again after changing the grid size.

Your sections and choices are saved in `research/shows/<song>.json`. That folder and your own
animations are gitignored, so **git doesn't back them up**.

### Storyboards: a matrix show from a text file

A storyboard writes a song's matrix show as a small TOML file instead of clicking it together:
which scene plays at which beat, in blocks you can repeat (a chorus, a verse). The scenes are
drawn by code (the `lspcompose/scenes/` package: a donkey that trots, kicks and dances, Santa's
sleigh, bells, a waving flag, a pinwheel, presents, notes, a green grump and his dog, a tree, a
police light, a bullet train in a blizzard, lightning hits, a wizard, still or scrolling words
in the bold grid font), so they're sharp at grid size.
Drawings you can't publish (film characters, one-offs) go in `lspcompose/scenes/local/`, which
is gitignored and loaded automatically; see its `__init__.py`. Building it writes the GIFs to
`research/animations/<song>/` and the Matrix tab's file `research/shows/<song>.json`.

```bash
cd research
cp storyboards/example.toml storyboards/MySong.toml                    # then set song = "MySong"
python -m lspcompose.storyboard timing MySong --plot /tmp/vocals.png    # beats, sections, sung phrases
python -m lspcompose.storyboard build storyboards/MySong.toml --sheet /tmp/mysong.png
```

Then open the song in the Matrix tab: preview it, drag any boundary or swap an animation, and
**Send to Pi**. Rebuilding overwrites `research/shows/<song>.json`, so change timing in the
storyboard rather than in the tab if you'll rebuild. `build` reads the grid size from the lab's
LED config (or `--size 28x18`, `--config <file>`), and the beats the same way the lab does. See
the docstring at the top of `lspcompose/storyboard.py` for the file format and
`storyboards/example.toml` for a whole song. `style = "day"` (dark donkey on white snow) or
`"night"` (bright donkey on black) sets the look; `build --style` overrides it. Your own
storyboards in `research/storyboards/` are gitignored like your shows, so **git doesn't back
them up**; so is `research/lyrics/` for notes. Keep lyrics out of anything you commit.

### Editing a sequence by hand

The **Edit** tab shows a song's sequence as a timeline: time left to right, one row per channel
(named from the Pi's layout), with the song's sections, beats and loudness behind. Build the
song first, pick what to **start from** (a built variant, one of your edits, or blank) and
**Load**.

- **Paint** (P) or **Erase** (E): click to fill one cell of the snap grid, or drag across time
  and channels. **Snap** to the beat, 1/2 or 1/4 beat, or single rows (24.989 ms each).
  Channels marked ◐ are dimmable (LEDs and other non-relay outputs) and take the **Level**;
  relay channels (○) are always fully on or off.
- **Select** (S): drag a box, then ⌘C, ⌘X, ⌘V (pastes at the playhead), Delete, the arrow keys
  (one snap step, or one channel) or drag the box to move it. ⌘Z / ⇧⌘Z undo and redo.
- **Play:** Space or the player; click the top band to move the playhead. **Loop the
  selection** repeats it while you work. Scroll to move along the song, ⌘-scroll or −/+ to zoom.
- **Relay limits:** short flashes and gaps the relay preset doesn't allow get red boxes as you
  paint. **Fix relay limits** lengthens and joins them on the relay channels only, in one
  step you can undo. Nothing is fixed unless you press it.
- **Save as a new variant:** give it a name (not the name of a built pattern or `fft`, `csv`,
  `rotate`, `random`). It is saved to `research/edits/<song>/<name>.csv` and added to the
  bundle, so it shows up in Compare, can be rated and sent to the Pi. Saving under an existing
  edit's name asks first. Built variants are never changed.

Rebuilding a song adds its edits back (`bundle.py --edits-dir` picks another folder). An edit
that no longer fits (the Pi's channel count changed, say) is skipped with a warning and its file
kept. `research/edits/` is gitignored, so **git doesn't back it up**.

## Variants

| # | Name | What you'll see |
|---|---|---|
| 1 | `fft` | **Today's show**: one frequency band per channel, ON above a 0.5 threshold. It's simulated with the Pi's own `fft.py` and your `chunk_size = 2048` and channel mapping. |
| 2 | `fft_safe` | The same levels with hysteresis and minimum on/off times. The same look with far less flicker. |
| 3 | `onset_bands` | **Steve's pick.** Today's FFT bands and channel mapping, but lights fire on *hits* (drums, note attacks), not loudness. Hits near a beat snap to it. The mel spectrogram is cut at the Pi's band edges (`bands = "mel"`); before 2026-12-14 it was split evenly into one slice per light, which is still `bands = "mel_even"`. |
| 4 | `onset_dynamic` | Hits per band, plus: how many channels may fire per beat follows loudness (sparse when quiet, full in big moments), and **everything cuts to dark the instant the music drops ≥ 10 dB and stays down**. |
| 5 | `onset_smooth` | The dynamic version with each hit held a full beat: calmer. |
| 6 | `onset_sensitive` | The dynamic version that catches softer hits and cuts on smaller (6 dB) drops, for gentle songs. |
| 7 | `onset_runs` | **Hits + scale sweeps + starts.** `onset_pi` (hits on the FFT's bands) plus: fast rising or falling scale runs fill the display as they climb or fall, a light per note change (`sweep_style = "fill"`: each light comes on once as the run passes it, so relays don't chatter), and when the music crashes back in after a stop, every light flashes on that hit (`flash_starts`). `--order 1,3,5,…` sets the display's physical end-to-end order. Before 2026-12-07 this used the even mel split, and the drop cut erased most sweeps. |
| 8 | `stems` | **Instrument per light.** Demucs separates the song; each light follows one instrument: kick drum, snare/hats, bass, low voice, high voice, guitar, piano, other, whichever are present. Spare lights split the loudest instrument into low/high. Drums blink on hits; pitched parts light per note while they sound. The menu and preview label each light. |
| 9 | `beat_chase` | A group of adjacent channels steps along on every beat and bounces at the ends. Louder means a bigger group; quiet passages go dark. |
| 10 | `beat_chase_calm` | The chase on every other beat with at most 3 channels lit. |
| 11 | `vu_meter` | A bar graph from channel 1 up, refreshed on each beat. |
| 12 | `beat_ab` | Odd and even channels swap on every beat. |
| 13 | `sections` | A different look per song section (sparse → A/B → chase → all-pulse, by loudness), and the same look when a section repeats. A short blackout and a flash lead into louder sections. |
| 14 | `bands_calm` | **Today's show, calm.** The FFT show's own bands and channel mapping (`custom_channel_mapping`; production is 5 bands on 7 lights), so lights split the music exactly like today, but each light stays on at least half a beat and off at least a quarter beat. Quiet passages light fewer bands (`dynamic`, `quiet_damp`): the FFT judges each band against its own song average, so a faint band blips as much in a quiet passage as a loud one (Angels' quiet intro: 26 light-ons in 12 s down to 8). Steady pulsing chases (`repeats`, below). Wizards in Winter: 75 switches per light per minute against the FFT's 191. |
| 15 | `bands_zoom` | `bands_calm` plus **runs that travel**. Zoom: when the notes sit in one or two of the Pi's bands (a piano solo) for 2 s or more, that range is spread over every band and the lights follow the loudest note (bass-only stretches don't zoom). Run sweeps: each fast scale run the note tracker finds, often in the short breaks between hits, walks across the lights, one light up when the note rises and one down when it falls. |
| 16 | `onset_pi` | `onset_dynamic` on the **FFT's bands** (`bands = "pi"`) instead of an even mel split, which put kick, bass and melody on light 1 and four lights above 1.8 kHz. **Song hits** (`hits = "song"`): hits are found on the whole song, and on each the bands carrying at least `hit_share` of it fire together, instead of each band finding its own hits (which looked muddy: on Wizards half the bass band's hits matched no hit in the song). Gaps under a quarter beat are bridged (`bridge_beats`), so a busy band stays lit instead of blinking every hit. Quiet passages need bigger hits (`quiet_damp = 0.5`: Angels' quiet intro goes from 48 light-ons in 12 s to 22, loud passages unchanged), and steady pulsing chases (`repeats`, below). |
| 17 | `onset_pi_zoom` | `onset_pi` plus the same zoom and run sweeps (a light up or down per note). Both are exempt from the drop cut, which otherwise reads a quiet run after a loud hit as a "drop" and goes dark; one that starts in a drop waits half a beat (`zoom_dark_beats`) so the drop still reads. |
| 18 | `bands_voices` | `bands_zoom` for **a cappella and quiet solos**. Bands cover this song's own range (`band_range = "song"`), so the top and bottom lights carry music: on the Pi's fixed bands Rudolph's treble light is near the loudest band 4% of the time (song bands: 41%), and Christmas Canon's 1% (50%). When the bass and beatbox drop out (`zoom_bassless_db`: everything under 75 Hz 30 dB below the loudest band) the lights follow the voices: one light at a time (the loudest note), at least 4 semitones per light (`voice_semitones`, so a tune within an octave uses a few lights) and held at least a beat (`voice_hold_beats`). Angels' quiet intro: 38 light-ons in 16 s (the FFT: 87). That covers Angels' quiet intro and Dance's verses (22% and 43% of those songs), Wizards in Winter 5%, Rudolph none. |
| 19 | `onset_pi_voices` | `onset_pi_zoom` with the same song bands and voices zoom, and silent bands no longer firing on their noise (`flux_floor_db`): flux sums dB rises, and a band 60 dB down wobbles as much as a loud one, so in Angels' quiet intro the silent bass band had the most "hits". |
| 20 | `test_alternate` | Odd/even swap every 0.5 s whatever the music does. It checks the CSV path and audio/light sync. |

**Band patterns and zoom** (14–19): `research/lspcompose/spectrum.py` computes a semitone
spectrogram once per song (cached next to the features), and the patterns sum it into the
Pi's bands, using fft.py's exact edges and the Pi's own FFT settings (`custom_channel_mapping`,
min/max frequency, `custom_channel_frequencies`, chunk size) from the saved layout; `--fft-mapping`
and `--fft-chunk` override them. Lights that share a band
(1 and 2, 4 and 6 in production) stay identical in the band look. Zoom (`zoom`) finds stretches where at most
`zoom_bands` bands (judged below 4.2 kHz: above that it's overtones and cymbals) are within
`zoom_margin` std of the loudest, for at least `zoom_seconds`. The zoomed range follows where
the loudest note goes. Run sweeps (`sweep_runs`) use the same run detector as `onset_runs`.
Sweeps walk (`sweep_style = "walk"`): a light up per rising note, down per falling one,
stopping at the ends; a run within a beat of the last carries on from where it stopped,
else it starts at the end it moves away from. A run with more moves than lights left is
paced so it reaches the end on its last note, and it lets go when the next note sounds (or
after `zoom_hold_beats`). Run notes are snapped onto the audio's onsets (the note tracker
hears attacks ~35 ms late). A run that starts in a drop lights from its first note: the run
is the music coming back (`sweep_dark_beats`, 0; zoom still waits `zoom_dark_beats`). `"pitch"` (each note's place in the run's range, which skips
lights on short runs) and `"fill"` are the alternatives. Zoom still follows the loudest
note's place in the zoomed range.
Both give every light that is on in the show its own step, in `--order` if given (else
channel order), and skip only `--dead` channels: the Pi's always on/off and invert
overrides act on the relays after the pattern, so no pattern sees them. Virtual columns light with the channel they mirror.
Each light holds at least `zoom_hold_beats`. On Wizards in Winter, zoom covers the 92-97 s piano passage and run sweeps
cover the 33 short runs between hits. The detector also finds runs in most other songs
(Undermistletoe 35, Deck the Halls 16), so set `sweep_runs = false` where they look random.

**Steady repetition** (`repeats`, `research/lspcompose/repeats.py`): a light pulsing on
every 8th note or every beat (a guitar chug, a hi-hat) is true to the music but tiring to
watch. After `repeat_beats` (8, two bars) of it, `"chase"` moves each pulse to the next of
the lights pulsing together, bouncing end to end (three cycle; a lone light alternates with
a dark neighbour, else thins), so the rhythm stays but travels; `"thin"` drops every other pulse, and after as
long again three in four. Pulses are matched to the beat grid, so snapping's uneven 8ths
still count and a held note ends the stretch. Sweeps and zoom are left alone. Hit
patterns vary the pulses before bridging, which would otherwise fill a chug in solid.
`bands_calm`, `bands_zoom` and the three song-hit patterns chase; it changes 15% of Wizards
in Winter and Christmas Canon in `onset_pi` and doesn't add switching (Canon 78 → 67 per
light per minute).
The manifest reports `zoom_spans`, `zoom_seconds` and `run_sweeps` per variant. Every option
is in the `patterns.toml` header.

**The drop cut** (variants 4–8): the cut lands on the loudness cliff itself (on Deck
the Halls at 44.8 s it switches off within one 25 ms row of the drop). The lights stay dark until
the music is back within 10 dB (6 dB for "sensitive") of where it was, or for at most 3 s. After
that they relight at the new, quieter level. Near-silence (35 dB below the song's loud level) is
always dark.

**Relay limits: `--relays mechanical|ssr`.** Every variant keeps each pulse at least
`min_on` long with at least `min_off` between pulses:
- `mechanical` (the default): 0.20 / 0.15 s, so contacts don't wear.
- `ssr` (solid-state relays): 0.05 / 0.05 s. That's fast enough for 16th notes and syncopation.

Put `export LSP_RELAYS=ssr` in your shell profile to make `ssr` your default. `--min-on` and
`--min-off` override either preset, and the setting is recorded in each bundle's
`manifest.json`.

**Close-together hits (syncopation).** Variants 4–8 place hits with a scheduler instead of
dropping a hit that arrives while its light is still on:
1. It shortens the previous pulse when both still fit the relay limits.
2. Otherwise it moves the hit to a free neighbouring band's light (hits per band only; an
   instrument never moves to another instrument's light).
3. Otherwise the stronger hit wins.

Variant 3 keeps the original "first hit wins" placement for comparison. The beat variants put
every switch-on on a beat.

## Bundles in detail (`research/bundle.py`)

```bash
conda activate lightshowpi-neo-lab               # make lab-env creates it
python research/bundle.py music/sample/evilwezil_carol-of-the-bells.mp3 \
    music/sample/ovenrake_deck-the-halls.mp3 --channels 7
open research/out/evilwezil_carol-of-the-bells/preview.html     # every variant in the browser
```

- `--channels` must equal the Pi's `gpio_len` (7 on `piserver-neo`). The test bed checks it and
  refuses a mismatched bundle.
- `--dead 2` marks channels with no light at all (1-based): every variant leaves them empty.
  The Pi's `always_off_channels` aren't dead; they only darken the relay at show time.
- `--always-on 7` (default: the layout's `always_on`) draws those relays lit in the preview,
  as the Pi does; the data is unchanged.
- **FFT benchmark:** `python research/fft_bench.py <song> --sync <.song.sync from the Pi>`
  recomputes the Pi's FFT cache in the lab and compares it, chunk by chunk (levels, mean,
  std, brightness, relays on/off). Copy the `.sync` and the `.cfg` beside it from the Pi's
  music folder; the settings come from that `.cfg`.
- Lights that share a band in `custom_channel_mapping` always fire together in the hit
  patterns (hits are scheduled per band, then copied to the band's lights), as on the Pi.
  To give a song more separate lights, set overrides for that song rather than splitting bands.
- Instrument separation (`stems`) takes ~20 s per minute of audio on the Mac CPU the first time
  and is cached in `research/out/.cache` (also its ~50 MB model). `--no-stems` skips it.
- The clip defaults to 20 s before to 10 s after the song's biggest sudden drop, so you can see the
  drop cut; with no drop, it's the loudest 30 s. Use `--clip-start 62` (seconds) to choose your own, and
  `--clip-seconds` to change its length.
- To pick variants: `--variants fft,beat_chase,sections`. Use `--tempo-scale 0.5` or `2` if the
  beat tracker got a song's tempo half or double.
- The audio is decoded on the Mac and saved as WAV. The Pi plays exactly the samples the CSVs were
  timed against, so there's no decoder offset between them.

## Test bed over ssh: copy bundles to the Pi

```bash
ssh piserver-neo.local mkdir -p lightshowpi/research/out
rsync -av --exclude .cache research/out/ piserver-neo.local:lightshowpi/research/out/
```

The test bed itself is in the repo (`research/testbed.py`). Merge the `research-composer` PR
and run `make deploy HOST=piserver-neo`. Don't rsync `research/` code into the Pi's checkout:
the deploy's `git` step won't overwrite untracked files, and the next deploy would fail.

## Test bed over ssh: run it on the Pi

```bash
ssh piserver-neo.local
cd ~/lightshowpi && source ~/miniforge3/bin/activate lightshowpi-neo
python research/testbed.py
```

It asks for your sudo password once, stops the running show, and shows a menu:

```
━━ evilwezil_carol-of-the-bells  ·  7 channels  ·  123 BPM  ·  mode: 30 s clip (14-44 s)
   1. Today's show (FFT)           What plays now: one frequency band per channel...
   2. Today's show, relay-safe     ...
   ...
  number = play it   a = all back to back   l = loop all until Ctrl-C
  m = switch clip/full   i N = details of variant N   s = pick another song   q = quit
```

- **Compare the same 30 s back to back:** press `a`. Each variant's title prints as it starts.
- `l` loops all variants until **Ctrl-C**. Ctrl-C always stops the current variant and turns the
  lights off.
- **Without the menu:**
  `python research/testbed.py run evilwezil_carol-of-the-bells --variants fft,beat_chase,sections --repeat 3`
- Each variant runs `py/synchronized_lights.py --file=…` with a generated `config/testbed.cfg`.
  That file is your `overrides.cfg` with the pre-show and postshow off, and with
  `always_on`/`always_off`/`invert_channels` reset, so every relay shows every pattern.
  `--keep-overrides` keeps those three. `light_delay`, Nanoleaf (`[output:nanoleaf]`) and network
  clients behave as in the real show.
  The show's own output goes to `logs/testbed.log`.
- **When done:** the show stays stopped. Run `bin/start_music_and_lights`, or let cron start it.
  The test bed prints cron's start time when it can read the crontab.

Each variant starts a fresh show process, so expect a few seconds of dark between them. A run
that stops early (for example a column mismatch) is reported with the end of the log. Judge
`sections` in full-song mode (`m`), because a 30 s clip usually sits inside one section.

**Step 0:** play `test_alternate` (menu 18) first. It passes when odd and even channels swap steadily every
0.5 s and stay in time with the music, with no audio dropouts.

## Single-strategy tool

`research/compose.py` writes one strategy's CSV and a preview, for quick experiments. It's
superseded by `bundle.py` for testing on the lights.

## Tests

```bash
make lab-test        # the composer and lab tests in lightshowpi-neo-lab
make test            # the whole suite in lightshowpi-neo-dev (as CI runs it)
```

CI and the dev env run the same files; the librosa and Demucs tests skip there.
