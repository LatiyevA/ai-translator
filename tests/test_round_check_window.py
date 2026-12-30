"""Round 439: the window checks a translation from elsewhere against the chosen book."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipIf
from unittest.mock import patch

import _isolation  # noqa: F401  # keeps the run away from the real cache key

try:
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    from ai_translator.desktop import Window
    from ai_translator.desktop_checking import CheckDialog
    from ai_translator.pairs import read_pairs
except ModuleNotFoundError as exc:
    if exc.name not in {"PySide6", "shiboken6"}:
        raise
    QApplication = None

ORIGINAL = ("第一章 雪", "他左手拿着灯。", "徐峰笑了笑，没有说话。", "他看见徐峰站在门口。", "大家都在等徐峰。", "雪停了。")
TRANSLATION = ("Глава 1. Снег", "В правой руке он держал лампу.", "Но Сюй Фэн улыбнулся и промолчал.", "Он увидел у дверей Сюй Фэна.", "Все ждали Сюй Фэна.", "Снег перестал.")


@skipIf(QApplication is None, "Нужен Qt для десктопных тестов")
class CheckWindowTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.original, self.translation = self.folder / "книга.txt", self.folder / "перевод.txt"
        self.original.write_text("\n".join(ORIGINAL), encoding="utf-8")
        self.translation.write_text("\n".join(TRANSLATION), encoding="utf-8")

    def test_the_window_opens_the_check(self):
        with patch("ai_translator.desktop.QSettings", lambda *_: QSettings(str(self.folder / "settings.ini"), QSettings.Format.IniFormat)):
            window = Window()
        self.addCleanup(window.close)
        window.source.setText(str(self.folder / "нет.txt"))
        window.reading.check.click()
        self.assertTrue(window.status.text().startswith("Файл оригинала не найден."), window.status.text())
        window.source.setText(str(self.original))
        self.assertFalse(window.reading.check.isHidden())
        with patch("ai_translator.desktop.QFileDialog.getOpenFileName", return_value=(str(self.translation), "")), patch.object(CheckDialog, "exec") as shown:
            window.reading.check.click()
        shown.assert_called_once()
        self.assertIn("Стоит проверить мест: 1 (смысл изменился 1).", window.status.text())
        with patch("ai_translator.desktop.QFileDialog.getOpenFileName", return_value=(str(self.original), "")):
            window.reading.check.click()
        self.assertIn("Не удалось проверить перевод. В книге книга.txt нет русского текста.", window.status.text())

    def test_what_the_check_shows_and_saves(self):
        dialog = CheckDialog(self.original, self.translation, None, None)
        self.addCleanup(dialog.deleteLater)
        self.assertEqual([dialog.table.item(0, column).text() for column in range(4)],
                         ["Глава 1. Снег\nабзац 2", "В оригинале 左手 (слева, левая рука), а в переводе «правой руке».", TRANSLATION[1], ORIGINAL[1]])

        def save(button, path, chosen=""):
            with patch("ai_translator.desktop_checking.QFileDialog.getSaveFileName", return_value=(str(path), chosen)):
                button.click()
            return dialog.saved.text()

        self.assertEqual(save(dialog.save_places, self.folder / "места"), "Сохранено · места.txt")
        self.assertIn("左手", (self.folder / "места.txt").read_text(encoding="utf-8"))
        self.assertEqual(save(dialog.save_names, self.folder / "имена.json"), "Сохранено · имена.json")
        self.assertEqual(json.loads((self.folder / "имена.json").read_text(encoding="utf-8")), {"徐峰": "Сюй Фэн"})
        self.assertEqual(save(dialog.save_table, self.folder / "пары", "CSV (*.csv)"), "Сохранено · пары.csv")
        self.assertEqual(len(read_pairs(self.folder / "пары.csv")), 6)
        self.assertTrue(dialog.go_on.isHidden())
        self.assertTrue(dialog.kind.isHidden())
        # The books themselves are never written over, and another file only after a question.
        self.assertIn("Не удалось сохранить.", save(dialog.save_places, self.translation))
        with patch("ai_translator.desktop_dialogs._confirm_replace", return_value=False) as asked:
            save(dialog.save_places, self.folder / "места.txt")
        asked.assert_called_once()
        self.assertEqual(self.translation.read_text(encoding="utf-8"), "\n".join(TRANSLATION))

    def test_a_translation_without_its_original(self):
        self.translation.write_text("Глава 1. Снег\nОн сказала это тихо.\n- Привет, - сказал он...\n", encoding="utf-8")
        with patch("ai_translator.desktop.QSettings", lambda *_: QSettings(str(self.folder / "settings.ini"), QSettings.Format.IniFormat)):
            window = Window()
        self.addCleanup(window.close)
        window.source.clear()

        def look(dialog):
            with patch("ai_translator.desktop_checking.QFileDialog.getSaveFileName", return_value=(str(self.folder / "новый.txt"), "")):
                dialog.put_right.click()
            self.assertEqual(dialog.saved.text(), "Сохранено · новый.txt. Приведено в порядок абзацев: 1.")
            self.assertIn("— Привет, — сказал он…", (self.folder / "новый.txt").read_text(encoding="utf-8"))
            self.assertEqual((dialog.table.item(0, 1).text(), dialog.table.isColumnHidden(3), dialog.save_names.isHidden(), dialog.save_table.isHidden()),
                             ("Слова не согласуются: «Он сказала».", True, True, True))

        with patch("ai_translator.desktop.QFileDialog.getOpenFileName", return_value=(str(self.translation), "")), patch.object(CheckDialog, "exec", look):
            window.reading.check.click()
        self.assertIn("оригинала нет", window.status.text())

    def test_the_list_shows_one_kind(self):
        self.translation.write_text("\n".join([*TRANSLATION, "Эту строку вставил сайт с пиратскими книгами."]), encoding="utf-8")
        dialog = CheckDialog(self.original, self.translation, None, None)
        self.addCleanup(dialog.deleteLater)
        self.assertFalse(dialog.kind.isHidden())
        self.assertEqual([dialog.kind.itemText(place) for place in range(3)], ["Все замечания: 2", "Смысл изменился: 1", "Абзацы без оригинала: 1"])
        self.assertEqual(dialog.table.rowCount(), 2)
        dialog.kind.setCurrentIndex(2)
        self.assertEqual((dialog.table.rowCount(), dialog.table.item(0, 2).text()), (1, "Эту строку вставил сайт с пиратскими книгами."))

    def test_the_places_of_an_earlier_list_go(self):
        dialog = CheckDialog(self.original, self.translation, None, None)
        self.addCleanup(dialog.deleteLater)
        seen = self.folder / "места.txt"
        dialog.check.write_places(seen)
        with patch("ai_translator.desktop_checking.QFileDialog.getOpenFileName", return_value=(str(self.translation), "")):
            dialog.known.click()
        self.assertIn("Не удалось прочитать список. В файле перевод.txt нет мест из прежней проверки.", dialog.saved.text())
        with patch("ai_translator.desktop_checking.QFileDialog.getOpenFileName", return_value=(str(seen), "")):
            dialog.known.click()
        self.assertIn("Из прежнего списка осталось 1, ушло 0.", dialog.summary.text())
        self.assertEqual((dialog.table.rowCount(), dialog.known.isEnabled(), dialog.save_places.isEnabled(), dialog.saved.text()), (0, False, False, ""))

    def test_the_doubtful_places_are_translated_again(self):
        with patch("ai_translator.desktop.QSettings", lambda *_: QSettings(str(self.folder / "settings.ini"), QSettings.Format.IniFormat)):
            window = Window()
        self.addCleanup(window.close)
        window.source.setText(str(self.original))
        window.operation.setCurrentIndex(window.operation.findData("sample"))

        def mend(dialog):
            self.assertEqual((dialog.mend.text(), dialog.mend.isHidden(), dialog.go_on.isHidden()), ("Исправить места: 1…", False, True))
            dialog.mend.click()

        with patch("ai_translator.desktop.QFileDialog.getOpenFileName", return_value=(str(self.translation), "")), patch.object(CheckDialog, "exec", mend):
            window.reading.check.click()
        self.assertTrue(window.status.text().startswith("Мест, которые модель переведёт заново: 1, по одному запросу на абзац."))
        arguments = window._arguments("translate", self.folder / "c.toml", self.original, self.folder / "book.ru.txt", [])
        self.assertIn(f"--ready={self.translation}", arguments)
        self.assertTrue(any(argument.startswith("--mend-of=") for argument in arguments), arguments)
        self.assertEqual(window.operation.currentData(), "translate")

    def test_the_translation_goes_on_from_where_it_stopped(self):
        # Two volumes with the same headings: the translation has the first of them.
        volume = [line for number in ("一", "二", "三") for line in (f"第{number}章", *ORIGINAL[1:], *ORIGINAL[2:])]
        done = [line for number in (1, 2, 3) for line in (f"Глава {number}", *TRANSLATION[1:], *TRANSLATION[2:])]
        self.original.write_text("\n".join([*volume, *volume]), encoding="utf-8")
        self.translation.write_text("\n".join(done), encoding="utf-8")
        with patch("ai_translator.desktop.QSettings", lambda *_: QSettings(str(self.folder / "settings.ini"), QSettings.Format.IniFormat)):
            window = Window()
        self.addCleanup(window.close)
        window.source.setText(str(self.original))

        def go_on(dialog):
            self.assertEqual(dialog.go_on.text(), "Перевести дальше с главы 4…")
            dialog.go_on.click()

        with patch("ai_translator.desktop.QFileDialog.getOpenFileName", return_value=(str(self.translation), "")), patch.object(CheckDialog, "exec", go_on):
            window.reading.check.click()
        self.assertEqual((window.first.value(), window.until.value(), window.ready.text()), (1, 0, str(self.translation)))
        self.assertEqual(window.status.text(), "Готовые главы войдут в книгу как есть, с главы 4 её переведёт модель. Проверьте параметры и запустите перевод.")
        output = self.folder / "book.ru.txt"
        ready = f"--ready={self.translation}"
        self.assertIn(ready, window._arguments("translate", self.folder / "c.toml", self.original, output, []))
        self.assertIn(ready, window._arguments("inspect", self.folder / "c.toml", self.original, output, []))
        self.assertTrue(window.edit_ready.isHidden())
        window.edit.setChecked(True)
        self.assertNotIn("--edit-ready", window._arguments("translate", self.folder / "c.toml", self.original, output, []))
        self.assertFalse(window.edit_ready.isHidden())
        window.edit_ready.setChecked(True)
        self.assertIn("--edit-ready", window._arguments("translate", self.folder / "c.toml", self.original, output, []))
        window.operation.setCurrentIndex(window.operation.findData("sample"))
        self.assertTrue(window.ready.isHidden())
        self.assertNotIn(ready, window._arguments("sample", self.folder / "c.toml", self.original, output, []))
        # The ready translation belongs to its book, as its cache does.
        other = self.folder / "другая.txt"
        other.write_text("第一章\n雪。\n", encoding="utf-8")
        window.source.setText(str(other))
        self.assertEqual(window.ready.text(), "")
        window.source.setText(str(self.original))
        self.assertEqual(window.ready.text(), str(self.translation))
