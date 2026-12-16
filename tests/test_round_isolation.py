import _isolation  # noqa: F401  # keeps the run away from the real cache key
import os
import subprocess
import sys
from pathlib import Path
from unittest import TestCase, main

from ai_translator import seal


class IsolationTests(TestCase):
    def test_the_run_uses_a_temporary_cache_key(self):
        path = seal.key_path()
        self.assertTrue(path.is_relative_to(_isolation.FOLDER))

    def test_programs_started_by_the_tests_use_the_same_key(self):
        code = "from ai_translator import seal; print(seal.key_path())"
        result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True, env=os.environ.copy())
        self.assertEqual(Path(result.stdout.strip()), seal.key_path())


if __name__ == "__main__":
    main()
