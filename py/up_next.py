"""Which song plays next, for the LED grid's "up next" idle screen.

``synchronized_lights.get_song`` picks the song when it starts; this predicts
that pick from the same files (state.cfg and the playlist) without changing
them. ``tests/test_up_next.py`` checks the two agree.
"""
import configparser
import fcntl
import logging
import os

import configuration_manager

log = logging.getLogger(__name__)


def pick(songs, song_to_play, randomize=False):
    """The playlist entry ``get_song`` will play next, or None when unknown.

    The most-voted song wins (the later one on a tie), then the lineup. A
    random playlist without votes is only drawn when the song starts.
    """
    if not songs:
        return None
    voted = [song for song in songs if song[2]]
    if voted:
        most = max(len(song[2]) for song in voted)
        return [song for song in voted if len(song[2]) == most][-1]
    if randomize:
        return None
    return songs[song_to_play if song_to_play < len(songs) else 0]


def _signature(path):
    st = os.stat(path)
    return st.st_mtime_ns, st.st_size, st.st_ino


class NextSong(object):
    """Callable giving the next song's playlist name, or None when unknown.

    Safe to poll from the idle ticker's thread: it parses its own copy of the
    state (never the show's shared ConfigParser), re-reads only when a file
    changed, and never raises or exits.

    :param cm: the show's Configuration
    :param playlist: playlist file; blank = no next song (a single --file)
    :param preshow: True in a preshow, where the song about to play is
        already picked (``current_song``)
    """

    def __init__(self, cm, playlist, preshow=False):
        self.state_file = getattr(cm, "state_file", None)
        self.state_section = getattr(cm, "state_section", None)
        self.randomize = bool(getattr(cm.lightshow, "randomize_playlist", False))
        self.playlist = playlist
        self.preshow = preshow
        self._seen = None
        self._title = None

    def __call__(self):
        if not self.playlist or not self.state_file:
            return None
        try:
            seen = _signature(self.state_file), _signature(self.playlist)
            if seen != self._seen:
                self._title = self._read()
                self._seen = seen
        except Exception as error:      # keep the last title; try again next poll
            log.debug("could not read the next song: %s", error)
        return self._title

    def _state(self, name):
        state = configparser.RawConfigParser()
        with open(self.state_file) as state_fp:
            fcntl.lockf(state_fp, fcntl.LOCK_SH)
            state.read_file(state_fp)
        return int(state.get(self.state_section, name, fallback="0") or 0)

    def _read(self):
        songs = configuration_manager.read_playlist(self.playlist)
        if self.preshow:
            index = self._state("current_song")
            song = songs[index] if 0 <= index < len(songs) else None
        else:
            song = pick(songs, self._state("song_to_play"), self.randomize)
        return song[0].strip() if song else None
