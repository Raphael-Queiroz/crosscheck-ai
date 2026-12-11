"""Lightweight stand-in PDF readers for implementer child-process tests (T-033).

Kept free of app and test imports so the spawned child process starts quickly.
"""

import os
import time


def crashing_reader(*args, **kwargs):
    """Terminates the child immediately without writing to the pipe."""
    os._exit(1)


def raising_reader(*args, **kwargs):
    """Raises an unhandled exception inside the child process."""
    raise RuntimeError("boom inside child reader")


def bad_return_reader(*args, **kwargs):
    """Returns an unexpected non-protocol value."""
    return "unexpected-result"


def lingering_reader(*args, **kwargs):
    """Marks readiness in a file, then sleeps for a short bounded duration."""
    marker = os.environ.get("CROSSCHECK_TEST_EXTRA_MARKER")
    if marker:
        with open(marker, "w", encoding="ascii") as handle:
            handle.write(str(os.getpid()))
    time.sleep(2.0)
    return ("ok", 1, 10, True)
