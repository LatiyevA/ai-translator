"""Keep a test run away from the user's own settings.

Every test module imports this first. The run then makes its cache key in a temporary folder that is removed at the
end, instead of creating or reading the real key in the user's settings folder. Programs the tests start inherit the
same key through the environment.
"""

import atexit
import faulthandler
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from ai_translator.awake import ALLOW_SLEEP_ENV
from ai_translator.seal import KEY_FILE_ENV

FOLDER = Path(tempfile.mkdtemp(prefix="ai-translator-tests-"))
atexit.register(shutil.rmtree, FOLDER, ignore_errors=True)
os.environ[KEY_FILE_ENV] = str(FOLDER / "cache-key")
# Thousands of short runs need no helper that keeps the computer awake.
os.environ[ALLOW_SLEEP_ENV] = "1"

# A crash inside Qt ends the process with no Python traceback; this prints where every thread was.
faulthandler.enable()


# Qt prints an exception raised in a slot and goes on, so a broken button would pass every test that presses it.
_in_slots: list = []


def _remember(kind, error, trace) -> None:
    _in_slots.append((kind, error, trace))
    sys.__excepthook__(kind, error, trace)


def _stop_test(result: unittest.TestResult, test: unittest.TestCase) -> None:
    while _in_slots:
        result.addError(test, _in_slots.pop(0))
    _original_stop_test(result, test)


sys.excepthook = _remember
_original_stop_test = unittest.TestResult.stopTest
unittest.TestResult.stopTest = _stop_test  # type: ignore[method-assign]
