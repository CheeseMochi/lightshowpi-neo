"""
Lightshow Manager Service

Manages the synchronized_lights.py subprocess and provides
control methods for the lightshow.

A show this API didn't start (cron's ``bin/start_music_and_lights``, or one run
by hand) is *adopted*: status reports it as playing, with the song the show
writes to the state file; Start is refused while it runs, so there is never a
second show on the GPIO; Stop ends it with ``bin/stop_music_and_lights``
(leaving the button manager running). API shutdown never stops an adopted
show.
"""

import os
import sys
import signal
import subprocess
import logging
import time
from collections import deque
from typing import Optional, Dict, Any, Callable
from threading import Event, Thread, Lock

# Add py directory to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '../..', 'py'))

import event_log
from show_lock import EXIT_SHOW_RUNNING
from api.core.config import APIConfig, refresh_playlist_path
from api.models.schemas import LightshowState
from api.services.button_manager import REPEAT_STATE_KEY
from api.services.show_processes import (default_runner, find_show_pids, show_loop_pid,
                                         stop_requested_since)

log = logging.getLogger(__name__)


def record_event(event_type: str, source: Optional[str] = None,
                 user: Optional[str] = None, **details) -> None:
    """Write an event-log entry with the acting user (never raises)."""
    if user:
        details["user"] = user
    event_log.record(event_type, source=source, **details)


def _parse_float(value) -> Optional[float]:
    """Parse a state-file value as float; blank/invalid -> None."""
    try:
        if value is None or str(value).strip() == "":
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def compute_elapsed(started_at: Optional[float], duration: Optional[float],
                    now: Optional[float] = None) -> Optional[float]:
    """
    Seconds elapsed since the current song started.

    Clamped to [0, duration] when a duration is known. Returns None when
    no song is playing (started_at unknown).
    """
    if started_at is None:
        return None
    if now is None:
        now = time.time()
    elapsed = max(0.0, now - started_at)
    if duration is not None and duration > 0:
        elapsed = min(elapsed, duration)
    return round(elapsed, 1)


class LightshowManager:
    """
    Manages the lightshow subprocess.

    This class provides control over the synchronized_lights.py process
    while maintaining backward compatibility with traditional CLI usage.
    """

    OUTPUT_TAIL_LINES = 15
    # How long a look for an adopted show is reused (status is polled often)
    ADOPTED_CACHE_S = 2.0

    def __init__(self, config: APIConfig, runner: Callable[..., Any] = default_runner,
                 proc_dir: str = "/proc"):
        """
        Initialize lightshow manager.

        Args:
            config: API configuration instance
            runner: runs ps and the stop script (injected in tests)
            proc_dir: where to read a process's command line (Linux /proc)
        """
        self.config = config
        self.process: Optional[subprocess.Popen] = None
        self.state = LightshowState.IDLE
        self.current_song: Optional[str] = None
        self.current_playlist: Optional[str] = None
        self.requested_playlist: Optional[str] = None
        self.current_mode: Optional[str] = None
        self.test_mode = None  # TestModeManager, set via set_test_mode_manager()
        self.lock = Lock()
        self.output_thread: Optional[Thread] = None
        self.error_message: Optional[str] = None

        # Playlist loop: synchronized_lights.py plays one song per run, so a
        # supervisor thread starts the next run until a stop condition.
        self._cmd: Optional[list] = None
        self._stop_event = Event()
        self._supervisor: Optional[Thread] = None
        self._spawned_at: Optional[float] = None
        self._spawned_wall: Optional[float] = None
        # Last lines the current run printed, so a crash's cause reaches the
        # event log instead of only the API log.
        self._output_tail: deque = deque(maxlen=self.OUTPUT_TAIL_LINES)
        self.min_run_seconds = 5.0        # a run shorter than this counts as a failure
        self.max_fast_failures = 3        # consecutive short runs before giving up
        self.fast_failure_pause = 5.0     # pause after a short run
        self.startup_check_seconds = 1.0  # how long start() waits before checking the process

        # Get paths
        self.home = os.getenv("SYNCHRONIZED_LIGHTS_HOME")
        if not self.home:
            raise ValueError("SYNCHRONIZED_LIGHTS_HOME not set")

        self.python_bin = sys.executable
        self.synchronized_lights_script = os.path.join(
            self.home, "py", "synchronized_lights.py"
        )

        # Shows started outside this API (cron, by hand)
        self._runner = runner
        self._proc_dir = proc_dir
        self.stop_script = os.path.join(self.home, "bin", "stop_music_and_lights")
        self._adopted_at: Optional[float] = None
        self._adopted: Optional[Dict[str, Any]] = None

        log.info("LightshowManager initialized")

    def set_test_mode_manager(self, test_mode) -> None:
        """Set the TestModeManager used to keep the show and test mode exclusive."""
        self.test_mode = test_mode

    def is_test_mode_active(self) -> bool:
        return self.test_mode is not None and self.test_mode.is_active()

    def _read_output(self, process: Optional[subprocess.Popen] = None,
                     tail: Optional[deque] = None):
        """Read subprocess output in background thread.

        Args:
            process: The run to read (default: self.process)
            tail: Deque that keeps that run's last lines
        """
        process = process or self.process
        if not process:
            return

        try:
            for line in iter(process.stdout.readline, b''):
                if line:
                    decoded = line.decode('utf-8', errors='replace').strip()
                    log.info(f"[lightshow] {decoded}")
                    if tail is not None and decoded:
                        tail.append(decoded)

                    # Parse output for current song info
                    if "Playing:" in decoded or "Now playing:" in decoded:
                        # Extract song name from output
                        parts = decoded.split(":", 1)
                        if len(parts) > 1:
                            self.current_song = parts[1].strip()
        except Exception as e:
            log.error(f"Error reading subprocess output: {e}")

    def start(self, playlist: Optional[str] = None, song: Optional[str] = None,
              mode: Optional[str] = None, source: str = "api",
              user: Optional[str] = None) -> bool:
        """
        Start the lightshow.

        Args:
            playlist: Optional path to playlist file
            song: Optional path to single song file
            mode: Optional lightshow mode (playlist, ambient, audio-in, stream-in)
            source: Who asked, for the event log (api, schedule, button)
            user: Username, for the event log

        Returns:
            bool: True if started successfully
        """
        ok = self._start(playlist=playlist, song=song, mode=mode)
        if ok:
            record_event("show_start", source=source, user=user, mode=mode or "playlist",
                         playlist=self.current_playlist, file=self.current_song)
        elif self.state == LightshowState.ERROR:
            record_event("error", source=source, user=user, action="start",
                         message=self.error_message)
        return ok

    def _start(self, playlist: Optional[str] = None, song: Optional[str] = None,
               mode: Optional[str] = None) -> bool:
        """Start the show process (see start())."""
        with self.lock:
            if self.state in [LightshowState.PLAYING, LightshowState.STARTING]:
                log.warning("Lightshow already running")
                return False

            if self.is_test_mode_active():
                log.warning("Cannot start lightshow while test mode is active")
                self.error_message = "Test mode is active - exit test mode first"
                return False

            # Never a second show next to one cron started (GPIO, audio). A
            # finished run left in self.process must not skip the check.
            own_alive = self.process is not None and self.process.poll() is None
            found = None if own_alive else self.adopted_show(fresh=True)
            if found:
                self.error_message = self._adopted_message(found)
                log.warning(self.error_message)
                return False

            try:
                self.state = LightshowState.STARTING
                self.error_message = None
                self.current_mode = mode
                self.current_song = None
                self.current_playlist = None
                # Only a playlist the caller named sticks on restart(); without
                # one, restart() re-reads the configured playlist
                self.requested_playlist = playlist

                # Build command
                cmd = [self.python_bin, self.synchronized_lights_script]

                # Add mode if specified
                if mode:
                    cmd.extend(["--mode", mode])
                    log.info(f"Starting in {mode} mode")

                # For non-ambient modes, handle playlist/song
                if mode and mode == "ambient":
                    # Ambient mode doesn't need playlist/song
                    pass
                elif playlist:
                    playlist = os.path.expandvars(playlist)
                    if not os.path.exists(playlist):
                        log.error(f"Playlist file not found: {playlist}")
                        self.state = LightshowState.ERROR
                        self.error_message = f"Playlist file not found: {playlist}"
                        return False
                    cmd.extend(["--playlist", playlist])
                    self.current_playlist = playlist
                elif song:
                    song = os.path.expandvars(song)
                    if not os.path.exists(song):
                        log.error(f"Song file not found: {song}")
                        self.state = LightshowState.ERROR
                        self.error_message = f"Song file not found: {song}"
                        return False
                    cmd.extend(["--file", song])
                    self.current_song = song
                else:
                    # For playlist mode (default), use default playlist from config
                    # For other modes (audio-in, stream-in), config provides the mode
                    if not mode or mode == "playlist":
                        try:
                            # Re-read: overrides.cfg may name a new playlist since startup
                            default_playlist = refresh_playlist_path(self.config)
                            if default_playlist:
                                # Expand environment variables in path
                                default_playlist = os.path.expandvars(default_playlist)
                                # Validate file exists
                                if not os.path.exists(default_playlist):
                                    log.error(f"Default playlist file not found: {default_playlist}")
                                    self.state = LightshowState.ERROR
                                    self.error_message = f"Playlist file not found: {default_playlist}"
                                    return False
                                cmd.extend(["--playlist", default_playlist])
                                self.current_playlist = default_playlist
                            else:
                                log.error("No playlist or song specified")
                                self.state = LightshowState.ERROR
                                self.error_message = "No playlist or song specified"
                                return False
                        except AttributeError:
                            log.error("No playlist configured in defaults.cfg")
                            self.state = LightshowState.ERROR
                            self.error_message = "No playlist configured"
                            return False
                    # For audio-in, stream-in modes, no playlist needed

                log.info(f"Starting lightshow: {' '.join(cmd)}")

                self._stop_event.clear()
                self._spawn(cmd)

                # Give it a moment to start; stop waiting as soon as it exits
                started_by = time.monotonic() + self.startup_check_seconds
                while self.process.poll() is None and time.monotonic() < started_by:
                    time.sleep(0.05)

                # Check if process is still running
                if self.process.poll() is not None:
                    log.error("Lightshow process terminated immediately")
                    self.state = LightshowState.ERROR
                    reason, _ = self._last_run_summary(self.process)
                    self.error_message = f"Process terminated immediately ({reason})"
                    return False

                self.state = LightshowState.PLAYING
                log.info("Lightshow started successfully")

                # Playlists: keep playing song after song until stopped
                if self.current_playlist and (not mode or mode == "playlist"):
                    self._cmd = cmd
                    self._supervisor = Thread(target=self._supervise, daemon=True,
                                              name="lightshow-playlist-loop")
                    self._supervisor.start()
                return True

            except Exception as e:
                log.error(f"Failed to start lightshow: {e}")
                self.state = LightshowState.ERROR
                self.error_message = str(e)
                return False

    def _spawn(self, cmd: list) -> None:
        """Start one synchronized_lights.py run and its output reader."""
        self.process = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            cwd=self.home,
            env=os.environ.copy()
        )
        self._spawned_at = time.monotonic()
        self._spawned_wall = time.time()  # compared with the stop script's marker
        self._output_tail = deque(maxlen=self.OUTPUT_TAIL_LINES)
        self.output_thread = Thread(target=self._read_output,
                                    args=(self.process, self._output_tail), daemon=True)
        self.output_thread.start()

    def _last_run_summary(self, proc: subprocess.Popen) -> tuple:
        """Exit code and last output lines of a finished run.

        Returns:
            (reason, lines): a short "exit code N: <last line>" string for the
            error message, and the captured tail for the event details.
        """
        reader = self.output_thread
        if reader is not None and reader.is_alive():
            reader.join(timeout=1.0)  # let it drain what the run printed last
        lines = list(self._output_tail)
        reason = f"exit code {proc.returncode}"
        if lines:
            reason += f": {lines[-1][:200]}"
        return reason, lines

    def _supervise(self) -> None:
        """Start the next song each time a run ends, until a stop condition.

        Stops on: stop()/pause (the stop event), test mode becoming active, or
        max_fast_failures consecutive runs shorter than min_run_seconds (a
        crash or bad config; state becomes ERROR rather than spinning).
        """
        fast_failures = 0
        while True:
            proc = self.process
            if proc is None:
                return
            proc.wait()
            if self._stop_event.is_set():
                return
            if self._stand_down(proc):
                return
            ran = time.monotonic() - (self._spawned_at or 0)
            if ran < self.min_run_seconds:
                fast_failures += 1
                log.warning(f"Lightshow run ended after {ran:.1f}s "
                            f"({fast_failures}/{self.max_fast_failures})")
                if fast_failures >= self.max_fast_failures:
                    reason, output = self._last_run_summary(proc)
                    with self.lock:
                        if self._stop_event.is_set():
                            return
                        self.process = None
                        self.state = LightshowState.ERROR
                        self.error_message = (f"Show exited {fast_failures} times in a row "
                                              f"within {self.min_run_seconds:.0f}s; stopped "
                                              f"({reason})")
                    log.error(self.error_message)
                    record_event("error", source="api", action="playlist_loop",
                                 message=self.error_message, exit_code=proc.returncode,
                                 output=output)
                    return
                if self._stop_event.wait(self.fast_failure_pause):
                    return
            else:
                fast_failures = 0

            with self.lock:
                if self._stop_event.is_set():
                    return
                if self.is_test_mode_active():
                    log.info("Test mode is active - not starting the next song")
                    self.process = None
                    self.state = LightshowState.IDLE
                    return
                # A show started elsewhere since (by hand, cron between our
                # songs): never start a second one next to it
                found = self.adopted_show(fresh=True)
                if found:
                    self.process = None
                    self.state = LightshowState.IDLE
                    self.error_message = None
                    log.warning("Playlist loop stopped: %s", self._adopted_message(found))
                    record_event("show_stop", source="external", reason="other_show",
                                 pid=(found["pids"] or [found["loop_pid"]])[0])
                    return
                try:
                    self._spawn(self._cmd)
                    self.state = LightshowState.PLAYING
                    log.info("Playlist loop: started next song")
                except Exception as e:
                    log.error(f"Playlist loop could not start the next song: {e}")
                    self.process = None
                    self.state = LightshowState.ERROR
                    self.error_message = str(e)
                    record_event("error", source="api", action="playlist_loop",
                                 message=self.error_message)
                    return

    def _stand_down(self, proc: subprocess.Popen) -> bool:
        """End the playlist loop when its run was ended from outside the API.

        Two cases look like a song ending but are not, and starting the next
        song in them plays two shows at once (or keeps a stopped show going):

        - the run exited with EXIT_SHOW_RUNNING: another show holds the show
          lock (py/show_lock.py)
        - bin/stop_music_and_lights ran after this run started: cron's stop,
          or bin/start_music_and_lights taking the show over

        Returns:
            True when the loop must stop (state and event are set here)
        """
        if proc.returncode == EXIT_SHOW_RUNNING:
            reason, detail = "other_show", "another show holds the show lock"
            state = LightshowState.IDLE
        elif stop_requested_since(self.home, self._spawned_wall or 0.0):
            reason, detail = "stop_script", "bin/stop_music_and_lights ran"
            state = LightshowState.STOPPED
        else:
            return False
        with self.lock:
            if self._stop_event.is_set():
                return True
            self.process = None
            self.current_song = None
            self.state = state
            self.error_message = None
        log.warning("Playlist loop stopped: %s", detail)
        record_event("show_stop", source="external", reason=reason)
        return True

    def _looping(self) -> bool:
        return (self._supervisor is not None and self._supervisor.is_alive()
                and not self._stop_event.is_set())

    def stop(self, graceful: bool = True, source: str = "api",
             user: Optional[str] = None, include_adopted: bool = True) -> bool:
        """
        Stop the lightshow (and the playlist loop, so no next song starts).

        Also ends repeat mode, which would otherwise start the next song.

        Args:
            graceful: If True, send SIGTERM; if False, send SIGKILL
            source: Who asked, for the event log (api, schedule, button)
            user: Username, for the event log
            include_adopted: Also stop a show started outside the API (cron).
                False on API shutdown, which must leave such a show running.

        Returns:
            bool: True if stopped successfully
        """
        self._end_repeat_mode()
        was_running = self.process is not None or self._looping()
        if not was_running and include_adopted:
            found = self.adopted_show(fresh=True)
            if found:
                ok = self._stop_adopted(found)
                if ok:
                    record_event("show_stop", source=source, user=user, adopted=True)
                else:
                    record_event("error", source=source, user=user, action="stop",
                                 message=self.error_message)
                return ok
        ok = self._stop(graceful)
        if was_running:
            if ok:
                record_event("show_stop", source=source, user=user)
            else:
                record_event("error", source=source, user=user, action="stop",
                             message=self.error_message)
        return ok

    def _end_repeat_mode(self) -> None:
        """Turn repeat mode off in the shared state file.

        The button manager's repeat loop queues a song whenever none is
        playing, so a stopped show (web UI, schedule) would start again.
        """
        try:
            self.config.reload_state()
            if self.config.get_state(REPEAT_STATE_KEY, "") == "1":
                self.config.update_state(REPEAT_STATE_KEY, "0")
                log.info("Repeat mode ended by show stop")
        except Exception as e:  # noqa: BLE001 - stopping must not fail on this
            log.warning(f"Could not clear {REPEAT_STATE_KEY}: {e}")

    def _stop(self, graceful: bool = True) -> bool:
        """Stop the show process (see stop())."""
        self._stop_event.set()
        with self.lock:
            if not self.process:
                log.warning("No lightshow process running")
                self.state = LightshowState.IDLE
                return True

            try:
                self.state = LightshowState.STOPPING
                log.info(f"Stopping lightshow (graceful={graceful})")

                if graceful:
                    # Send SIGTERM for graceful shutdown
                    self.process.terminate()

                    # Wait up to 5 seconds for graceful shutdown
                    try:
                        self.process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        log.warning("Graceful shutdown timed out, forcing kill")
                        self.process.kill()
                        self.process.wait()
                else:
                    # Force kill
                    self.process.kill()
                    self.process.wait()

                self.process = None
                self.current_song = None
                self.state = LightshowState.STOPPED
                log.info("Lightshow stopped successfully")
                return True

            except Exception as e:
                log.error(f"Failed to stop lightshow: {e}")
                self.state = LightshowState.ERROR
                self.error_message = str(e)
                return False

    def skip(self, source: str = "api", user: Optional[str] = None) -> bool:
        """
        Skip to next song.

        Uses the state file to signal skip request.

        Args:
            source: Who asked, for the event log (api, button)
            user: Username, for the event log

        Returns:
            bool: True if skip signal sent successfully
        """
        try:
            # Use configuration manager's update_state
            self.config.update_state('play_now', '-1')
            log.info("Skip signal sent via state file")
            song = None
            try:
                song = self.config.get_state('song_title', '') or None
            except Exception:
                pass
            record_event("skip", source=source, user=user, song=song)
            return True
        except Exception as e:
            log.error(f"Failed to send skip signal: {e}")
            return False

    def adopted_show(self, fresh: bool = False) -> Optional[Dict[str, Any]]:
        """
        A show running that this API didn't start, or None.

        Returns:
            dict: ``pids`` (show processes) and ``loop_pid`` (cron's playlist
            loop, alive between songs too), or None when neither runs
        """
        now = time.monotonic()
        if (not fresh and self._adopted_at is not None
                and now - self._adopted_at < self.ADOPTED_CACHE_S):
            return self._adopted
        me = os.getpid()
        own = self.process.pid if self.process else None
        pids = find_show_pids(self._runner, exclude=[p for p in (me, own) if p],
                              exclude_children_of=me)
        loop = show_loop_pid(self.home, self._proc_dir)
        found = {"pids": pids, "loop_pid": loop} if (pids or loop) else None
        self._adopted_at, self._adopted = now, found
        return found

    def _adopted_message(self, found: Dict[str, Any]) -> str:
        pid = (found["pids"] or [found["loop_pid"]])[0]
        return (f"A show started outside the web UI (cron or by hand) is already "
                f"running (PID {pid}). Stop it first.")

    def _stop_adopted(self, found: Dict[str, Any]) -> bool:
        """Stop a show this API didn't start, with the same script cron uses."""
        log.info("Stopping a show started outside the API: %s", found)
        env = dict(os.environ, LSP_STOP_KEEP_BUTTONS="1")
        try:
            res = self._runner([self.stop_script], timeout=60, env=env, cwd=self.home)
            detail = ((getattr(res, "stdout", "") or "") + (getattr(res, "stderr", "") or ""))
        except Exception as e:  # noqa: BLE001 - reported below
            detail = str(e)
        left = self.adopted_show(fresh=True)
        with self.lock:
            if left and left["pids"]:
                self.error_message = ("Could not stop the show started outside the API "
                                      f"(PID {left['pids'][0]}): {detail.strip()[-200:]}")
                log.error(self.error_message)
                return False
            self.state = LightshowState.STOPPED
            self.current_song = None
            self.error_message = None
        return True

    def _own_running(self) -> bool:
        """True while the show this API started (or its playlist loop) runs."""
        # Between songs of a looping playlist the show is still running
        if self._looping():
            return True

        if not self.process:
            return False

        # Check if process has terminated
        poll = self.process.poll()
        if poll is not None:
            # Process terminated
            self.process = None
            if self.state == LightshowState.PLAYING:
                self.state = LightshowState.IDLE
            return False

        return True

    def is_running(self) -> bool:
        """
        Check if a show is running: this API's, or one it adopted (cron).

        Returns:
            bool: True if a show is running
        """
        return self._own_running() or self.adopted_show() is not None

    def get_status(self) -> Dict[str, Any]:
        """
        Get current lightshow status.

        Returns:
            dict: Status information
        """
        # Update state based on process status
        own = self._own_running()
        adopted = None if own else self.adopted_show()
        running = own or adopted is not None

        if not own and self.state == LightshowState.PLAYING:
            self.state = LightshowState.IDLE

        song_title = None
        song_path = None
        elapsed_time = None
        total_time = None

        # Song metadata is written to the state file by synchronized_lights.py
        # (song_title, song_path, song_duration, song_started_at).
        # now_playing is only a "0"/"1" flag.
        if running:
            try:
                self.config.reload_state()
                song_title = self.config.get_state('song_title', '') or None
                song_path = self.config.get_state('song_path', '') or None
                total_time = _parse_float(self.config.get_state('song_duration', ''))
                started_at = _parse_float(self.config.get_state('song_started_at', ''))
                elapsed_time = compute_elapsed(started_at, total_time)
            except Exception as e:
                log.warning(f"Could not read state file: {e}")

        current_song = song_title or (self.current_song if running else None)

        state = self.state.value
        if adopted is not None:
            state = LightshowState.PLAYING.value
        elif not running and self.is_test_mode_active():
            state = LightshowState.TEST_MODE.value

        pid = self.process.pid if self.process else None
        if adopted is not None:
            pid = (adopted["pids"] or [adopted["loop_pid"]])[0]

        return {
            "state": state,
            "is_running": running,
            "current_song": current_song,
            "song_path": song_path,
            "current_playlist": self.current_playlist,
            "mode": self.current_mode,
            "elapsed_time": elapsed_time,
            "total_time": total_time,
            "error_message": None if adopted is not None else self.error_message,
            "pid": pid,
            "started_outside_api": adopted is not None,
        }

    def restart(self, source: str = "api", user: Optional[str] = None) -> bool:
        """
        Restart the lightshow in the current mode. The configured playlist is
        re-read; a playlist the caller named on start is kept.

        Args:
            source: Who asked, for the event log
            user: Username, for the event log

        Returns:
            bool: True if restarted successfully
        """
        # The configured playlist is re-read on start, so a new playlist_path
        # applies; only one the caller named explicitly is reused
        playlist = self.requested_playlist
        mode = self.current_mode

        if not self.stop(source=source, user=user):
            return False

        time.sleep(1)

        return self.start(playlist=playlist, mode=mode, source=source, user=user)

    def cleanup(self):
        """Clean up resources (never a show started outside the API)."""
        if self.process:
            self.stop(graceful=True, include_adopted=False)


# Global instance
_lightshow_manager: Optional[LightshowManager] = None
_manager_lock = Lock()


def get_lightshow_manager(config: Optional[APIConfig] = None) -> LightshowManager:
    """
    Get or create the global lightshow manager instance.

    Args:
        config: Optional API config (required on first call)

    Returns:
        LightshowManager: Global manager instance
    """
    global _lightshow_manager

    with _manager_lock:
        if _lightshow_manager is None:
            if config is None:
                from api.core.config import get_api_config
                config = get_api_config()
            _lightshow_manager = LightshowManager(config)

        return _lightshow_manager


def set_lightshow_manager(manager: LightshowManager) -> None:
    """
    Set the global lightshow manager instance.

    This is used during application startup to inject the manager instance.

    Args:
        manager: LightshowManager instance to set as global
    """
    global _lightshow_manager

    with _manager_lock:
        _lightshow_manager = manager
        log.info("Global lightshow manager set")


if __name__ == "__main__":
    # Test the manager
    logging.basicConfig(level=logging.INFO)

    from api.core.config import get_api_config

    config = get_api_config()
    manager = LightshowManager(config)

    print("Status:", manager.get_status())
    print("\nStarting lightshow...")
    manager.start()

    print("Status:", manager.get_status())
    time.sleep(5)

    print("\nSkipping song...")
    manager.skip()
    time.sleep(3)

    print("\nStopping lightshow...")
    manager.stop()
    print("Status:", manager.get_status())
