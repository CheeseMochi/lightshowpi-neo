#!/usr/bin/env python
#
# Licensed under the BSD license.  See full license in LICENSE file.
# http://www.lightshowpi.org/
#
# Author: Paul Dunn (dunnsept@gmail.com)
# Author: Tom Enos (tomslick.ca@gmail.com)

"""Control the raspberry pi network.

The network controller handles all interaction with the raspberry pi
to send or receive data to/from lightshowpi network enabled raspberry pi(s).
"""

import pickle
import json
import logging as log
import socket
import numpy as np
import sys
from collections import namedtuple

from network_keepalive import Keepalive

# Named tuples for sending more deliberate messages over the network
# There's got to be a better solution than putting these at global scope in networking.py
# If I make them part of the Networking class, pickling fails
BcastPin = namedtuple('BcastPin', ['pin', 'brightness', 'use_overrides'])
BcastArray = namedtuple('BcastArray', ['array', 'use_overrides'])
BcastOverrides = namedtuple('BcastOverrides', ['always_off', 'always_on', 'inverted'])

# [network] networking modes
SERVER_MODES = ("server", "serverjson", "sacn_server")
CLIENT_MODES = ("client", "sacn_client")
SACN_MODES = ("sacn_server", "sacn_client")


def is_server_mode(mode):
    """True if this Pi sends light data to clients."""
    return mode in SERVER_MODES


def is_client_mode(mode):
    """True if this Pi receives light data from a server."""
    return mode in CLIENT_MODES


def create(cm):
    """Return the network controller for cm.network.networking.

    sacn_server / sacn_client use E1.31 (networking_sacn.SACNNetworking);
    everything else uses the legacy pickle/JSON transport.
    """
    if cm.network.networking in SACN_MODES:
        import networking_sacn
        return networking_sacn.SACNNetworking(cm)
    return Networking(cm)

class Networking(object):
    """Control the raspberry pi network.

    The network controller handles all interaction with the raspberry pi
    to send or receive data to/from lightshowpi network enabled raspberry pi(s).
    """

    # Off until __init__ sets the real one (also for objects made without it)
    _keepalive = Keepalive(0, lambda: None)
    _last_packet = None

    def __init__(self, cm):
        self.cm = cm

        self.networking = cm.network.networking
        self.ip_clients = cm.network.ip_clients
        self.port = cm.network.port
        self.network_buffer = cm.network.buffer
        self.channels = cm.network.channels
        self.get_overrides = cm.network.get_overrides
        self.playing = False
        # ready is added to make sure networking has actually been set up before we broadcast
        self.ready = False

        self.network_stream = None

        # Server: resend the last frame when nothing was sent for a while
        # ([network] keepalive_interval; 0 = off; see network_keepalive.py)
        interval = getattr(cm.network, 'keepalive_interval', 0.0) if is_server_mode(
            self.networking) else 0.0
        self._keepalive = Keepalive(interval, self._resend_last)
        self._last_packet = None

        self.setup()

    def setup(self):
        """Setup as either server or client"""
        if self.networking == "server" or self.networking == "serverjson":
            self.setup_server()
        elif self.networking == "client":
            self.setup_client()

        self.ready = True

    def setup_server(self):
        """Setup network broadcast stream if this RPi is to be serving data"""

        print("streaming on port: " + str(self.port))
        try:
            self.network_stream = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.network_stream.bind(('', 0))
            self.network_stream.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            log.info("streaming on port: " + str(self.port))
        except OSError as err:
            log.error('Failed create socket or bind. Error code: %s : %s',
                      err.errno, err.strerror)
            print("error creating and binding socket for broadcast")
            sys.exit(1)

    def setup_client(self):
        """Setup network receive stream if this RPi is to be a client"""
        log.info("Network client mode starting")
        print("Network client mode starting...")
        try:
            self.network_stream = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.network_stream.bind(('', self.port))

            print("listening on port: " + str(self.port))

            log.info("client channels mapped as\n" + str(self.channels))
            log.info("listening on port: " + str(self.port))
        except OSError as err:
            log.error('Failed create socket or bind. Error code: %s : %s',
                      err.errno, err.strerror)
            if self.network_stream:
                self.network_stream.close()
            sys.exit(1)

    def set_receive_timeout(self, seconds):
        """Make receive() return None after ``seconds`` without a packet.

        Off by default (the socket blocks); used for the client silence
        blackout. A timed-out receive sets ``rx_timed_out``.
        """
        self.rx_timed_out = False
        if self.network_stream is not None:
            self.network_stream.settimeout(seconds)

    def close_connection(self):
        """Close the network stream"""
        self.ready = False
        self._keepalive.stop()
        if self.network_stream:
            self.network_stream.close()
            self.network_stream = None

    def receive(self):
        """Receive the data sent from the server and decode it

        :return: data
        :rtype tuple: np.array | tuple
        """
        try:
            data, address = self.network_stream.recvfrom(self.network_buffer)
        except socket.timeout:
            # Only with set_receive_timeout() ([client] silence_blackout_s)
            self.rx_timed_out = True
            return None
        try:
            data = pickle.loads(data)
        except Exception as err:  # truncated/garbled packet: lights off for one frame
            log.warning("Dropping undecodable network packet (%d bytes): %s", len(data), err)
            data = (np.zeros(self.cm.hardware.gpio_len, dtype='float32'),)

        return data

    def broadcast(self, *args):
        """Broadcast data over the network

        args will be pickled before being sent

        :param args: (list of lists) to broadcast clients channel data

                        (tuple) pin, brightness pair

        :type args: list | tuple
        """
        with self._keepalive.lock:
            # Check if network stream is still available (may be None during shutdown)
            if self.network_stream is None:
                log.debug("Network stream closed, skipping broadcast")
                return

            payload = args[0] if args else None
            if self.networking == "server":
                data = pickle.dumps(args)
            elif self.networking == "serverjson":
                if isinstance(payload, BcastArray):
                    payload = payload.array
                elif isinstance(payload, (BcastPin, BcastOverrides)):
                    # JSON clients only understand brightness arrays
                    return
                try:
                    levels = list(map(str, [(round(float(item), 3)) for item in payload]))
                except (TypeError, ValueError) as err:
                    log.warning("serverjson: can't send %r: %s", type(payload), err)
                    return
                data = bytes(json.dumps({'data': (levels)}), 'utf-8')
            else:
                return

            self._send_packet(data)
            # Overrides are a setting, not a frame: the keepalive repeats frames
            if not isinstance(payload, BcastOverrides):
                self._last_packet = data
                self._keepalive.sent()

    def _send_packet(self, data):
        """Send one encoded packet to every client (or the broadcast address)."""
        if self.network_stream is None:
            return
        try:
            if self.ip_clients[0] != '':
                for ip_client in self.ip_clients:
                    self.network_stream.sendto(data, (ip_client, self.port))
            else:
                self.network_stream.sendto(data, ('<broadcast>', self.port))
        except OSError as err:
            self._log_send_error(err)

    def _resend_last(self):
        """Keepalive: send the last frame again, byte for byte."""
        if self._last_packet is not None:
            self._send_packet(self._last_packet)

    @staticmethod
    def _log_send_error(err):
        """Log a failed UDP send without stopping the show.

        A client dropping off Wi-Fi (ENETUNREACH, EHOSTUNREACH, ...) must not
        crash the server's audio loop. EBADF (9) means the socket was closed
        during shutdown and is ignored.
        """
        if err.errno != 9:
            log.error("network send failed: %s %s", err.errno, err.strerror)

    def set_playing(self):
        """Set a flag for playing,

        Setting this flag allows for synchronized_lights.py to broadcast
        the matrix, std, and mean.

        If this flag is set to False the turn_off_light/set_light methods
        will broadcast the pin number and brightness.  Useful if you want
        to broadcast the pre/post show data to your clients without codding
        the pre/post shows config or scripts to broadcast. Allowing then to
        remain unchanged
        """
        self.playing = True

    def unset_playing(self):
        """Unset the playing flag."""
        self.playing = False
