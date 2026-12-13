"""Bold 5x7 digits for LED grid idle screens (matrix_idle.py).

The 3x5 TINYFONT (``led_font``) has 1-pixel strokes, which blur together on a
grid of bulbs seen from the street. These digits have 2-pixel vertical strokes
so numbers stay readable. Only digits, ':' and ' ' are drawn; anything else
falls back to the small font in matrix_idle.

Each glyph is a list of rows, '#' lit and '.' dark, top row first.
"""

HEIGHT = 7
SEP = 1  # blank columns between glyphs

GLYPHS = {
    "0": (".###.",
          "##.##",
          "##.##",
          "##.##",
          "##.##",
          "##.##",
          ".###."),
    "1": ("..##.",
          ".###.",
          "..##.",
          "..##.",
          "..##.",
          "..##.",
          ".####"),
    "2": (".###.",
          "##.##",
          "...##",
          "..##.",
          ".##..",
          "##...",
          "#####"),
    "3": ("####.",
          "...##",
          "...##",
          ".###.",
          "...##",
          "...##",
          "####."),
    "4": ("...##",
          "..###",
          ".#.##",
          "##.##",
          "#####",
          "...##",
          "...##"),
    "5": ("#####",
          "##...",
          "####.",
          "...##",
          "...##",
          "##.##",
          ".###."),
    "6": (".###.",
          "##...",
          "##...",
          "####.",
          "##.##",
          "##.##",
          ".###."),
    "7": ("#####",
          "...##",
          "..##.",
          "..##.",
          ".##..",
          ".##..",
          ".##.."),
    "8": (".###.",
          "##.##",
          "##.##",
          ".###.",
          "##.##",
          "##.##",
          ".###."),
    "9": (".###.",
          "##.##",
          "##.##",
          ".####",
          "...##",
          "...##",
          ".###."),
    ":": ("..",
          "##",
          "##",
          "..",
          "##",
          "##",
          ".."),
    " ": ("..",) * 7,
}


def covers(text):
    """True when every character of ``text`` has a bold glyph."""
    return bool(text) and all(c in GLYPHS for c in text)
