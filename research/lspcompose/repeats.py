"""
Variety for steady repetition: a light that keeps pulsing at the same rate
(a guitar or bass chugging 8th notes, a hi-hat on every beat) is true to the
music but tiring to watch. After ``repeat_beats`` of it, the pulses change:

- "chase": each pulse moves to the next light of the pulsing group, bouncing
  end to end (three lights cycle instead: a bounce would leave the middle one
  on the beat). A lone pulsing light alternates with a dark neighbour, or
  thins if both neighbours are busy. The rhythm stays but travels;
- "thin": every other pulse drops, and after as long again three in four,
  so the repetition gets sparser the longer it goes.

Works on finished 0/1 levels (after the relay pass), so it sees what the
lights would actually do. Run the relay pass again afterwards.
"""

from dataclasses import dataclass
from typing import List, Optional, Sequence

import numpy as np

from . import safety

STYLES = ("off", "chase", "thin")


@dataclass
class Repeat:
    column: int
    pulses: List[tuple]       # (start_row, end_row) of each pulse, in order
    period: float             # rows between pulse starts (median)

    @property
    def start(self) -> int:
        return self.pulses[0][0]

    @property
    def end(self) -> int:
        return self.pulses[-1][1]


def _grid(beats: np.ndarray, per_beat: int) -> np.ndarray:
    """Slot positions (rows): every beat (1) or every 8th note (2)."""
    if per_beat == 1:
        return beats
    mids = (beats[:-1] + beats[1:]) / 2
    return np.sort(np.concatenate([beats, mids]))


def find_repeats(levels: np.ndarray, columns: Sequence[int], beats: np.ndarray,
                 min_beats: float = 8.0, slack: float = 0.3) -> List[Repeat]:
    """
    Steady pulsing per column, on the beat grid: a pulse starting in every 8th
    note slot (or every beat slot), within ``slack`` of a slot, for at least
    ``min_beats`` in a row. A held note (longer than a slot) ends a stretch;
    beat snapping's uneven 8ths don't. 8ths win over beats where both fit.
    """
    beats = np.asarray(beats, dtype=float)
    found = []
    if beats.size < 3:
        return found
    for c in columns:
        pulses = safety.runs(np.asarray(levels[:, c]) > 0.5)
        if len(pulses) < 4:
            continue
        starts = np.array([s for s, _ in pulses], dtype=float)
        lengths = np.array([e - s for s, e in pulses], dtype=float)
        taken = np.zeros(len(pulses), dtype=bool)
        for per_beat in (2, 1):
            slots = _grid(beats, per_beat)
            width = np.diff(slots).mean()
            near = np.abs(starts[None, :] - slots[:, None])            # [slots, pulses]
            hit = near.argmin(axis=1)
            filled = ((near[np.arange(slots.size), hit] <= slack * width)
                      & (lengths[hit] <= (1 + slack) * width))         # a held note isn't a pulse
            for a, b in safety.runs(filled):
                if (b - a) / per_beat < min_beats:
                    continue
                idx = sorted(set(hit[a:b]))
                if taken[idx].any():
                    continue
                taken[idx] = True
                found.append(Repeat(c, [pulses[i] for i in idx], float(width)))
    return found


def _groups(repeats: List[Repeat]) -> List[List[Repeat]]:
    """Repeats that overlap in time with the same pulse rate: lights chugging together."""
    groups: List[List[Repeat]] = []
    for r in sorted(repeats, key=lambda r: r.start):
        for g in groups:
            lead = g[0]
            if r.start < lead.end and lead.start < r.end and abs(r.period - lead.period) <= 0.2 * lead.period:
                g.append(r)
                break
        else:
            groups.append([r])
    return groups


def vary_repeats(levels: np.ndarray, order: Sequence[int], beats: np.ndarray, style: str,
                 repeat_beats: float = 8.0, keep: Optional[np.ndarray] = None) -> tuple:
    """
    Levels with steady repetition varied after ``repeat_beats`` (see top).
    ``order``: the on lights, one end of the display to the other (chase order,
    and where a lone light finds its neighbour). ``beats``: beat positions in
    rows. ``keep`` (bool per row): rows left alone (sweeps and zoom). Returns
    (levels, number of repeats varied).
    """
    out = np.array(levels, dtype=float)
    beats = np.asarray(beats, dtype=float)
    if style == "off" or beats.size < 3 or len(order) < 2:
        return out, 0
    beat_rows = float(np.median(np.diff(beats)))
    order = list(order)
    groups = _groups(find_repeats(out, order, beats, repeat_beats))
    keep = np.zeros(out.shape[0], dtype=bool) if keep is None else np.asarray(keep, dtype=bool)
    for group in groups:
        lead = max(group, key=lambda r: len(r.pulses))
        cols = sorted({r.column for r in group}, key=order.index)
        settle = lead.start + repeat_beats * beat_rows   # as-is until then
        later = [p for p in lead.pulses if p[0] >= settle]
        if not later:
            continue
        lo, hi = later[0][0], lead.end
        mode = style
        if mode == "chase" and len(cols) == 1:           # alternate with a dark neighbour
            i = order.index(cols[0])
            free = [order[j] for j in (i + 1, i - 1) if 0 <= j < len(order)
                    and (out[lo:hi, order[j]] > 0.5).mean() < 0.1]
            if free:
                cols = sorted(cols + free[:1], key=order.index)
            else:
                mode = "thin"                            # no neighbour to borrow: thin instead
        for r in group:                                  # clear each light's own chug only
            rows = np.arange(max(lo, r.start), r.end)
            out[rows[~keep[rows]], r.column] = 0.0
        # three lights cycle (a bounce would give the middle one every other pulse: a beat again)
        bounce = cols + cols[-2:0:-1] if len(cols) > 3 else cols
        for k, (s, e) in enumerate(later):
            if keep[s:e].any():
                continue
            if mode == "chase":
                out[s:e, bounce[k % len(bounce)]] = 1.0
            else:                                        # thin: 1 in 2, later 1 in 4
                late = s >= settle + repeat_beats * beat_rows
                if k % (4 if late else 2) == 0:
                    for r in group:
                        if r.start <= s < r.end:
                            out[s:e, r.column] = 1.0
    return out, len(groups)
