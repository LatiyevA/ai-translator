"""Help texts: the desktop launcher speaks Russian, and the command help names defaults and requirements."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
from contextlib import redirect_stderr, redirect_stdout
from unittest import TestCase

from ai_translator.cli import main as cli


def output(main, *args) -> str:
    stdout, stderr = io.StringIO(), io.StringIO()
    with redirect_stdout(stdout), redirect_stderr(stderr):
        try:
            main(list(args))
        except SystemExit:
            pass
    return stdout.getvalue() + stderr.getvalue()


class HelpTextTests(TestCase):
    def test_the_desktop_help_is_russian(self):
        try:
            from ai_translator.desktop import main as desktop
        except ImportError:
            self.skipTest("Нужен Qt")
        text = output(desktop, "--help")
        self.assertIn("использование: ai-translator-desktop", text)
        self.assertIn("КНИГА", text)
        self.assertNotIn("usage:", text)
        self.assertIn("ошибка", output(desktop, "a", "b"))

    def test_the_command_help_names_defaults_and_requirements(self):
        self.assertIn("по умолчанию codex", output(cli, "doctor", "--help"))
        translate = " ".join(output(cli, "translate", "--help").split())
        self.assertIn("сохранён черновик. Требуется --edit.", translate)
        self.assertIn("Можно повторить.", translate)
        inspect = " ".join(output(cli, "inspect", "--help").split())
        self.assertIn("(по умолчанию translate)", inspect)
        self.assertIn("пакетов взять для пробы по пакетам (по умолчанию 1)", inspect)
