"""bin/stop_lightshow_client, run for real with fake `python` and `sudo` on PATH.

Regression: the stop script only matched processes whose command line holds
$SYNCHRONIZED_LIGHTS_HOME. start_lightshow_client (and the @reboot cron job)
runs `python py/synchronized_lights.py` with a relative path under the conda
python, so the old client survived every stop, kept the GPIO lines claimed
('GPIO busy') and shared the sACN port with the new client.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent


def _pgrep_works():
    """pgrep can list processes (some sandboxes refuse: exit status 3)."""
    if sys.platform.startswith("win") or not shutil.which("pgrep"):
        return False
    rc = subprocess.run(["pgrep", "-f", "."], stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL).returncode
    return rc in (0, 1)


pytestmark = [
    pytest.mark.unit,
    pytest.mark.skipif(not _pgrep_works(), reason="needs bash and a working pgrep"),
]

FAKE_SUDO = """#!/bin/bash
[ "$1" = "-E" ] && shift
exec "$@"
"""


@pytest.fixture
def home(tmp_path):
    home = tmp_path / "lsphome"
    (home / "bin").mkdir(parents=True)
    (home / "py").mkdir()
    for script in ("stop_lightshow_client", "stop_lightshow_server", "stop_music_and_lights",
                   "show_user.sh", "env_error_msg"):
        shutil.copy(REPO / "bin" / script, home / "bin" / script)
    (home / "py" / "synchronized_lights.py").write_text("# placeholder\n")
    fake = tmp_path / "fakebin"
    fake.mkdir()
    # The stop script's GPIO cleanup runs `python hardware_controller.py`: no-op
    (fake / "python").write_text("#!/bin/bash\nexit 0\n")
    (fake / "sudo").write_text(FAKE_SUDO)
    for name in ("python", "sudo"):
        (fake / name).chmod(0o755)
    env = dict(os.environ, SYNCHRONIZED_LIGHTS_HOME=str(home),
               PATH=f"{fake}:{os.environ['PATH']}")
    return home, env


def test_stop_kills_client_started_with_relative_path(home):
    home, env = home
    # As start_lightshow_client runs it: cwd = home and a relative script
    # path, so $SYNCHRONIZED_LIGHTS_HOME is not in the command line
    client = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(60)", "py/synchronized_lights.py"],
        cwd=home, env=env)
    try:
        subprocess.run(["bash", str(home / "bin" / "stop_lightshow_client")], env=env,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=30, check=True)
        client.wait(timeout=10)
    finally:
        if client.poll() is None:
            client.kill()
            client.wait()
            pytest.fail("stop_lightshow_client left the client running")


@pytest.mark.parametrize("script", ["stop_lightshow_client", "stop_lightshow_server",
                                    "stop_music_and_lights"])
def test_stop_never_kills_its_own_callers(home, script):
    """A stop run under a caller whose command line matches its patterns
    (`sudo env ... SYNCHRONIZED_LIGHTS_HOME=... bin/start_music_and_lights`,
    i.e. a start run as root) must leave that caller alive. It used to kill
    the sudo/runuser wrapper above it, which ended the whole session."""
    home, env = home
    # The caller's command line holds "lightshowpi", the repo path and a
    # start script, like the sudo wrapper of a root start
    caller_name = f"bash {home}/bin/start_music_and_lights lightshowpi"
    result = subprocess.run(
        ["bash", "-c", 'bash "$1"; exit 0', caller_name, str(home / "bin" / script)],
        env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
    assert result.returncode == 0, f"{script} killed its caller ({result.returncode})"


# stop_lightshow_server stops the API on purpose, so it isn't listed
@pytest.mark.parametrize("script", ["stop_lightshow_client", "stop_music_and_lights"])
def test_stop_spares_the_api(home, script):
    """bin/start_api.sh runs the API under `sudo ... bash -c "source .../activate
    lightshowpi-neo && cd <repo> && python -m api.main"`. That command line holds
    "lightshowpi" and the repo path, so the `pgrep -f lightshowpi` sweep killed
    it (and sudo passed the SIGTERM on to the API). The client supervisor calls
    stop_lightshow_client from inside the API, so the API must survive it."""
    home, env = home
    api = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(60)",
         f"bash -c source activate lightshowpi-neo && cd {home} && python -m api.main"],
        cwd=home, env=env)
    try:
        subprocess.run(["bash", str(home / "bin" / script)], env=env,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
        assert api.poll() is None, f"{script} killed the API"
    finally:
        api.kill()
        api.wait()


def test_stop_stops_the_systemd_client_unit(home, tmp_path):
    """With lsp_client_boot: systemd, a killed client comes back (Restart=always),
    so the stop script stops lightshowpi-client.service first, without a prompt."""
    home, env = home
    calls = tmp_path / "systemctl.log"
    fake = Path(env["PATH"].split(":")[0]) / "systemctl"
    fake.write_text(f'#!/bin/bash\necho "$*" >> "{calls}"\nexit 0\n')
    fake.chmod(0o755)
    subprocess.run(["bash", str(home / "bin" / "stop_lightshow_client")], env=env,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   timeout=60, check=True)
    lines = calls.read_text().splitlines()
    assert "is-active --quiet lightshowpi-client.service" in lines
    assert "--no-ask-password stop lightshowpi-client.service" in lines
