"""Round 188: in a terminal the progress keeps to one line."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
from contextlib import redirect_stderr, redirect_stdout
from unittest import TestCase
from unittest.mock import patch

from ai_translator import cli


class Terminal(io.StringIO):
    def isatty(self):
        return True


class ProgressLineTests(TestCase):
    def say(self, stream, *messages, columns=80):
        with redirect_stderr(stream), redirect_stdout(stream), \
                patch.object(cli.shutil, "get_terminal_size", lambda: type("Size", (), {"columns": columns})()):
            for message, passing in messages:
                cli._say(message, stream, passing=passing)
        self.assertEqual(cli._passing_width, 0)
        return stream.getvalue()

    def test_a_terminal_shows_the_latest_step(self):
        shown = self.say(Terminal(), ("Перевод 9/10 · осталось ≈ 1 мин", True), ("Перевод 10/10", True), ("Готово", False))
        self.assertEqual(shown, "\rПеревод 9/10 · осталось ≈ 1 мин\rПеревод 10/10" + " " * 18 + "\nГотово\n")

    def test_a_file_and_a_narrow_terminal_get_whole_lines(self):
        messages = ("Перевод 9/10", True), ("Перевод 10/10", True), ("Готово", False)
        plain = "Перевод 9/10\nПеревод 10/10\nГотово\n"
        self.assertEqual(self.say(io.StringIO(), *messages), plain)
        self.assertEqual(self.say(Terminal(), *messages, columns=10), plain)
