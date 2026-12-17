"""Keep a test run away from the user's own settings.

Every test module imports this first. The run then makes its cache key in a temporary folder that is removed at the
end, instead of creating or reading the real key in the user's settings folder. Programs the tests start inherit the
same key through the environment.
"""

import atexit
import faulthandler
import os
import shutil
import tempfile
from pathlib import Path

from ai_translator.seal import KEY_FILE_ENV

FOLDER = Path(tempfile.mkdtemp(prefix="ai-translator-tests-"))
atexit.register(shutil.rmtree, FOLDER, ignore_errors=True)
os.environ[KEY_FILE_ENV] = str(FOLDER / "cache-key")

# A crash inside Qt ends the process with no Python traceback; this prints where every thread was.
faulthandler.enable()
