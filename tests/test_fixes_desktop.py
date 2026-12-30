"""Regression tests for the desktop fixes from the QA report (D-*, R-1, R-2 and the desktop improvements)."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import codecs
import json
import os
import sys
import unicodedata
import warnings
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from unittest import TestCase, skipIf
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from ai_translator import desktop
    from ai_translator.desktop import PLAN_EMPTY, QApplication, QSettings, Window, history_time, install_qt_translations
    from ai_translator.desktop_dialogs import GlossaryDialog, SamplePreview, _confirm_replace, changes_html, sample_overview_html
    from ai_translator.desktop_panels import ChapterPicker, TxtMapEditor, encoding_label
    from ai_translator.txt_reading import read_txt_document
    from ai_translator.pipeline import SamplePair
    from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QMimeData, QPoint, QPointF, QTimer, Qt, QUrl
    from PySide6.QtGui import QDragEnterEvent, QDropEvent, QFontMetrics
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QDialogButtonBox, QDoubleSpinBox, QFileDialog, QMessageBox, QPushButton
except ImportError:
    if os.environ.get("AI_TRANSLATOR_REQUIRE_QT") == "1":
        raise
    QApplication = None


PANGRAM = "Съешь же ещё этих мягких французских булок, да выпей чаю."


def _worker(code: str):
    """A stand-in for the CLI worker: runs the given Python code instead of ai_translator.cli."""
    prelude = "import json, sys, time\nout = sys.stdout.buffer\n"
    return lambda args: (sys.executable, ["-c", prelude + code])


@skipIf(QApplication is None, "Нужен Qt для десктопных тестов")
class DesktopFixTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name).resolve()
        self.ini = self.directory / "desktop.ini"
        self.window = self._open_window()
        self.addCleanup(self._close_window)
        self.source = self.directory / "雨中的信.txt"
        self.source.write_text("她轻轻地推开门。\n", encoding="utf-8")
        self.window.source.setText(str(self.source))

    def _open_window(self):
        prefs = QSettings(str(self.ini), QSettings.Format.IniFormat)
        with patch("ai_translator.desktop.QSettings", return_value=prefs):
            window = Window()
        window.show()
        return window

    def _close_window(self, window=None):
        window = window or self.window
        if window is None:
            return
        if window.process is not None:
            window.cancel()
            self._until(lambda: window.process is None)
        window.close()
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        if window is self.window:
            self.window = None

    def _until(self, condition, timeout=20):
        deadline = monotonic() + timeout
        while not condition() and monotonic() < deadline:
            QTest.qWait(20)
        self.assertTrue(condition(), self.window.log.toPlainText() if self.window else "")

    def _until_in_dialog(self, condition, timeout=20):
        """Wait the way a modal question does, in a nested event loop of its own.

        QTest.qWait also forces deferred deletes, which inside closeEvent can free the finished QProcess while
        Qt still uses it; a real dialog's loop never does that.
        """
        loop = QEventLoop()
        deadline = monotonic() + timeout
        timer = QTimer()
        timer.setInterval(20)
        timer.timeout.connect(lambda: loop.quit() if condition() or monotonic() >= deadline else None)
        timer.start()
        loop.exec()
        timer.stop()
        self.assertTrue(condition(), self.window.log.toPlainText() if self.window else "")

    def _run_fake(self, code: str, action="doctor"):
        with patch("ai_translator.desktop.worker_command", _worker(code)):
            self.window.start(action)
            self.assertIsNotNone(self.window.process)
            self._until(lambda: self.window.process is None)

    def _browse_button(self, label):
        buttons = [button for button in self.window.findChildren(QPushButton) if button.accessibleName() == f"Обзор: {label}"]
        self.assertEqual(len(buttons), 1)
        return buttons[0]

    # D-1
    def test_yes_after_the_worker_finished_closes_the_window_and_leaves_no_flag(self):
        window = self.window
        with patch("ai_translator.desktop.worker_command", _worker(
            'print(json.dumps({"event": "authentication_ok", "message": "ok"}), flush=True)\ntime.sleep(0.4)'
        )):
            window.start("doctor")
            self.assertIsNotNone(window.process)

            def answer_after_worker_exits(*args, **kwargs):
                self._until_in_dialog(lambda: window.process is None)
                return True

            with patch("ai_translator.desktop.confirm", side_effect=answer_after_worker_exits):
                self.assertTrue(window.close())
        self.assertFalse(window.isVisible())
        self.assertFalse(window.close_when_finished)

        window.show()
        self._run_fake('print(json.dumps({"event": "authentication_ok", "message": "ok"}), flush=True)')
        self.assertTrue(window.isVisible(), "A later run must not close the window by itself.")

    def test_no_keeps_the_window_and_a_stale_flag_is_reset_by_the_next_run(self):
        window = self.window
        with patch("ai_translator.desktop.worker_command", _worker("time.sleep(0.3)")):
            window.start("doctor")
            with patch("ai_translator.desktop.confirm", return_value=False):
                self.assertFalse(window.close())
            self.assertFalse(window.close_when_finished)
            self._until(lambda: window.process is None)
        self.assertTrue(window.isVisible())
        window.close_when_finished = True  # left over from an earlier session of the same window
        self._run_fake("pass")
        self.assertTrue(window.isVisible())

    def test_yes_while_the_worker_runs_stops_it_and_closes_afterwards(self):
        window = self.window
        with patch("ai_translator.desktop.worker_command", _worker("time.sleep(30)")):
            window.start("doctor")
            with patch("ai_translator.desktop.confirm", return_value=True):
                self.assertFalse(window.close())
            self.assertTrue(window.close_when_finished)
            self._until(lambda: window.process is None)
        self._until(lambda: not window.isVisible())

    # D-2
    def test_unexpected_json_lines_are_logged_and_the_real_error_survives(self):
        lines = ['123', '"text"', 'null', '[1, 2]', '{"event": "progress"}', '{"event": "chapters", "chapters": 5}',
                 '{"event": "error", "message": "Настоящая ошибка"}']
        self._run_fake(f"out.write({chr(10).join(lines) + chr(10)!r}.encode())\nout.flush()\nsys.exit(1)")
        self.assertEqual(self.window.status.text(), "Настоящая ошибка")
        log = self.window.log.toPlainText()
        for line in ("123", '"text"', "null", "[1, 2]", '{"event": "chapters", "chapters": 5}'):
            self.assertIn(line, log)
        self.assertTrue(self.window.run.isEnabled())
        self.assertTrue(self.window.options.isEnabled())

    def test_last_event_without_a_newline_is_still_read(self):
        self._run_fake('out.write(\'{"event": "error", "message": "Хвост без перевода строки"}\'.encode())\n'
                       'out.flush()\nsys.exit(1)')
        self.assertEqual(self.window.status.text(), "Хвост без перевода строки")

    def test_stderr_keeps_a_utf8_character_split_between_reads(self):
        data = "Ошибка провайдера".encode()
        self._run_fake(f"err = sys.stderr.buffer\nerr.write({data[:3]!r}); err.flush(); time.sleep(0.3)\n"
                       f"err.write({data[3:]!r} + b'\\n'); err.flush()")
        self.assertIn("Ошибка провайдера", self.window.log.toPlainText())
        self.assertNotIn("�", self.window.log.toPlainText())

    # D-3, DI-3
    def _drop(self, target, mime):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)  # PySide6 marks the only QDragEnterEvent constructor
            enter = QDragEnterEvent(QPoint(5, 5), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                                    Qt.KeyboardModifier.NoModifier)
        QCoreApplication.sendEvent(target, enter)
        drop = QDropEvent(QPointF(5, 5), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                          Qt.KeyboardModifier.NoModifier)
        QCoreApplication.sendEvent(target, drop)
        return enter, drop

    def _file_mime(self, path: Path) -> "QMimeData":
        mime = QMimeData()
        url = QUrl.fromLocalFile(str(path))
        mime.setUrls([url])
        mime.setText(url.toString())  # what Nautilus and Dolphin add next to the URL
        return mime

    def test_the_empty_log_says_how_to_begin(self):
        hint = self.window.log.placeholderText()
        named = [button.text() for button in (self.window.check_login, self.window.inspect)] + [desktop.OPERATIONS["sample"],
                                                                                                         desktop.BUDGET_FIELDS["--max-calls"]]
        for name in named:
            self.assertIn(f"«{name}»", hint)

    def test_file_dropped_on_a_text_field_opens_the_book_instead_of_inserting_its_uri(self):
        window = self.window
        book = self.directory / "другая книга.fb2"
        book.write_text("<FictionBook/>", encoding="utf-8")
        window.options.setCurrentIndex(1)
        for target in (window.source, window.fandom, window.style_edit.viewport()):
            window.source.clear()
            window.fandom.setText("Фэндом")
            self._drop(target, self._file_mime(book))
            self.assertEqual(window.source.text(), str(book))
            self.assertEqual(window.fandom.text(), "Фэндом")
            self.assertNotIn("file://", window.style_edit.toPlainText())
            self.assertEqual(window.options.currentIndex(), 0)

    def _volumes(self, count):
        volumes = [self.directory / f"том {number}.fb2" for number in range(1, count + 1)]
        for path in volumes:
            path.write_text("<FictionBook/>", encoding="utf-8")
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(path)) for path in volumes])
        return volumes, mime

    def _run_queue(self, code):
        started = []

        def worker(args):
            started.append(args)
            return _worker(code)(args)

        window = self.window
        with patch("ai_translator.desktop.worker_command", worker):
            window.start("translate")
            self.assertIsNotNone(window.process, window.status.text())
            self._until(lambda: window.process is None and "Очередь" in window.status.text())
        return [Path(args[-1]).name for args in started], started

    def test_several_dropped_books_are_translated_one_after_another(self):
        window = self.window
        volumes, mime = self._volumes(4)
        self._drop(window.source, mime)
        self.assertEqual((window.source.text(), window.queue), (str(volumes[0]), volumes[1:]))
        self.assertIn("том 2.fb2\nтом 3.fb2\nтом 4.fb2", window.queue_label.text())
        self.assertTrue(window.queue_label.isVisibleTo(window))
        glossary = self.directory / "имена.json"
        glossary.write_text("{}", encoding="utf-8")
        window.glossary.setText(str(glossary))
        series = self.directory / "серия.json"
        window.series.setText("серия.json")
        # The third book has its translation already, and nobody is there to answer a question about it.
        window._suggested_output(volumes[2], "translate", None).write_text("перевод", encoding="utf-8")
        budget = {"event": "request_budget", "message": "", "attempts": 1, "ceiling": 70}
        report = {"event": "proofreading", "message": "Вычитка: 3.", "doubts": 3}
        names, started = self._run_queue(f"print(json.dumps({budget!r}), flush=True)\nprint(json.dumps({report!r}), flush=True)")
        self.assertEqual(names, ["том 1.fb2", "том 2.fb2", "том 4.fb2"])
        self.assertTrue(all(f"--glossary={glossary}" in " ".join(map(str, args)) or str(glossary) in args for args in started))
        self.assertTrue(all(f"--series={series}" in args for args in started))
        self.assertNotIn("--max-total-calls", started[0])
        for args in started[1:]:
            self.assertEqual(args[args.index("--max-total-calls") + 1], "70")
        self.assertIn("Готовых книг: 4 из 4", window.status.text())
        self.assertIn("перевод уже есть", window.log.toPlainText())
        self.assertIn("стоит проверить:\nтом 1.fb2: 3\nтом 2.fb2: 3\nтом 4.fb2: 3\n", window.log.toPlainText())
        self.assertFalse(window.queue_label.isVisibleTo(window))

    def test_ready_wishes_are_added_to_the_style(self):
        window = self.window
        guide = (Path(__file__).parents[1] / "docs" / "configuration.md").read_text(encoding="utf-8")
        for name, wish in desktop.STYLES.items():
            self.assertIn(f"| {name} | {wish} |", guide)
        window.style_edit.setPlainText("Без сносок.")
        first, second = window.style_examples.menu().actions()[:2]
        for action in (first, second, first):
            action.trigger()
        wishes = list(desktop.STYLES.values())
        self.assertEqual(window._style_text(), f"Без сносок.\n{wishes[0]}\n{wishes[1]}")
        self.assertIn(wishes[1], window._profile_text())

    def test_several_books_chosen_in_the_dialog(self):
        window = self.window
        volumes, _ = self._volumes(2)
        with patch.object(QFileDialog, "getOpenFileNames", return_value=(list(map(str, volumes)), "")):
            window.source_browse.click()
        self.assertEqual((window.source.text(), window.queue), (str(volumes[0]), volumes[1:]))
        chapters = [self.directory / f"{number}.txt" for number in (1, 2)]
        with patch.object(QFileDialog, "getOpenFileNames", return_value=(list(map(str, chapters)), "")), \
                patch.object(window, "_join_chapters") as join:
            window.source_browse.click()
        join.assert_called_once_with(chapters)
        # A novel in TXT beside volumes in FB2 is a book of its own.
        self.assertFalse(window._are_chapters([*volumes, *chapters]))
        self.assertFalse(window._are_chapters(chapters[:1]))

    def test_a_failed_book_does_not_hold_the_queue_but_an_expired_login_does(self):
        window = self.window
        volumes, mime = self._volumes(2)
        self._drop(window.source, mime)
        names, _ = self._run_queue('print(json.dumps({"event": "error", "message": "Книга без текста."}), flush=True)\nsys.exit(1)')
        self.assertEqual(names, ["том 1.fb2", "том 2.fb2"])
        self.assertIn("Готовых книг: 0 из 2. Не переведены: том 1.fb2, том 2.fb2", window.status.text())
        for stop in ({"event": "authentication", "message": "Войдите."},
                     {"event": "error", "message": "Лимит.", "option": "--wait-for-limit"}):
            window.queue.clear()
            self._drop(window.source, mime)
            names, _ = self._run_queue(f"print(json.dumps({stop!r}), flush=True)\nsys.exit(4)")
            self.assertEqual((names, window.queue), (["том 1.fb2"], volumes[1:]))
            self.assertIn("Очередь ждёт, книг в ней: 1", window.status.text())
        window.queue_clear.click()
        self.assertEqual(window.queue, [])

    def test_the_next_volume_takes_the_file_of_names(self):
        volumes, _ = self._volumes(2)
        series = self.directory / "серия.json"
        self.window.source.setText(str(volumes[0]))
        self.assertEqual(self.window.series.text(), "")
        self.window.series.setText(str(series))
        with patch("ai_translator.desktop.worker_command", _worker("")):
            self.window.start("translate")
            self._until(lambda: self.window.process is None)
        self._close_window()
        self.window = window = self._open_window()
        # The first volume has not been finished yet, and there is no file.
        window.source.setText(str(volumes[1]))
        self.assertEqual(window.series.text(), "")
        series.write_text("{}", encoding="utf-8")
        for path, wanted in ((self.source, ""), (volumes[1], ""), (volumes[0], ""), (self.directory / "том 3.epub", str(series)),
                             (self.directory / "другой том 3.epub", "")):
            path.touch()
            window.source.setText(str(path))
            with self.subTest(path.name):
                self.assertEqual(window.series.text(), wanted)
        # A file that the user has taken off stays off.
        window.source.setText(str(self.directory / "том 3.epub"))
        window.series.clear()
        window.source.setText(str(self.source))
        window.source.setText(str(self.directory / "том 3.epub"))
        self.assertEqual(window.series.text(), "")

    def test_the_queue_outlives_the_window(self):
        volumes, mime = self._volumes(3)
        self._drop(self.window.source, mime)
        self._close_window()
        volumes[1].unlink()
        self.window = self._open_window()
        self.assertEqual(self.window.queue, volumes[2:])
        self.assertIn("в очереди книг: 1", self.window.status.text())
        self.assertTrue(self.window.queue_label.isVisibleTo(self.window))
        # A second window beside this one has a queue of its own.
        other = self._open_window()
        self.assertEqual(other.queue, [])
        self._close_window(other)
        self.window.queue_clear.click()
        self._close_window()
        self.window = self._open_window()
        self.assertEqual(self.window.queue, [])

    def test_a_book_dropped_during_a_translation_waits_for_it(self):
        window = self.window
        volumes, mime = self._volumes(2)
        with patch("ai_translator.desktop.worker_command", _worker("time.sleep(0.5)")):
            window.start("translate")
            self._drop(window.source, mime)
            self.assertEqual((window.source.text(), window.queue), (str(self.source), volumes))
            window.cancel()
            self._until(lambda: window.process is None)
        self.assertEqual(window.queue, volumes)
        self.assertIn("Очередь ждёт", window.status.text())

    def test_dropping_an_unsupported_file_explains_why(self):
        other = self.directory / "notes.djvu"
        other.write_bytes(b"%PDF")
        self._drop(self.window.source, self._file_mime(other))
        self.assertEqual(self.window.source.text(), str(self.source))
        self.assertIn("Преобразуйте DJVU в EPUB", self.window.status.text())

    # D-4, DI-4
    def test_browse_starts_in_the_book_folder_instead_of_the_placeholder_text(self):
        calls = []

        def remember(_parent, _caption, directory, *_args, **_kwargs):
            calls.append(directory)
            return "", ""

        with patch.object(QFileDialog, "getOpenFileName", side_effect=remember), \
                patch.object(QFileDialog, "getSaveFileName", side_effect=remember):
            self._browse_button("Файл кеша").click()
            self._browse_button("Карта TXT").click()
            self._browse_button("Готовый глоссарий").click()
        self.assertEqual(calls, [str(self.directory)] * 3)

    def test_cache_can_be_created_with_a_save_dialog_and_gets_an_extension(self):
        new_cache = self.directory / "новый кеш"
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(new_cache), "")) as dialog:
            self._browse_button("Файл кеша").click()
        self.assertEqual(self.window.cache.text(), str(new_cache) + ".sqlite3")
        self.assertEqual(dialog.call_args.kwargs["options"], QFileDialog.Option.DontConfirmOverwrite)

    # D-5
    def test_zipped_fb2_is_a_book(self):
        book = self.directory / "книга.fb2.zip"
        book.write_bytes(b"PK")
        self.window.source.setText(str(book))
        self.assertTrue(self.window.run.isEnabled())
        self.assertTrue(self.window.inspect.isEnabled())
        self.assertIn("*.fb2.zip", desktop.FORMATS)
        self.assertFalse(desktop.is_book(self.directory / "архив.zip"))

    def test_loaded_profile_keeps_context_lengths(self):
        profile = self.directory / "profile.toml"
        profile.write_text('provider = "codex"\npreceding_chars = 1200\nfollowing_chars = 0\n', encoding="utf-8")
        self.window._load_profile(profile)
        settings = desktop.parse_config(self.window._profile_text())
        self.assertEqual((settings.preceding_chars, settings.following_chars), (1200, 0))
        self._close_window()
        self.window = self._open_window()
        settings = desktop.parse_config(self.window._profile_text())
        self.assertEqual((settings.preceding_chars, settings.following_chars), (1200, 0))

    def test_term_button_stays_disabled_while_a_run_is_going(self):
        window = self.window
        pairs = [SamplePair("春雨来了。", "Весенний дождь.", None, None, None),
                 SamplePair("妙丽推开门。", "Гермиона открыла дверь.", None, None, None)]
        window.preview.set_pairs(self.directory / "sample.txt", pairs, {"赫敏": {"ru": "Гермиона", "aliases": ["妙丽"], "forms": []}})
        with patch("ai_translator.desktop.worker_command", _worker("time.sleep(30)")):
            window.start("doctor")
            window.preview.next.click()
            self.assertEqual(window.preview.position.value(), 2)
            self.assertFalse(window.preview.term.isEnabled())
            window.cancel()
            self._until(lambda: window.process is None)
        self.assertTrue(window.preview.term.isEnabled())

    # D-6, DI-8
    def test_window_fits_a_768_pixel_screen_at_150_percent(self):
        # A 1366 x 768 screen at 150 % is about 910 x 512 logical pixels; less a taskbar (Windows, Linux)
        # or the menu bar (macOS) that leaves about 480 or 487 pixels of height.
        height = 487 if sys.platform == "darwin" else 480
        hint = self.window.minimumSizeHint()
        self.assertLessEqual(self.window.minimumSize().height(), height, self._widest("height"))
        self.assertLessEqual(hint.height(), height, self._widest("height"))
        # The width comes from Russian labels, so 910 px holds for the Linux test font, where this pangram
        # is 370 px wide, and scales with it elsewhere: offscreen Qt on Windows draws Cyrillic much wider.
        pangram = QFontMetrics(self.window.font()).horizontalAdvance(PANGRAM)
        self.assertLessEqual(hint.width(), 910 * max(pangram, 370) // 370,
                             f"pangram {pangram} px; " + self._widest("width"))

    def _widest(self, side: str) -> str:
        """The chain of widgets that sets the window's minimum size, for a failure message."""
        from PySide6.QtWidgets import QWidget

        parts, widget = [], self.window
        while True:
            children = [child for child in widget.findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly)
                        if child.isVisibleTo(self.window)]
            if not children:
                break
            widget = max(children, key=lambda child: getattr(child.minimumSizeHint(), side)())
            label = widget.text() if hasattr(widget, "text") and callable(widget.text) else ""
            parts.append(f"{type(widget).__name__}({widget.objectName()!r}, {label[:20]!r})"
                         f"={getattr(widget.minimumSizeHint(), side)()}")
        return f"style {self.app.style().name()}: " + " > ".join(parts)

    def test_geometry_splitter_and_tab_are_restored(self):
        hint = self.window.minimumSizeHint()
        self.window.resize(max(700, hint.width()), max(500, hint.height()))
        size = (self.window.width(), self.window.height())
        self.window.options.setCurrentIndex(1)
        self.window.splitter.setSizes([300, 500])
        sizes = self.window.splitter.sizes()
        self._close_window()
        self.window = self._open_window()
        self.assertEqual((self.window.width(), self.window.height()), size)
        self.assertEqual(self.window.options.currentIndex(), 1)
        self.assertEqual(self.window.splitter.sizes(), sizes)

    def test_the_least_width_does_not_depend_on_a_chosen_book(self):
        """Large letters, as on Windows, make every row count."""
        plain = self.app.font()
        large = self.app.font()
        large.setPointSizeF(plain.pointSizeF() * 2)
        self.addCleanup(self.app.setFont, plain)
        self._close_window()
        self.app.setFont(large)
        self.window = self._open_window()
        self.app.processEvents()
        empty = self.window.results.minimumSizeHint().width()
        self.window.source.setText(str(self.source))
        self.app.processEvents()
        self.assertEqual(self.window.results.minimumSizeHint().width(), empty)

    # D-7
    def test_new_book_shows_the_empty_plan_not_a_stale_one(self):
        window = self.window
        window.plan_text = "Перевести · вся книга"
        window.plan_inputs = []
        window.plan_summary.setPlainText(window.plan_text)
        other = self.directory / "вторая.txt"
        other.write_text("他看见窗外的雨。\n", encoding="utf-8")
        window.source.setText(str(other))
        self.assertEqual(window.plan_summary.toPlainText(), PLAN_EMPTY)

    # D-8
    def test_browse_buttons_and_limit_mode_have_distinct_accessible_names(self):
        names = [button.accessibleName() for button in self.window.findChildren(QPushButton) if button.text() == "Обзор…"]
        self.assertEqual(len(names), 10)  # book, ready translation, output, cover, list of fixes, glossary, glossary export, series, cache and TXT map
        self.assertEqual(len(set(names)), len(names))
        self.assertTrue(all(name.startswith("Обзор: ") for name in names))
        self.assertEqual(self.window.total_budget_mode.accessibleName(), "Режим общего лимита запросов")

    # D-9, DI-5
    def test_invalid_saved_timeout_is_replaced_and_cannot_be_typed(self):
        self._close_window()
        prefs = QSettings(str(self.ini), QSettings.Format.IniFormat)
        prefs.setValue("timeout", "abc")
        prefs.sync()
        self.window = self._open_window()
        timeout = self.window.timeout
        self.assertIsInstance(timeout, QDoubleSpinBox)
        self.assertEqual(timeout.value(), 300)
        self.assertEqual(timeout.suffix(), " с")
        timeout.lineEdit().selectAll()
        QTest.keyClicks(timeout.lineEdit(), "abc")
        self.assertEqual(timeout.value(), 300)
        self.assertIn("timeout = 300", self.window._profile_text())
        timeout.setValue(45)
        self._close_window()
        self.window = self._open_window()
        self.assertEqual(self.window.timeout.value(), 45)
        self.assertIn("timeout = 45\n", self.window._profile_text())

    # R-1
    def test_qt_standard_buttons_are_russian(self):
        installed = install_qt_translations(self.app)
        if installed:
            self.addCleanup(lambda: self.app.removeTranslator(desktop._TRANSLATORS.pop()))
            standard = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
            self.addCleanup(standard.deleteLater)
            self.assertEqual(standard.button(QDialogButtonBox.StandardButton.Cancel).text(), "Отмена")
        picker = ChapterPicker([{"number": 1, "title": "Глава", "units": 1}], {1}, self.window)
        self.addCleanup(picker.deleteLater)
        box = picker.findChild(QDialogButtonBox)
        self.assertEqual(box.button(QDialogButtonBox.StandardButton.Cancel).text(), "Отмена")
        seen = []

        def inspect(dialog):
            seen.extend(button.text() for button in dialog.buttons())
            return QMessageBox.StandardButton.Cancel.value

        with patch.object(QMessageBox, "exec", inspect):
            self.assertFalse(_confirm_replace(self.window, "Заменить файлы?", "a.txt"))
        self.assertCountEqual(seen, ["Заменить", "Отмена"])

    def test_txt_encoding_is_shown_in_human_terms(self):
        plain = self.directory / "plain.txt"
        plain.write_text("第一章\n她\n", encoding="utf-8")
        with_bom = self.directory / "bom.txt"
        with_bom.write_bytes(codecs.BOM_UTF8 + "第一章\n".encode())
        self.assertEqual(encoding_label("utf-8-sig", plain), "UTF-8")
        self.assertEqual(encoding_label("utf-8-sig", with_bom), "UTF-8 с BOM")
        self.assertTrue(encoding_label("cp950").startswith("Big5"))
        self.assertTrue(encoding_label("GB18030").startswith("GB18030"))
        editor = TxtMapEditor(read_txt_document(plain), {}, self.window, source=plain)
        self.addCleanup(editor.deleteLater)
        self.assertIn("кодировка UTF-8", editor.count.text())
        self.assertNotIn("utf-8-sig", editor.count.text())

    # R-2
    def test_history_time_is_local_and_short(self):
        moment = "2026-12-15T06:36:46.581+00:00"
        local = datetime(2026, 12, 15, 6, 36, 46, tzinfo=timezone.utc).astimezone()
        expected = f"{local.day} {desktop.MONTHS[local.month - 1]}, {local:%H:%M}"
        self.assertEqual(history_time(moment, now=datetime(2026, 12, 20)), expected)
        self.assertTrue(history_time(moment, now=datetime(2027, 1, 2)).endswith(f"2026, {local:%H:%M}"))
        self.assertEqual(history_time(None), "время неизвестно")

    def test_recent_runs_show_local_time_and_can_drop_one_record(self):
        window = self.window
        profile = window._profile_text()
        first, second = self.directory / "1.ru.txt", self.directory / "2.ru.txt"
        window._remember_last_run("translate", self.source, first, profile)
        window._remember_last_run("translate", self.source, second, profile)
        texts = []

        def inspect_and_remove():
            dialog = self.app.activeModalWidget()
            entries = dialog.findChild(desktop.QListWidget)
            texts.extend(entries.item(row).text() for row in range(entries.count()))
            entries.setCurrentRow(0)
            next(button for button in dialog.findChildren(QPushButton) if button.text() == "Удалить из списка").click()
            texts.append(entries.count())
            dialog.reject()

        QTimer.singleShot(0, inspect_and_remove)
        window._show_history()
        self.assertEqual(texts[-1], 1)
        self.assertFalse(any("+00:00" in text or "T" in text.split("\n")[0].split(" · ")[-1] for text in texts[:-1]))
        self.assertEqual([Path(record["output"]) for record in window._history()], [first])

    def test_clearing_recent_runs_asks_first(self):
        window = self.window
        window._remember_last_run("translate", self.source, self.directory / "1.ru.txt", window._profile_text())
        with patch.object(Window, "_confirm_forget", return_value=False):
            window.forget_run.click()
        self.assertEqual(len(window._history()), 1)
        with patch.object(Window, "_confirm_forget", return_value=True):
            window.forget_run.click()
        self.assertEqual(window._history(), [])

    # DI-9
    def test_journal_keeps_earlier_runs_under_headings(self):
        self._run_fake('print("первый запуск", flush=True)')
        self._run_fake('print("второй запуск", flush=True)')
        # On macOS Qt passes the stand-in worker's code in decomposed form, so й arrives as и + breve.
        log = unicodedata.normalize("NFC", self.window.log.toPlainText())
        self.assertIn("первый запуск", log)
        self.assertIn("второй запуск", log)
        self.assertEqual(log.count("── Проверка входа ·"), 2)

    # DI-6, DI-7
    def test_progress_bar_shows_step_elapsed_time_and_estimate(self):
        window = self.window
        window.job_started = monotonic() - 65
        window._show_progress(1, 12, "Перевод 1/12", "Перевод")
        self.assertTrue(window.progress.isTextVisible())
        self.assertTrue(window.progress.format().startswith("Перевод 1/12 · 1:0"))
        window.pace.stages[("Перевод", 12)] = (1, monotonic() - 20, [])
        window._show_progress(3, 12, "Перевод 3/12", "Перевод")
        self.assertIn("осталось ≈", window.progress.format())
        self.assertEqual(window.progress.maximum(), 12)
        self.assertEqual(window.progress.value(), 2)
        # Parallel chapters interleave stages; switching to another stage and back keeps the estimate.
        window._show_progress(1, 12, "Редактура 1/12", "Редактура")
        window._show_progress(4, 12, "Перевод 4/12", "Перевод")
        self.assertIn("осталось ≈", window.progress.format())

    def test_a_resumed_run_estimates_from_batches_that_did_work(self):
        window = self.window
        clock = [1000.0]
        with patch.object(desktop, "monotonic", lambda: clock[0]):
            window.job_started = clock[0]
            # Fifteen batches come from the cache at once, then each new one takes 60 s.
            for step in range(1, 16):
                window._show_progress(step, 20, f"Перевод {step}/20", "Перевод")
                clock[0] += 0.01
            self.assertNotIn("осталось", window.progress.format())
            for step in (16, 17):
                clock[0] += 60
                window._show_progress(step, 20, f"Перевод {step}/20", "Перевод")
        # Four batches are left, about four minutes, not the seconds the cached batches would suggest.
        self.assertIn("осталось ≈ 4:00", window.progress.format())

    def test_keyboard_shortcuts_run_the_main_actions(self):
        window = self.window
        window.activateWindow()
        self.assertTrue(QTest.qWaitForWindowActive(window))
        with patch.object(window, "start") as start:
            QTest.keyClick(window, Qt.Key.Key_I, Qt.KeyboardModifier.ControlModifier)
            QTest.keyClick(window, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual([call.args[0] for call in start.call_args_list], ["inspect", "translate"])
        with patch.object(QFileDialog, "getOpenFileNames", return_value=([], "")) as dialog:
            QTest.keyClick(window, Qt.Key.Key_O, Qt.KeyboardModifier.ControlModifier)
        dialog.assert_called_once()
        with patch("ai_translator.desktop.worker_command", _worker("time.sleep(30)")):
            window.start("doctor")
            QTest.keyClick(window, Qt.Key.Key_Escape)
            self.assertTrue(window.cancel_requested)
            self._until(lambda: window.process is None)

    # DI-10, R-6
    def test_glossary_cancel_asks_about_unsaved_edits(self):
        dialog = GlossaryDialog(None, self.window)
        self.addCleanup(dialog.deleteLater)
        dialog.open()
        dialog.add_term.click()
        dialog.table.item(0, 0).setText("李明")
        with patch.object(QMessageBox, "exec", return_value=QMessageBox.StandardButton.Cancel.value) as ask:
            dialog.reject()
        ask.assert_called_once()
        self.assertTrue(dialog.isVisible())
        with patch.object(QMessageBox, "exec", return_value=QMessageBox.StandardButton.Discard.value):
            dialog.reject()
        self.assertFalse(dialog.isVisible())
        untouched = GlossaryDialog(None, self.window)
        self.addCleanup(untouched.deleteLater)
        untouched.open()
        with patch.object(QMessageBox, "exec") as ask:
            untouched.reject()
        ask.assert_not_called()

    def test_glossary_editor_offers_collected_terms(self):
        glossary = self.directory / "terms.json"
        glossary.write_text('{"赫敏": "Гермиона"}', encoding="utf-8")
        dialog = GlossaryDialog(glossary, self.window, suggestions={"李明": "Ли Мин", "赫敏": "Другая",
                                                                    "王芳": {"ru": "Ван Фан", "forms": ["Ван Фан"]}})
        self.addCleanup(dialog.deleteLater)
        self.assertFalse(dialog.add_found.isHidden())
        self.assertIn("(2)", dialog.add_found.text())
        dialog.add_found.click()
        self.assertEqual(json.loads(dialog._content()), {"赫敏": "Гермиона", "李明": "Ли Мин",
                                                          "王芳": {"ru": "Ван Фан", "forms": ["Ван Фан"]}})
        self.assertTrue(dialog.add_found.isHidden())

    def test_window_passes_terms_collected_by_the_last_glossary_run(self):
        window = self.window
        collected = self.directory / "collected.json"
        collected.write_text('{"李明": "Ли Мин"}', encoding="utf-8")
        window.job_action = "glossary"
        window.pending_output, window.pending_export, window.pending_glossary = collected, None, {}
        window._collect_glossary()
        self.assertEqual(window._collected_terms(), {"李明": "Ли Мин"})
        other = self.directory / "вторая.txt"
        other.write_text("他\n", encoding="utf-8")
        window.source.setText(str(other))
        self.assertEqual(window._collected_terms(), {})

    # DI-18
    def test_txt_map_editor_search_click_and_error_line(self):
        source = self.directory / "map.txt"
        source.write_text("序言\n她走路。\n第一章 山路\n他看见雨。\n", encoding="utf-8")
        document = read_txt_document(source)
        editor = TxtMapEditor(document, {3: "第一章 山路"}, self.window, source=source)
        self.addCleanup(editor.deleteLater)
        editor.search.setText("看见")
        editor.find_next.click()
        self.assertEqual(editor.line.value(), 4)
        editor.search.setText("не найти")
        editor.find_next.click()
        self.assertFalse(editor.error.isHidden())
        self.assertIn("Строк 4", editor.count.text())
        editor.starts.itemClicked.emit(editor.starts.item(0))
        self.assertEqual(editor.line.value(), 3)
        with patch("ai_translator.desktop_panels.ask_text", return_value=("две\nстроки", True)):
            editor.add.click()
        self.assertIn("одну строку", editor.error.text())
        self.assertIn("Строк 4", editor.count.text())

    # R-7
    def test_whole_sample_view_shows_parallel_columns_and_marks_edits(self):
        preview = SamplePreview()
        self.addCleanup(preview.deleteLater)
        pairs = [SamplePair("春雨来了。", "Пришёл весенний дождь.", "Весенний дождь пришёл.", "Пришёл весенний дождь.", None),
                 SamplePair("她<走>了。", "Она ушла.", "Она ушла.", "Она ушла.", None)]
        preview.set_pairs(self.directory / "sample.txt", pairs, versions_enabled=True)
        preview.whole.setChecked(True)
        self.assertIs(preview.pages.currentWidget(), preview.overview)
        text = preview.overview.toPlainText()
        for fragment in ("Оригинал", "Черновик", "春雨来了。", "她<走>了。", "Пришёл весенний дождь."):
            self.assertIn(fragment, text)
        markup = sample_overview_html(pairs, True)
        self.assertIn("&lt;走&gt;", markup)
        self.assertEqual(markup.count("✎"), 2)  # the legend and the one edited fragment
        before, after = changes_html("Весенний дождь пришёл.", "Пришёл весенний дождь.")
        self.assertIn("<s>", before)
        self.assertIn("<b><u>", after)
        preview.whole.setChecked(False)
        self.assertIsNot(preview.pages.currentWidget(), preview.overview)

    # DI-14, DI-15
    def test_frozen_build_runs_the_worker_through_the_app_itself(self):
        args = ["-m", "ai_translator.cli", "doctor", "--json-events"]
        self.assertEqual(desktop.worker_command(args), (sys.executable, ["-P", *args]))
        with patch.object(sys, "frozen", True, create=True):
            self.assertEqual(desktop.worker_command(args), (sys.executable, ["--worker", "doctor", "--json-events"]))
        import ai_translator.cli  # noqa: F401  (loaded so that patch can find it)
        with patch("ai_translator.cli.main", return_value=7) as cli_main:
            self.assertEqual(desktop.main(["--worker", "doctor", "--json-events"]), 7)
        cli_main.assert_called_once_with(["doctor", "--json-events"])
