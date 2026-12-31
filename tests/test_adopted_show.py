"""The server API adopting a show it didn't start (cron's start_music_and_lights):
process discovery, status, Start refused, Stop through the stop script, and
API shutdown leaving it alone. ps and the stop script are faked."""

import os
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from api.models.schemas import LightshowState
from api.services import lightshow_manager as lm
from api.services import show_processes as sp

API_PID = os.getpid()

# What ps shows on piserver-neo with a cron-started show: the loop (bash), its
# show (python), the show's own python child, the API and an unrelated grep
PS_CRON_SHOW = f"""\
  700     1 /bin/bash /home/scroce/lightshowpi/bin/start_music_and_lights
  701   700 /bin/bash /home/scroce/lightshowpi/bin/start_music_and_lights
  702   701 /home/scroce/miniconda3/envs/lightshowpi-neo/bin/python /home/scroce/lightshowpi/py/synchronized_lights.py
  703   702 /home/scroce/miniconda3/envs/lightshowpi-neo/bin/python /home/scroce/lightshowpi/py/synchronized_lights.py
{API_PID:>5}     1 /home/scroce/miniconda3/envs/lightshowpi-neo/bin/python -m uvicorn api.main:app
  900   850 grep synchronized_lights.py
"""


class FakeConfig:
    """Minimal APIConfig stand-in backed by a dict."""

    def __init__(self, state=None):
        self.state = state or {}

    def reload_state(self):
        pass

    def get_state(self, key, default=""):
        return self.state.get(key, default)


class FakeRunner:
    """Answers ps with ``ps_outputs`` in turn (the last one repeats) and records
    every other command (the stop script)."""

    def __init__(self, *ps_outputs):
        self.ps_outputs = list(ps_outputs)
        self.ps_calls = 0
        self.commands = []

    def __call__(self, argv, timeout=60.0, **kwargs):
        if argv[0] == "ps":
            out = self.ps_outputs[min(self.ps_calls, len(self.ps_outputs) - 1)]
            self.ps_calls += 1
            return SimpleNamespace(returncode=0, stdout=out, stderr="")
        self.commands.append((argv, kwargs))
        return SimpleNamespace(returncode=0, stdout="Stopping lightshow...", stderr="")


@pytest.fixture
def real_discovery(monkeypatch):
    """Undo conftest's no-outside-shows patch: these tests fake ps instead."""
    monkeypatch.setattr(lm, "find_show_pids", sp.find_show_pids)
    monkeypatch.setattr(lm, "show_loop_pid", lambda *a, **k: None)


def manager(runner, state=None):
    return lm.LightshowManager(FakeConfig(state), runner=runner)


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------

@pytest.mark.unit
class TestFindShowPids:

    def test_top_level_python_show_only(self):
        runner = FakeRunner(PS_CRON_SHOW)
        assert sp.find_show_pids(runner, exclude=[API_PID]) == [702]

    def test_shows_this_api_started_are_left_out(self):
        own = f"  555 {API_PID} /usr/bin/python3 /x/py/synchronized_lights.py --playlist p\n"
        runner = FakeRunner(PS_CRON_SHOW + own)
        assert sp.find_show_pids(runner, exclude=[API_PID],
                                 exclude_children_of=API_PID) == [702]

    def test_ps_failure_means_none(self):
        def boom(argv, timeout=60.0):
            raise OSError("no ps")
        assert sp.find_show_pids(boom) == []


@pytest.mark.unit
class TestShowLoopPid:

    def _setup(self, tmp_path, cmdline):
        home = tmp_path / "repo"
        (home / "logs").mkdir(parents=True)
        (home / "logs" / "show_loop.pid").write_text("700\n")
        proc = tmp_path / "proc"
        if cmdline is not None:
            (proc / "700").mkdir(parents=True)
            (proc / "700" / "cmdline").write_bytes(cmdline)
        return str(home), str(proc)

    def test_live_loop(self, tmp_path):
        home, proc = self._setup(
            tmp_path, b"/bin/bash\0/home/scroce/lightshowpi/bin/start_music_and_lights\0")
        assert sp.show_loop_pid(home, proc) == 700

    def test_pid_reused_by_something_else(self, tmp_path):
        home, proc = self._setup(tmp_path, b"/usr/sbin/sshd\0-D\0")
        assert sp.show_loop_pid(home, proc) is None

    def test_loop_gone_or_no_pid_file(self, tmp_path):
        home, proc = self._setup(tmp_path, None)
        assert sp.show_loop_pid(home, proc) is None
        assert sp.show_loop_pid(str(tmp_path / "elsewhere"), proc) is None


# ---------------------------------------------------------------------------
# LightshowManager
# ---------------------------------------------------------------------------

@pytest.mark.unit
@pytest.mark.usefixtures("real_discovery")
class TestAdoptedShow:

    def test_the_new_year_show_counts_as_running(self):
        """A button press or Start must not launch a second show next to it."""
        ps = "  810 1 /usr/bin/python /srv/lights/py/new_year_show.py --minutes 5\n"
        mgr = manager(FakeRunner(ps))
        assert mgr.is_running() is True
        assert mgr.get_status()["pid"] == 810
        assert mgr.start() is False

    def test_status_reports_the_cron_show_as_playing(self):
        mgr = manager(FakeRunner(PS_CRON_SHOW), state={
            "song_title": "Carol of the Bells", "song_path": "/music/carol.mp3"})
        status = mgr.get_status()
        assert status["state"] == "playing"
        assert status["is_running"] is True
        assert status["started_outside_api"] is True
        assert status["pid"] == 702
        # The show writes its song to the state file, whoever started it
        assert status["current_song"] == "Carol of the Bells"
        assert mgr.is_running() is True

    def test_no_show_means_idle(self):
        mgr = manager(FakeRunner(""))
        status = mgr.get_status()
        assert status["state"] == "idle"
        assert status["started_outside_api"] is False
        assert mgr.is_running() is False

    def test_loop_between_songs_still_counts(self, monkeypatch):
        monkeypatch.setattr(lm, "show_loop_pid", lambda *a, **k: 700)
        status = manager(FakeRunner("")).get_status()
        assert status["state"] == "playing" and status["pid"] == 700

    def test_status_polls_reuse_one_ps(self):
        runner = FakeRunner(PS_CRON_SHOW)
        mgr = manager(runner)
        for _ in range(5):
            mgr.get_status()
        assert runner.ps_calls == 1

    def test_start_is_refused_while_it_runs(self):
        mgr = manager(FakeRunner(PS_CRON_SHOW))
        with patch.object(lm.subprocess, "Popen") as popen:
            assert mgr.start(mode="ambient") is False
        popen.assert_not_called()
        assert "already running (PID 702)" in mgr.error_message
        assert mgr.state != LightshowState.ERROR

    def test_stop_uses_the_stop_script_and_keeps_buttons(self):
        runner = FakeRunner(PS_CRON_SHOW, "")   # running, then gone after the script
        mgr = manager(runner)
        assert mgr.stop(source="api", user="steve") is True
        [(argv, kwargs)] = runner.commands
        assert argv == [mgr.stop_script]
        assert argv[0].endswith(os.path.join("bin", "stop_music_and_lights"))
        assert kwargs["env"]["LSP_STOP_KEEP_BUTTONS"] == "1"
        assert kwargs["cwd"] == mgr.home
        assert mgr.state == LightshowState.STOPPED
        assert mgr.get_status()["started_outside_api"] is False

    def test_stop_reports_a_show_that_survives(self):
        mgr = manager(FakeRunner(PS_CRON_SHOW))
        assert mgr.stop() is False
        assert "Could not stop the show started outside the API (PID 702)" in mgr.error_message

    def test_api_shutdown_leaves_the_cron_show_running(self):
        runner = FakeRunner(PS_CRON_SHOW)
        mgr = manager(runner)
        assert mgr.stop(graceful=True, include_adopted=False) is True
        assert runner.commands == []
        mgr.cleanup()
        assert runner.commands == []
