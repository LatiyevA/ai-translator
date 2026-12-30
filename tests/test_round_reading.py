"""Round 288: the finished book in the window, the original beside the translation."""

import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from unittest import TestCase, skipIf
from unittest.mock import patch

import _isolation  # noqa: F401  # keeps the run away from the real cache key

try:
    from PySide6.QtCore import QCoreApplication, QEvent, QSettings, Qt
    from PySide6.QtGui import QCloseEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QPlainTextEdit
    from ai_translator.desktop import Window
    from ai_translator.pairs import read_pairs
    from ai_translator.desktop_reading import ROWS_SHOWN, ReadingView
except ModuleNotFoundError as exc:
    if exc.name not in {"PySide6", "shiboken6"}:
        raise
    QApplication = None

WORKER = """
import json, sys
from ai_translator import pipeline
from ai_translator.provider import Usage
TEXTS = {TEXTS}
class Backend:
    usage = Usage()
    def check(self): pass
    def complete(self, model, instructions, data, schema):
        return {"translations": [{"id": block["id"], "text": TEXTS[block["text"]]} for block in json.loads(data)["blocks"]]}
pipeline.provider_backend = lambda *_: Backend()
from ai_translator.cli import main
sys.exit(main(sys.argv[1:]) or 0)
"""
TEXTS = {"第一章 雪": "Глава 1. Снег", "李梅走了。": "Ли Мэй ушла.", "第二章 雨": "Глава 2. Дождь", "他抬起右手。": "Он поднял левую руку."}


@skipIf(QApplication is None, "Нужен Qt для десктопных тестов")
class ReadingTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def drop(self, widget):
        widget.close()
        widget.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def view(self, pairs):
        view = ReadingView()
        self.addCleanup(self.drop, view)
        view.set_pairs(pairs)
        return view

    def test_chapters_and_parts(self):
        view = self.view([("", "序", "Пролог")] + [("Глава 1", f"第{n}行", f"Строка {n}") for n in range(ROWS_SHOWN + 5)] + [("Глава 2", "完", "Конец")])
        self.assertEqual([view.chapter.itemText(index) for index in range(view.chapter.count())],
                         ["Начало книги", "Глава 1 · часть 1", "Глава 1 · часть 2", "Глава 2"])
        self.assertEqual((view.table.rowCount(), view.previous.isEnabled(), view.fix.isEnabled()), (1, False, False))
        view.next.click()
        self.assertEqual((view.table.rowCount(), view.table.item(3, 1).text()), (ROWS_SHOWN, "Строка 3"))
        view.search.setText("  строка  152 ")
        view.find_next()
        self.assertEqual((view.chapter.currentIndex(), view.original(), view.found.text(), view.fix.isEnabled()), (2, "第152行", "1 из 1", True))
        # The reader stays at the paragraph when the book is written again.
        view.set_pairs([(chapter, original, text.upper()) for chapter, original, text in view.pairs], keep_place=True)
        self.assertEqual((view.original(), view.table.item(view.table.currentRow(), 1).text()), ("第152行", "СТРОКА 152"))
        # The first part of the book is drawn anew as well.
        view.chapter.setCurrentIndex(1)
        view.table.selectRow(2)
        view.set_pairs([(chapter, original, text.lower()) for chapter, original, text in view.pairs], keep_place=True)
        self.assertEqual(view.table.item(2, 1).text(), "строка 2")
        view.set_pairs(view.pairs[1:])
        view.table.selectRow(2)
        view.set_pairs([(chapter, original, text.upper()) for chapter, original, text in view.pairs], keep_place=True)
        self.assertEqual((view.original(), view.table.item(2, 1).text()), ("第2行", "СТРОКА 2"))
        view.set_pairs([("", "序", "ПРОЛОГ"), *view.pairs])
        view.chapter.setCurrentIndex(2)
        view.search.setText("нет такого")
        view.find_next()
        self.assertEqual(view.found.text(), "Не найдено")
        view.next.click()
        self.assertEqual((view.original(), view.next.isEnabled(), view.fix.isEnabled()), ("", False, False))
        self.assertFalse(view.show_original("没有"))
        self.assertTrue(view.show_original("序…"))
        self.assertEqual(view.original(), "序")
        view.set_pairs([])
        self.assertTrue(view.table.isHidden() and not view.empty.isHidden())

    def test_search_goes_round(self):
        view = self.view([("", "雪", "Чёрный снег"), ("", "雨", "Дождь"), ("", "黑", "Черный дом")])
        view.search.setText("чёрный")
        shown = []
        for _ in range(3):
            view.find_next()
            shown.append((view.original(), view.found.text()))
        self.assertEqual(shown, [("雪", "1 из 2"), ("黑", "2 из 2"), ("雪", "1 из 2")])
        view.show()
        view.activateWindow()
        self.assertTrue(QTest.qWaitForWindowActive(view))
        view.table.setFocus()
        QTest.keyClick(view.table, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
        self.assertIs(view.focusWidget(), view.search)
        QTest.keyClick(view.search, Qt.Key.Key_Return)
        self.assertEqual(view.original(), "黑")

    def test_places_of_the_proofreading(self):
        view = self.view([("Глава 1", "他抬起右手走了", "Он"), ("Глава 1", "雨", "Дождь"), ("Глава 2", "他说：“是。”", "Да")])
        self.assertTrue(view.next_doubt.isHidden())
        view.set_doubts([("是。", "Поздно", "Ответ."), ("他抬起…", "Рука", "Рука правая."), ("他抬起…", "Нога", "Рука правая."), ("没有", "Нет такого", "")])
        self.assertEqual((view.doubts, view.next_doubt.isHidden()), ({0: "Рука\nНога", 2: "Поздно"}, False))
        self.assertEqual((view.table.item(0, 1).toolTip(), view.table.item(1, 1).toolTip()), ("Рука\nНога", ""))
        shown = []
        for _ in range(3):
            view.next_doubt.click()
            shown.append((view.original(), view.found.text()))
        self.assertEqual(shown, [("他抬起右手走了", "1 из 2"), ("他说：“是。”", "2 из 2"), ("他抬起右手走了", "1 из 2")])
        self.assertEqual((view.reason.text(), view.reason.isHidden()), ("Рука\nНога", False))
        self.assertEqual(view.remark(), "Рука правая.")
        view.table.item(0, 1).setText("Он ушёл")
        self.assertEqual(view.table.item(0, 1).toolTip(), "Ваш текст, в книге его ещё нет")
        # A paragraph that has changed is judged anew by the next proofreading.
        view.set_pairs([("Глава 1", "他抬起右手走了", "Он ушёл"), *view.pairs[1:]], keep_place=True)
        self.assertEqual(view.doubts, {2: "Поздно"})

    def test_edits_in_the_table(self):
        view = self.view([("", "雪", "Снег"), ("", "雨", "Дождь"), ("", "风", "Ветер")])
        self.assertTrue(view.apply.isHidden())
        self.assertFalse(view.table.item(1, 0).flags() & Qt.ItemFlag.ItemIsEditable)
        view.table.item(1, 1).setText("Ливень")
        view.table.item(2, 1).setText("  Ветер ")
        self.assertEqual((view.wishes(), view.apply.text(), view.apply.isHidden()), ([("雨", "Ливень")], "Применить правки · 1", False))
        self.assertTrue(view.table.item(1, 1).font().italic())
        view.table.item(0, 1).setText("")
        self.assertEqual(view.table.item(0, 1).text(), "Снег")
        view.table.item(0, 1).setText("Пурга")
        # One edit has reached the book, the other has not.
        view.set_pairs([("", "雪", "Снег"), ("", "雨", "Ливень"), ("", "风", "Ветер")], keep_place=True)
        self.assertEqual((view.wishes(), view.table.item(0, 1).text(), view.table.item(1, 1).font().italic()), ([("雪", "Пурга")], "Пурга", False))
        view.table.item(0, 1).setText("Снег")
        self.assertEqual((view.wishes(), view.apply.isHidden()), ([], True))
        view.set_pairs([("", "是。", "Да."), ("", "雨", "Дождь"), ("", "“是！”", "Да!")])
        view.table.item(2, 1).setText("Ага!")
        self.assertEqual(view.wishes(), [("“是！” #2", "Ага!")])
        view.set_pairs(view.pairs)
        view.restore([("“是！” #2", "Ага!"), ("没有", "Нет")])
        self.assertEqual(view.edits, {2: "Ага!"})
        view.set_pairs([("", "雪", "Снег"), ("", "雨", "Ливень"), ("", "风", "Ветер")])
        # Enter ends the edit of a paragraph.
        view.show()
        view.table.editItem(view.table.item(2, 1))
        editor = view.table.findChild(QPlainTextEdit)
        editor.setPlainText("Сильный\nветер")
        QTest.keyClick(editor, Qt.Key.Key_Return)
        self.assertEqual(view.wishes(), [("风", "Сильный ветер")])

    def test_the_page_is_remembered(self):
        view = self.view([("Глава 1", f"第{n}行", "Слово " * 40) for n in range(60)] + [("Глава 2", f"二{n}", "Слово " * 40) for n in range(60)])
        view.resize(700, 500)
        view.show()
        self.assertTrue(QTest.qWaitForWindowExposed(view))
        QTest.qWait(100)
        self.assertEqual(view.top(), 0)
        view.next.click()
        view.table.scrollToItem(view.table.item(30, 0), view.table.ScrollHint.PositionAtTop)
        self.assertEqual(view.top(), 90)
        # Marks that come later and a larger text leave the page where it is.
        view.set_doubts([("二2", "Рука", "")])
        self.assertEqual(view.top(), 90)
        zoomed = []
        view.zoomed.connect(zoomed.append)
        height = view.table.rowHeight(30)
        QTest.keyClick(view.table, Qt.Key.Key_Equal, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual((view.top(), zoomed, view.table.rowHeight(30) > height), (90, [1], True))
        view.set_zoom(100)
        view.set_zoom(0)
        self.assertEqual((zoomed, view.table.rowHeight(30)), ([1, 12, 0], height))
        # A book opened while another tab is in front goes there once it is shown.
        other = self.view(view.pairs)
        other.resize(700, 500)
        other.go_back_to(90)
        self.assertEqual(other.top(), 90)
        other.show()
        self.assertTrue(QTest.qWaitForWindowExposed(other))
        QTest.qWait(100)
        self.assertEqual((other.top(), other.chapter.currentIndex(), other.waiting, other.original()), (90, 1, None, ""))

    def test_two_translations_side_by_side(self):
        view = self.view([("", "雪", "Снег"), ("", "雨", "Дождь"), ("", "是", "Да"), ("", "是", "Да")])
        self.assertEqual((view.table.columnCount(), view.compare_with([])), (2, 0))
        view._compare_choices()
        self.assertEqual((view.compare_earlier.isEnabled(), view.compare_end.isEnabled()), (False, False))
        # The other book lacks one paragraph, and its second «是» differs.
        self.assertEqual(view.compare_with([("", "雨", "Ливень"), ("", "是", " Да "), ("", "是", "Так"), ("", "风", "Ветер")]), 2)
        shown = [[view.table.item(row, column).text() for column in range(3)] for row in range(4)]
        self.assertEqual(shown, [["雪", "Снег", ""], ["雨", "Дождь", "Ливень"], ["是", "Да", ""], ["是", "Да", "Так"]])
        view.next_other.click()
        self.assertEqual((view.original(), view.found.text()), ("雨", "1 из 2"))
        self.assertIn("Взять другой перевод", [action.text() for action in view.menu().actions()])
        view.table.cellDoubleClicked.emit(1, 2)
        self.assertEqual((view.wishes(), view.table.item(1, 1).text()), ([("雨", "Ливень")], "Ливень"))
        view.next_other.click()
        self.assertEqual(view.original(), "是 #2")
        view._compare_choices()
        view.compare_end.trigger()
        self.assertEqual((view.table.columnCount(), view.next_other.isHidden(), view.table.item(1, 1).text()), (2, True, "Ливень"))

    def test_words_replaced_in_the_book(self):
        view = self.view([("", "猫", "Кот спал. Который кот?"), ("", "狮子", "Лев и лев,\xa0ещё чёрный лев"), ("Глава 2", "花猫！", "Кот!"), ("Глава 2", "雪", "— Да")])
        self.assertTrue(view.replace_row.isHidden())
        view.replacing.click()
        self.assertEqual((view.replace_row.isHidden(), view.replace_all.isEnabled()), (False, False))

        def replaced(wanted, new):
            view.search.setText(wanted)
            view.replacement.setText(new)
            view.replace_all.click()
            texts = [text for _, _, text in view.rows()]
            view.drop_edits.click()
            return view.found.text(), texts

        view.table.selectRow(1)
        self.assertEqual(replaced("кот", "пёс")[1], ["Пёс спал. Который пёс?", "Лев и лев,\xa0ещё чёрный лев", "Пёс!", "— Да"])
        self.assertEqual((view.found.text(), view.edits, view.drop_edits.isHidden(), view.original()), ("Заменено: 3", {}, True, "狮子"))
        self.assertEqual(replaced("Лев", "Лео")[1][1], "Лео и лев,\xa0ещё чёрный лев")
        self.assertEqual(replaced("лев, еще  черный", "лев да")[1][1], "Лев и лев да лев")
        self.assertEqual(replaced("— да", "— нет")[1][3], "— нет")
        self.assertEqual(replaced("спал.", "")[1][0], "Кот Который кот?")
        self.assertEqual(replaced("кто", "что")[0], "Такого слова нет")
        # The whole paragraph is never taken out.
        self.assertEqual(replaced("— да", "")[1][3], "— Да")
        # One at a time: the first press finds the place, the next ones replace and go on.
        view.table.clearSelection()
        view.search.setText("кот")
        view.replacement.setText("пёс")
        view.replace_one.click()
        self.assertEqual((view.original(), view.edits), ("花猫！", {}))
        view.replace_one.click()
        self.assertEqual((view.original(), view.edits), ("猫", {2: "Пёс!"}))
        self.assertEqual(view.apply.text(), "Применить правки · 1")
        view.set_pairs([])
        self.assertTrue(view.replace_row.isHidden())

    def test_the_book_of_a_run(self):
        folder = Path(self.enterContext(TemporaryDirectory())).resolve()
        book = folder / "book.txt"
        book.write_text("\n".join(TEXTS), encoding="utf-8")
        preferences = QSettings(str(folder / "desktop.ini"), QSettings.Format.IniFormat)
        with patch("ai_translator.desktop.QSettings", return_value=preferences):
            window = Window()
        self.addCleanup(self.drop, window)
        window.show()
        window.source.setText(str(book))
        window.auto_glossary.setChecked(False)

        def run(action):
            code = WORKER.replace("{TEXTS}", json.dumps(TEXTS, ensure_ascii=False))
            with patch("ai_translator.desktop.worker_command", lambda args: (sys.executable, ["-c", code, *args[args.index("ai_translator.cli") + 1:]])), \
                    patch("ai_translator.desktop_dialogs._confirm_replace", return_value=True):
                action() if callable(action) else window.start(action)
                deadline = monotonic() + 30
                while window.process is not None and monotonic() < deadline:
                    QTest.qWait(20)
            self.assertIsNone(window.process)
            self.assertIn("Готово" if action != "read" else "", window.status.text(), window.log.toPlainText())

        run("translate")
        self.assertEqual([pair[1:] for pair in window.reading.pairs], list(TEXTS.items()))
        self.assertEqual(window.reading.chapter.count(), 2)
        self.assertEqual(list(window.reading.doubts), [3])
        # The places come with a book opened again as well.
        window.source.setText("")
        window.source.setText(str(book))
        run("read")
        self.assertEqual((list(window.reading.doubts), window.review_summary.items.count), ([3], 1))
        # The reader may call the place right, and then change their mind.
        window.reading.next_doubt.click()
        self.assertFalse(window.reading.right.isHidden())
        window.reading.right.click()
        self.assertEqual((window.reading.doubts, window.review_summary.items.doubts, window.reading.right.isHidden(), window.reading.original()),
                         ({}, [], True, "他抬起右手。"))
        run("read")
        self.assertEqual(window.reading.doubts, {})
        preferences.remove("settledDoubts")
        run("read")
        self.assertEqual(list(window.reading.doubts), [3])
        # From a doubt to its place in the book, and from there to the fix of the paragraph.
        self.assertEqual([row.original for row in window.review_summary.shown], ["他抬起右手。"])
        window.review_summary.read.click()
        self.assertIs(window.results.currentWidget(), window.reading)
        self.assertEqual(window.reading.original(), "他抬起右手。")
        window.reading.fix.click()
        self.assertEqual((window.operation.currentData(), window.fix_phrase.text()), ("fix", "他抬起右手。"))
        self.assertIn("右手", window.fix_remark.text())
        window.fix_text.setPlainText("Он поднял правую руку.")
        run("fix")
        self.assertEqual(window.reading.pairs[-1], ("Глава 2. Дождь", "他抬起右手。", "Он поднял правую руку."))
        self.assertEqual(window.reading.original(), "他抬起右手。")
        self.assertEqual(sorted(path.name for path in folder.glob("*.csv")), [])
        # Texts typed into the table go into the book in one run.
        window.reading.chapter.setCurrentIndex(0)
        window.reading.table.item(1, 1).setText("Ли Мэй вышла.")
        table = folder / "table.xlsx"
        with patch("ai_translator.desktop.QFileDialog.getSaveFileName", return_value=(str(folder / "table"), "")):
            window.reading.save.click()
        self.assertEqual([pair[2] for pair in read_pairs(table)], ["Глава 1. Снег", "Ли Мэй вышла.", "Глава 2. Дождь", "Он поднял правую руку."])
        window.source.setText("")
        window.source.setText(str(book))
        run("read")
        self.assertEqual(window.reading.wishes(), [("李梅走了。", "Ли Мэй вышла.")])
        run(window.reading.apply.click)
        self.assertEqual((window.reading.wishes(), window.reading.pairs[1][2]), ([], "Ли Мэй вышла."))
        self.assertIn("Ли Мэй вышла.", (folder / "book.ru.txt").read_text(encoding="utf-8"))
        # The menu of a paragraph takes the fix back.
        window.reading.chapter.setCurrentIndex(0)
        window.reading.table.selectRow(1)
        actions = {action.text(): action for action in window.reading.menu().actions()}
        actions["Копировать перевод"].trigger()
        self.assertEqual(QApplication.clipboard().text(), "Ли Мэй вышла.")
        actions["Копировать оригинал"].trigger()
        self.assertEqual(QApplication.clipboard().text(), "李梅走了。")
        run(actions["Вернуть прежний перевод"].trigger)
        self.assertEqual(window.reading.pairs[1][2], "Ли Мэй ушла.")
        # The book of a run with other settings stands beside the one from before, or beside a table.
        old = TEXTS.copy()
        with patch.dict(TEXTS, {"他抬起右手。": "Он вскинул правую руку.", "李梅走了。": "Ли Мэй ушла прочь."}):
            window.style_edit.setPlainText("Живее.")
            run("translate")
        window.reading.compare_earlier.trigger()
        self.assertEqual(list(window.reading.other.values()), [old["李梅走了。"]])
        with patch("ai_translator.desktop.QFileDialog.getOpenFileName", return_value=(str(table), "")):
            window.reading.compare_table.trigger()
        self.assertEqual((list(window.reading.other.values()), window.status.text()),
                         (["Ли Мэй вышла."], "Другой перевод показан рядом, отличий: 1."))
        with patch("ai_translator.desktop.QFileDialog.getOpenFileName", return_value=(str(book), "")):
            window.reading.compare_table.trigger()
        self.assertIn("Не удалось открыть другой перевод. В книге book.txt нет русского текста.", window.status.text())
        window.style_edit.setPlainText("")
        run("translate")
        # Another book has nothing to read yet.
        other = folder / "other.txt"
        other.write_text("雪", encoding="utf-8")
        window.source.setText(str(other))
        self.assertEqual(window.reading.pairs, [])
        run("read")
        self.assertIn("В кеше нет перевода этой книги", window.status.text())
        # The first book comes back from its cache, and no file changes.
        window.source.setText(str(book))
        before = {path: path.stat().st_mtime_ns for path in folder.iterdir() if path.suffix in (".txt", ".sqlite")}
        run("read")
        self.assertEqual((window.status.text(), len(window.reading.pairs)), ("Книга открыта для чтения.", 4))
        self.assertEqual(list(window.reading.doubts), [])
        # The page is remembered between the books and after the window is closed.
        window.reading.chapter.setCurrentIndex(1)
        window.source.setText(str(other))
        window.source.setText(str(book))
        run("read")
        # The page is turned once the tab has been drawn.
        deadline = monotonic() + 5
        while window.reading.waiting is not None and monotonic() < deadline:
            QTest.qWait(20)
        self.assertEqual(window.reading.chapter.currentIndex(), 1)
        window.closeEvent(QCloseEvent())
        self.assertEqual(json.loads(preferences.value("readingPlaces")), {str(book): 2})
        self.assertIs(window.results.currentWidget(), window.reading)
        self.assertEqual({path: path.stat().st_mtime_ns for path in folder.iterdir() if path.suffix in (".txt", ".sqlite")}, before)
        self.assertEqual(window.reading.pairs[-1][2], "Он поднял правую руку.")

    def test_a_remark_about_a_missing_row_is_no_failure(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        with patch("ai_translator.desktop.QSettings", return_value=QSettings(str(folder / "desktop.ini"), QSettings.Format.IniFormat)):
            view = Window()
        self.addCleanup(self.drop, view)
        view.job_action, view.pending_output = "fix", Path("book.ru.txt")
        view.job_events = {"notice": {"message": "Строки таблицы не нашлись в книге и пропущены: «雪»."}}
        view.status.setText("Готово.")
        view._finish_summary(True)
        self.assertEqual(view.status.text(), "Готово.")
        self.assertIn("не нашлись в книге", view.run_summary.toPlainText())
