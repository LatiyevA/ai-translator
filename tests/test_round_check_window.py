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
        window.reading.check.click()
        self.assertEqual(window.status.text(), "Сначала выберите оригинал на китайском.")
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
                         ["Глава 1. Снег\nабзац 2", "В оригинале 左手, а в переводе «правой руке».", TRANSLATION[1], ORIGINAL[1]])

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
        # The books themselves are never written over, and another file only after a question.
        self.assertIn("Не удалось сохранить.", save(dialog.save_places, self.translation))
        with patch("ai_translator.desktop_dialogs._confirm_replace", return_value=False) as asked:
            save(dialog.save_places, self.folder / "места.txt")
        asked.assert_called_once()
        self.assertEqual(self.translation.read_text(encoding="utf-8"), "\n".join(TRANSLATION))
