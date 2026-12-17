"""Round 34: fixing a typo in the book path keeps its cache and TXT map, and the FB2 copy of the description has no ids."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipIf
from unittest.mock import patch

from lxml import etree
from test_fixes_formats import translate_all

from ai_translator.formats import read_book

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from ai_translator.desktop import QApplication, QSettings, Window
    from PySide6.QtCore import QCoreApplication, QEvent
except ImportError:
    if os.environ.get("AI_TRANSLATOR_REQUIRE_QT") == "1":
        raise
    QApplication = None

FB2 = """<?xml version="1.0" encoding="utf-8"?>
<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0"><description><title-info>
<book-title>春天</book-title><annotation><p id="ann1">一本书。</p></annotation><lang>zh</lang>
</title-info></description><body><section id="s1"><p>他走了。</p></section></body></FictionBook>
"""


class Fb2IdTests(TestCase):
    def test_the_copied_original_description_repeats_no_id(self):
        directory = Path(self.enterContext(TemporaryDirectory())).resolve()
        source = directory / "book.fb2"
        source.write_text(FB2, encoding="utf-8")
        book = read_book(source)
        translate_all(book)
        output = directory / "out.fb2"
        book.write(output)
        root = etree.parse(str(output)).getroot()
        ids = [element.get("id") for element in root.iter() if element.get("id")]
        self.assertEqual(sorted(ids), ["ann1", "s1"])
        self.assertIsNotNone(root.find(".//{*}src-title-info/{*}annotation/{*}p"))


@skipIf(QApplication is None, "PySide6 не установлен")
class DesktopTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory())).resolve()

    def window(self):
        prefs = QSettings(str(self.directory / "desktop.ini"), QSettings.Format.IniFormat)
        with patch("ai_translator.desktop.QSettings", return_value=prefs):
            window = Window()
        self.addCleanup(self._close, window)
        return window

    @staticmethod
    def _close(window):
        window.close()
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_retyping_the_book_path_keeps_its_cache_and_txt_map(self):
        book = self.directory / "book.txt"
        book.write_text("他走了。\n", encoding="utf-8")
        window = self.window()
        window.source.setText(str(book))
        cache, txt_map = str(self.directory / "my-cache.sqlite3"), str(self.directory / "map.json")
        window.cache.setText(cache)
        window.txt_map.setText(txt_map)
        window.source.setText(str(book)[:-1])
        self.assertEqual((window.cache.text(), window.txt_map.text()), ("", ""))
        window.source.setText(str(book))
        self.assertEqual((window.cache.text(), window.txt_map.text()), (cache, txt_map))

    def test_another_book_starts_with_its_own_cache(self):
        first, second = self.directory / "a.txt", self.directory / "b.txt"
        for path in (first, second):
            path.write_text("他走了。\n", encoding="utf-8")
        window = self.window()
        window.source.setText(str(first))
        window.cache.setText(str(self.directory / "a.sqlite3"))
        window.source.setText(str(second))
        self.assertEqual(window.cache.text(), "")
