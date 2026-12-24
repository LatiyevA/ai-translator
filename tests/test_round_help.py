"""Round 258: the help of a command has its options by subject, and an error does not begin with forty of them."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
from contextlib import redirect_stderr, redirect_stdout
from unittest import TestCase

from ai_translator.cli import main as cli


class HelpTests(TestCase):
    def run_cli(self, *arguments):
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output), self.assertRaises(SystemExit):
            cli(list(arguments))
        return output.getvalue()

    def test_options_stand_by_subject(self):
        text = self.run_cli("translate", "--help")
        titles = ["исходная книга:", "имена и термины:", "модель и качество:", "что взять:", "готовая книга:", "результат:", "ход работы:"]
        self.assertEqual([line for line in text.splitlines() if line in titles], titles)
        names = text.split("имена и термины:")[1].split("модель и качество:")[0]
        self.assertIn("--rename", names)
        self.assertNotIn("--batches", text)
        self.assertIn("--batches", self.run_cli("sample", "--help"))

    def test_an_error_is_short(self):
        lines = self.run_cli("translate", "книга.txt", "--parallel", "много").splitlines()
        self.assertEqual(lines[0], "использование: ai-translator translate [параметры] КНИГА")
        self.assertLessEqual(len(lines), 3)
