"""
Words in the bold grid font: held still in the middle, or scrolling across.
"""


from .core import (
    blank, blit, blit_outlined, finish, hills, ITALIA, scaled, scene, snow, STYLE, text_sprite
)


@scene(step="beat", beats_per_frame=1, accent=0.3)
def text(width, height, text="HELLO", colors=ITALIA, background="none", flakes=False,
         pulse=2, style=STYLE, scale=1):
    """Words held still in the middle: ``pulse`` frames, the colours rotating each one.
    ``background`` = none or hills. ``scale = 2`` doubles the letters (for a short
    number or word: 2x is 14 rows tall) when they still fit, else they stay normal size."""
    frames = []
    cols = list(colors)
    for t in range(max(1, pulse)):
        f = hills(width, height, style=style) if background == "hills" else blank(width, height)
        if flakes:
            snow(f, t, pulse, style=style if background == "hills" else "night")
        spr = text_sprite(text, cols[t % len(cols):] + cols[:t % len(cols)])
        if spr.shape[1] * scale <= width and spr.shape[0] * scale <= height:
            spr = scaled(spr, scale)                       # only if the bigger word still fits
        y = (height - spr.shape[0]) // 2 - (3 if background == "hills" else 0)
        put = blit_outlined if background == "hills" else blit   # words on a lit sky need an edge
        put(f, spr, (width - spr.shape[1]) // 2, max(0, y))
        frames.append(f)
    return finish(frames)


@scene(step="fps", fps=10, once=True)
def scroll(width, height, text="HELLO", colors=ITALIA, flakes=False, background="none",
           style=STYLE):
    """Words sliding right to left, one pixel a frame, from off the right edge until
    they're gone. Pair with ``once = true`` so it fits the section exactly."""
    spr = text_sprite(text, colors)
    n = width + spr.shape[1]
    frames = []
    for t in range(n):
        f = hills(width, height, style=style) if background == "hills" else blank(width, height)
        if flakes:
            snow(f, t, n, style=style if background == "hills" else "night")
        y = (height - spr.shape[0]) // 2 - (3 if background == "hills" else 0)
        put = blit_outlined if background == "hills" else blit
        put(f, spr, width - t, max(0, y))
        frames.append(f)
    return finish(frames)


@scene(step="beat", beats_per_frame=1)
def flip_words(width, height, words=("NICE", "BAD"), colors=("green", "red"), scale=1):
    """Words taking turns in the middle, one a frame, each in the next colour (``NICE``/``BAD``,
    ``ONE``/``MORE``/``TIME``). ``scale = 2`` doubles a short word if it fits."""
    frames = []
    for i, word in enumerate(words or ["HI"]):
        spr = text_sprite(word, [colors[i % len(colors)]])
        if scale > 1 and spr.shape[1] * scale <= width and spr.shape[0] * scale <= height:
            spr = scaled(spr, scale)
        f = blank(width, height)
        blit(f, spr, (width - spr.shape[1]) // 2, max(0, (height - spr.shape[0]) // 2))
        frames.append(f)
    return finish(frames)
