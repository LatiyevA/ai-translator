"""Round 234: an idle computer stays awake while a book is translated."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import os
import subprocess
import sys
from unittest import TestCase, skipUnless
from unittest.mock import patch

from ai_translator.awake import ALLOW_SLEEP_ENV, awake


class AwakeTests(TestCase):
    def test_the_tests_and_the_user_can_switch_it_off(self):
        self.assertTrue(os.environ[ALLOW_SLEEP_ENV])
        with patch.object(subprocess, "Popen") as start, patch.object(sys, "platform", "darwin"), awake():
            start.assert_not_called()

    def test_macos_has_a_helper_that_ends_with_the_run(self):
        with patch.dict(os.environ, {ALLOW_SLEEP_ENV: ""}), patch.object(sys, "platform", "darwin"):
            with patch.object(subprocess, "Popen") as start:
                with self.assertRaises(KeyboardInterrupt), awake():
                    self.assertEqual(start.call_args.args[0], ["/usr/bin/caffeinate", "-i", "-w", str(os.getpid())])
                    start.return_value.terminate.assert_not_called()
                    raise KeyboardInterrupt
                start.return_value.terminate.assert_called_once()
            with patch.object(subprocess, "Popen", side_effect=FileNotFoundError), awake():
                pass

    @skipUnless(sys.platform in ("darwin", "win32"), "Только macOS и Windows")
    def test_the_real_system_accepts_the_request(self):
        with patch.dict(os.environ, {ALLOW_SLEEP_ENV: ""}), awake():
            pass
