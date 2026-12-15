"""py/show_lock.py: one show per Pi, whoever starts it (two shows at once, 2026-12-14)."""
import os
import subprocess
import sys
import time

import pytest

import show_lock

pytestmark = pytest.mark.unit


def lock_path(tmp_path):
    return str(tmp_path / "logs" / show_lock.LOCK_NAME)


def test_first_show_gets_the_lock_and_records_its_pid(tmp_path):
    lock = show_lock.ShowLock(lock_path(tmp_path))
    assert lock.acquire(wait=0) is True
    assert lock.held
    assert lock.holder() == os.getpid()
    lock.release()


def test_second_show_waits_then_gives_up(tmp_path):
    first = show_lock.ShowLock(lock_path(tmp_path))
    assert first.acquire(wait=0)
    second = show_lock.ShowLock(lock_path(tmp_path))
    started = time.monotonic()
    assert second.acquire(wait=0.3, poll=0.05) is False
    assert time.monotonic() - started >= 0.3
    assert not second.held
    first.release()


def test_lock_is_free_again_after_release(tmp_path):
    first = show_lock.ShowLock(lock_path(tmp_path))
    first.acquire(wait=0)
    first.release()
    second = show_lock.ShowLock(lock_path(tmp_path))
    assert second.acquire(wait=0) is True
    second.release()


def test_waiting_show_starts_once_the_old_one_lets_go(tmp_path):
    first = show_lock.ShowLock(lock_path(tmp_path))
    first.acquire(wait=0)
    second = show_lock.ShowLock(lock_path(tmp_path))
    polls = []

    def sleep(s):
        polls.append(s)
        if len(polls) == 3:
            first.release()     # the stopped show finished cleaning up

    assert second.acquire(wait=5, poll=0.01, sleep=sleep) is True
    assert len(polls) == 3
    second.release()


def test_lock_fd_is_not_inherited_by_children(tmp_path):
    lock = show_lock.ShowLock(lock_path(tmp_path))
    lock.acquire(wait=0)
    assert os.get_inheritable(lock._fd) is False
    lock.release()


def test_killed_show_releases_the_lock(tmp_path):
    # kill -9 included: the kernel drops a flock when the process dies
    path = lock_path(tmp_path)
    py_dir = os.path.join(os.path.dirname(__file__), os.pardir, "py")
    holder = subprocess.Popen(
        [sys.executable, "-c",
         "import sys, time; sys.path.insert(0, sys.argv[1]); import show_lock; "
         "assert show_lock.ShowLock(sys.argv[2]).acquire(wait=0); "
         "print('locked', flush=True); time.sleep(60)", py_dir, path],
        stdout=subprocess.PIPE, text=True)
    try:
        assert holder.stdout.readline().strip() == "locked"
        other = show_lock.ShowLock(path)
        assert other.acquire(wait=0) is False
        assert other.holder() == holder.pid
        holder.kill()
        holder.wait(5)
        assert other.acquire(wait=2, poll=0.05) is True
        other.release()
    finally:
        if holder.poll() is None:
            holder.kill()
            holder.wait(5)


def test_unopenable_lock_never_blocks_the_show(tmp_path, caplog):
    blocker = tmp_path / "logs"
    blocker.write_text("a file where the logs directory should be")
    lock = show_lock.ShowLock(str(blocker / show_lock.LOCK_NAME))
    assert lock.acquire(wait=0) is True
    assert "running without it" in caplog.text


def test_read_only_lock_file_still_locks(tmp_path):
    # Left root-owned (not writable by the show user) by an old root run
    path = lock_path(tmp_path)
    os.makedirs(os.path.dirname(path))
    with open(path, "w") as f:
        f.write("1\n")
    os.chmod(path, 0o444)
    first = show_lock.ShowLock(path)
    assert first.acquire(wait=0) is True
    second = show_lock.ShowLock(path)
    assert second.acquire(wait=0) is False
    first.release()
