---
name: matrix-storyboard
description: Build an LED grid (matrix) show for a song from Steve's description and the song's lyrics, as a storyboard the pattern lab plays. Use when Steve asks for a matrix/LED grid show, matrix pattern or matrix sequence for a specific song, or to change one built this way.
---

# Matrix show from a description and lyrics

The output is `research/storyboards/<song>.toml`, built with
`python -m lspcompose.storyboard build` into GIFs (`research/animations/<song>/`) and the
lab's Matrix tab file (`research/shows/<song>.json`). Steve previews it in the Matrix tab and
sends it to the Pi from there. Read the docstrings at the top of
`research/lspcompose/storyboard.py` (file format) and `research/lspcompose/scenes/__init__.py`
(drawings), and `research/storyboards/example.toml` (a whole song), before you start.
Storyboards for Steve's songs live in `research/storyboards/<song>.toml` and are **gitignored**:
they're his show, not the repo's. Start a new one by copying the example.

## 1. Inputs

- **Lyrics: Steve pastes them.** Don't fetch or recite them. If they're useful later, save them in
  `research/lyrics/<song>.txt` (gitignored). **Never put lyrics in a storyboard or a commit**: the
  repo is public. Short words drawn on the grid ("HO HO", "JOY") are fine.
- **His description** of the show, or offer a concept (scenes per section, imagery from the
  lyrics) and let him pick. Ask how tightly to sync. The default that worked: lyric-cued moments
  for the hooks, looping scenes per section in between.
- **The song must be built in the lab** (a bundle in `research/out/<song>/`, with stems), so
  its beats and Demucs vocals are cached. The song name is the bundle folder name.

## 2. Timing, in beat numbers

```bash
cd research
python -m lspcompose.storyboard timing <song> --plot $TMPDIR/vocals.png
```

It prints the analysis sections and the sung stretches with their **beat numbers**, and plots
the vocals with a red line every 4 beats. Read the plot. Then:

- Vocal entries after a silence are verse or chorus starts. A pickup ("Ay!") is a beat or two
  before the line's downbeat.
- Find the song's repeating cycle in beats (one song came out at 70 beats: chorus 16, tag 16,
  gap 6, verse 32). Lines usually start every 4 or 8 beats. Old recordings drift in tempo, so count
  beats and don't use seconds.
- If the choruses don't line up, cross-correlate the vocals stem's mel spectrogram
  (`stems-*.npz` in `research/out/.cache`, key `mel_vocals`) around each chorus against the
  cleanest one. The lags show which moments correspond.
- Check against the analysis sections: a repeated section label should start at the beat your
  structure predicts.

Write the timing as `[blocks.*]` (offsets in beats) cued at beat numbers. Timing is line-level at
best, not word-level: say so to Steve.

## 3. Write the storyboard

- One `[scenes.<name>]` per idea. `draw` is a function in `scenes.SCENES`. Cue settings
  (`step`, `beats_per_frame`, `fps`, `accent`, `once`) and the drawing's options go alongside.
  `once = true` plays the frames exactly once per section: use it for scrolling text and
  things that cross the grid.
- New drawings go in a themed module of `research/lspcompose/scenes/` (a new song with its
  own imagery gets its own module), registered with `@scene(step=..., ...)` from `core`, and
  need a test in `tests/test_research_scenes.py` (the parametrized test covers every registered
  scene automatically). A new module is imported in `scenes/__init__.py`.
- Drawings that can't be published (film or TV characters, Steve's private one-offs) go in
  `research/lspcompose/scenes/local/`, which is gitignored and loaded automatically. Never
  commit them. Keep them chunky: the grid
  is about 28x18 bulbs seen from the street, and Steve rejected 1-pixel text. Use
  `text_sprite` (bold 7-row font) for words, 2-pixel strokes where it matters, and black for off.
  Make loops periodic so they don't jump.
- Sections must be at least 0.5 s long and the Pi takes at most 2000 frames and 5 MB per show.
  `build` warns about any of these.

## 4. Build and look

```bash
python -m lspcompose.storyboard build storyboards/<song>.toml --sheet $TMPDIR/<song>.png
```

Read the contact sheet (each section at two moments) and fix what doesn't read well, then
rebuild. The grid size comes from the lab's LED config (`--size 28x18` or `--config <file>`
to override).

**In a worktree:** `research/out`, `research/lab.local.json` and the LED configs aren't there,
and the main checkout may not be writable from the sandbox. Pass
`--out-dir <main>/research/out --music <music dir> --config <main>/deploy/local/<pi>/config/led_grid.cfg`
explicitly. Then tell Steve to copy `research/animations/<song>/` and `research/shows/<song>.json`
into his checkout, or to rerun `build` there.

## 5. Hand-off to Steve

- Open the song in the lab's Matrix tab (`make lab`), preview it, adjust, then **Send to Pi**.
  Rebuilding overwrites the tab's file, so lasting timing changes belong in the storyboard.
- The grid's LED config needs `matrix_show = True` (and `led_multiprocess = False`) for the Pi
  to play it. Only the real grid shows how it actually looks: put the check in his Show Week
  Checklist doc.
- Don't commit the song's storyboard: it's gitignored and stays on Steve's Mac. Commit new scenes
  and their tests (and changes to the example), except the `scenes/local/` ones. The GIFs and the show file are gitignored too.
