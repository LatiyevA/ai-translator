"""Round 31: a profile without a provider keeps the window's provider, and a trailing semicolon is not a variant."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
import os
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipIf
from unittest.mock import patch

from ai_translator.cli import main as cli
from ai_translator.config import load_config

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from ai_translator import desktop_dialogs
    from ai_translator.desktop import QApplication, QSettings, Window
    from PySide6.QtCore import QCoreApplication, QEvent
except ImportError:
    if os.environ.get("AI_TRANSLATOR_REQUIRE_QT") == "1":
        raise
    QApplication = None

PROFILE = 'style = "кратко"\n[edit]\nmodel = "opus"\n'


class ProfileTests(TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory())).resolve()

    def test_a_profile_without_a_provider_runs_with_the_current_one(self):
        profile = self.directory / "p.toml"
        profile.write_text(PROFILE, encoding="utf-8")
        settings = load_config(profile, None, current="claude-code")
        self.assertEqual(settings.provider, "claude-code")
        self.assertEqual([model.name for model in settings.models.values()], ["haiku", "sonnet", "opus", "sonnet"])

    def test_a_profile_with_a_provider_keeps_it(self):
        profile = self.directory / "p.toml"
        profile.write_text('provider = "codex"\n' + PROFILE, encoding="utf-8")
        self.assertEqual(load_config(profile, None, current="claude-code").provider, "codex")


@skipIf(QApplication is None, "PySide6 не установлен")
class DesktopTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory())).resolve()

    def window(self):
        prefs = QSettings(str(self.directory / "desktop.ini"), QSettings.Format.IniFormat)
        with patch("ai_translator.desktop.QSettings", return_value=prefs):
            window = Window()
        self.addCleanup(self._close, window)
        return window

    @staticmethod
    def _close(window):
        window.close()
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_loading_a_profile_without_a_provider_keeps_the_window_on_its_provider(self):
        window = self.window()
        window.provider.setCurrentIndex(window.provider.findData("claude-code"))
        profile = self.directory / "p.toml"
        profile.write_text(PROFILE, encoding="utf-8")
        window._load_profile(profile)
        self.assertEqual(window.provider.currentData(), "claude-code")
        self.assertEqual([model.currentText() for model, _ in window.models], ["haiku", "sonnet", "opus", "sonnet"])

    def test_a_trailing_semicolon_does_not_add_an_empty_variant(self):
        dialog = desktop_dialogs.GlossaryDialog(None, None)
        self.addCleanup(dialog.deleteLater)
        dialog._add_row("林凡", "Линь Фань", "Линь Фань;Линя Фаня;", True, aliases="林帆; ")
        self.assertEqual(json.loads(dialog._content()),
                         {"林凡": {"ru": "Линь Фань", "forms": ["Линь Фань", "Линя Фаня"], "aliases": ["林帆"]}})


class RetryFlagTests(TestCase):
    def test_retrying_kept_drafts_without_editing_is_refused(self):
        directory = Path(self.enterContext(TemporaryDirectory())).resolve()
        book = directory / "book.txt"
        book.write_text("哈利推开门。\n", encoding="utf-8")
        for command in (["translate"], ["inspect", "--list-chapters"]):
            with self.subTest(command=command):
                stderr = io.StringIO()
                with redirect_stdout(io.StringIO()), redirect_stderr(stderr):
                    status = cli([*command, "--retry-kept-drafts", str(book)])
                self.assertNotEqual(status, 0)
                self.assertIn("--retry-kept-drafts применяется вместе с --edit.", stderr.getvalue())
