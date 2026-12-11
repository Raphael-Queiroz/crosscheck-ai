"""Stand-in PDF readers for the T-033 tests; imported by the spawned child process.

Kept free of app and test imports so the child starts quickly.
"""

import os
import time

PID_FILE_ENV = "CROSSCHECK_TEST_READER_PID_FILE"
SLOW_READER_SECONDS = 60


def slow_reader(*args, **kwargs):
    """Records the process it runs in, then reads 'forever' (a slow-parse fixture, R-SBX-06)."""
    pid_file = os.environ.get(PID_FILE_ENV)
    if pid_file:
        with open(pid_file, "w", encoding="ascii") as handle:
            handle.write(str(os.getpid()))
    time.sleep(SLOW_READER_SECONDS)
