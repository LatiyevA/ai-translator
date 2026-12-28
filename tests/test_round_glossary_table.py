"""A glossary goes to a spreadsheet and comes back with all its fields."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import csv
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipIf
from unittest.mock import patch

import test_fixes_desktop as base
from ai_translator.cli import main as cli
from ai_translator.pipeline import load_glossary, parse_glossary
from ai_translator.term_table import COLUMNS, table_entries, write_glossary
from test_fixes_desktop import QApplication

GLOSSARY = {
    "林黛玉": {"ru": "Линь Дайюй", "forms": ["Линь Дайюй", "Дайюй"], "aliases": ["黛玉", "颦儿"], "note": "девушка, говорит «язвительно»; умна"},
    "灵根": {"ru": "духовный корень", "strict": False, "footnote": "врождённая способность, даёт силу"},
    "衙门": "ямэнь", "天": {"ru": "небо"}, "减": "-минус", "加": "=плюс", "雪\"夜": "снег",
}


class GlossaryTableTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory())).resolve()

    def test_every_field_comes_back(self):
        glossary = parse_glossary(json.dumps(GLOSSARY, ensure_ascii=False))
        for kind in (".xlsx", ".csv", ".json"):
            with self.subTest(kind):
                path = self.folder / f"terms{kind}"
                write_glossary(path, glossary, kind)
                self.assertEqual(load_glossary(path), glossary)

    def test_a_table_saved_by_a_spreadsheet_with_other_columns_and_delimiters(self):
        glossary = parse_glossary(json.dumps(GLOSSARY, ensure_ascii=False))
        write_glossary(self.folder / "terms.csv", glossary, ".csv")
        with (self.folder / "terms.csv").open(encoding="utf-8-sig", newline="") as source:
            rows = [["№", *reversed(row)] for row in csv.reader(source)]
        for delimiter, encoding in ((";", "utf-8-sig"), ("\t", "utf-16")):
            with self.subTest(delimiter), (self.folder / "excel.csv").open("w", encoding=encoding, newline="") as target:
                csv.writer(target, delimiter=delimiter).writerows(rows)
            self.assertEqual(load_glossary(self.folder / "excel.csv"), glossary)

    def test_what_a_table_cannot_say(self):
        with self.assertRaisesRegex(ValueError, "поставьте «да» в столбце «Проверять»"):
            table_entries([(1, list(COLUMNS)), (2, ["雪", "снег", "", "", "", "снега", ""])])
        # A table of the user's own with one of the headings is still read by the letters in its columns.
        self.assertEqual(table_entries([(1, ["Перевод", "Оригинал"]), (2, ["снег", "雪"])]), {"雪": "снег"})

    def run_cli(self, *arguments):
        text = io.StringIO()
        with redirect_stdout(text), redirect_stderr(text):
            code = cli([str(argument) for argument in arguments])
        return code or 0, text.getvalue()

    def test_the_command_saves_a_table_and_reads_it(self):
        book, names = self.folder / "book.txt", self.folder / "names.json"
        book.write_text("No Chinese here.\n", encoding="utf-8")
        names.write_text(json.dumps(GLOSSARY, ensure_ascii=False), encoding="utf-8")
        for name in ("saved.xlsx", "saved.CSV"):
            code, text = self.run_cli("glossary", book, "--glossary", names, "-o", self.folder / name)
            self.assertEqual(code, 0, text)
            self.assertEqual(load_glossary(self.folder / name), load_glossary(names))
        code, text = self.run_cli("glossary", book, "--glossary", names, "-o", self.folder / "saved.docx")
        self.assertIn("должен иметь расширение .json, .xlsx или .csv", text)
        self.assertNotEqual(code, 0)


@skipIf(QApplication is None, "Нужен Qt для десктопных тестов")
class GlossaryTableWindowTests(TestCase):
    setUpClass = base.DesktopFixTests.__dict__["setUpClass"]
    setUp = base.DesktopFixTests.setUp
    _open_window = base.DesktopFixTests._open_window
    _close_window = base.DesktopFixTests._close_window

    def test_the_editor_saves_a_table_too(self):
        from ai_translator.desktop_dialogs import GlossaryDialog
        path = self.directory / "names.json"
        path.write_text(json.dumps(GLOSSARY, ensure_ascii=False), encoding="utf-8")
        dialog = GlossaryDialog(path, self.window)
        self.addCleanup(dialog.deleteLater)
        with patch("ai_translator.desktop_dialogs.QFileDialog.getSaveFileName", return_value=(str(self.directory / "имена"), "Excel (*.xlsx)")) as asked:
            dialog._save()
        self.assertEqual(asked.call_args.args[3], "JSON (*.json);;Excel (*.xlsx);;CSV (*.csv)")
        self.assertEqual(dialog.saved_path, self.directory / "имена.xlsx")
        self.assertEqual(load_glossary(dialog.saved_path), load_glossary(path))
        again = GlossaryDialog(dialog.saved_path, self.window, tables=False)
        self.addCleanup(again.deleteLater)
        self.assertEqual(again._target().suffix, ".json")

    def test_the_run_takes_a_table_for_the_terms(self):
        window = self.window
        with patch("ai_translator.desktop.QFileDialog.getSaveFileName", return_value=(str(self.directory / "имена"), "CSV (*.csv)")):
            next(button for button in window.findChildren(type(window.source_browse))
                 if button.accessibleName() == "Обзор: Сохранить глоссарий").click()
        self.assertEqual(window.save_glossary.text(), str(self.directory / "имена.csv"))


if __name__ == "__main__":
    from unittest import main
    main()
