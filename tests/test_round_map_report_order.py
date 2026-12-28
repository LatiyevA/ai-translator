"""Round 54: a TXT map fits every name of its encoding, the desktop editor starts a new map, and the
proofreading report follows the book."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import codecs
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipIf
from unittest.mock import patch

import test_round_editing as editing
from ai_translator.cli import _book_order
from ai_translator.txt_reading import StaleTxtMap, read_txt_document

BIG5_BOOK = ("第一章 開始\n他們走進了這個古老的城市，看見很多人在街上買東西。裏面很熱鬧。\n"
             "第二章 回家\n她說：「我們應該回家了。」\n") * 20


class TxtMapEncodingTests(TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.book = self.directory / "book.txt"
        self.map = self.directory / "book.chapters.json"

    def made_with(self, encoding):
        self.map.write_text(read_txt_document(self.book, encoding).map_content({1: "第一章 開始"}), encoding="utf-8")

    def test_a_map_made_with_big5_fits_the_detected_cp950(self):
        # 裏 is a cp950 addition, so the Big5 asked for is read as cp950.
        self.book.write_bytes(BIG5_BOOK.encode("cp950"))
        self.made_with("big5")
        self.assertEqual(json.loads(self.map.read_text(encoding="utf-8"))["encoding"], "cp950")
        self.assertEqual(read_txt_document(self.book, None).load_map(self.map), {1: "第一章 開始"})
        self.assertEqual(read_txt_document(self.book, "big5").load_map(self.map), {1: "第一章 開始"})

    def test_a_map_written_with_the_old_big5_name_still_fits_the_same_option(self):
        self.book.write_bytes(BIG5_BOOK.encode("cp950"))
        document = read_txt_document(self.book, "big5")
        content = json.loads(document.map_content({1: "第一章 開始"}))
        content["encoding"] = "big5"
        self.map.write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(document.load_map(self.map), {1: "第一章 開始"})

    def test_utf16_with_a_mark_fits_either_way_it_is_named(self):
        self.book.write_bytes(codecs.BOM_UTF16_LE + "第一章\n哈利来了。\n".encode("utf-16-le"))
        self.made_with("utf-16-le")
        self.assertEqual(read_txt_document(self.book, None).load_map(self.map), {1: "第一章 開始"})
        self.made_with(None)
        self.assertEqual(read_txt_document(self.book, "utf-16-le").load_map(self.map), {1: "第一章 開始"})

    def test_a_map_entry_that_is_not_an_object_is_named(self):
        self.book.write_text("第一章\n哈利来了。\n", encoding="utf-8")
        document = read_txt_document(self.book, None)
        content = json.loads(document.map_content({1: "第一章"}))
        content["anchors"].append(5)
        self.map.write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")
        with self.assertRaises(ValueError) as caught:
            document.load_map(self.map)
        self.assertIn("Граница 2", str(caught.exception))
        self.assertIn(str(self.map), str(caught.exception))
        self.assertNotIn("None", str(caught.exception))

    def test_a_stale_map_says_which_file(self):
        self.book.write_text("第一章\n哈利来了。\n", encoding="utf-8")
        self.made_with(None)
        self.book.write_text("第一章\n哈利走了。\n", encoding="utf-8")
        with self.assertRaises(StaleTxtMap) as caught:
            read_txt_document(self.book, None).load_map(self.map)
        self.assertIn(str(self.map), str(caught.exception))


class BookOrderTests(TestCase):
    def test_rows_come_in_book_and_stage_order(self):
        rows = [
            {"section": 2, "block": 1, "part": 1, "stage": "glossary", "n": 1},
            {"section": 1, "block": 3, "part": 1, "stage": "edit", "n": 2},
            {"section": 1, "block": 3, "part": 1, "stage": "translate", "n": 3},
            {"section": 1, "block": 1, "part": 2, "stage": "review", "n": 4},
            {"section": 1, "block": 3, "part": 1, "stage": "edit", "n": 5},
        ]
        spool = io.StringIO("".join(json.dumps(row) + "\n" for row in rows))
        self.assertEqual([row["n"] for row in _book_order(spool)], [4, 3, 2, 5, 1])


class ReportOrderTests(editing.Book):
    def test_a_rejected_translation_is_reported_before_the_kept_draft(self):
        answers = {"count": 0}
        original = editing.Scripted.complete

        def complete(self, model, instructions, data, schema):
            payload = json.loads(data)
            if "draft" not in payload and "choices" not in schema["properties"] and not answers["count"]:
                answers["count"] += 1
                editing.Scripted.calls.append(("translate", payload))
                return {"translations": []}
            return original(self, model, instructions, data, schema)

        editing.Scripted.edit = lambda payload: {"translations": []}
        with patch.object(editing.Scripted, "complete", complete):
            events = self.translate("--proofreading")
        items = [(event["stage"], event["status"]) for event in events if event["event"] == "proofreading_item"]
        self.assertEqual(items, [("translate", "rejected_then_accepted"), ("edit", "draft_kept")])


os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from ai_translator import desktop_dialogs
    from ai_translator.desktop import QApplication, QSettings, Window
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QDialog, QFileDialog
except ImportError:
    if os.environ.get("AI_TRANSLATOR_REQUIRE_QT") == "1":
        raise
    QApplication = None


@skipIf(QApplication is None, "PySide6 не установлен")
class TxtMapEditorTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory())).resolve()
        prefs = QSettings(str(self.directory / "desktop.ini"), QSettings.Format.IniFormat)
        with patch("ai_translator.desktop.QSettings", return_value=prefs):
            self.window = Window()
        self.addCleanup(self._close, self.window)
        self.book = self.directory / "Book.txt"
        self.book.write_text("第一章\n哈利来了。\n第二章\n哈利走了。\n", encoding="utf-8")
        self.map = self.directory / "Book.chapters.json"
        self.window.source.setText(str(self.book))
        self.window.txt_map.setText(str(self.map))
        self.opened = []

    def edit(self):
        opened = self.opened
        statuses = []
        window = self.window

        class Editor:
            def __init__(self, document, anchors, parent, *, source, save):
                self.anchors, self.save, self.saved_path = anchors, save, None
                opened.append(dict(anchors))

            def exec(self):
                statuses.append(window.status.text())
                self.saved_path = self.save(self.anchors)
                return QDialog.DialogCode.Accepted

            def deleteLater(self):
                pass

        with patch("ai_translator.desktop.TxtMapEditor", Editor), \
                patch.object(QFileDialog, "getSaveFileName", return_value=(str(self.map), "")), \
                patch.object(desktop_dialogs, "_confirm_replace", return_value=True):
            self.window._edit_txt_map()
        return statuses

    def test_a_typed_path_for_a_new_map_opens_the_editor_and_saves_there(self):
        self.edit()
        self.assertEqual(self.opened, [{1: "第一章", 3: "第二章"}])
        self.assertEqual(self.window.status.text(), f"Карта сохранена · {self.map}")
        self.assertEqual(read_txt_document(self.book, None).load_map(self.map), {1: "第一章", 3: "第二章"})

    def test_a_stale_map_is_started_again_from_the_headings(self):
        self.map.write_text(read_txt_document(self.book, None).map_content({1: "第一章"}), encoding="utf-8")
        self.book.write_text("第一章\n哈利来了。\n第二章\n哈利跑了。\n", encoding="utf-8")
        statuses = self.edit()
        self.assertEqual(self.opened, [{1: "第一章", 3: "第二章"}])
        self.assertIn("устарела", statuses[0])
        self.assertEqual(self.window.status.text(), f"Карта сохранена · {self.map}")

    @staticmethod
    def _close(window):
        window.close()
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
