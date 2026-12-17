"""
The Pi's channel layout, as the composer needs it.

``GET /api/layout`` on the Pi reports how many CSV columns a sequence needs
(``gpio_len``), which of them are physical GPIO, LED-EXTEND or virtual
channels, and which show channels each output (Nanoleaf, LED strips) uses.
The composer uses it to size CSVs, to run the FFT baseline on the base
channel count (virtual columns mirror, as on the Pi), and to offer one mix
group per light source. Without a Pi, ``PiLayout.simple(n)`` is n relays.
"""

import json
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple


@dataclass
class Group:
    label: str
    channels: List[int]          # 0-based show channels
    kind: str = "relays"         # relays | led | virtual | output


@dataclass
class FftSettings:
    """The Pi's FFT show settings (``[audio_processing]``, SD_low/SD_high)."""
    chunk_size: int = 2048
    min_frequency: float = 20.0
    max_frequency: float = 15000.0
    mapping: Optional[List[int]] = None        # custom_channel_mapping, 1-based band per channel
    frequencies: Optional[List[float]] = None  # custom_channel_frequencies (band edges, Hz)
    sd_low: float = 0.5
    sd_high: float = 0.75
    attenuate_pct: float = 0.0
    decay_factor: float = 0.0

    @classmethod
    def from_api(cls, data: dict) -> "FftSettings":
        d = cls()
        return cls(int(data.get("chunk_size") or d.chunk_size),
                   float(data.get("min_frequency") or d.min_frequency),
                   float(data.get("max_frequency") or d.max_frequency),
                   [int(x) for x in data.get("custom_channel_mapping") or []] or None,
                   [float(x) for x in data.get("custom_channel_frequencies") or []] or None,
                   float(data.get("sd_low", d.sd_low)), float(data.get("sd_high", d.sd_high)),
                   float(data.get("attenuate_pct") or 0.0), float(data.get("decay_factor") or 0.0))

    def to_dict(self) -> dict:
        return {"chunk_size": self.chunk_size, "min_frequency": self.min_frequency,
                "max_frequency": self.max_frequency, "custom_channel_mapping": self.mapping,
                "custom_channel_frequencies": self.frequencies, "sd_low": self.sd_low,
                "sd_high": self.sd_high, "attenuate_pct": self.attenuate_pct,
                "decay_factor": self.decay_factor}


@dataclass
class PiLayout:
    gpio_len: int
    base_count: int                          # columns before any virtual channels
    groups: List[Group] = field(default_factory=list)
    virtual_source: List[int] = field(default_factory=list)   # FFT mirror source per virtual column
    always_off: List[int] = field(default_factory=list)       # 0-based columns the show keeps dark
    fft: Optional[FftSettings] = None        # None: a Pi too old to report them (or no Pi)
    always_on: List[int] = field(default_factory=list)        # 0-based columns the show keeps lit
    invert: List[int] = field(default_factory=list)           # 0-based columns the show inverts
    names: Dict[int, str] = field(default_factory=dict)       # column -> light name (Pi relay names)

    @classmethod
    def simple(cls, channels: int) -> "PiLayout":
        return cls(channels, channels, [Group("Relays", list(range(channels)))])

    @property
    def virtual(self) -> List[int]:
        return list(range(self.base_count, self.gpio_len))

    def mirror_source(self, column: int) -> int:
        """Which base column an FFT-mode virtual column copies (as the Pi does)."""
        i = column - self.base_count
        if 0 <= i < len(self.virtual_source):
            return self.virtual_source[i]
        return i % max(1, self.base_count)

    def to_dict(self) -> dict:
        return {"gpio_len": self.gpio_len, "base_count": self.base_count,
                "virtual_source": self.virtual_source, "always_off": self.always_off,
                "fft": self.fft.to_dict() if self.fft else None,
                "always_on": self.always_on, "invert": self.invert,
                "names": {str(c): n for c, n in sorted(self.names.items())},
                "groups": [{"label": g.label, "channels": g.channels, "kind": g.kind}
                           for g in self.groups]}


def _span(value) -> Optional[Tuple[int, int]]:
    if not value:
        return None
    if isinstance(value, dict):
        return int(value.get("start", 0)), int(value.get("end", 0))
    return int(value[0]), int(value[1])


def from_api(data: dict) -> PiLayout:
    """
    Build a PiLayout from the Pi's /api/layout JSON (or a saved copy of it).

    Tolerant of optional keys: ``gpio_len`` is required; ``physical``,
    ``led_extend`` and ``virtual`` are [start, end) spans (or null);
    ``outputs`` is a list of {name, type, channels}; ``virtual_channel_source``
    (or ``virtual_sources``, as the Pi's API names it) lists the FFT mirror
    source per virtual column.
    """
    if "gpio_len" not in data:
        raise ValueError("layout has no gpio_len")
    gpio_len = int(data["gpio_len"])
    physical = _span(data.get("physical")) or (0, gpio_len)
    led = _span(data.get("led_extend"))
    virtual = _span(data.get("virtual"))
    base = virtual[0] if virtual else gpio_len
    groups = []
    if physical[1] > physical[0]:
        groups.append(Group("GPIO relays", list(range(*physical)), "relays"))
    if led and led[1] > led[0]:
        groups.append(Group("LED strip channels", list(range(*led)), "led"))
    for out in data.get("outputs") or []:
        chans = [int(c) for c in out.get("channels") or [] if 0 <= int(c) < gpio_len]
        if not chans:
            continue
        label = str(out.get("name") or out.get("type") or "output")
        # An output that only mirrors channels already in a group (e.g. an LED
        # strip in MIRROR mode on the relay channels) isn't a separate source:
        # name it on that group instead of adding an overlapping one.
        host = next((g for g in groups if set(chans) <= set(g.channels)), None)
        if host is not None:
            host.label += f" + {label}"
            continue
        groups.append(Group(label, chans, "output"))
    if virtual and virtual[1] > virtual[0]:
        claimed = {c for g in groups if g.kind == "output" for c in g.channels}
        rest = [c for c in range(*virtual) if c not in claimed]
        if rest:
            groups.append(Group("Virtual channels", rest, "virtual"))
    source = [int(x) for x in (data.get("virtual_sources")
                               or data.get("virtual_channel_source") or [])]
    # [lightshow] always_off_channels, 0-based (Pis before this field don't report it)
    off = sorted({int(c) for c in data.get("always_off") or [] if 0 <= int(c) < gpio_len})
    on = sorted({int(c) for c in data.get("always_on") or [] if 0 <= int(c) < gpio_len})
    inv = sorted({int(c) for c in data.get("invert") or [] if 0 <= int(c) < gpio_len})
    fft = FftSettings.from_api(data["fft"]) if data.get("fft") else None
    # relay names from the Pi's device registry (or a saved copy: "names")
    raw = data.get("channel_labels") or data.get("names") or {}
    names = {int(c): str(n) for c, n in raw.items()
             if str(c).lstrip("-").isdigit() and 0 <= int(c) < gpio_len and str(n).strip()}
    return PiLayout(gpio_len, base, groups, source, always_off=off, fft=fft, always_on=on,
                    invert=inv, names=names)


# What the lab assumed before Pis reported their FFT settings (production in 2026)
LEGACY_MAPPING = [1, 2, 2, 3, 4, 5, 4]


def band_count(fft: FftSettings, channels: int) -> int:
    """How many bands the FFT show splits the music into on ``channels`` base channels."""
    return max(fft.mapping) if fft.mapping else channels


def resolve_fft(pi_layout: PiLayout, mapping: Optional[str] = None,
                chunk_size: Optional[int] = None) -> Tuple[FftSettings, List[str]]:
    """
    The FFT settings to compose with: the Pi's (from its layout), with the
    --fft-mapping / --fft-chunk flags overriding them ('' = no mapping).
    Without settings from the Pi, falls back to LEGACY_MAPPING and says so.
    A mapping whose length isn't the base channel count is dropped, as the Pi
    drops it (one band per channel), with a warning. Returns (settings, warnings).
    """
    warnings = []
    if pi_layout.fft is not None:
        fft = FftSettings(**vars(pi_layout.fft))
    else:
        fft = FftSettings(mapping=list(LEGACY_MAPPING))
        if mapping is None:
            warnings.append("the Pi's layout doesn't report its FFT settings (update the Pi, then "
                            "re-pull the layout in the lab); assuming custom_channel_mapping = "
                            + ",".join(map(str, LEGACY_MAPPING)))
    if mapping is not None:
        fft.mapping = [int(x) for x in mapping.split(",") if x.strip()] or None
    if chunk_size is not None:
        fft.chunk_size = int(chunk_size)
    base = pi_layout.base_count
    if fft.mapping and len(fft.mapping) != base:
        warnings.append(f"custom_channel_mapping {','.join(map(str, fft.mapping))} has "
                        f"{len(fft.mapping)} entries for {base} FFT channels; the Pi ignores it "
                        f"too, so it's one band per channel")
        fft.mapping = None
    return fft, warnings


def describe_fft(fft: FftSettings, channels: int) -> str:
    """One line: how the FFT show splits the music onto the lights."""
    n = band_count(fft, channels)
    how = f"mapping {','.join(map(str, fft.mapping))}" if fft.mapping else "one band per channel"
    edges = ("custom_channel_frequencies" if fft.frequencies and len(fft.frequencies) > n
             else f"{fft.min_frequency:g}-{fft.max_frequency:g} Hz")
    return f"{n} bands on {channels} channels ({how}), {edges}, chunk {fft.chunk_size}"


def load(path: str) -> PiLayout:
    with open(path) as f:
        return from_api(json.load(f))
