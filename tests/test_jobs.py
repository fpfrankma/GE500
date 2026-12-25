"""The one-collect-at-a-time lock."""

from __future__ import annotations

import subprocess
import sys
import threading
import time

import pytest

from ge500.jobs import collect_lock

HOLDER = """
import sys, time
from pathlib import Path
from ge500.jobs import collect_lock
with collect_lock(Path(sys.argv[1])):
    print("held", flush=True)
    time.sleep(60)
"""


def test_a_running_collect_blocks_a_killed_one_does_not(tmp_path):
    other = subprocess.Popen([sys.executable, "-c", HOLDER, str(tmp_path)], stdout=subprocess.PIPE, text=True)
    try:
        assert other.stdout.readline().strip() == "held"
        with pytest.raises(RuntimeError, match="another collect is running"):
            with collect_lock(tmp_path):
                pass
    finally:
        other.kill()                                 # no clean-up of its own, like a power cut
        other.wait()
    assert (tmp_path / "collect.lock").exists()
    with collect_lock(tmp_path, wait_seconds=5):
        pass


def test_the_age_of_the_file_means_nothing(tmp_path):
    """A run of more than three hours used to get a second one beside it."""
    import os
    with collect_lock(tmp_path):
        os.utime(tmp_path / "collect.lock", (time.time() - 9 * 3600,) * 2)
        with pytest.raises(RuntimeError):
            with collect_lock(tmp_path):
                pass


def test_waiting_for_the_other_one(tmp_path):
    entered, leave = threading.Event(), threading.Event()

    def first():
        with collect_lock(tmp_path):
            entered.set()
            leave.wait(10)
    t = threading.Thread(target=first)
    t.start()
    entered.wait(10)
    threading.Timer(0.3, leave.set).start()
    with collect_lock(tmp_path, wait_seconds=20):
        assert leave.is_set()
    t.join()
