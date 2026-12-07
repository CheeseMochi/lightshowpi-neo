"""The audio relay follows the web UI however the show was started.

py/buttonmanager.py owns the relay GPIO. The API and it share ``audio_on`` in
config/state.cfg: the API writes it on web presses, the button manager drives
the relay from it and writes it back on physical presses and auto-shutoff.
Also covers the button manager liveness check and the systemd install script.
"""

import os
import subprocess
import sys
from unittest.mock import MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

if 'gpiozero' not in sys.modules:
    sys.modules['gpiozero'] = MagicMock()

import buttonmanager  # noqa: E402
from api.core.auth import require_operator  # noqa: E402
from api.routers import buttons  # noqa: E402
from api.services.button_manager import ButtonAction, ButtonManagerService  # noqa: E402
from api.services.show_processes import find_button_manager_pids  # noqa: E402

pytestmark = pytest.mark.unit

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class FakeState:
    """In-memory stand-in for the shared state file (APIConfig / Configuration)."""

    def __init__(self, **values):
        self.values = {k: str(v) for k, v in values.items()}

    def get_state(self, key, default=""):
        return self.values.get(key, default)

    def update_state(self, key, value):
        self.values[key] = str(value)

    def reload_state(self):
        pass

    def refresh_state(self):
        return True

    def load_state(self):
        pass


class FakeOutlet:
    def __init__(self, lit=False):
        self.is_lit = lit

    def on(self):
        self.is_lit = True

    def off(self):
        self.is_lit = False


@pytest.fixture
def bm(monkeypatch):
    """buttonmanager with a fake outlet and state file."""
    state = FakeState()
    outlet = FakeOutlet()
    monkeypatch.setattr(buttonmanager, 'cm', state)
    monkeypatch.setattr(buttonmanager, 'outlet', outlet)
    monkeypatch.setattr(buttonmanager, 'audio_turnoff', 0)
    monkeypatch.setattr(buttonmanager, 'repeat_mode', False)
    return buttonmanager, state, outlet


# --- py/buttonmanager.py ---------------------------------------------------

def test_physical_audio_on_and_off_publish_state(bm):
    mod, state, outlet = bm
    mod.audio_on()
    assert outlet.is_lit and state.values['audio_on'] == "1"
    mod.audio_off()
    assert not outlet.is_lit and state.values['audio_on'] == "0"


def test_web_ui_turns_relay_on_and_arms_shutoff(bm):
    mod, state, outlet = bm
    state.values['audio_on'] = "1"
    mod.sync_outlet_from_state()
    assert outlet.is_lit
    assert mod.audio_turnoff > 0


def test_web_ui_turns_relay_off(bm):
    mod, state, outlet = bm
    outlet.is_lit = True
    state.values['audio_on'] = "0"
    mod.sync_outlet_from_state()
    assert not outlet.is_lit


@pytest.mark.parametrize("value", ["", "garbage"])
def test_missing_or_unknown_state_leaves_relay_alone(bm, value):
    mod, state, outlet = bm
    outlet.is_lit = True
    if value:
        state.values['audio_on'] = value
    mod.sync_outlet_from_state()
    assert outlet.is_lit


def test_unreadable_state_file_leaves_relay_alone(bm):
    mod, state, outlet = bm
    state.refresh_state = MagicMock(side_effect=OSError("gone"))
    outlet.is_lit = True
    mod.sync_outlet_from_state()
    assert outlet.is_lit


def test_tick_auto_shutoff_publishes_off(bm, monkeypatch):
    mod, state, outlet = bm
    outlet.is_lit = True
    state.values['audio_on'] = "1"
    monkeypatch.setattr(mod, 'audio_turnoff', 1)  # long past
    mod.run_tick(check_repeat=False)
    assert not outlet.is_lit
    assert state.values['audio_on'] == "0"


def test_tick_repeat_queues_next_song(bm, monkeypatch):
    mod, state, outlet = bm
    monkeypatch.setattr(mod, 'repeat_mode', True)
    monkeypatch.setattr(mod, 'repeat_songs', 0)
    state.values['now_playing'] = "0"
    with patch.object(mod, 'playsong') as playsong:
        mod.run_tick(check_repeat=False)
        playsong.assert_not_called()
        mod.run_tick(check_repeat=True)
        playsong.assert_called_once_with(-1, replay=True)


def test_api_press_applies_the_state_the_api_wrote(bm, monkeypatch):
    """API-mode press: the relay follows what the API wrote, not a local flip
    that a sync tick in between could invert."""
    mod, state, outlet = bm
    monkeypatch.setattr(mod, 'API_ENABLED', True)
    monkeypatch.setattr(mod, 'audio_cooldown', 0)

    def api_writes_on(endpoint, method="POST"):
        state.values['audio_on'] = "1"
        mod.sync_outlet_from_state()  # a main-loop tick lands first
        return True

    monkeypatch.setattr(mod, 'call_api', api_writes_on)
    mod.audiobutton()
    assert outlet.is_lit
    assert state.values['audio_on'] == "1"


def test_switch_and_publish_are_atomic_against_sync(bm):
    """A sync on another thread waits for a press's switch-and-publish."""
    import threading
    mod, state, outlet = bm
    state.values['audio_on'] = "0"
    in_switch = threading.Event()
    release = threading.Event()
    real_on = outlet.on

    def slow_on():
        real_on()
        in_switch.set()
        release.wait(2)  # relay switched, state not yet published

    outlet.on = slow_on
    presser = threading.Thread(target=mod.set_outlet, args=(True,))
    presser.start()
    assert in_switch.wait(2)
    syncer = threading.Thread(target=mod.sync_outlet_from_state)
    syncer.start()
    syncer.join(0.2)
    assert syncer.is_alive()  # blocked on the lock, didn't revert the relay
    release.set()
    presser.join(2)
    syncer.join(2)
    assert outlet.is_lit and state.values['audio_on'] == "1"


def test_crash_exits_non_zero_for_systemd_restart(bm):
    mod, state, outlet = bm
    with patch.object(mod.sys, 'exit') as exit_, patch.object(mod.time, 'sleep'), \
            patch.object(mod, 'repeat_button', None), patch.object(mod, 'skip_button', None), \
            patch.object(mod, 'audio_button', None), patch.object(outlet, 'close', create=True):
        mod.doCleanup(exit_code=1)
    exit_.assert_called_once_with(1)
    assert state.values['audio_on'] == "0"


def test_sigterm_cleans_up():
    import signal
    assert signal.getsignal(signal.SIGTERM) is buttonmanager.sigint_handler


# --- API service ------------------------------------------------------------

class FakeShow:
    def __init__(self):
        self.running = True

    def is_running(self):
        return self.running

    def start(self, **kwargs):
        self.running = True

    def skip(self, **kwargs):
        pass


def make_service(state=None, pids=()):
    return ButtonManagerService({'button_manager': {'enabled': True, 'cooldown': 0}},
                                FakeShow(), state=state, find_daemon=lambda: list(pids))


def test_api_audio_toggle_writes_state():
    state = FakeState()
    svc = make_service(state)
    assert svc.handle_button_action(ButtonAction.AUDIO_TOGGLE) is True
    assert state.values['audio_on'] == "1"
    assert svc.handle_button_action(ButtonAction.AUDIO_TOGGLE) is False
    assert state.values['audio_on'] == "0"


def test_api_skip_and_repeat_off_drive_audio_state():
    state = FakeState()
    svc = make_service(state)
    svc.handle_button_action(ButtonAction.SKIP)
    assert state.values['audio_on'] == "1"
    svc.handle_button_action(ButtonAction.REPEAT_TOGGLE)  # on
    svc.handle_button_action(ButtonAction.REPEAT_TOGGLE)  # off -> audio off
    assert state.values['audio_on'] == "0"


def test_api_status_follows_physical_presses():
    state = FakeState(audio_on="1")
    svc = make_service(state)
    assert svc.get_status()['audio_on'] is True
    state.values['audio_on'] = "0"  # physical press or auto-shutoff
    assert svc.get_status()['audio_on'] is False


def test_api_toggle_starts_from_the_shared_state():
    """A relay switched on physically is switched off by the next web press."""
    state = FakeState(audio_on="1")
    svc = make_service(state)
    assert svc.handle_button_action(ButtonAction.AUDIO_TOGGLE) is False
    assert state.values['audio_on'] == "0"


def test_status_reports_daemon_running():
    assert make_service(pids=[1234]).get_status()['daemon_running'] is True
    assert make_service(pids=[]).get_status()['daemon_running'] is False


def test_status_daemon_check_never_raises():
    svc = ButtonManagerService({'button_manager': {'enabled': True}}, FakeShow(),
                               find_daemon=MagicMock(side_effect=OSError("no ps")))
    assert svc.get_status()['daemon_running'] is None


def test_status_daemon_none_when_buttons_disabled():
    svc = ButtonManagerService({'button_manager': {'enabled': False}}, FakeShow(),
                               find_daemon=lambda: [1])
    assert svc.get_status()['daemon_running'] is None


def test_status_endpoint_includes_daemon_running():
    app = FastAPI()
    buttons._button_manager = make_service(pids=[])
    app.include_router(buttons.router)
    app.dependency_overrides[require_operator] = lambda: {"username": "t", "id": 1, "role": "operator"}
    res = TestClient(app).get("/api/buttons/status")
    assert res.status_code == 200
    assert res.json()['daemon_running'] is False


def test_find_button_manager_pids():
    ps = ("  10     1 /opt/env/bin/python py/buttonmanager.py --mode auto\n"
          "  11     1 /opt/env/bin/python py/synchronized_lights.py\n"
          "  12     1 bash -c python py/buttonmanager.py\n")
    runner = MagicMock(return_value=MagicMock(stdout=ps, returncode=0))
    assert find_button_manager_pids(runner) == [10]


def test_find_button_manager_pids_raises_when_ps_fails():
    with pytest.raises(RuntimeError):
        find_button_manager_pids(MagicMock(return_value=MagicMock(stdout="", returncode=1)))
    with pytest.raises(OSError):
        find_button_manager_pids(MagicMock(side_effect=OSError("no ps")))


def test_daemon_check_is_cached():
    finder = MagicMock(return_value=[1])
    svc = ButtonManagerService({'button_manager': {'enabled': True}}, FakeShow(),
                               find_daemon=finder)
    svc.get_status()
    svc.get_status()
    assert finder.call_count == 1


# --- scripts ------------------------------------------------------------------

def test_install_script_renders_unit_for_this_install(tmp_path):
    py = tmp_path / "env" / "bin" / "python"
    py.parent.mkdir(parents=True)
    py.write_text("#!/bin/sh\n")
    py.chmod(0o755)
    out = subprocess.run([os.path.join(REPO, "bin", "install_buttons_service.sh"), "--print"],
                         env=dict(os.environ, LSP_PYTHON=str(py)),
                         capture_output=True, text=True, timeout=30, check=True).stdout
    assert f"ExecStart={py} py/buttonmanager.py" in out
    assert f"WorkingDirectory={REPO}\n" in out
    assert f'SYNCHRONIZED_LIGHTS_HOME={REPO}"' in out
    assert f"User={os.environ.get('USER') or subprocess.getoutput('id -un')}\n" in out
    assert "/home/pi" not in out
    assert "User=root" not in out
    assert "PartOf=" not in out


@pytest.mark.parametrize("cgroup,expected", [
    ("0::/system.slice/lightshowpi-buttons.service\n", 0),
    ("0::/user.slice/user-1000.slice/session-3.scope\n", 1),
])
def test_stop_scripts_recognise_the_button_service(tmp_path, cgroup, expected):
    (tmp_path / "4242").mkdir()
    (tmp_path / "4242" / "cgroup").write_text(cgroup)
    res = subprocess.run(
        ["bash", "-c", f'. "{REPO}/bin/show_user.sh"; lsp_is_button_service 4242'],
        env=dict(os.environ, LSP_PROC_DIR=str(tmp_path), SYNCHRONIZED_LIGHTS_HOME=REPO),
        capture_output=True, text=True, timeout=30)
    assert res.returncode == expected
