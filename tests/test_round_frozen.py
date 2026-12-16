"""Round 13: a packaged app can start provider CLIs, publish errors name the user's file, resumed runs estimate time."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import errno
import os
import stat
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

from ai_translator import cli, posix_job, provider, windows_job
from ai_translator.errors import os_error


class FrozenSupervisorTests(TestCase):
    def test_a_packaged_app_starts_the_supervisor_through_itself(self):
        with patch.object(sys, "frozen", True, create=True):
            self.assertEqual(posix_job._launcher("posix", Path("posix_job.py")),
                             [sys.executable, "--provider-supervisor", "posix"])
            self.assertEqual(windows_job._launcher("windows", Path("windows_job.py")),
                             [sys.executable, "--provider-supervisor", "windows"])
        self.assertEqual(posix_job._launcher("posix", Path("/x/posix_job.py")), [sys.executable, "-I", str(Path("/x/posix_job.py"))])

    def test_the_command_line_hands_the_supervisor_flag_to_the_right_module(self):
        with patch.object(posix_job, "main") as posix:
            self.assertEqual(cli.main(["--provider-supervisor", "posix", "3", "4", "codex"]), 0)
        posix.assert_called_once_with(["3", "4", "codex"])
        with patch.object(windows_job, "main", return_value=5) as windows:
            self.assertEqual(cli.main(["--provider-supervisor", "windows", "7", "rejected", "codex"]), 5)
        windows.assert_called_once_with(7, Path("rejected"), ["codex"])

    @skipUnless(os.name == "posix", "the POSIX supervisor")
    def test_a_provider_runs_when_the_app_itself_is_the_interpreter(self):
        with TemporaryDirectory() as folder:
            app = Path(folder) / "app"
            # A stand-in for a packaged app: its executable runs the desktop entry point, nothing else.
            app.write_text(f'#!/bin/sh\nexec "{sys.executable}" -c '
                           '"import sys; from ai_translator.desktop import main; sys.exit(main(sys.argv[1:]))" "$@"\n')
            app.chmod(app.stat().st_mode | stat.S_IEXEC)
            with patch.object(sys, "frozen", True, create=True), patch.object(sys, "executable", str(app)):
                result = provider._run_cli(["/bin/echo", "provider-ran"], provider="test", env=dict(os.environ),
                                           timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "provider-ran")


class PublishErrorTests(TestCase):
    def test_a_refused_replace_names_the_target_not_the_temporary_file(self):
        error = PermissionError(errno.EACCES, "Access is denied", "/books/.ai-translator-tmp-1", None, "/books/b.ru.txt")
        self.assertEqual(os_error(error), "нет доступа к файлу или папке: /books/b.ru.txt")
        self.assertTrue(os_error(FileNotFoundError(errno.ENOENT, "No such file", "/books/a.txt")).endswith("/books/a.txt"))
