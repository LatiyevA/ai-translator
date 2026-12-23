"""Round 145: the window and MCP clients ask for one paragraph again."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import json
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest import TestCase, skipIf
from unittest.mock import patch

import test_fixes_desktop as base
from test_fixes_desktop import QApplication, _worker

from ai_translator.mcp_server import ServerError, Translator
from ai_translator.pipeline import default_state_path, open_state
from ai_translator.renaming import Renames


@skipIf(QApplication is None, "Нужен Qt для десктопных тестов")
class FixInTheWindowTests(TestCase):
    setUpClass = base.DesktopFixTests.__dict__["setUpClass"]
    setUp = base.DesktopFixTests.setUp
    _open_window = base.DesktopFixTests._open_window
    _close_window = base.DesktopFixTests._close_window
    _until = base.DesktopFixTests._until

    def arguments(self):
        output = self.directory / "book.ru.txt"
        return self.window._arguments("fix", self.directory / "settings.toml", self.source, output, [str(output)])

    def choose(self):
        window = self.window
        window.operation.setCurrentIndex(window.operation.findData("fix"))
        window.fix_phrase.setText(" -- не оглянувшись ")
        window.fix_remark.setText("Это женщина.")

    def test_the_fields_belong_to_the_action(self):
        window = self.window
        self.assertFalse(window.form.isRowVisible(window.fix_phrase))
        self.choose()
        self.assertTrue(all(window.form.isRowVisible(control)
                            for control in (window.fix_phrase, window.fix_remark, window.fix_undo)))
        self.assertEqual(window.output.placeholderText(), str(self.source.with_suffix(".ru.txt")))
        self.assertFalse(window.save_glossary.isEnabled() or window.proofreading.isEnabled())

    def test_the_paragraph_is_asked_for_with_the_settings_of_the_translation(self):
        window = self.window
        self.choose()
        window.edit.setChecked(True)
        window.budget.setValue(2)
        window.total_budget_mode.setCurrentIndex(1)
        args = self.arguments()
        self.assertEqual(args[2], "translate")
        for wanted in ("--fix=-- не оглянувшись", "--remark=Это женщина.", "--edit", "--max-calls",
                       f"--replace-existing={self.directory / 'book.ru.txt'}"):
            self.assertIn(wanted, args)
        self.assertNotIn("--max-total-calls", args)
        window.fix_text.setPlainText("Она ушла.")
        self.assertFalse(window.fix_remark.isEnabled())
        args = self.arguments()
        self.assertIn("--fix-text=Она ушла.", args)
        self.assertFalse([value for value in args if value.startswith("--remark")])
        window.fix_undo.setChecked(True)
        self.assertFalse(window.fix_remark.isEnabled())
        args = self.arguments()
        self.assertIn("--unfix=-- не оглянувшись", args)
        self.assertFalse([value for value in args if value.startswith(("--remark", "--fix"))])

    def test_a_line_of_the_proofreading_report_prepares_the_fix(self):
        from ai_translator.desktop_panels import ProofreadingRows
        window = self.window
        self.assertFalse(window.review_summary.fix.isEnabled())
        rows = ProofreadingRows()
        rows.append("1/1/1 · Глава 1 · перевод · Причина · 天亮了。")
        rows.append("1/4/1 · Глава 1 · редактура · Причина · 他走了，头也…")
        window.review_summary.set_report({"message": "", "parts": 1, "checked": 1, "source": "", "revision": ""}, rows)
        cursor = window.review_summary.rows.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        window.review_summary.rows.setTextCursor(cursor)
        window.review_summary.fix.click()
        self.assertEqual((window.operation.currentData(), window.fix_phrase.text()), ("fix", "他走了，头也…"))
        self.assertEqual(window.fix_remark.text(), "")

    def test_the_report_suggests_the_remark(self):
        from ai_translator.desktop_panels import Doubt, ProofreadingRows
        window = self.window
        rows = ProofreadingRows()
        rows.append("1/1/1 · перевод · Причина · 天亮了。", doubt=True, mendable=Doubt("", "Причина", "", "天亮了。", "Ли Мэй — женщина."))
        window.review_summary.set_report({"message": "", "parts": 1, "checked": 1, "source": "", "revision": ""}, rows)
        window.review_summary.fix.click()
        self.assertEqual((window.fix_phrase.text(), window.fix_remark.text()), ("天亮了。", "Ли Мэй — женщина."))

    def test_without_a_phrase_nothing_starts(self):
        self.choose()
        self.window.fix_phrase.setText("  ")
        with patch("ai_translator.desktop.worker_command") as command:
            self.window.start("fix")
        command.assert_not_called()
        self.assertIn("Укажите фразу", self.window.status.text())

    def test_the_summary_shows_both_texts_and_the_last_run_is_kept(self):
        self.choose()
        window = self.window
        before = window.preferences.value("lastRun")
        message = "Было: Он ушёл.\nСтало: Она ушла."
        events = [{"event": "fix", "message": message, "before": "Он ушёл.", "after": "Она ушла."},
                  {"event": "output", "path": str(self.directory / "book.ru.txt"), "role": "result", "message": "x"}]
        # On macOS Qt decomposes «й» in a process argument, so the text travels as ASCII escapes.
        code = "".join(f"print({json.dumps(event)!r}, flush=True)\n" for event in events)
        with patch("ai_translator.desktop.worker_command", _worker(code)):
            window.start("fix")
            self._until(lambda: window.process is None)
        self.assertIn(message, window.run_summary.toPlainText())
        self.assertTrue(window.open_result.isEnabled())
        self.assertEqual(window.preferences.value("lastRun"), before)

    def test_a_name_is_replaced_in_the_whole_book(self):
        window = self.window
        window.operation.setCurrentIndex(window.operation.findData("rename"))
        self.assertEqual(window.output.placeholderText(), str(self.source.with_suffix(".ru.txt")))
        events = [{"event": "renames", "message": "Заменены имена: «Чен Вей» → «Чэнь Вэй» (3).", "names": []},
                  {"event": "output", "path": str(self.directory / "book.ru.txt"), "role": "result", "message": "x"}]
        code, started = "".join(f"print({json.dumps(event)!r}, flush=True)\n" for event in events), []

        def worker(arguments):
            started.append(arguments)
            return _worker(code)(arguments)

        with patch("ai_translator.desktop.worker_command", worker):
            for old, new, words in (("", "", "Укажите имя"), ("Чен", "Маша", "склоняются по-разному"), ("Чен Вей", "Вэй", "разное число слов")):
                window.old_name.setText(old)
                window.new_name.setText(new)
                window.start("rename")
                self.assertIn(words, window.status.text())
            self.assertEqual(started, [])
            window.old_name.setText(" Чен Вей ")
            window.new_name.setText("Чэнь Вэй")
            window.start("rename")
            self._until(lambda: window.process is None)
        self.assertIn("--rename=Чен Вей=Чэнь Вэй", started[0])
        self.assertIn("«Чен Вей» → «Чэнь Вэй» (3)", window.run_summary.toPlainText())
        window.new_name.clear()
        self.assertIn("--rename=Чен Вей=", window._arguments("rename", self.directory / "settings.toml", self.source, self.directory / "x.txt", []))

    def test_the_window_shows_what_is_renamed_already(self):
        window = self.window
        window.operation.setCurrentIndex(window.operation.findData("rename"))
        self.assertFalse(window.form.isRowVisible(window.renamed))
        with open_state(default_state_path(self.source)) as db:
            Renames({"Чен Вей": "Чэнь Вэй"}).save(db)
        window._update_form()
        self.assertTrue(window.form.isRowVisible(window.renamed))
        self.assertEqual(window.renamed.text(), "Уже заменены: «Чен Вей» → «Чэнь Вэй».")
        window.operation.setCurrentIndex(window.operation.findData("translate"))
        self.assertFalse(window.form.isRowVisible(window.renamed))

    def test_a_doubtful_name_is_ready_to_be_replaced(self):
        window = self.window
        event = {"event": "glossary_doubts", "message": "Проверьте имена. В готовой книге имя без новых запросов меняет --rename \"Чен=Чэнь\".",
                 "pairs": [[["王五", "Ван У"], ["王六", "Вань Лю"]], [["陈伟", "Чен Вей"], ["陈伟", "Чэнь Вэй"]]]}
        with patch("ai_translator.desktop.worker_command", _worker(f"print({json.dumps(event)!r}, flush=True)\n")):
            window.start("translate")
            self._until(lambda: window.process is None)
        self.assertEqual((window.old_name.text(), window.new_name.text()), ("Чен Вей", "Чэнь Вэй"))
        self.assertIn("меняет действие «Заменить имя»: \"Чен=Чэнь\"", window.run_summary.toPlainText())
        # The report on the finished book adds its own names; one that cannot be declined alike is left out.
        window._offer_rename([[["", "Бэйцзин"], ["", "Пекин"]], [["", "Маша"], ["", "Чен"]], [["", 5], ["", "Чен"]]])
        self.assertEqual((window.old_name.text(), window.new_name.text()), ("Чен Вей; Бэйцзин", "Чэнь Вэй; Пекин"))
        arguments = window._arguments("rename", self.directory / "settings.toml", self.source, self.directory / "x.txt", [])
        self.assertEqual([part for part in arguments if part.startswith("--rename")], ["--rename=Чен Вей=Чэнь Вэй", "--rename=Бэйцзин=Пекин"])
        window.new_name.setText("Чэнь Вэй")
        window.start("rename")
        self.assertIn("Имён в книге 2, а новых 1", window.status.text())
        window.new_name.clear()
        self.assertEqual(window._renames(), ["Чен Вей=", "Бэйцзин="])
        # What the user types is never replaced.
        window.old_name.setText("Ли Гон")
        window._offer_rename([[["", "Бэйцзин"], ["", "Пекин"]]])
        self.assertEqual(window._renames(), ["Ли Гон="])
        window.source.setText(str(self.directory / "other.txt"))
        self.assertEqual(window.old_name.text(), "")
        window._offer_rename([[["", "Бэйцзин"], ["", "Пекин"]]])
        self.assertEqual(window._renames(), ["Бэйцзин=Пекин"])

    def test_a_list_of_fixes_takes_the_place_of_the_phrase(self):
        self.choose()
        window = self.window
        listed = self.directory / "правки.txt"
        listed.write_text("Он ушёл\n", encoding="utf-8")
        window.fix_file.setText("правки.txt")
        self.assertFalse(any(control.isEnabled() for control in (window.fix_phrase, window.fix_remark, window.fix_text, window.fix_undo)))
        events = [{"event": "fix", "message": "Было: А\nСтало: Б"}, {"event": "fix_failed", "message": "Не исправлено «В»"},
                  {"event": "fix", "message": "Было: Г\nСтало: Д"},
                  {"event": "output", "path": str(self.directory / "book.ru.txt"), "role": "result", "message": "x"}]
        code = "".join(f"print({json.dumps(event)!r}, flush=True)\n" for event in events)
        started = []

        def worker(arguments):
            started.extend(arguments)
            return _worker(code)(arguments)

        with patch("ai_translator.desktop.worker_command", worker):
            window.start("fix")
            self._until(lambda: window.process is None)
        self.assertIn(f"--fix-file={listed}", started)
        self.assertFalse([value for value in started if value.startswith(("--fix=", "--unfix", "--remark"))])
        summary = window.run_summary.toPlainText()
        self.assertLess(summary.index("Не исправлено «В»"), summary.index("Стало: Б"))
        self.assertIn("Стало: Д", summary)

    def test_the_fixes_are_saved_from_the_window(self):
        from ai_translator.fixes import Fixes, read_wishes
        from ai_translator.formats import read_book
        from ai_translator.pipeline import default_state_path, open_state
        window = self.window
        self.choose()
        window.save_fixes.click()
        self.assertIn("нет исправленных", window.status.text())
        book = read_book(self.source)
        with open_state(default_state_path(self.source)) as db:
            fixes = Fixes(db, book, track=True)
            fixes.apply(book.sections[0][0], "Она толкнула дверь.")
            fixes.save(db, book.sections[0][0], "Она тихо открыла дверь.")
        target = self.directory / "правки.txt"
        with patch("ai_translator.desktop.QFileDialog.getSaveFileName", return_value=(str(target.with_suffix("")), "")):
            window.save_fixes.click()
        self.assertEqual([wish.text for wish in read_wishes(target)], ["Она тихо открыла дверь."])
        self.assertIn("Исправлений сохранено: 1", window.status.text())
        with patch("ai_translator.desktop.QFileDialog.getSaveFileName", return_value=(str(target), "")), \
                patch("ai_translator.desktop.dialogs._confirm_replace", return_value=False) as asked:
            window.save_fixes.click()
        asked.assert_called_once()
        # The book itself is no place for the list.
        before = self.source.read_bytes()
        with patch("ai_translator.desktop.QFileDialog.getSaveFileName", return_value=(str(self.source), "")):
            window.save_fixes.click()
        self.assertEqual(self.source.read_bytes(), before)
        self.assertIn("Не удалось", window.status.text())


class SaveFixesThroughMcpTests(TestCase):
    def test_the_list_is_written_or_the_reason_named(self):
        with TemporaryDirectory() as folder:
            book = Path(folder) / "книга.txt"
            book.write_text("他走了。", encoding="utf-8")
            translator, target = Translator(), Path(folder) / "правки.txt"
            with self.assertRaisesRegex(ServerError, "нет исправленных"):
                translator.save_fixes(str(book), str(target))
            events = [{"event": "fixes", "message": "", "paragraphs": 2}, {"event": "output", "path": str(target), "role": "fixes"}]
            with patch.object(translator, "_quick", return_value=(0, events, "")) as quick:
                self.assertEqual(translator.save_fixes(str(book), str(target)), {"path": str(target), "paragraphs": 2})
            arguments, = quick.call_args.args
            self.assertEqual(arguments[arguments.index("--save-fixes") + 1], str(target))


class FixThroughMcpTests(TestCase):
    def test_the_parameters_reach_the_command_line(self):
        with TemporaryDirectory() as folder:
            book = Path(folder) / "книга.txt"
            book.write_text("他走了。", encoding="utf-8")
            translator = Translator()
            with patch.object(Translator, "_launch", lambda self, action, source, provider, arguments: arguments):
                arguments = translator.start_job("translate", str(book), "codex", overwrite=True, fix="- Да", remark="Мягче")
                self.assertIn("--fix=- Да", arguments)
                self.assertIn("--remark=Мягче", arguments)
                self.assertIn("--unfix=Он", translator.start_job("translate", str(book), "codex", unfix="Он"))
                listed = Path(folder) / "list.txt"
                listed.write_text("Он", encoding="utf-8")
                arguments = translator.start_job("translate", str(book), "codex", fix_file=str(listed))
                self.assertEqual(arguments[arguments.index("--fix-file") + 1], str(listed))
                with self.assertRaises(ServerError):
                    translator.start_job("sample", str(book), "codex", fix="Он")
