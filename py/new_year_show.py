#!/usr/bin/env python
"""Play the New Year's Eve countdown and fireworks on all the lights.

    bin/start_new_year_show --audio music/auld_lang_syne.mp3    # stops the show first
    bin/start_new_year_show --playlist music/new_year.playlist  # for the buttons
    bin/start_new_year_show --rehearse 75                       # midnight is 75 s away

Start it any time on December 31: the lights follow the Pi's clock, so zero is
midnight however long starting took. ``new_year.py`` has the drawings. The
audio file starts at zero (or ``--audio-lead`` seconds before), and the
fireworks run for ``--minutes`` or until the song ends, whichever is later.
Then all lights go off and it exits.

Pressing a button plays the ``--playlist``; skip goes to its next song and
never ends the show (:class:`Player`).

It holds the show lock, so the playlist, the buttons and the web UI can't
start a second show on top of it. ``bin/stop_music_and_lights`` stops it.
"""
import argparse
import datetime
import logging
import os
import signal
import sys
import threading
import time

import new_year

log = logging.getLogger("new_year_show")

FPS = 20
#: Never more than this ahead: starting it in July is a mistake
MAX_AHEAD_S = 24 * 3600
#: Audio is written in pieces this long (frames), as the show does
CHUNK_FRAMES = 2048
#: With a midnight song, button music stops this long before it starts
QUIET_S = 10.0
#: Seconds before that song the speakers' relay is switched on
RELAY_LEAD_S = 5.0
#: How often the buttons are checked while nothing plays
POLL_S = 0.1
#: Button state changes this close together (seconds) are one press
ONE_PRESS_S = 1.0
TITLE = "New Year's countdown"
IDLE_STATES = {'now_playing': "0", 'song_title': '', 'song_path': '', 'song_duration': '',
               'song_started_at': '', 'song_sequence': ''}


def next_midnight(now, length):
    """Epoch seconds of the New Year to play for: the one just gone while its
    fireworks would still be running, else the next (local time)."""
    year = datetime.datetime.fromtimestamp(now).year
    this = datetime.datetime(year, 1, 1).timestamp()
    if now < this + length:
        return this
    return datetime.datetime(year + 1, 1, 1).timestamp()


def coming_year(midnight):
    """The year to show: 2027 around that New Year, and for a rehearsal the
    New Year that is nearest."""
    return (datetime.datetime.fromtimestamp(midnight) + datetime.timedelta(days=182)).year


class Track(object):
    """One audio file, opened and ready to read in equal pieces.

    :raises Exception: when the file can't be opened
    """

    def __init__(self, path):
        import audioread
        self.path = path
        self._file = audioread.audio_open(path)
        self.channels = self._file.channels
        self.rate = self._file.samplerate
        self.duration = float(self._file.duration or 0.0)

    def chunks(self):
        """The audio in CHUNK_FRAMES pieces, the last one padded."""
        size = CHUNK_FRAMES * 2 * self.channels
        rest = b""
        for data in self._file.read_data():
            rest += data
            while len(rest) >= size:
                yield rest[:size]
                rest = rest[size:]
        if rest:
            yield rest.ljust(size, b"\0")

    def close(self):
        try:
            self._file.close()
        except Exception:
            pass


def open_track(path):
    """The Track, or None (logged): sound problems never stop the lights."""
    try:
        return Track(path)
    except Exception as err:
        log.error("Can't play %s (%s: %s)", path, type(err).__name__, err)
        return None


def read_songs(playlist, home):
    """(name, path) for each song of a playlist file; [] (logged) when it can't
    be read."""
    if not playlist:
        return []
    import configuration_manager
    try:
        songs = configuration_manager.read_playlist(playlist)
    except Exception as err:
        log.error("Can't read playlist %s: %s", playlist, err)
        return []
    return [(song[0].strip(), song[1].strip().replace("$SYNCHRONIZED_LIGHTS_HOME", home))
            for song in songs]


class Player(object):
    """All the show's sound, on its own thread (one owner of the sound card).

    Until ``QUIET_S`` before the midnight song and again after the midnight song, the
    buttons play the playlist. They (and the web UI) work through two keys of
    the shared state file, as in a normal show:

    * ``audio_on`` "1" means the speakers' relay is on: play. "0" (the audio
      button, or its auto-shutoff timer): stop.
    * ``play_now`` is a skip press: start the music, or go to the next song.
      It never ends the show, and it skips the midnight song too.

    The midnight song starts ``lead`` seconds before zero, without a press. Without one, the button
    music just carries on through midnight. The last song wraps to the first.

    :param cm: the show's Configuration (state file, sound card)
    :param songs: [(name, path)] for the buttons
    :param song: the midnight Track, already open, or None
    :param lead: seconds before midnight that song starts
    """

    def __init__(self, cm, midnight, songs=(), song=None, clock=time.time, lead=0.0):
        self.cm = cm
        self.song_at = midnight - lead
        self.songs = list(songs)
        self.song = song
        self.clock = clock
        self.card = cm.lightshow.audio_out_card or 'default'
        self._next = 0
        self._started = None            # when the music last started from silence
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        self._thread = threading.Thread(target=self._run, name="new-year-audio", daemon=True)
        self._thread.start()

    def stop(self, timeout=3.0):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)

    # --- buttons -------------------------------------------------------------

    def _wanted(self):
        """True while the speakers are switched on."""
        self.cm.refresh_state()
        return self.cm.get_state('audio_on', "0") == "1"

    def _take_skip(self):
        """True once for each skip press."""
        self.cm.refresh_state()
        if self.cm.get_state('play_now', "0") in ("0", ""):
            return False
        self.cm.update_state('play_now', "0")
        return True

    def _quiet_due(self):
        return self.song is not None and self.clock() >= self.song_at - QUIET_S

    # --- the thread ----------------------------------------------------------

    def _run(self):
        try:
            # Speakers left on from the playlist would make the next press an
            # "off"; a press from before the show isn't for us either
            self.cm.update_states({'audio_on': "0", 'play_now': "0"})
        except Exception as err:
            log.error("Could not reset the buttons: %s", err)
        while not self._stop.is_set():
            try:
                if self._quiet_due():
                    self._midnight_song()
                elif self._take_skip() or self._wanted():
                    self._music()
                else:
                    self._stop.wait(POLL_S)
            except Exception as err:
                log.error("Sound: %s: %s", type(err).__name__, err)
                self._stop.wait(1.0)

    def _music(self):
        """Song after song until the speakers go off or the midnight song is near."""
        if not self.songs:
            log.warning("Button pressed, but there is no playlist to play")
            self.cm.update_state('audio_on', "0")
            return
        self.cm.update_state('audio_on', "1")
        self._started = time.monotonic()
        failed = 0
        while not (self._stop.is_set() or self._quiet_due()):
            name, path = self.songs[self._next]
            self._next = (self._next + 1) % len(self.songs)
            track = open_track(path)
            if track is None:
                failed += 1
                if failed >= len(self.songs):       # not one can be played
                    self.cm.update_state('audio_on', "0")
                    return
                continue
            failed = 0
            log.info("Playing %s", name)
            self.cm.update_state('song_title', name)
            try:
                ended = self._play(track, lambda: self._quiet_due() or not self._wanted())
            finally:
                track.close()
                self.cm.update_state('song_title', TITLE)
            if not ended:
                return

    def _midnight_song(self):
        """Silence, speakers on, then the song exactly on time."""
        track, self.song = self.song, None
        try:
            # Off first: the button manager starts its auto-shutoff timer only
            # when the relay goes on, so speakers switched on at 23:56 would
            # otherwise go quiet at 00:01
            self.cm.update_state('audio_on', "0")
            if self._stop.wait(max(0.0, self.song_at - RELAY_LEAD_S - self.clock())):
                return
            self.cm.update_states({'audio_on': "1", 'play_now': "0"})
            log.info("Playing the midnight song %s", track.path)
            skipped = self._play(track, lambda: not self._wanted(), at=self.song_at) == "skip"
        finally:
            track.close()
        if skipped:
            self._music()
        else:
            self.cm.update_state('audio_on', "0")   # so the next press is an "on"

    def _device(self, track):
        import alsaaudio as aa
        return aa.PCM(aa.PCM_PLAYBACK, aa.PCM_NORMAL, self.card,
                      channels=track.channels, rate=track.rate,
                      format=aa.PCM_FORMAT_S16_LE, periodsize=CHUNK_FRAMES)

    def _play(self, track, cancelled, at=None):
        """Play one track. "end" or "skip" when it is time for the next one,
        None when ``cancelled()`` or the show is over.

        :param at: epoch seconds to start at, with the card open and the
            first piece decoded beforehand
        """
        chunks = track.chunks()
        chunk = next(chunks, None)
        device = self._device(track)
        try:
            if at is not None:
                if self._stop.wait(max(0.0, at - self.clock())):
                    return None
                # A press in the last seconds must not cost the song
                self.cm.update_states({'audio_on': "1", 'play_now': "0"})
            while chunk is not None:
                if self._stop.is_set() or cancelled():
                    return None
                if self._take_skip():
                    # The press that started the music writes audio_on and
                    # play_now one after the other: that's one press
                    if self._started is None or time.monotonic() - self._started > ONE_PRESS_S:
                        return "skip"
                device.write(chunk)
                chunk = next(chunks, None)
            return "end"
        finally:
            close = getattr(device, "close", None)
            if callable(close):
                close()


def run(hc, show, clock=time.time, sleep=time.sleep, fps=FPS):
    """Draw ``show`` until it is done."""
    period = 1.0 / fps
    while True:
        now = clock()
        if show.done(now):
            return
        hc.write_scene(show, now)
        sleep(max(0.0, period - (clock() - now)))


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument('--audio', help='audio file to start at midnight')
    p.add_argument('--audio-lead', type=float, default=0.0, metavar='SECONDS',
                   help='start the audio file this long before midnight (default 0)')
    p.add_argument('--playlist', help='playlist file the buttons play from')
    p.add_argument('--minutes', type=float, default=5.0,
                   help='minutes of fireworks (longer when the song is; default 5)')
    p.add_argument('--rehearse', type=float, metavar='SECONDS',
                   help='pretend midnight is this many seconds away')
    p.add_argument('--config', default=None, help='Config File Override')
    args = p.parse_args(argv)
    if args.minutes <= 0:
        p.error("--minutes must be more than 0")
    if args.rehearse is not None and args.rehearse < 0:
        p.error("--rehearse must be 0 or more")
    if args.audio_lead < 0:
        p.error("--audio-lead must be 0 or more")
    return args


def main(argv=None):
    args = parse_args(argv)
    home = os.getenv("SYNCHRONIZED_LIGHTS_HOME")
    if not home:
        print("Need to setup SYNCHRONIZED_LIGHTS_HOME environment variable, see readme")
        return 1
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')

    length = args.minutes * 60
    if args.rehearse is None:
        midnight = next_midnight(time.time(), length)
        if midnight - time.time() > MAX_AHEAD_S:
            print("New Year is more than a day away. Try it now with --rehearse 75.")
            return 1
    else:
        midnight = time.time() + args.rehearse

    # Before any audio or GPIO, as synchronized_lights.py does
    import show_lock
    lock = show_lock.ShowLock(os.path.join(home, "logs", show_lock.LOCK_NAME))
    if not lock.acquire():
        print("Another show is running. Start this with bin/start_new_year_show, "
              "which stops it first.", file=sys.stderr)
        return show_lock.EXIT_SHOW_RUNNING

    import hardware_controller
    # Stopping it (bin/stop_music_and_lights) must still turn the lights off.
    # After the import, which ignores SIGINT.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    signal.signal(signal.SIGINT, lambda *_: sys.exit(0))

    hc = hardware_controller.Hardware(param_config=args.config)
    player = None
    try:
        # The last song may have left its own overrides on the client Pis
        hc.set_custom_overrides(always_off=[], always_on=[], inverted=[])
        hc.initialize()
        song = open_track(args.audio) if args.audio else None
        if song:
            length = max(length, song.duration - args.audio_lead)
        show = new_year.NewYearShow(midnight, coming_year(midnight), length)
        # "Playing" for the web UI, and so repeat mode doesn't queue a song
        hc.cm.update_states(dict(IDLE_STATES, now_playing="1", song_title=TITLE))
        player = Player(hc.cm, midnight, read_songs(args.playlist, home), song,
                        lead=args.audio_lead)
        player.start()
        log.info("Midnight in %.0f s, then %.0f s of fireworks", midnight - time.time(), length)
        run(hc, show)
    finally:
        if player is not None:
            player.stop()
        hc.clean_up()
        hc.cm.update_states(IDLE_STATES)
    return 0


if __name__ == "__main__":
    sys.exit(main())
