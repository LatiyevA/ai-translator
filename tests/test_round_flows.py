"""Regression tests for the window and command flows of the December 16 review round."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
import os
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from unittest import TestCase, skipIf
from unittest.mock import patch

from ai_translator.cli import _json_events_requested
from ai_translator.cli import main as cli
from ai_translator.config import parse_config
from ai_translator.txt_reading import read_txt_document

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from ai_translator.desktop import QApplication, QSettings, Window
    from ai_translator.desktop_panels import TxtMapEditor
    from PySide6.QtCore import QCoreApplication, QEvent, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QMessageBox
except ImportError:
    if os.environ.get("AI_TRANSLATOR_REQUIRE_QT") == "1":
        raise
    QApplication = None


def run_cli(*args):
    stdout, stderr = io.StringIO(), io.StringIO()
    with redirect_stdout(stdout), redirect_stderr(stderr):
        try:
            status = cli(list(map(str, args)))
        except SystemExit as exit_:
            status = exit_.code
    return status, stdout.getvalue(), stderr.getvalue()


class CommandFlowTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.source = self.directory / "book.txt"
        self.source.write_text("第一章\n她轻轻地推开门。\n", encoding="utf-8")

    def test_an_abbreviated_json_events_flag_still_reports_usage_errors_as_events(self):
        self.assertTrue(_json_events_requested(["inspect", "--json", "book.txt"]))
        self.assertFalse(_json_events_requested(["inspect", "--", "--json"]))
        status, stdout, _ = run_cli("inspect", "--json", "--chapter", "x", self.source)
        self.assertEqual(status, 2)
        self.assertEqual(json.loads(stdout.splitlines()[-1])["event"], "usage_error")

    def test_txt_only_options_on_another_format_are_usage_errors(self):
        book = self.directory / "book.fb2"
        book.write_text('<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0"/>', encoding="utf-8")
        for option in ("--encoding=gbk", f"--txt-map={self.directory / 'map.json'}"):
            with self.subTest(option=option):
                status, stdout, _ = run_cli("inspect", "--json-events", option, book)
                self.assertEqual(status, 2)
                self.assertEqual(json.loads(stdout.splitlines()[-1])["event"], "usage_error")

    def test_a_cache_in_a_missing_folder_is_a_usage_error(self):
        status, _, stderr = run_cli("inspect", self.source, "--state", self.directory / "нет" / "s.sqlite3")
        self.assertEqual(status, 2)
        self.assertIn("Папка для файла кеша не существует", stderr)
        self.assertNotIn(".lock", stderr)

    def test_a_zipped_fb2_needs_a_zipped_fb2_output(self):
        import zipfile
        source = self.directory / "book.fb2.zip"
        with zipfile.ZipFile(source, "w") as archive:
            archive.writestr("book.fb2", '<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0">'
                             '<body><section><p>她推开门。</p></section></body></FictionBook>')
        status, _, stderr = run_cli("translate", source, "-o", self.directory / "out.zip")
        self.assertEqual(status, 2)
        self.assertIn(".fb2.zip", stderr)

    def test_another_provider_from_the_command_line_drops_the_profile_models(self):
        profile = 'provider = "codex"\n[translate]\nmodel = "gpt-x"\nreasoning = "low"\n'
        self.assertEqual(parse_config(profile).models["translate"].name, "gpt-x")
        self.assertEqual(parse_config(profile, "codex").models["translate"].name, "gpt-x")
        self.assertNotEqual(parse_config(profile, "claude-code").models["translate"].name, "gpt-x")
        # Without a provider of its own the profile's models are meant for whichever provider is chosen.
        bare = '[translate]\nmodel = "my-model"\n'
        self.assertEqual(parse_config(bare, "claude-code").models["translate"].name, "my-model")

    def test_a_txt_map_survives_another_spelling_of_its_encoding(self):
        document = read_txt_document(self.source)
        path = self.directory / "map.json"
        path.write_text(document.map_content({1: "第一章"}), encoding="utf-8")
        self.assertEqual(read_txt_document(self.source, "utf-8").load_map(path), {1: "第一章"})
        gb = self.directory / "gb.txt"
        gb.write_bytes("第一章\n她推开门。\n".encode("gbk"))
        path.write_text(read_txt_document(gb, "gbk").map_content({1: "第一章"}), encoding="utf-8")
        self.assertEqual(read_txt_document(gb, "gb18030").load_map(path), {1: "第一章"})

    def test_the_extra_glossary_is_reported_as_a_glossary(self):
        source = self.directory / "plain.txt"
        source.write_text("Only English here.\n", encoding="utf-8")
        terms = self.directory / "terms.json"
        status, stdout, stderr = run_cli("translate", source, "--json-events", "--no-auto-glossary",
                                         "--save-glossary", terms, "--state", self.directory / "s.sqlite3")
        self.assertEqual(status, 0, stderr)
        outputs = [event for line in stdout.splitlines() if (event := json.loads(line))["event"] == "output"]
        self.assertEqual([event["role"] for event in outputs], ["glossary"])


@skipIf(QApplication is None, "Нужен Qt для десктопных тестов")
class WindowFlowTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name).resolve()
        prefs = QSettings(str(self.directory / "desktop.ini"), QSettings.Format.IniFormat)
        with patch("ai_translator.desktop.QSettings", return_value=prefs):
            self.window = Window()
        self.window.show()
        self.addCleanup(self._close)
        self.source = self.directory / "book.txt"
        self.source.write_text("第一章\n她轻轻地推开门。\n第二章\n他看着窗外的雨。\n", encoding="utf-8")

    def _close(self):
        window = self.window
        if window.process is not None:
            window.cancel()
            self._until(lambda: window.process is None)
        window.close()
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def _until(self, condition, timeout=20):
        deadline = monotonic() + timeout
        while not condition() and monotonic() < deadline:
            QTest.qWait(20)
        self.assertTrue(condition(), self.window.log.toPlainText())

    def test_a_failed_map_save_keeps_the_editor_and_its_boundaries(self):
        document = read_txt_document(self.source)
        calls = []

        def save(anchors):
            calls.append(anchors)
            if len(calls) == 1:
                raise ValueError("Для карты TXT укажите путь с расширением .json.")
            return None if len(calls) == 2 else self.directory / "map.json"

        editor = TxtMapEditor(document, {}, self.window, source=self.source, save=save)
        editor.anchors[3] = "第二章"
        editor.accept()
        self.assertFalse(editor.result())
        self.assertIn(".json", editor.error.text())
        editor.accept()  # the file dialog was cancelled
        self.assertIsNone(editor.saved_path)
        editor.accept()
        self.assertEqual(editor.saved_path, self.directory / "map.json")
        self.assertEqual(calls[-1], {3: "第二章"})

    def test_closing_the_map_editor_with_changes_asks_first(self):
        editor = TxtMapEditor(read_txt_document(self.source), {}, self.window, source=self.source)
        editor.show()
        editor.anchors[3] = "第二章"

        def answer():
            question = self.app.activeModalWidget()
            if isinstance(question, QMessageBox):
                question.button(QMessageBox.StandardButton.Cancel).click()

        QTimer.singleShot(0, answer)
        editor.reject()
        self.assertTrue(editor.isVisible())
        editor.anchors = dict(editor.initial)
        editor.reject()
        self.assertFalse(editor.isVisible())

    def test_a_bare_output_name_goes_beside_the_book(self):
        window = self.window
        window.source.setText(str(self.source))
        window.operation.setCurrentIndex(window.operation.findData("translate"))
        window.output.setText("перевод.ru.txt")
        window.cache.setText("кеш.sqlite3")
        with patch.object(window, "_profile_text", side_effect=ValueError("stop")):
            window.start("translate")
        self.assertEqual(Path(window.output.text()), self.source.parent / "перевод.ru.txt")
        self.assertEqual(Path(window.cache.text()), self.source.parent / "кеш.sqlite3")

    def test_a_malformed_chapter_list_is_not_applied(self):
        window = self.window
        window.job_matches_source = True
        before = (window.chapter_entries, window.chapter_revision)
        with self.assertRaises(TypeError):
            window._handle_event({"event": "chapters", "message": "", "chapters": [{"number": 1, "title": "x"}],
                                  "revision": "r"}, "")
        self.assertEqual((window.chapter_entries, window.chapter_revision), before)

    def test_the_context_lengths_are_shown_and_follow_a_loaded_profile(self):
        window = self.window
        profile = self.directory / "profile.toml"
        profile.write_text('provider = "codex"\npreceding_chars = 1500\nfollowing_chars = 100\n', encoding="utf-8")
        window._load_profile(profile)
        self.assertEqual((window.context_before.value(), window.context_after.value()), (1500, 100))
        window.context_before.setValue(700)
        window.context_after.setValue(400)
        self.assertNotIn("preceding_chars", window._profile_text())
