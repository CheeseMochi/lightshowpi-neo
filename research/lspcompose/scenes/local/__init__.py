"""
Your own scene drawings, kept out of git (this folder is gitignored, except this file).

Use it for drawings you can't or don't want to publish: characters from a film or TV
special, one-off pieces for a single song. Every ``*.py`` here (not ``_*.py``) is imported
when ``lspcompose.scenes`` is, and its ``@scene`` drawings join ``SCENES``, so storyboards
can ``draw`` them by name. The tests draw them too (on your Mac only: CI never sees them).

A local module looks like any other scenes module::

    from ..core import blank, finish, scene

    @scene(step="beat", beats_per_frame=1)
    def my_drawing(width, height, color="red"):
        \"\"\"What it draws (one frame per beat).\"\"\"
        f = blank(width, height)
        ...
        return finish([f])

Names must not clash with a built-in scene (that raises, naming both modules).
Back these files up yourself: git won't.
"""
