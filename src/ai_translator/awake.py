"""Keeps an idle computer from falling asleep in the middle of a long translation."""

import os
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager

ALLOW_SLEEP_ENV = "AI_TRANSLATOR_ALLOW_SLEEP"
_CONTINUOUS, _SYSTEM_REQUIRED = 0x80000000, 0x00000001


@contextmanager
def awake() -> Iterator[None]:
    """The screen may still go dark, and a closed lid or the user's own «Sleep» works as always.

    Linux desktops have no common way to ask for this, so nothing happens there.
    """
    if os.environ.get(ALLOW_SLEEP_ENV):
        yield
    elif sys.platform == "darwin":
        try:
            # -w ends the helper even if this process is killed.
            helper = subprocess.Popen(["/usr/bin/caffeinate", "-i", "-w", str(os.getpid())], stdin=subprocess.DEVNULL,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            yield
            return
        try:
            yield
        finally:
            helper.terminate()
            helper.wait()
    elif sys.platform == "win32":
        import ctypes

        kernel = ctypes.WinDLL("kernel32")
        kernel.SetThreadExecutionState(ctypes.c_uint(_CONTINUOUS | _SYSTEM_REQUIRED))
        try:
            yield
        finally:
            kernel.SetThreadExecutionState(ctypes.c_uint(_CONTINUOUS))
    else:
        yield
