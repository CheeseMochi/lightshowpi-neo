#!/usr/bin/env python
"""Play the New Year's Eve countdown and fireworks on all the lights.

    bin/start_new_year_show --audio music/auld_lang_syne.mp3    # stops the show first
    bin/start_new_year_show --rehearse 75                       # midnight is 75 s away

Start it any time on December 31: the lights follow the Pi's clock, so zero is
midnight however long starting took. ``new_year.py`` has the drawings. The
audio file starts at zero, and the fireworks run for ``--minutes`` or until
the song ends, whichever is later. Then all lights go off and it exits.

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
#: Seconds before zero the audio relay is switched on, after this long off
RELAY_LEAD_S = 5.0
RELAY_OFF_S = 2.0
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


class Song(object):
    """An audio file played once, starting at ``midnight``, on its own thread.

    Nothing here may stop the lights: a missing file, decoder or sound card
    is logged and the show goes on in silence.

    :param path: the audio file
    :param card: ALSA device ([lightshow] audio_out_card)
    :param on_start: called shortly before zero (switches the audio relay on)
    """

    def __init__(self, path, card, on_start=None):
        self.path = path
        self.card = card
        self.on_start = on_start
        self.duration = 0.0
        self._file = None
        self._stop = threading.Event()
        self._thread = None

    def open(self):
        """Open the file. False (and logged) when it can't be played."""
        try:
            import audioread
            self._file = audioread.audio_open(self.path)
            self.duration = float(self._file.duration or 0.0)
            return True
        except Exception as err:
            log.error("No sound: can't open %s (%s: %s)", self.path, type(err).__name__, err)
            return False

    def start(self, midnight, clock=time.time):
        self._thread = threading.Thread(target=self._play, args=(midnight, clock),
                                        name="new-year-audio", daemon=True)
        self._thread.start()

    def stop(self, timeout=2.0):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)

    def _device(self):
        import alsaaudio as aa
        return aa.PCM(aa.PCM_PLAYBACK, aa.PCM_NORMAL, self.card,
                      channels=self._file.channels, rate=self._file.samplerate,
                      format=aa.PCM_FORMAT_S16_LE, periodsize=CHUNK_FRAMES)

    def _chunks(self):
        """The file's audio in CHUNK_FRAMES pieces."""
        size = CHUNK_FRAMES * 2 * self._file.channels
        rest = b""
        for data in self._file.read_data():
            rest += data
            while len(rest) >= size:
                yield rest[:size]
                rest = rest[size:]
        if rest:
            yield rest.ljust(size, b"\0")

    def _play(self, midnight, clock):
        try:
            if self._stop.wait(max(0.0, midnight - RELAY_LEAD_S - clock())):
                return
            if self.on_start:
                self.on_start()
            device = self._device()
            chunks = self._chunks()
            chunk = next(chunks, None)              # decoded before zero
            if self._stop.wait(max(0.0, midnight - clock())):
                return
            log.info("Playing %s", self.path)
            while chunk is not None and not self._stop.is_set():
                device.write(chunk)
                chunk = next(chunks, None)
        except Exception as err:
            log.error("Sound stopped: %s: %s", type(err).__name__, err)
        finally:
            try:
                self._file.close()
            except Exception:
                pass


def switch_audio_on(cm, sleep=time.sleep):
    """Ask the button manager for the speakers. Off first: it starts its
    auto-shutoff timer only when the relay goes on, so speakers someone
    switched on at 23:56 would otherwise go quiet at 00:01."""
    cm.update_state('audio_on', "0")
    sleep(RELAY_OFF_S)
    cm.update_state('audio_on', "1")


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
    song = None
    try:
        # The last song may have left its own overrides on the client Pis
        hc.set_custom_overrides(always_off=[], always_on=[], inverted=[])
        hc.initialize()
        if args.audio:
            # audio_on: the button manager switches the speakers' relay
            song = Song(args.audio, hc.cm.lightshow.audio_out_card or 'default',
                        on_start=lambda: switch_audio_on(hc.cm))
            if song.open():
                length = max(length, song.duration)
                song.start(midnight)
            else:
                song = None
        show = new_year.NewYearShow(midnight, coming_year(midnight), length)
        # "Playing" for the web UI, and so repeat mode doesn't queue a song
        hc.cm.update_states(dict(IDLE_STATES, now_playing="1", song_title=TITLE))
        log.info("Midnight in %.0f s, then %.0f s of fireworks", midnight - time.time(), length)
        run(hc, show)
    finally:
        if song is not None:
            song.stop()
        hc.clean_up()
        hc.cm.update_states(IDLE_STATES)
    return 0


if __name__ == "__main__":
    sys.exit(main())
