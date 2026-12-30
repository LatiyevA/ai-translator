"""Round 46: the sample shows a failed edit, spacing changes keep their spacing, a typed new glossary opens empty,
file dialogs start beside the book, and the summary names a glossary written for a book with no Chinese text."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import json
from unittest import TestCase, skipIf
from unittest.mock import patch

from ai_translator.pipeline import SamplePair

import test_fixes_desktop as base
from test_fixes_desktop import QApplication, _worker

if QApplication is not None:
    from ai_translator.desktop_dialogs import GlossaryDialog, changes_html


@skipIf(QApplication is None, "Нужен Qt для десктопных тестов")
class DesktopResultTests(TestCase):
    setUpClass = base.DesktopFixTests.__dict__["setUpClass"]
    setUp = base.DesktopFixTests.setUp
    _open_window = base.DesktopFixTests._open_window
    _close_window = base.DesktopFixTests._close_window
    _until = base.DesktopFixTests._until

    def test_a_change_of_spacing_alone_keeps_the_words_apart(self):
        self.assertEqual(changes_html("Он ушёл.  Она", "Он ушёл. Она"), ("Он ушёл.  Она", "Он ушёл. Она"))
        _, right = changes_html("Он ушёл.\nОна осталась.", "Он ушёл. Она осталась.")
        self.assertEqual(right, "Он ушёл. Она осталась.")
        left, right = changes_html("Он ушёл.", "Он убежал.")
        self.assertIn("<s>ушёл.</s>", left)
        self.assertIn("<b><u>убежал.</u></b>", right)

    def test_the_sample_says_when_the_edit_of_a_fragment_failed(self):
        preview = self.window.preview
        preview.set_pairs(None, [SamplePair("她来了。", "Она пришла.", draft="Она пришла.", edited=None)],
                          versions_enabled=True)
        self.assertIn("Редактура или сверка этого фрагмента не удалась", preview.review_choice.text())
        self.assertIn("Редактура или сверка не удалась, в файле черновик.", preview.overview.toPlainText())
        self.assertTrue(preview.review_choice.isHidden())
        preview.whole.setChecked(False)
        self.assertFalse(preview.review_choice.isHidden())
        preview.set_pairs(None, [SamplePair("她来了。", "Она вошла.", draft="Она пришла.", edited="Она вошла.")],
                          versions_enabled=True)
        self.assertTrue(preview.review_choice.isHidden())

    def test_the_whole_sample_comes_first_and_a_step_shows_one_paragraph(self):
        preview = self.window.preview
        pairs = [SamplePair("她来了。", "Она пришла."), SamplePair("他走了。", "Он ушёл.")]
        preview.set_pairs(None, pairs)
        self.assertTrue(preview.whole.isChecked())
        self.assertIn("Он ушёл.", preview.overview.toPlainText())
        # Without an edit there is nothing to step through.
        self.assertTrue(preview.changes.isHidden())
        preview.next.click()
        self.assertEqual((preview.whole.isChecked(), preview.translation.toPlainText()), (False, "Он ушёл."))
        # The choice of the reader stays for the next sample.
        preview.set_pairs(None, pairs)
        self.assertFalse(preview.whole.isChecked())

    def test_the_result_can_be_opened_while_the_same_book_is_being_fixed(self):
        window = self.window
        source = self.directory / "книга.txt"
        source.write_text("她来了。", encoding="utf-8")
        window.source.setText(str(source))
        window.last_output = self.directory / "книга.ru.txt"
        window.last_output_selection = (str(source), "translate", None, None)
        for operation, offered in (("translate", True), ("fix", True), ("rename", True), ("sample", False), ("glossary", False)):
            with self.subTest(operation=operation):
                window.operation.setCurrentIndex(window.operation.findData(operation))
                window._update_form()
                self.assertEqual(window.open_result.isEnabled(), offered)

    def test_the_size_of_a_sample_is_told_in_characters(self):
        window = self.window
        window.batch_size.setValue(2400)
        window.batches.setValue(3)
        self.assertEqual(window.batches.text(), "3 · до 7 200 иероглифов")
        window.batch_size.setValue(1000)
        self.assertEqual(window.batches.text(), "3 · до 3 000 иероглифов")

    def test_a_chosen_row_of_the_report_can_be_copied(self):
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QGuiApplication
        from PySide6.QtTest import QTest

        from ai_translator.desktop_panels import ProofreadingRows, ReportRow
        view = self.window.review_summary
        rows = ProofreadingRows()
        rows.append("1", doubt=True, shown=ReportRow("1", "Глава 1", "Имя написано иначе.", "Он ушёл.", "他走了。"))
        rows.append("2", doubt=True, shown=ReportRow("2", "Глава 2", "Число изменилось.", "Два дня.", "三天。"))
        view.set_report({"message": "", "parts": 1, "checked": 0, "source": "", "revision": ""}, rows)
        self.window.results.setCurrentWidget(view)
        view.rows.setCurrentCell(1, 0)
        view.rows.setFocus()
        QTest.keyClick(view.rows, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(QGuiApplication.clipboard().text(), "Глава 2\nЧисло изменилось.\nДва дня.\n三天。")

    def test_a_typed_glossary_that_does_not_exist_yet_opens_empty_and_is_saved_there(self):
        target = self.directory / "my-terms.json"
        dialog = GlossaryDialog(target, self.window)
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.table.rowCount(), 0)
        with patch("ai_translator.desktop_dialogs.QFileDialog.getSaveFileName", return_value=("", "")) as save:
            dialog._save()
        self.assertEqual(save.call_args.args[2], str(target))
        with self.assertRaises(FileNotFoundError):
            GlossaryDialog(self.directory / "missing" / "terms.json", self.window)

    def test_an_empty_glossary_field_suggests_a_file_beside_the_book(self):
        captured = {}

        def fake_dialog(path, parent, **kwargs):
            captured.update(kwargs)
            raise ValueError("stop")

        with patch("ai_translator.desktop.GlossaryDialog", side_effect=fake_dialog):
            self.window._edit_glossary()
        self.assertEqual(captured["suggested_path"], self.directory / "glossary.json")

    def test_file_dialogs_start_beside_the_book_for_a_bare_name(self):
        self.window.glossary.setText("terms.json")
        self.assertEqual(self.window._browse_start(self.window.glossary), str(self.directory / "terms.json"))
        self.assertEqual(self.window._browse_start(self.window.source), str(self.source))
        with patch("ai_translator.desktop.QFileDialog.getSaveFileName", return_value=("", "")) as save:
            self.window._export_profile()
        self.assertEqual(save.call_args.args[2], str(self.directory / "translation.toml"))

    def test_the_summary_names_the_glossary_written_for_a_book_without_chinese_text(self):
        glossary = self.directory / "terms.json"
        events = [{"event": "notice", "message": "Китайский текст для обработки не найден."},
                  {"event": "output", "path": str(glossary), "role": "glossary"}]
        code = "".join(f"print(json.dumps({event!r}, ensure_ascii=False), flush=True)\n" for event in events)
        with patch("ai_translator.desktop.worker_command", _worker(code.replace("'", '"'))):
            self.window.start("translate")
            self._until(lambda: self.window.process is None)
        self.assertIn(f"Глоссарий · {glossary}", self.window.run_summary.toPlainText())

    def test_the_status_points_to_kept_drafts(self):
        code = 'print(json.dumps({"event": "kept_drafts", "batches": "2", "message": "x"}), flush=True)\n'
        with patch("ai_translator.desktop.worker_command", _worker(code)):
            self.window.start("translate")
            self._until(lambda: self.window.process is None)
        self.assertIn("Редактура или сверка не удалась в части пакетов", self.window.status.text())
        self.assertIn("не удалась: 2.", self.window.run_summary.toPlainText())

    def test_the_window_can_wait_for_a_limit_to_reset(self):
        self.assertFalse(self.window.wait_for_limit.isChecked())
        code = ('print(json.dumps({"event": "error", "message": "Достигнут лимит Codex.", "option": "--wait-for-limit"}), '
                'flush=True)\nsys.exit(1)\n')
        with patch("ai_translator.desktop.worker_command", _worker(code)):
            self.window.start("translate")
            self._until(lambda: self.window.process is None)
        self.assertIn("отметьте «Ждать сброса лимита подписки и продолжать»", self.window.status.text())
        self.window.wait_for_limit.setChecked(True)
        seen = []
        code = ('print(json.dumps({"event": "limit_wait", "message": "Жду до 23.12 15:31 и продолжу."}), flush=True)\n'
                'print(json.dumps({"event": "notice", "message": " ".join(sys.argv)}), flush=True)\nimport time; time.sleep(1)\n')
        with patch("ai_translator.desktop.worker_command", _worker(code)):
            self.window.start("translate")
            self._until(lambda: seen.append(self.window.status.text()) or "Жду до" in seen[-1])
            self._until(lambda: self.window.process is None)
        config = self.directory / "config.toml"
        arguments = self.window._arguments("translate", config, self.source, self.directory / "out.txt", [])
        self.assertIn("--wait-for-limit", arguments)
        self.assertNotIn("--wait-for-limit", self.window._arguments("inspect", config, self.source, None, []))
        # The choice is kept for the next session.
        self.window._store_preferences()
        again = self._open_window()
        self.addCleanup(self._close_window, again)
        self.assertTrue(again.wait_for_limit.isChecked())

    def test_the_summary_tells_about_batches_without_terms(self):
        code = 'print(json.dumps({"event": "glossary_skipped", "message": "x"}), flush=True)\n'
        with patch("ai_translator.desktop.worker_command", _worker(code)):
            self.window.start("translate")
            self._until(lambda: self.window.process is None)
        self.assertIn("Термины части пакетов собрать не удалось", self.window.run_summary.toPlainText())

    def test_the_window_can_leave_a_failed_paragraph_in_chinese(self):
        window = self.window
        config = self.directory / "settings.toml"
        self.assertNotIn("--leave-failed", window._arguments("translate", config, self.source, self.source, []))
        code = ('print(json.dumps({"event": "error", "message": "Абзац не переведён.", "option": "--leave-failed"}), '
                'flush=True)\nsys.exit(1)\n')
        with patch("ai_translator.desktop.worker_command", _worker(code)):
            window.start("translate")
            self._until(lambda: window.process is None)
        self.assertIn(f"отметьте «{window.leave_failed.text()}»", window.status.text())
        window.leave_failed.setChecked(True)
        for action in ("translate", "inspect"):
            self.assertIn("--leave-failed", window._arguments(action, config, self.source, self.source, []))
        message = "Абзацев, оставшихся на китайском: 1. «坏话»."
        event = json.dumps({"event": "left_untranslated", "message": message, "paragraphs": 1}, ensure_ascii=True)
        with patch("ai_translator.desktop.worker_command", _worker(f"print({event!r}, flush=True)\n")), \
                patch("ai_translator.desktop.dialogs._confirm_replace", return_value=True):
            window.start("translate")
            self._until(lambda: window.process is None)
        self.assertIn(message, window.run_summary.toPlainText())
        self.assertIn("Часть абзацев осталась на китайском", window.status.text())

    def test_path_fields_stay_readable_in_a_narrow_window(self):
        self.window.show()
        self.window.resize(self.window.minimumSizeHint())
        self.app.processEvents()
        for field in (self.window.source, self.window.output, self.window.glossary, self.window.cache):
            self.assertGreaterEqual(field.width(), 170)
        form = self.window.options.widget(0)
        self.assertEqual(form.horizontalScrollBar().maximum(), 0)

    def test_the_buttons_of_the_check_go_on_in_the_next_line(self):
        view = self.window.review_summary
        lines = view.layout().itemAt(3).layout()
        wide, narrow = lines.heightForWidth(2000), lines.heightForWidth(lines.minimumSize().width())
        self.assertGreater(narrow, 2 * wide)
        view.resize(view.minimumSizeHint())
        view.layout().activate()
        self.assertLessEqual(max(button.geometry().right() for button in (view.read, view.fix, view.fix_all)), view.width())
