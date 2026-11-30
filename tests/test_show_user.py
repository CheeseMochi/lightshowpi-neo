"""bin/ start scripts run the show as the show user, never as root.

The show user owns $SYNCHRONIZED_LIGHTS_HOME; the gpio and audio groups give
it the hardware. Regressions:

- a manual start looped `sudo` for every song and stalled at a password
  prompt once the cached credentials expired (one song plus the postshow);
- root runs (root's crontab, sudo) left root-owned .sync caches, and the
  web UI's show (running as the API user) crashed writing them, before its
  postshow.

Runs the real scripts with fake `python`, `sudo` and (for the root case) `id`
on PATH, and `--file`, so the show plays once and starts no background loop.
"""
import getpass
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent

pytestmark = [
    pytest.mark.unit,
    pytest.mark.skipif(sys.platform.startswith("win"), reason="needs bash"),
    pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0,
                       reason="the non-root case can't run as root"),
]

FAKE_PYTHON = """#!/bin/bash
case "$*" in
  *synchronized_lights.py*) echo "run $*" >> "$SYNCHRONIZED_LIGHTS_HOME/logs/runs.txt" ;;
  *-c*) echo False ;;
  *) exit 0 ;;
esac
"""

# Fake sudo and runuser: log their arguments, drop their options and run the
# command as us. A real runuser refuses non-root callers, and CI's Linux has
# one, so the root test must never reach it.
FAKE_SUDO = """#!/bin/bash
echo "sudo $*" >> "$SYNCHRONIZED_LIGHTS_HOME/logs/priv.txt"
while [ $# -gt 0 ]; do
  case "$1" in
    -u) shift 2 ;;
    -*) shift ;;
    *) break ;;
  esac
done
exec "$@"
"""

FAKE_RUNUSER = """#!/bin/bash
echo "runuser $*" >> "$SYNCHRONIZED_LIGHTS_HOME/logs/priv.txt"
while [ $# -gt 0 ] && [ "$1" != "--" ]; do shift; done
shift
exec "$@"
"""

# Fake id: claims to be root
FAKE_ID_ROOT = """#!/bin/bash
[ "$1" = "-u" ] && { echo 0; exit 0; }
exec /usr/bin/id "$@"
"""


@pytest.fixture
def home(tmp_path):
    home = tmp_path / "lsphome"
    (home / "bin").mkdir(parents=True)
    (home / "py").mkdir()
    (home / "logs").mkdir()
    for script in ("start_music_and_lights", "stop_music_and_lights", "show_user.sh",
                   "env_error_msg"):
        shutil.copy(REPO / "bin" / script, home / "bin" / script)
    (home / "py" / "synchronized_lights.py").write_text("# placeholder\n")
    fake = tmp_path / "fakebin"
    fake.mkdir()
    for name, body in (("python", FAKE_PYTHON), ("sudo", FAKE_SUDO)):
        (fake / name).write_text(body)
        (fake / name).chmod(0o755)
    env = {k: v for k, v in os.environ.items() if k != "LSP_AS_SHOW_USER"}
    env.update(SYNCHRONIZED_LIGHTS_HOME=str(home), PATH=f"{fake}:{os.environ['PATH']}")
    return home, env, fake


def _lines(path, timeout=10):
    """Lines of path once it has some (the song runs in the background)."""
    end = time.time() + timeout
    while time.time() < end:
        if path.exists() and path.read_text().strip():
            return path.read_text().splitlines()
        time.sleep(0.05)
    return []


def _start(home, env):
    subprocess.run(["bash", str(home / "bin" / "start_music_and_lights"), "--file=song.mp3"],
                   env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   timeout=30, check=True)


def _expected_run(home):
    return ["run " + str(home / "py" / "synchronized_lights.py") + " --file=song.mp3"]


def _fake(fake, name, body):
    (fake / name).write_text(body)
    (fake / name).chmod(0o755)


def test_non_root_start_never_switches_user(home):
    home, env, fake = home
    _fake(fake, "runuser", FAKE_RUNUSER)
    _start(home, env)
    assert _lines(home / "logs" / "runs.txt") == _expected_run(home)
    priv_log = home / "logs" / "priv.txt"
    assert not priv_log.exists(), priv_log.read_text()


@pytest.mark.parametrize("tool", ["runuser", "sudo"])
def test_root_start_reruns_once_as_the_show_user(home, tool):
    home, env, fake = home
    _fake(fake, "id", FAKE_ID_ROOT)
    user = getpass.getuser()
    if tool == "runuser":
        _fake(fake, "runuser", FAKE_RUNUSER)
        prefix = f"runuser -u {user} -- env PATH={env['PATH']} "
    else:
        if shutil.which("runuser"):
            pytest.skip("a real runuser is on PATH, so the sudo fallback isn't used")
        prefix = f"sudo -E -H -u {user} env PATH={env['PATH']} "
    _start(home, env)

    assert _lines(home / "logs" / "runs.txt") == _expected_run(home)
    calls = _lines(home / "logs" / "priv.txt")
    reruns = [c for c in calls if "start_music_and_lights" in c]
    assert len(reruns) == 1  # no re-exec loop
    rerun = reruns[0]
    # The repo owner (us, in the test), keeping the conda PATH
    assert rerun.startswith(prefix), rerun
    assert "LSP_AS_SHOW_USER=1" in rerun
    assert rerun.endswith("start_music_and_lights --file=song.mp3")
    # The stop pass (its GPIO cleanup) ran as root before switching users, so
    # a root-owned show left by an old root crontab could still be killed
    cleanup = [i for i, c in enumerate(calls) if "hardware_controller.py" in c]
    assert cleanup and cleanup[0] < calls.index(rerun)
