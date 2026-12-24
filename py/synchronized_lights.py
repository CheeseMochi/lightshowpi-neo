#!/usr/bin/env python
#
# Licensed under the BSD license.  See full license in LICENSE file.
# http://www.lightshowpi.org/
#
# Author: Todd Giles (todd@lightshowpi.org)
# Author: Chris Usey (chris.usey@gmail.com)
# Author: Ryan Jennings
# Author: Paul Dunn (dunnsept@gmail.com)
# Author: Tom Enos (tomslick.ca@gmail.com)

"""Play any audio file and synchronize lights to the music

When executed, this script will play an audio file, as well as turn on
and off N channels of lights to the music (by default the first 8 GPIO
channels on the Raspberry Pi), based upon music it is playing. Many
types of audio files are supported (MP3, WAV, FLAC, OGG, etc.).

The timing of the lights turning on and off is based upon the frequency
response of the music being played.  A short segment of the music is
analyzed via FFT to get the frequency response across each defined
channel in the audio range.  Each light channel is then faded in and
out based upon the amplitude of the frequency response in the
corresponding audio channel.  Fading is accomplished with a software
PWM output.  Each channel can also be configured to simply turn on and
off as the frequency response in the corresponding channel crosses a
threshold.

FFT calculation can be CPU intensive and in some cases can adversely
affect playback of songs (especially if attempting to decode the song
as well, as is the case for an mp3).  For this reason, the FFT
calculations are cached after the first time a new song is played.
The values are cached in a gzipped text file in the same location as the
song itself.  Subsequent requests to play the same song will use the
cached information and not recompute the FFT, thus reducing CPU
utilization dramatically and allowing for clear music playback of all
audio file types.

Recent optimizations have improved this dramatically and most users are
no longer reporting adverse playback of songs even on the first
playback.

Sample usage:
To play an entire list -
sudo python synchronized_lights.py --playlist=/home/pi/music/.playlist

To play a specific song -
sudo python synchronized_lights.py --file=/home/pi/music/jingle_bells.mp3

Third party dependencies:

alsaaudio: for audio input/output
    http://pyalsaaudio.sourceforge.net/

audioread: audio file decoding (MP3, OGG, FLAC, WAV, M4A/AAC, etc.)
    https://pypi.org/project/audioread/

numpy: for FFT calculation
    http://www.numpy.org/
"""

import configparser
import argparse
import atexit
from collections import deque
import errno
import json
import logging as log
import os
import random
import subprocess
import signal
import stat
import sys
import time
import wave
import curses
import bright_curses
import mutagen
from queue import Queue, Empty
from threading import Thread
import csv

import alsaaudio as aa
import audioread
import numpy as np
from numpy import where, clip, round, nan_to_num

import Platform
import audio_timing
import client_status
import fft
import matrix_show
import networking
from prepostshow import PrePostShow
import RunningStats
import sequence_select
import virtual_channels


# ============================================================================
# Audio Decoder Compatibility Wrapper
# ============================================================================
# Wrapper for audioread to provide decoder.py-compatible API
class AudioFileWrapper:
    """Wraps audioread to match the old decoder.py API

    Supports many formats including MP3, WAV, FLAC, OGG, M4A/AAC via ffmpeg/GStreamer
    """

    def __init__(self, audio_file):
        """Initialize wrapper with audioread file object

        Args:
            audio_file: audioread audio file object or path string
        """
        if isinstance(audio_file, str):
            self.audio_file = audioread.audio_open(audio_file)
            self._owns_file = True
        else:
            self.audio_file = audio_file
            self._owns_file = False

        # Get audio properties
        self.samplerate = self.audio_file.samplerate
        self.channels = self.audio_file.channels
        self.duration = self.audio_file.duration

        # Create iterator for reading data
        self._data_iterator = self.audio_file.read_data()
        self._buffer = b''
        self._finished = False

    def close(self):
        """Close the underlying audio file if we opened it"""
        if self._owns_file and self.audio_file:
            self.audio_file.__exit__(None, None, None)

    def getframerate(self):
        """Return sample rate"""
        return self.samplerate

    def getnchannels(self):
        """Return number of channels"""
        return self.channels

    def getnframes(self):
        """Return total number of frames"""
        # Calculate total frames from duration and sample rate
        return int(self.duration * self.samplerate)

    def readframes(self, n):
        """Read n frames and return as bytes (int16)

        Args:
            n: Number of frames to read

        Returns:
            bytes: Raw audio data as int16 bytes
        """
        # Calculate bytes needed (2 bytes per sample for int16, * channels)
        bytes_needed = n * 2 * self.channels

        # Read from iterator until we have enough data
        while len(self._buffer) < bytes_needed and not self._finished:
            try:
                chunk = next(self._data_iterator)
                self._buffer += chunk
            except StopIteration:
                self._finished = True
                break

        # Extract requested data from buffer
        if len(self._buffer) >= bytes_needed:
            data = self._buffer[:bytes_needed]
            self._buffer = self._buffer[bytes_needed:]
        else:
            # Return what we have (end of file)
            data = self._buffer
            self._buffer = b''

        return data


class decoder:
    """Compatibility module to replace old decoder.py

    Supports MP3, WAV, FLAC, OGG, M4A/AAC and other formats via audioread
    """

    @staticmethod
    def open(filename, force_header=False):
        """Open an audio file and return a decoder-compatible wrapper

        Args:
            filename: Path to audio file
            force_header: Ignored (kept for compatibility)

        Returns:
            AudioFileWrapper: Wrapper object with decoder-compatible API
        """
        audio_file = audioread.audio_open(filename)
        return AudioFileWrapper(audio_file)


# Make sure SYNCHRONIZED_LIGHTS_HOME environment variable is set
HOME_DIR = os.getenv("SYNCHRONIZED_LIGHTS_HOME")

if not HOME_DIR:
    print("Need to setup SYNCHRONIZED_LIGHTS_HOME environment variable, see readme")
    sys.exit()

LOG_DIR = HOME_DIR + '/logs'

# logging levels
levels = {'DEBUG': log.DEBUG,
          'INFO': log.INFO,
          'WARNING': log.WARNING,
          'ERROR': log.ERROR,
          'CRITICAL': log.CRITICAL}

# Arguments
parser = argparse.ArgumentParser()
parser.add_argument('--log', default=None,
                    help='Set the logging level. levels:INFO, DEBUG, WARNING, ERROR, CRITICAL')
parser.add_argument('--config', default=None, help='Config File Override')
parser.add_argument('--mode', default=None,
                    help='Lightshow mode override (playlist, ambient, audio-in, stream-in). Overrides config file.')

file_group = parser.add_mutually_exclusive_group()
file_group.add_argument('--playlist', default=None,
                        help='Playlist to choose song from.')
file_group.add_argument('--file', help='path to the song to play (required if no '
                                       'playlist is designated)')

cache_group = parser.add_mutually_exclusive_group()
cache_group.add_argument('--readcache', type=bool, default=True,
                         help='read light timing from cache if available. Default: true')
cache_group.add_argument('--createcache', action="store_true",
                         help='create light timing cache without audio playback or lightshow.')

# Module-level imports
import event_log
import hardware_controller
import show_lock
import show_logging

# These will be initialized in main when running as script
args = None
hc = None
cm = None

# song_start / song_end events (one song per process; never raises)
song_tracker = event_log.SongTracker()

class Lightshow(object):
    def __init__(self):
        self.stream = None
        self.streaming = None
        self.sample_rate = None
        self.num_channels = None
        self.music_file = None
        self.fft_calc = None
        self.light_delay = None
        self.cache_found = None
        self.cache_matrix = None
        self.cache_filename = None
        self.config_filename = None
        self.song_filename = None
        self.terminal = None
        self.sequence_filename = None
        self.sequence_type = 'auto'
        self.matrix_show = None  # the song's matrix_show.MatrixShow, if any

        self.output = lambda raw_data: None

        # FFT analyses only the base channels (GPIO + LED EXTEND); virtual
        # channels ([hardware] virtual_channels) mirror them in update_lights.
        # Without virtual channels the base count is gpio_len.
        self.fft_channel_count = virtual_channels.base_channel_count(cm.hardware)
        self.virtual_sources = virtual_channels.mirror_sources(cm.hardware)

        self.mean = np.array([12.0 for _ in range(self.fft_channel_count)], dtype='float32')
        self.std = np.array([1.5 for _ in range(self.fft_channel_count)], dtype='float32')

        self.attenuate_pct = cm.lightshow.attenuate_pct
        self.sd_low = cm.lightshow.SD_low
        self.sd_high = cm.lightshow.SD_high

        self.decay_factor = cm.lightshow.decay_factor
        self.decay = np.zeros(self.fft_channel_count, dtype='float32')
        self.physical_gpio_len = cm.hardware.physical_gpio_len
        self.network = hc.network
        self.server = networking.is_server_mode(self.network.networking)
        self.client = networking.is_client_mode(self.network.networking)

        if cm.lightshow.use_fifo:
            if os.path.exists(cm.lightshow.fifo):
                os.remove(cm.lightshow.fifo)
            os.mkfifo(cm.lightshow.fifo, 0o777)

        self.chunk_size = cm.audio_processing.chunk_size  # Use a multiple of 8
        self.chunk_unit = audio_timing.UNIT_FRAMES

        atexit.register(self.exit_function)

        # Remove traceback on Ctrl-C
        signal.signal(signal.SIGINT, lambda x, y: sys.exit(0))
        signal.signal(signal.SIGTERM, lambda x, y: sys.exit(0))

        if cm.terminal.enabled:
            self.terminal = bright_curses.BrightCurses(cm.terminal)
            curses.wrapper(self.launch_curses)

        # Reset the state to indicate whether we're playing
        cm.update_states({'now_playing': "0",
                          'song_title': '',
                          'song_path': '',
                          'song_duration': '',
                          'song_started_at': '',
                          'song_sequence': ''})

    def exit_function(self):
        """atexit function"""
        # Killed or stopped mid-song: close the song_end event first. A second
        # SIGTERM (sys.exit) landing in the write must not skip the clean-up below.
        try:
            song_tracker.end("stopped")
        except BaseException:
            pass

        if self.server:
            self.network.set_playing()
            hc.set_array([0. for _ in range(cm.hardware.gpio_len)], False)
            time.sleep(1)
            self.network.unset_playing()

        hc.clean_up()

        # Reset the state to indicate whether we're playing
        cm.update_states({'now_playing': "0",
                          'song_title': '',
                          'song_path': '',
                          'song_duration': '',
                          'song_started_at': '',
                          'song_sequence': ''})

        if cm.lightshow.mode == 'stream-in':
            try:
                self.streaming.stdin.write(b"q")
            except IOError:
                pass
            os.kill(self.streaming.pid, signal.SIGINT)
            if cm.lightshow.use_fifo:
                os.unlink(cm.lightshow.fifo)

        os.system("/bin/echo \"\" >" + cm.home_dir + "/logs/now_playing.txt")


    def update_lights(self, matrix, position=None):
        """Update the state of all the lights

        Update the state of all the lights based upon the current
        frequency response matrix

        :param matrix: row of data from cache matrix
        :type matrix: list

        :param position: optional ``matrix_show.SongPosition`` for LED grids
            that play the song's matrix show
        """
        if self.sequence_type == 'auto':
            brightness = matrix - self.mean + (self.std * self.sd_low)
            brightness = (brightness / (self.std * (self.sd_low + self.sd_high))) \
            * (1.0 - (self.attenuate_pct / 100.0))

            # insure that the brightness levels are in the correct range
            brightness = clip(brightness, 0.0, 1.0)
            # brightness = round(brightness, decimals=3)
            brightness = nan_to_num(brightness)

            # calculate light decay rate if used
            if self.decay_factor > 0:
                self.decay = where(self.decay <= brightness,
                                   brightness,
                                   self.decay)

                brightness = where(self.decay <= brightness,
                                   brightness,
                                   self.decay)

                self.decay = where(self.decay - self.decay_factor > 0,
                                   self.decay - self.decay_factor,
                                   0)

        elif self.sequence_type == 'csv':
            brightness = matrix / cm.custom_sequences.brightness_range

            # insure that the brightness levels are in the correct range
            brightness = clip(brightness, 0.0, 1.0)
            # brightness = round(brightness, decimals=3)
            brightness = nan_to_num(brightness)

        if self.terminal:
            self.terminal.curses_render(brightness)
            return

        # in the instance a single channel is defined convert scalar back into array
        if not hasattr(brightness, "__len__"):
            brightness = np.array([brightness])

        # FFT frames cover the base channels only: append the virtual channels,
        # each mirroring its source channel (CSV rows already have every column)
        if self.sequence_type == 'auto' and self.virtual_sources \
                and len(brightness) == self.fft_channel_count:
            brightness = virtual_channels.append_mirrored(brightness, self.virtual_sources)

        # GPIO channels, network clients and every output (LEDs, ...)
        if position is None:
            hc.set_array(brightness,True)
        else:
            hc.set_array(brightness, True, position=position)

    def load_matrix_show(self):
        """The current song's matrix show, or None (no LED grid wants one,
        no file, or a bad file). Never stops the song."""
        if getattr(hc, 'wants_position', False) is not True:
            return None
        try:
            return matrix_show.load_for_song(cm.lightshow.sequences_dir, self.song_filename)
        except Exception as err:
            log.warning("Matrix show not loaded: %s", err)
            return None

    def song_position(self, row):
        """The SongPosition for the lights shown at playback ``row``, or None.

        The lights lag the audio by ``light_delay`` rows, so they show song
        time ``(row - light_delay) * chunk_size / sample_rate``.
        """
        if self.matrix_show is None:
            return None
        seconds = (row - self.light_delay) * self.chunk_size / float(self.sample_rate)
        return matrix_show.SongPosition(seconds, self.matrix_show)

    def set_audio_device(self):

        if cm.lightshow.audio_out_card != '':
            if cm.lightshow.mode == 'stream-in':
                self.num_channels = 2

            output_device = aa.PCM(aa.PCM_PLAYBACK, aa.PCM_NORMAL, cm.lightshow.audio_out_card,
                                   channels=self.num_channels,
                                   rate=self.sample_rate,
                                   format=aa.PCM_FORMAT_S16_LE,
                                   periodsize=self.chunk_size)

            self.output = lambda raw_data: output_device.write(raw_data)

    def set_audio_source(self):
        stream_reader = None
        outq = None

        if cm.lightshow.mode == 'audio-in':
            # Open the input stream from default input device
            self.streaming = aa.PCM(aa.PCM_CAPTURE, aa.PCM_NORMAL, cm.lightshow.audio_in_card,
                                    channels=self.num_channels,
                                    rate=self.sample_rate,
                                    format=aa.PCM_FORMAT_S16_LE,
                                    periodsize=self.chunk_size)

            stream_reader = lambda: self.streaming.read()[-1]
            # ALSA periods are chunk_size frames
            self.chunk_unit = audio_timing.UNIT_FRAMES

        elif cm.lightshow.mode == 'stream-in':

            outq = Queue()

            if cm.lightshow.use_fifo:
                self.streaming = subprocess.Popen(cm.lightshow.stream_command_string,
                                                  stdin=subprocess.PIPE,
                                                  stdout=subprocess.PIPE,
                                                  preexec_fn=os.setsid)
                io = os.open(cm.lightshow.fifo, os.O_RDONLY | os.O_NONBLOCK)
                stream_reader = lambda: os.read(io, self.chunk_size)
                outthr = Thread(target=self.enqueue_output, args=(self.streaming.stdout, outq))
            else:
                # Open the input stream from command string
                self.streaming = subprocess.Popen(cm.lightshow.stream_command_string,
                                                  stdin=subprocess.PIPE,
                                                  stdout=subprocess.PIPE,
                                                  stderr=subprocess.PIPE)
                stream_reader = lambda: self.streaming.stdout.read(self.chunk_size)
                outthr = Thread(target=self.enqueue_output, args=(self.streaming.stderr, outq))

            # stream-in reads chunk_size bytes at a time
            self.chunk_unit = audio_timing.UNIT_BYTES

            outthr.daemon = True
            outthr.start()

        return stream_reader,outq

    def audio_in(self):
        """Control the lightshow from audio coming in from a real time audio"""

        self.sample_rate = cm.lightshow.input_sample_rate
        self.num_channels = cm.lightshow.input_channels

        stream_reader,outq = self.set_audio_source()

        log.debug("Running in %s mode - will run until Ctrl+C is pressed" % cm.lightshow.mode)
        print("Running in %s mode, use Ctrl+C to stop" % cm.lightshow.mode)

        # setup light_delay.
        light_delay = audio_timing.light_delay_chunks(
            cm.lightshow.light_delay, self.sample_rate, self.num_channels,
            self.chunk_size, self.chunk_unit, cm.lightshow.light_delay_legacy_math)
        full_chunk_bytes = audio_timing.expected_chunk_bytes(
            self.num_channels, self.chunk_size, self.chunk_unit)
        matrix_buffer = deque([], 1000)

        self.set_audio_device()

        # Start with these as our initial guesses - will calculate a rolling mean / std
        # as we get input data.
        # preload running_stats to avoid errors, and give us a show that looks
        # good right from the start
        count = 2
        running_stats = RunningStats.Stats(self.fft_channel_count)
        running_stats.preload(self.mean, self.std, count)

        hc.initialize()
        fft_calc = fft.FFT(self.chunk_size,
                           self.sample_rate,
                           self.fft_channel_count,
                           cm.audio_processing.min_frequency,
                           cm.audio_processing.max_frequency,
                           cm.audio_processing.custom_channel_mapping,
                           cm.audio_processing.custom_channel_frequencies,
                           1,
                           cm.audio_processing.use_gpu)

        if self.server:
            self.network.set_playing()

        # Reset the state to indicate whether we're playing
        cm.update_states({'now_playing': "1",
                          'song_title': cm.lightshow.mode,
                          'song_path': '',
                          'song_duration': '',
                          'song_started_at': time.time()})

        songcount = 0

        # Listen on the audio input device until CTRL-C is pressed
        while True:

            if cm.lightshow.mode == 'stream-in':
                try:
                    streamout = outq.get_nowait().strip(b'\n\r').decode("utf-8")
                except Empty:
                    pass
                else:
                    print(streamout)
                    if cm.lightshow.stream_song_delim in streamout:
                        songcount+=1
                        streamout = streamout.replace('\033[2K','')
                        streamout = streamout.replace(cm.lightshow.stream_song_delim,'')
                        streamout = streamout.replace('"','')
                        os.system("/bin/echo " + "Now Playing \"" + streamout + "\"" + " >" + cm.home_dir + "/logs/now_playing.txt")
                        cm.update_states({'song_title': streamout,
                                          'song_started_at': time.time()})
                        if cm.lightshow.songname_command:
                            os.system(cm.lightshow.songname_command + ' "Now Playing ' + streamout + '"')

                    if cm.lightshow.stream_song_exit_count > 0 and songcount > cm.lightshow.stream_song_exit_count:
                        break

            try:
                data = stream_reader()

            except OSError as err:
                if err.errno == errno.EAGAIN or err.errno == errno.EWOULDBLOCK:
                    continue
            try:
                self.output(data)
            except aa.ALSAAudioError:
                continue

            if len(data) == full_chunk_bytes:
                # if the maximum of the absolute value of all samples in
                # data is below a threshold we will disregard it
                # audioop.max removed in Python 3.13, using numpy instead
                audio_max = np.abs(np.frombuffer(data, dtype=np.int16)).max()
                if audio_max < 250:
                    # we will fill the matrix with zeros and turn the lights off
                    matrix = np.zeros(self.fft_channel_count, dtype="float32")
                    log.debug("below threshold: '" + str(audio_max) + "', turning the lights off")
                else:
                    matrix = fft_calc.calculate_levels(data)
                    running_stats.push(matrix)
                    self.mean = running_stats.mean()
                    self.std = running_stats.std()

                matrix_buffer.appendleft(matrix)

                if len(matrix_buffer) > light_delay:
                    matrix = matrix_buffer[light_delay]
                    self.update_lights(matrix)

    def load_custom_config(self):
        """
        Load custom configuration settings for file config_filename
        """

        """
        example usage
        your song
        carol-of-the-bells.mp3

        First run your playlist (or single files) to create your sync files.  This will
        create a file in the same directory as your music file.
        .carol-of-the-bells.mp3.cfg

        DO NOT EDIT THE existing section [fft], it will cause your sync files to be ignored.

        If you want to use an override you need to add the appropriate section
        The add the options you wish to use, but do not add an option you do not
        want to use, as this will set that option to None and could crash your lightshow.
        Look at defaults.cfg for exact usages of each option

        network_* follows the same rules as always_on/always_off/invert but instead of
        overriding the server channels, these overrides are sent over the network. If your
        server and client are the same, just send the same overrides. However, if your client
        is at all different, set the overrides here appropriately. Also, make sure get_overrides
        is set to true in your client overrides file

        [custom_lightshow]
        always_on_channels =
        always_off_channels =
        invert_channels =
        network_always_on =
        network_always_off =
        network_invert =
        preshow_configuration =
        preshow_script =
        postshow_configuration =
        postshow_script =
        attenuate_pct =

        [custom_audio_processing]
        min_frequency =
        max_frequency =
        custom_channel_mapping =
        custom_channel_frequencies =

        Note: DO NOT EDIT THE existing section [fft]

        Note: If you use any of the options in "custom_audio_processing" your sync files will be
              automatically regenerated after every change.  This is normal as your sync file needs
              to match these new settings.  After they have been regenerated you will see that they
              now match the settings [fft], and you will not have to regenerate then again.  Unless
              you make more changes again.

        Note: Changes made in "custom_lightshow" do not affect the sync files, so you will not need
              to regenerate them after making changes.
        """
        if os.path.isfile(self.config_filename):
            config = configparser.RawConfigParser(allow_no_value=True)
            with open(self.config_filename) as f:
                config.read_file(f)

                if config.has_section('custom_lightshow'):
                    lsc = "custom_lightshow"

                    always_on = "always_on_channels"
                    if config.has_option(lsc, always_on):
                        cm.lightshow.always_on_channels = list(map(int, config.get(lsc, always_on).split(",")))

                    always_off = "always_off_channels"
                    if config.has_option(lsc, always_off):
                        cm.lightshow.always_off_channels = list(map(int, config.get(lsc, always_off).split(",")))

                    inverted = "invert_channels"
                    if config.has_option(lsc, inverted):
                        cm.lightshow.invert_channels = list(map(int, config.get(lsc, inverted).split(",")))

                    #hc.set_overrides()

                    aon = []
                    aoff = []
                    invert = []

                    always_on = "network_always_on"
                    if config.has_option(lsc, always_on):
                        aon = list(map(int, config.get(lsc, always_on).split(",")))

                    always_off = "network_always_off"
                    if config.has_option(lsc, always_off):
                        aoff = list(map(int, config.get(lsc, always_off).split(",")))

                    inverted = "network_invert"
                    if config.has_option(lsc, inverted):
                        invert = list(map(int, config.get(lsc, inverted).split(",")))

                    hc.set_custom_overrides(always_off=aoff,always_on=aon,inverted=invert)

                    attenuate = "attenuate_pct"
                    if config.has_option(lsc, attenuate):
                        self.attenuate_pct = float(config.get(lsc, attenuate))

                    # setup up custom preshow
                    has_preshow_configuration = config.has_option(lsc, 'preshow_configuration')
                    has_preshow_script = config.has_option(lsc, 'preshow_script')

                    if has_preshow_configuration or has_preshow_script:
                        preshow = None
                        try:
                            preshow_configuration = config.get(lsc, 'preshow_configuration')
                        except configparser.NoOptionError:
                            preshow_configuration = None
                        try:
                            preshow_script = config.get(lsc, 'preshow_script')
                        except configparser.NoOptionError:
                            preshow_script = None

                        if preshow_configuration and not preshow_script:
                            try:
                                preshow = json.loads(preshow_configuration)
                            except (ValueError, TypeError) as error:
                                msg = "Preshow_configuration not defined or not in JSON format."
                                log.error(msg + str(error))
                        else:
                            if os.path.isfile(preshow_script):
                                preshow = preshow_script

                        cm.lightshow.preshow = preshow

                    # setup postshow
                    has_postshow_configuration = config.has_option(lsc, 'postshow_configuration')
                    has_postshow_script = config.has_option(lsc, 'postshow_script')

                    if has_postshow_configuration or has_postshow_script:
                        postshow = None
                        postshow_configuration = config.get(lsc, 'postshow_configuration')
                        postshow_script = config.get(lsc, 'postshow_script')

                        if postshow_configuration and not postshow_script:
                            try:
                                postshow = json.loads(postshow_configuration)
                            except (ValueError, TypeError) as error:
                                msg = "Postshow_configuration not defined or not in JSON format."
                                log.error(msg + str(error))
                        else:
                            if os.path.isfile(postshow_script):
                                postshow = postshow_script

                        cm.lightshow.postshow = postshow

                if config.has_section('custom_audio_processing'):
                    if config.has_option('custom_audio_processing', 'min_frequency'):
                        cm.audio_processing.min_frequency = \
                            config.getfloat('custom_audio_processing', 'min_frequency')

                    if config.has_option('custom_audio_processing', 'max_frequency'):
                        cm.audio_processing.max_frequency = \
                            config.getfloat('custom_audio_processing', 'max_frequency')

                    if config.has_option('custom_audio_processing', 'custom_channel_mapping'):
                        temp = config.get('custom_audio_processing', 'custom_channel_mapping')
                        cm.audio_processing.custom_channel_mapping = \
                            map(int, temp.split(',')) if temp else 0

                    if config.has_option('custom_audio_processing', 'custom_channel_frequencies'):
                        temp = config.get('custom_audio_processing', 'custom_channel_frequencies')
                        cm.audio_processing.custom_channel_frequencies = \
                            map(int, temp.split(',')) if temp else 0

    def setup_audio(self):
        """Setup audio file

        and setup the output.  device.output is a lambda that will send data to
        fm process or to the specified ALSA sound card
        """
        # Set up audio
        force_header = False

        if any([ax for ax in [".mp4", ".m4a", ".m4b"] if ax in self.song_filename]):
            force_header = True

        self.music_file = decoder.open(self.song_filename, force_header)

        self.sample_rate = self.music_file.getframerate()
        self.num_channels = self.music_file.getnchannels()

        if self.sequence_type == 'csv':
            # Calculate chunk size for custom sequence
            self.chunk_size = int(self.sample_rate * (cm.custom_sequences.timing / 1000))

        self.fft_calc = fft.FFT(self.chunk_size,
                                self.sample_rate,
                                self.fft_channel_count,
                                cm.audio_processing.min_frequency,
                                cm.audio_processing.max_frequency,
                                cm.audio_processing.custom_channel_mapping,
                                cm.audio_processing.custom_channel_frequencies,
                                2,
                                cm.audio_processing.use_gpu)

        # setup output device
        self.set_audio_device()

        # decoder.readframes() returns chunk_size frames per read
        self.light_delay = audio_timing.light_delay_chunks(
            cm.lightshow.light_delay, self.sample_rate, self.num_channels,
            self.chunk_size, audio_timing.UNIT_FRAMES,
            cm.lightshow.light_delay_legacy_math)

        # Output a bit about what we're about to play to the logs
        num_frames = str(self.music_file.getnframes() / self.sample_rate)
        log.info("Playing: " + self.song_filename + " (" + num_frames + " sec)")

    def setup_cache(self):
        """Setup the cache_matrix, std and mean

        loading them from a file if it exists, otherwise create empty arrays to be filled
        :raise IOError:
        """
        # create empty array for the cache_matrix (FFT columns: base channels)
        self.cache_matrix = np.empty(shape=[0, self.fft_channel_count])
        self.cache_found = False

        # The values 12 and 1.5 are good estimates for first time playing back
        # (i.e. before we have the actual mean and standard deviations
        # calculated for each channel).

        self.cache_found = self.fft_calc.compare_config(self.cache_filename)

        if args.readcache:
            # Read in cached fft
            try:
                # compare configuration of cache file to current configuration
                self.cache_found = self.fft_calc.compare_config(self.cache_filename)
                if not self.cache_found:
                    # create empty array for the cache_matrix
                    self.cache_matrix = np.empty(shape=[0, self.fft_channel_count])
                    raise IOError()
                else:
                    # load cache from file using numpy loadtxt
                    self.cache_matrix = np.loadtxt(self.cache_filename)

                # get std from matrix / located at index 0
                self.std = np.array(self.cache_matrix[0])

                # get mean from matrix / located at index 1
                self.mean = np.array(self.cache_matrix[1])

                # delete mean and std from the array
                self.cache_matrix = np.delete(self.cache_matrix, 0, axis=0)
                self.cache_matrix = np.delete(self.cache_matrix, 0, axis=0)

                log.debug("std: " + str(self.std) + ", mean: " + str(self.mean))
            except IOError:
                self.cache_found = self.fft_calc.compare_config(self.cache_filename)
                msg = "Cached sync data song_filename not found: '"
                log.warning(msg + self.cache_filename + "'.  One will be generated.")

    def save_cache(self):
        """
        Save matrix, std, and mean to cache_filename for use during future playback

        :return: True when written, False when the files couldn't be written
            (logged; the show carries on without a cache)
        """
        # Compute the standard deviation and mean values for the cache
        mean = np.empty(self.fft_channel_count, dtype='float32')
        std = np.empty(self.fft_channel_count, dtype='float32')

        for pin in range(0, self.fft_channel_count):
            std[pin] = np.std([item for item in self.cache_matrix[:, pin] if item > 0])
            mean[pin] = np.mean([item for item in self.cache_matrix[:, pin] if item > 0])

        # Add mean and std to the top of the cache
        self.cache_matrix = np.vstack([mean, self.cache_matrix])
        self.cache_matrix = np.vstack([std, self.cache_matrix])

        # A cache that can't be written (e.g. a root-owned .sync file left by a
        # root run, with the show now run as the API user) must not end the
        # show: the song already played, and the postshow still has to run.
        try:
            # Save the cache using numpy savetxt
            np.savetxt(self.cache_filename, self.cache_matrix)

            # Save fft config
            self.fft_calc.save_config()
        except OSError as error:
            log.warning("Could not write cached sync data for '%s' (%s); playing on "
                        "without it. Fix ownership with: sudo chown -R $USER "
                        "$SYNCHRONIZED_LIGHTS_HOME/music", self.cache_filename, error)
            return False

        cm_len = str(len(self.cache_matrix))
        log.info("Cached sync data written to '." + self.cache_filename + "' [" + cm_len + " rows]")
        log.info("Cached config data written to '." + self.fft_calc.config_filename)
        return True

    def get_song(self):
        """
        Determine the next file to play

        :return: tuple containing 3 strings: song_filename, config_filename, cache_filename
        :rtype: tuple
        """
        play_now = int(cm.get_state('play_now', "0"))
        song_to_play = int(cm.get_state('song_to_play', "0"))
        self.song_filename = args.file

        if args.playlist is not None and args.file is None:
            most_votes = [None, None, []]
            songs = cm.get_playlist(args.playlist)
            for song in songs:
                if len(song[2]) > 0:
                    if len(song[2]) >= len(most_votes[2]):
                        most_votes = song

            if most_votes[0] is not None:
                log.info("Most Votes: " + str(most_votes))
                current_song = most_votes

                # Update playlist with latest votes
                for song in songs:
                    if current_song[0:3] == song[0:3] and len(song) == 3:
                        song.append("playing!")

                # Update playlist file
                cm.write_playlist(songs, args.playlist)

            else:
                # Get a "play now" requested song
                if 0 < play_now <= len(songs):
                    current_song = songs[play_now - 1]
                # Get random song
                elif cm.lightshow.randomize_playlist:
                    current_song = songs[random.randrange(0, len(songs))]
                # Play next song in the lineup
                else:
                    if not (song_to_play <= len(songs) - 1):
                        song_to_play = 0

                    current_song = songs[song_to_play]

                    if (song_to_play + 1) <= len(songs) - 1:
                        next_song = (song_to_play + 1)
                    else:
                        next_song = 0

                    cm.update_state('song_to_play', str(next_song))

            # Get filename to play and store the current song playing in state cfg
            self.song_filename = current_song[1]
            cm.update_state('current_song', str(songs.index(current_song)))

        self.song_filename = self.song_filename.replace("$SYNCHRONIZED_LIGHTS_HOME", cm.home_dir)

        filename = os.path.abspath(self.song_filename)

        self.config_filename = \
            os.path.dirname(filename) + "/." + os.path.basename(self.song_filename) + ".cfg"
        self.cache_filename = \
            os.path.dirname(filename) + "/." + os.path.basename(self.song_filename) + ".sync"

        # Per-song "[custom_lightshow] sequence" picks FFT, the legacy CSV or a
        # variant CSV; without it the original behaviour below is unchanged.
        sequence_setting = sequence_select.read_sequence_setting(self.config_filename)
        # A one-shot audition from the API ("play now with variant") overrides
        # the saved setting for this play only. Always taken (and cleared) so a
        # stale request can't fire later; ignored when auditions are off.
        try:
            once = sequence_select.take_once(filename, cm.get_state, cm.update_state)
        except Exception as error:
            log.warning("One-shot sequence check failed (%s)", error)
            once = None
        if once and getattr(cm.lightshow, 'allow_sequence_audition', False):
            log.info("Auditioning sequence '%s' for this play", once)
            sequence_setting = once
        if sequence_setting is None:
            self.sequence_filename = filename.rsplit('.',1)[0] + '.csv'
            if os.path.isfile(self.sequence_filename):
                sequence_channel_count = len(open(self.sequence_filename).readline().rstrip().split(","))
                if (sequence_channel_count == cm.hardware.gpio_len):
                    self.sequence_type = 'csv'
                else:
                   print("Number of channels in sequence does not match the number of channels set in LightShowPi!")
                   exit()
            song_sequence = 'csv' if self.sequence_type == 'csv' else 'fft'
        else:
            try:
                selection = sequence_select.choose(
                    sequence_setting, filename, cm.lightshow.sequences_dir,
                    cm.hardware.gpio_len, cm.get_state, cm.update_state)
            except Exception as error:  # never stop the show over a sequence choice
                log.warning("Sequence selection failed (%s); using FFT", error)
                selection = sequence_select.Selection('auto', None, 'fft')
            self.sequence_type = selection.sequence_type
            self.sequence_filename = selection.filename
            song_sequence = selection.name

        os.system("/bin/echo \"\" >" + cm.home_dir + "/logs/now_playing.txt")
        metadata = mutagen.File(self.song_filename, easy=True)
        song_title = None
        song_duration = ''
        if not metadata is None:
            if "title" in metadata and "artist" in metadata:
                song_title = metadata["title"][0] + " by " + metadata["artist"][0]
                now_playing = "Now Playing " + song_title
            elif "title" in metadata:
                song_title = metadata["title"][0]
                now_playing = "Now Playing " + song_title
            else:
                now_playing = "Now Playing Unknown"
            if cm.lightshow.songname_command:
                os.system(cm.lightshow.songname_command + " \"" + now_playing + "\"")
            try:
                song_duration = round(float(metadata.info.length), 2)
            except (AttributeError, TypeError, ValueError):
                song_duration = ''
        else:
            now_playing = "Now Playing " + os.path.basename(self.song_filename)
        os.system("/bin/echo " + " \"" + now_playing + "\"" + " >" + cm.home_dir + "/logs/now_playing.txt")

        # Publish song metadata for the API (song_started_at is set when playback begins)
        cm.update_states({'song_title': song_title or os.path.basename(self.song_filename),
                          'song_path': filename,
                          'song_duration': song_duration,
                          'song_started_at': '',
                          'song_sequence': song_sequence})

    def play_song(self):
        """Play the next song from the play list (or --file argument)."""

        # get the next song to play
        self.get_song()

        # If we're server tell the client to reset Overrides
        hc.set_custom_overrides(always_off=[],always_on=[],inverted=[])

        # load custom configuration from file
        self.load_custom_config()

        # Initialize Lights
        self.network.set_playing()
        hc.initialize()

        # Handle the pre/post show ("up next" on LED grids: none with --file)
        playlist = '' if args.file else args.playlist
        play_now = int(cm.get_state('play_now', "0"))

        self.network.unset_playing()

        if not play_now:
            result = PrePostShow('preshow', hc, playlist=playlist).execute()

            if result == PrePostShow.play_now_interrupt:
                play_now = int(cm.get_state('play_now', "0"))

        self.network.set_playing()

        # Ensure play_now is reset before beginning playback
        if play_now:
            cm.update_state('play_now', "0")
            play_now = 0

        # setup audio file and output device
        self.setup_audio()

        if self.sequence_type == 'auto':
            # setup our cache_matrix, std, mean
            self.setup_cache()
        elif self.sequence_type == 'csv':
            song_sequence_file = open(self.sequence_filename)

        matrix_buffer = deque([], 1000)

        # The song's LED grid animation, if any (matrix_show = True in an LED config)
        self.matrix_show = self.load_matrix_show()

        # Process audio song_filename
        row = 0
        data = self.music_file.readframes(self.chunk_size)

        if args.createcache and self.sequence_type == 'auto':
            total_frames = self.music_file.getnframes() / 100

            counter = 0
            percentage = 0

            while data != b'':
                # Compute FFT in this chunk, and cache results
                matrix = self.fft_calc.calculate_levels(data)

                # Add the matrix to the end of the cache
                self.cache_matrix = np.vstack([self.cache_matrix, matrix])
                data = self.music_file.readframes(self.chunk_size)

                if counter > total_frames:
                    percentage += 1
                    counter = 0

                counter += self.chunk_size

                sys.stdout.write("\rGenerating sync file for :%s %d%%" % (self.song_filename,
                                                                          percentage))
                sys.stdout.flush()

            sys.stdout.write("\rGenerating sync file for :%s %d%%" % (self.song_filename, 100))
            sys.stdout.flush()

            data = b''
            self.cache_found = False
            play_now = False
            print("\nsaving sync file")

        # Reset the state to indicate whether we're playing
        cm.update_states({'now_playing': "1", 'song_started_at': time.time()})
        if not args.createcache:
            song_tracker.start_from_state(cm.get_state, cm.lightshow.mode)

        while data != b'' and not play_now:
            # output data to sound device
            self.output(data)

            if self.sequence_type == 'auto':
                # Control lights with cached timing values if they exist
                matrix = None
                if self.cache_found and args.readcache:
                    if row < len(self.cache_matrix):
                        matrix = self.cache_matrix[row]
                    else:
                        log.warning("Ran out of cached FFT values, will update the cache.")
                        self.cache_found = False

                if matrix is None:
                    # No cache - Compute FFT in this chunk, and cache results
                    matrix = self.fft_calc.calculate_levels(data)

                    # Add the matrix to the end of the cache
                    self.cache_matrix = np.vstack([self.cache_matrix, matrix])

                matrix_buffer.appendleft(matrix)

                if len(matrix_buffer) > self.light_delay:
                    matrix = matrix_buffer[self.light_delay]
                    self.update_lights(matrix, self.song_position(row))
            elif self.sequence_type == 'csv':
                ssf_read = song_sequence_file.readline()
                if ssf_read:
                    ssf_line = list(map(float,ssf_read.strip().split(','))) # Get next line in CSV sequence file
                    matrix = np.asarray(ssf_line, dtype=np.float32)
                else:
                    matrix = np.zeros(cm.hardware.gpio_len, dtype='float32')
                matrix_buffer.appendleft(matrix)
                if len(matrix_buffer) > self.light_delay:
                    matrix = matrix_buffer[self.light_delay]
                    self.update_lights(matrix, self.song_position(row))

            # Read next chunk of data from music song_filename
            data = self.music_file.readframes(self.chunk_size)
            row += 1

            # Load new application state in case we've been interrupted
            # (stat-gated: re-parses only when state.cfg changed or every 1 s)
            cm.refresh_state()
            play_now = int(cm.get_state('play_now', "0"))

        song_tracker.end(song_tracker.end_reason(play_now))

        if not self.cache_found and not play_now and self.sequence_type == 'auto':
            self.save_cache()

        # check for postshow
        self.network.unset_playing()

        # Reset the state to indicate whether we're playing
        cm.update_states({'now_playing': "0", 'song_started_at': ''})

        if not play_now:
            PrePostShow('postshow', hc, playlist=playlist).execute()

        # We're done, turn it all off and clean up things ;)
        hc.clean_up()

    def network_client(self):
        """Network client support

        If in client mode, ignore everything else and just
        read data from the network and blink the lights
        """
        log.info("Network client mode starting")
        print("Network client mode starting...")
        print("press CTRL<C> to end")

        hc.initialize()

        print

        writer = self.start_client_status()

        try:
            while True:
                hc.receive_and_process()

        except KeyboardInterrupt:
            log.info("CTRL<C> pressed, stopping")
            print("stopping")

            # stop the writer before GPIO teardown (readback reads the pins)
            writer = self.stop_client_status(writer)
            hc.clean_up()

        finally:
            # SIGTERM/SIGINT arrive as SystemExit; atexit cleans up after this
            self.stop_client_status(writer)

    @staticmethod
    def start_client_status():
        """Set up the optional [client] status writer and silence blackout.

        Returns the running StatusWriter, or None when status is off. Both are
        off by default, leaving the client loop exactly as before.
        """
        client_cfg = getattr(cm, 'client', None)
        if client_cfg is None:
            return None

        writer = None
        stats = None
        if client_cfg.status_enabled:
            stats = client_status.ClientStats(mode=cm.network.networking)
            writer = client_status.StatusWriter(
                stats, hc.channels, client_cfg.status_file,
                interval=client_cfg.status_interval,
                metrics_textfile_dir=client_cfg.metrics_textfile_dir,
                metrics_interval=getattr(client_cfg, "metrics_interval", 15.0),
                readback=hc.read_relay_levels)
            hc.client_stats = stats
            writer.start()
            log.info("client status: writing %s every %.1f s%s",
                     client_cfg.status_file, client_cfg.status_interval,
                     " (+ metrics in %s)" % client_cfg.metrics_textfile_dir
                     if client_cfg.metrics_textfile_dir else "")

        if client_cfg.silence_blackout_s > 0:
            set_timeout = getattr(hc.network, 'set_receive_timeout', None)
            if callable(set_timeout):
                set_timeout(1.0)
                hc.silence_blackout = client_status.SilenceBlackout(
                    client_cfg.silence_blackout_s)
                log.info("client silence blackout: all channels off after %.1f s "
                         "without frames", client_cfg.silence_blackout_s)
            else:
                log.warning("silence_blackout_s is set but this network mode "
                            "has no receive timeout; ignoring it")
        return writer

    @staticmethod
    def stop_client_status(writer):
        """Stop the status writer (final ``running: false`` write). Returns None."""
        if writer is not None:
            try:
                writer.stop()
            except Exception:
                log.exception("could not stop the client status writer")
        return None

    def ambient_mode(self):
        """Ambient mode - hold lights steady without playing music

        This mode keeps specified lights on at configured brightness levels
        without playing any audio. Useful for "lights on" periods after the
        show ends, or as ambient lighting.

        Configuration in defaults.cfg:
            [ambient]
            channels = 0,1,3,4,5,6  # Which channels to turn on
            brightness = 1.0         # Brightness level (0.0 to 1.0)
        """
        log.info("Ambient mode starting")
        print("="*70)
        print("AMBIENT MODE - Lights On (No Music)")
        print("="*70)
        print("Press CTRL+C to stop")
        print()

        # Initialize hardware
        hc.initialize()

        # Get ambient configuration
        try:
            # Parse channel list (comma-separated channel numbers)
            channel_str = cm.config.get('ambient', 'channels', fallback='')
            if channel_str:
                channels = [int(ch.strip()) for ch in channel_str.split(',')]
            else:
                # Default: all channels
                channels = list(range(cm.hardware.gpio_len))

            # Get brightness (0.0 to 1.0)
            brightness = cm.config.getfloat('ambient', 'brightness', fallback=1.0)
            brightness = max(0.0, min(1.0, brightness))  # Clamp to 0-1

            log.info(f"Ambient mode: channels={channels}, brightness={brightness}")
            print(f"Channels: {channels}")
            print(f"Brightness: {brightness*100:.0f}%")
            print()
        except Exception as e:
            log.error(f"Error reading ambient configuration: {e}")
            print(f"Error in configuration: {e}")
            print("Using defaults: all channels at 100%")
            channels = list(range(cm.hardware.gpio_len))
            brightness = 1.0

        # Create brightness array - all off except specified channels
        brightness_array = [0.0] * cm.hardware.gpio_len
        for ch in channels:
            if 0 <= ch < cm.hardware.gpio_len:
                brightness_array[ch] = brightness
            else:
                log.warning(f"Channel {ch} out of range, skipping")

        # Set lights and hold
        log.info("Setting lights to ambient pattern...")
        hc.set_array(brightness_array)

        # Update state
        cm.update_states({'now_playing': "1",
                          'song_title': 'Ambient',
                          'song_path': '',
                          'song_duration': '',
                          'song_started_at': time.time()})

        print("Lights set - holding steady")
        print("Press CTRL+C to stop")

        try:
            # Hold indefinitely (until Ctrl+C or external stop)
            while True:
                # In server mode, broadcast to clients
                if self.server:
                    hc.network.broadcast(brightness_array)

                # Sleep to reduce CPU usage
                time.sleep(1)

        except KeyboardInterrupt:
            log.info("CTRL+C pressed, stopping ambient mode")
            print("\nStopping...")
        finally:
            # Clean up
            cm.update_states({'now_playing': "0", 'song_started_at': ''})
            hc.clean_up()
            print("Ambient mode stopped")

    def launch_curses(self, screen):
        self.terminal.init(screen)

    def enqueue_output(self, out, queue):
        for line in iter(out.readline, b''):
            queue.put(line)
        out.close()


if __name__ == "__main__":
    # Parse command-line arguments
    # Check for createcache flag first to adjust defaults
    temp_args = parser.parse_args()
    if temp_args.createcache:
        parser.set_defaults(readcache=False)

    # Parse args again with updated defaults
    args = parser.parse_args()

    # Setup log file (replaces any stderr handler an import-time warning created)
    show_logging.configure_show_logging(LOG_DIR, args.log)

    # One show at a time, whoever started it (cron, the API, buttons, by hand):
    # taken before any audio or GPIO, held until this process exits.
    # --createcache plays nothing, so it may run next to a show.
    if not args.createcache:
        show_lock_held = show_lock.ShowLock(os.path.join(LOG_DIR, show_lock.LOCK_NAME))
        if not show_lock_held.acquire():
            holder = show_lock_held.holder()
            message = ("Another show is already running%s; not starting a second one. "
                       "Stop it first (web UI Stop, or bin/stop_music_and_lights)."
                       % (" (PID %d)" % holder if holder else ""))
            log.error(message)
            print(message, file=sys.stderr)
            sys.exit(show_lock.EXIT_SHOW_RUNNING)

    # Initialize hardware controller
    hc = hardware_controller.Hardware(param_config=args.config)

    # Get copy of configuration manager
    cm = hc.cm

    # Event log settings ([events]); recording never raises
    event_log.configure(cm.config)

    # Set default playlist if not specified
    if not args.playlist:
        args.playlist = cm.lightshow.playlist_path

    # Set log level
    if args.log:
        level = levels.get(args.log.upper())
    elif cm.lightshow.log_level != "":
        level = levels.get(cm.lightshow.log_level.upper())
    else:
        level = levels.get('INFO')
    log.getLogger().setLevel(level)

    lightshow = Lightshow()

    # Determine mode - command line overrides config file
    mode = args.mode if args.mode else cm.lightshow.mode

    # Check mode and run appropriate function
    if mode == "ambient":
        # Ambient mode - hold lights steady without music
        log.info("Starting in AMBIENT mode (lights on, no music)")
        lightshow.ambient_mode()

    elif "-in" in mode:
        lightshow.audio_in()

    elif lightshow.client:
        lightshow.network_client()

    else:
        # Playlist mode - make sure playlist/file was specified
        if args.file is None and args.playlist is None:
            print("One of --playlist or --file must be specified")
            sys.exit()
        lightshow.play_song()
