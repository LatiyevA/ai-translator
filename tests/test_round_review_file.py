"""The proofreading report names the chapter of every place, and the window saves the report to a file."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipIf
from unittest.mock import patch

import test_fixes_desktop as base
from ai_translator import pipeline
from ai_translator.cli import main as cli
from ai_translator.provider import Usage
from test_fixes_desktop import QApplication

TEXT = {"序言写在前面。": "Предисловие стоит впереди.", "第一章 风起": "Глава 1. Поднялся ветер",
        "这本书三十五元。": "Эта книга стоит пятьдесят три юаня.", "第二章 雨落": "Глава 2. Пошёл дождь",
        "那本书四十六元。": "Та книга стоит шестьдесят четыре юаня."}


class Backend:
    def __init__(self, *_args):
        self.usage = Usage()

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        return {"translations": [{"id": block["id"], "text": TEXT[block["text"]]}
                                 for block in json.loads(data)["blocks"]]}


class ChapterAddressTests(TestCase):
    def test_every_place_has_its_chapter(self):
        with TemporaryDirectory() as directory:
            book = Path(directory).resolve() / "book.txt"
            book.write_text("\n\n".join(TEXT) + "\n", encoding="utf-8")
            for parallel in ("1", "2"):
                output, errors = io.StringIO(), io.StringIO()
                with patch.object(pipeline, "provider_backend", Backend), redirect_stdout(output), redirect_stderr(errors):
                    status = cli(["translate", "--no-auto-glossary", "--proofreading", "--json-events", "--force",
                                  "--parallel", parallel, str(book)])
                self.assertEqual(status, 0, output.getvalue())
                rows = [event for event in map(json.loads, output.getvalue().splitlines())
                        if event["event"] == "proofreading_item"]
                self.assertEqual([(row["block"], row["chapter"], row["chapter_title"]) for row in rows],
                                 [(3, 2, "第一章 风起"), (5, 3, "第二章 雨落")])
                self.assertEqual([row["chapter_translation"] for row in rows], [TEXT["第一章 风起"], TEXT["第二章 雨落"]])
                self.assertTrue(rows[0]["message"].startswith(f"1/3/1 · {TEXT['第一章 风起']} · перевод · "), rows[0]["message"])


@skipIf(QApplication is None, "Нужен Qt для десктопных тестов")
class SaveReviewTests(TestCase):
    setUpClass = base.DesktopFixTests.__dict__["setUpClass"]
    setUp = base.DesktopFixTests.setUp
    _open_window = base.DesktopFixTests._open_window
    _close_window = base.DesktopFixTests._close_window

    def _save(self, path):
        with patch("ai_translator.desktop.QFileDialog.getSaveFileName", return_value=(str(path), "")) as dialog:
            self.window.review_summary.save.click()
        return dialog

    def test_the_whole_report_is_saved_beside_the_book(self):
        from ai_translator.desktop_panels import ProofreadingRows
        view = self.window.review_summary
        self.assertFalse(view.save.isEnabled())
        rows = ProofreadingRows()
        for number in range(250):
            rows.append(f"1/{number + 1}/1 · замечание")
        view.set_report({"message": "Вычитка: замечаний 250.", "parts": 9, "checked": 0, "source": "book", "revision": "a"},
                        rows)
        target = self.directory / "report"
        dialog = self._save(target)
        self.assertEqual(dialog.call_args.args[2], str(self.source.with_suffix(".proofreading.txt")))
        saved = target.with_suffix(".txt").read_text(encoding="utf-8")
        self.assertTrue(saved.startswith("Вычитка: замечаний 250."))
        self.assertTrue(saved.endswith("1/250/1 · замечание\n"))
        self.assertEqual(saved.count("замечание\n"), 250)
        # The page on screen still reads from the same rows.
        view.page.setValue(3)
        self.assertTrue(view.rows.toPlainText().startswith("1/201/1"))
        before = self.source.read_bytes()
        self._save(self.source)
        self.assertEqual(self.source.read_bytes(), before)
        self.assertIn("Не удалось сохранить сводку", self.window.status.text())

    def test_the_places_worth_a_look_come_alone(self):
        from ai_translator.desktop_panels import ProofreadingRows
        view = self.window.review_summary
        header = {"message": "", "parts": 1, "checked": 1, "source": "book", "revision": "r"}
        rows = ProofreadingRows()
        for number in range(350):
            rows.append(f"строка {number}", doubt=number % 3 == 0)
        view.set_report(header, rows)
        self.assertTrue(view.only_doubts.isChecked())
        self.assertEqual((view.page.maximum(), view.rows.toPlainText().splitlines()[:2]), (2, ["строка 0", "строка 3"]))
        view.page.setValue(2)
        self.assertEqual(view.rows.toPlainText().splitlines()[-1], "строка 348")
        view.only_doubts.setChecked(False)
        self.assertEqual((view.page.maximum(), view.rows.toPlainText().splitlines()[:2]), (4, ["строка 0", "строка 1"]))
        # Without such places the whole report is shown.
        rows = ProofreadingRows()
        rows.append("строка")
        view.set_report(header, rows)
        self.assertEqual((view.only_doubts.isEnabled(), view.rows.toPlainText()), (False, "строка"))

    def test_one_kind_of_places_at_a_time(self):
        from ai_translator.desktop_panels import Doubt, ProofreadingRows
        view = self.window.review_summary
        header = {"message": "", "parts": 1, "checked": 1, "source": "book", "revision": "r"}
        rows = ProofreadingRows()
        doubts = {}
        for number in range(240):
            kind = "gender_changes" if number % 2 else "name_misspelled"
            doubts[number] = Doubt(str(number), "", f"текст {number}", "原文", "замечание")
            rows.append(f"строка {number}", doubt=True, mendable=doubts[number], kind=kind)
        rows.append("строка об изменениях")
        rows.append("прошло", doubt=True, mendable=doubts[0], kind="latin_left", settled=True)
        self.assertFalse(view.kind.isVisibleTo(view))
        view.set_report(header, rows)
        self.assertTrue(view.kind.isVisibleTo(view))
        self.assertEqual([view.kind.itemText(place) for place in range(view.kind.count())],
                         ["Все виды · 240", "Род героя · 120", "Написание имени · 120"])
        view.kind.setCurrentIndex(1)
        self.assertEqual((view.page.maximum(), view.rows.toPlainText().splitlines()[:2]), (2, ["строка 1", "строка 3"]))
        chosen = []

        def listed(dialog):
            chosen.extend(dialog.doubts)
            return 0

        with patch("ai_translator.desktop_dialogs.DoubtsDialog.exec", listed):
            view.fix_all.click()
        self.assertEqual(chosen, [doubts[number] for number in range(1, 240, 2)])
        # Nothing of the kind is left, so the others are shown.
        rows.settle({doubts[number].key for number in range(1, 240, 2)})
        view.refresh()
        self.assertFalse(view.kind.isVisibleTo(view))
        self.assertEqual((view.chosen_kind(), view.rows.toPlainText().splitlines()[0]), ("", "строка 0"))
        view.only_doubts.setChecked(False)
        self.assertFalse(view.kind.isEnabled())
        self.assertEqual(view.page.maximum(), 3)


if __name__ == "__main__":
    from unittest import main
    main()
