"""Command-line edges: symlink loops, the command placeholder, --json-events with a value."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
import os
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipIf

from ai_translator.cli import _json_events_requested
from ai_translator.cli import main as cli


def run_cli(*args):
    stdout, stderr = io.StringIO(), io.StringIO()
    with redirect_stdout(stdout), redirect_stderr(stderr):
        try:
            status = cli(list(map(str, args)))
        except SystemExit as exit_:
            status = exit_.code
    return status, stdout.getvalue(), stderr.getvalue()


class CommandLineEdgeTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.source = self.directory / "book.txt"
        self.source.write_text("第一章\n她轻轻地推开门。\n", encoding="utf-8")

    @skipIf(os.name == "nt", "Символические ссылки на Windows требуют прав")
    def test_a_symlink_loop_is_named_in_russian(self):
        loop = self.directory / "loop.sqlite"
        loop.symlink_to(loop.name)
        status, stdout, stderr = run_cli("translate", self.source, "--state", loop, "--json-events")
        self.assertEqual(status, 1)
        event = json.loads(stdout.splitlines()[-1])
        self.assertEqual(event["event"], "error")
        self.assertIn("циклическая символическая ссылка", event["message"])
        self.assertNotIn("internal", event)
        profile = self.directory / "profile.toml"
        profile.symlink_to(profile.name)
        status, stdout, _ = run_cli("inspect", self.source, "--config", profile, "--json-events")
        self.assertEqual(status, 1)
        self.assertIn("циклическая символическая ссылка", json.loads(stdout.splitlines()[-1])["message"])

    def test_the_command_placeholder_is_russian(self):
        for args in (("--json-event",), ("foo",)):
            with self.subTest(args=args):
                status, _, stderr = run_cli(*args)
                self.assertEqual(status, 2)
                self.assertIn("КОМАНДА", stderr)
                self.assertNotIn("command", stderr)

    def test_json_events_with_a_value_still_reports_the_usage_error_as_an_event(self):
        self.assertTrue(_json_events_requested(["inspect", "--json-events=yes", "book.txt"]))
        self.assertFalse(_json_events_requested(["inspect", "--jsonx=1"]))
        status, stdout, _ = run_cli("inspect", self.source, "--json-events=yes")
        self.assertEqual(status, 2)
        self.assertEqual(json.loads(stdout.splitlines()[-1])["event"], "usage_error")
