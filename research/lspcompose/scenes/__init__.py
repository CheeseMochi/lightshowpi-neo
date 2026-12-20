"""
Scene drawings for storyboarded matrix shows (see storyboard.py).

Each scene is a function ``draw(width, height, **options) -> [frame, ...]``
where a frame is an ``(height, width, 3)`` uint8 array. The storyboard saves
the frames as a GIF under ``research/animations/<song>/`` and the lab's Matrix
tab plays them like any other animation, so the Pi needs nothing new.

The drawings live in themed modules, each registering its scenes with
``@scene(...)`` (see ``core.scene``):

- ``core``: colours, sprites, the bold font, the night/day looks, hills, road and snow
- ``words``: text, scroll and words taking turns
- ``effects``: flag, pinwheel, notes, sparkle, warning, siren
- ``holiday``: bells, presents, tree, hearts, town, nogift, padlock, calendar, mug, checklist,
  sleeping
- ``donkey``: the Dominick donkey scenes
- ``grump``: the Grinch show's grump, his eyes, dog and sled
- ``groove``: a mirror ball, a stage of microphones under chasing spotlights, a face that
  smiles, cries or pouts, a dancing singer, a bass player, eyes glancing around
- ``toys``: a tin horn, a toy drum, a curly-haired doll, a parade of toys
- ``reindeer``: a reindeer standing, its face, a row of heads, a glowing nose, a flying
  sleigh team, fog with a light in it
- ``train``: a bullet train in a blizzard from the side, head-on, its windows whipping past,
  braking in a shower of sparks, and crossing a viaduct under the northern lights
- ``winter``: ice crystals climbing a scale, lightning and ice bursts for hits, an avalanche,
  falling icicles, big flakes, a whirlwind, a snow globe with a skater, a wizard
- ``local/``: your own drawings, gitignored (characters you can't publish, one-offs).
  Every ``local/*.py`` is imported here, so its ``@scene`` drawings show up in
  ``SCENES`` like the others. See ``local/__init__.py``.

``SCENES`` maps a storyboard ``draw`` name to ``(function, cue defaults)``; the
defaults (step, beats_per_frame, fps, accent, once) can be overridden in the
storyboard. Everything public in the modules is also importable from here
(``scenes.text_sprite``, ``scenes.GRUMP_W``, ...).
"""

import importlib.util
import os
import sys
from typing import List

from .core import *  # noqa: F401,F403  (the shared parts, re-exported)
from .core import SCENES  # noqa: F401
from .words import *  # noqa: F401,F403
from .effects import *  # noqa: F401,F403
from .holiday import *  # noqa: F401,F403
from .donkey import *  # noqa: F401,F403
from .grump import *  # noqa: F401,F403
from .reindeer import *  # noqa: F401,F403
from .groove import *  # noqa: F401,F403
from .toys import *  # noqa: F401,F403
from .train import *  # noqa: F401,F403
from .winter import *  # noqa: F401,F403

LOCAL_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "local")


def load_local(folder: str = LOCAL_DIR) -> List[str]:
    """Import every ``*.py`` in ``folder`` (not ``_*.py``) as ``lspcompose.scenes.local.<name>``,
    so its ``@scene`` drawings register. Returns the module names. A module that fails to
    import raises, naming the file: a broken local drawing should be loud, not missing."""
    loaded = []
    if not os.path.isdir(folder):
        return loaded
    for fname in sorted(os.listdir(folder)):
        if not fname.endswith(".py") or fname.startswith("_"):
            continue
        name = f"{__name__}.local.{fname[:-3]}"
        if name not in sys.modules:
            path = os.path.join(folder, fname)
            spec = importlib.util.spec_from_file_location(name, path)
            module = importlib.util.module_from_spec(spec)
            sys.modules[name] = module
            try:
                spec.loader.exec_module(module)
            except Exception as e:
                del sys.modules[name]
                raise ImportError(f"local scenes {path}: {e}") from e
        loaded.append(name)
    return loaded


load_local()
