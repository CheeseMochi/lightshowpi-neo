"""bin/start_music_and_lights re-runs itself under sudo once when not root.

Regression: started by hand, the playlist loop ran `sudo` for every song and
got stuck at a password prompt once the cached sudo credentials expired
(~15 min: one song plus the postshow).

Runs the real script with fake `python` and `sudo` on PATH and `--file`, so
it plays once and starts no background loop.
"""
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
                       reason="already root: the script doesn't re-exec"),
]

FAKE_PYTHON = """#!/bin/bash
case "$*" in
  *synchronized_lights.py*) echo "run $*" >> "$SYNCHRONIZED_LIGHTS_HOME/logs/runs.txt" ;;
  *-c*) echo False ;;
  *) exit 0 ;;
esac
"""

# Fake sudo: logs its arguments and runs the command (without becoming root)
FAKE_SUDO = """#!/bin/bash
echo "$*" >> "$SYNCHRONIZED_LIGHTS_HOME/logs/sudo.txt"
[ "$1" = "-E" ] && shift
exec "$@"
"""


@pytest.fixture
def home(tmp_path):
    home = tmp_path / "lsphome"
    (home / "bin").mkdir(parents=True)
    (home / "py").mkdir()
    (home / "logs").mkdir()
    for script in ("start_music_and_lights", "stop_music_and_lights", "env_error_msg"):
        shutil.copy(REPO / "bin" / script, home / "bin" / script)
    (home / "py" / "synchronized_lights.py").write_text("# placeholder\n")
    fake = tmp_path / "fakebin"
    fake.mkdir()
    for name, body in (("python", FAKE_PYTHON), ("sudo", FAKE_SUDO)):
        (fake / name).write_text(body)
        (fake / name).chmod(0o755)
    env = {k: v for k, v in os.environ.items() if k != "LSP_ELEVATED"}
    env.update(SYNCHRONIZED_LIGHTS_HOME=str(home), PATH=f"{fake}:{os.environ['PATH']}")
    return home, env


def _lines(path, timeout=10):
    """Lines of path once it exists (the song runs in the background)."""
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


def test_reexecs_once_under_sudo_keeping_path(home):
    home, env = home
    _start(home, env)
    assert _lines(home / "logs" / "runs.txt") == ["run " + str(home / "py" / "synchronized_lights.py")
                                                  + " --file=song.mp3"]
    first = _lines(home / "logs" / "sudo.txt")[0]
    assert first.startswith("-E env PATH=" + env["PATH"])
    assert "LSP_ELEVATED=1" in first
    assert first.endswith("start_music_and_lights --file=song.mp3")
    # Only the first sudo call re-runs the script: no re-exec loop
    sudo_calls = _lines(home / "logs" / "sudo.txt")
    assert sum("start_music_and_lights" in c for c in sudo_calls) == 1


def test_no_reexec_when_already_elevated(home):
    home, env = home
    env["LSP_ELEVATED"] = "1"
    _start(home, env)
    _lines(home / "logs" / "runs.txt")
    sudo_calls = (home / "logs" / "sudo.txt").read_text().splitlines()
    assert not any("start_music_and_lights" in c for c in sudo_calls)
