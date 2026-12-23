"""Round 59: a translated EPUB says it is Russian, FB2.ZIP errors name FB2.ZIP, help and journal lines read Russian."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import os
import re
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipIf
from unittest.mock import patch

from ai_translator.cli import main as cli
from ai_translator.formats import read_book

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from ai_translator.desktop import QApplication, QSettings, Window
    from ai_translator.desktop_dialogs import GlossaryDialog
    from PySide6.QtCore import QCoreApplication, QEvent
except ImportError:
    if os.environ.get("AI_TRANSLATOR_REQUIRE_QT") == "1":
        raise
    QApplication = None

HAN_RUN = re.compile(r"[\u3400-\u9fff]+")
CONTAINER = (b'<?xml version="1.0"?><container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0">'
             b'<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
             b'</rootfiles></container>')


def write_epub(path: Path, *, lang: str, metadata_lang: str = "", language_element: bool = True) -> None:
    language = f"<dc:language>{lang}</dc:language>" if language_element else ""
    wrapper = f' xml:lang="{metadata_lang}"' if metadata_lang else ""
    opf = ('<?xml version="1.0" encoding="utf-8"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0" '
           f'unique-identifier="id" xml:lang="{lang}"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"{wrapper}>'
           f'<dc:identifier id="id">x</dc:identifier><dc:title>春天的故事</dc:title>{language}</metadata>'
           '<manifest><item id="c1" href="c1.xhtml" media-type="application/xhtml+xml"/>'
           '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/></manifest>'
           '<spine toc="ncx"><itemref idref="c1"/></spine></package>')
    page = ('<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml" '
            f'xml:lang="{lang}" lang="{lang}"><head><title>章</title></head><body><p>他走了。</p></body></html>')
    ncx = ('<?xml version="1.0" encoding="utf-8"?><ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">'
           '<head/><docTitle xml:lang="zh"><text>春天的故事</text></docTitle><navMap><navPoint id="p1" playOrder="1">'
           '<navLabel xml:lang="zh"><text>第一章</text></navLabel><content src="c1.xhtml"/></navPoint></navMap></ncx>')
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(zipfile.ZipInfo("mimetype"), b"application/epub+zip")
        archive.writestr("META-INF/container.xml", CONTAINER)
        for name, data in (("content.opf", opf), ("c1.xhtml", page), ("toc.ncx", ncx)):
            archive.writestr("OEBPS/" + name, data.encode())


def translated(path: Path, output: Path) -> None:
    book = read_book(path, with_chapters=True)
    for section in book.sections:
        for unit in section:
            unit.replace(HAN_RUN.sub("Слово", unit.source))
    book.write(output)


class LanguageTests(TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory())).resolve()

    def read(self, name, **options):
        source, output = self.directory / f"{name}.epub", self.directory / f"{name}.out.epub"
        write_epub(source, **options)
        translated(source, output)
        archive = self.enterContext(zipfile.ZipFile(output))
        return {name: archive.read(f"OEBPS/{name}").decode() for name in ("content.opf", "c1.xhtml", "toc.ncx")}

    def test_an_unknown_language_becomes_russian(self):
        for lang in ("und", "mul", ""):
            with self.subTest(lang=lang):
                files = self.read(f"b{lang}", lang=lang)
                self.assertIn("<dc:language>ru</dc:language>", files["content.opf"])
                self.assertIn('xml:lang="ru"', files["content.opf"])
                self.assertIn('lang="ru"', files["c1.xhtml"])
                self.assertNotIn(f'lang="{lang}"', files["c1.xhtml"].replace('lang="ru"', ""))

    def test_a_missing_language_tag_is_added(self):
        files = self.read("none", lang="zh-CN", language_element=False)
        self.assertIn("<dc:language>ru</dc:language>", files["content.opf"])

    def test_wrappers_around_translated_text_say_russian(self):
        files = self.read("wrap", lang="zh-CN", metadata_lang="zh-CN")
        self.assertNotIn('xml:lang="zh', files["content.opf"])
        self.assertNotIn('xml:lang="zh', files["toc.ncx"])

    def test_a_language_of_a_passage_is_left_alone(self):
        files = self.read("en", lang="en")
        # A book tagged English may hold English passages; only unknown and Chinese tags change.
        self.assertIn("<dc:language>en</dc:language>", files["content.opf"])


FB2 = ('<?xml version="1.0" encoding="utf-8"?><FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0">'
       '<description><title-info><book-title>春天</book-title><lang>zh</lang></title-info></description>'
       '<body><section><p>他走了&nbsp;。&mdash;</p></section></body></FictionBook>')


class Fb2Tests(TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory())).resolve()

    def test_html_entities_in_fb2_are_read_as_in_epub(self):
        source = self.directory / "book.fb2"
        source.write_text(FB2, encoding="utf-8")
        book = read_book(source)
        texts = [unit.source for section in book.sections for unit in section]
        self.assertIn("他走了\u00a0。\u2014", texts)

    def test_fb2_zip_errors_name_the_archive_kind(self):
        source = self.directory / "book.fb2.zip"
        with zipfile.ZipFile(source, "w") as archive:
            archive.writestr("book.fb2", FB2)
            with patch("zipfile.ZipFile._writecheck"):
                archive.writestr("book.fb2", FB2)
        with self.assertRaises(ValueError) as caught:
            read_book(source)
        self.assertEqual(str(caught.exception), "В FB2.ZIP обнаружены повторяющиеся имена файлов.")


class CommandLineTests(TestCase):
    def test_help_shows_russian_placeholders_and_fb2_zip(self):
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cli(["translate", "--help"])
        text = output.getvalue()
        self.assertIn("FB2.ZIP", text)
        for english in ("CONFIG", "GLOSSARY", "STATE", "OUTPUT", "MAX_CALLS", "SAVE_GLOSSARY", "REPLACE_EXISTING"):
            self.assertNotIn(english, text)
        self.assertIn("--output ФАЙЛ", text)

    def test_inspect_settings_read_as_russian(self):
        directory = Path(self.enterContext(TemporaryDirectory())).resolve()
        book = directory / "book.txt"
        book.write_text("他走了。\n", encoding="utf-8")
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            status = cli(["inspect", "--state", str(directory / "s.sqlite"), str(book)])
        self.assertEqual(status, 0, output.getvalue())
        line = next(line for line in output.getvalue().splitlines() if line.startswith("Codex:"))
        self.assertIn("перевод · ", line)
        self.assertNotIn("translate=", line)
        self.assertNotIn("auto", line)


@skipIf(QApplication is None, "PySide6 is not installed")
class GlossaryEditorTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        prefs = QSettings(os.path.join(folder, "desktop.ini"), QSettings.Format.IniFormat)
        with patch("ai_translator.desktop.QSettings", return_value=prefs):
            self.window = Window()
        self.addCleanup(self._close)

    def _close(self):
        self.window.close()
        self.window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_an_error_shows_the_row_hidden_by_the_search(self):
        dialog = GlossaryDialog(None, self.window)
        self.addCleanup(dialog.deleteLater)
        dialog._add_row("李四", "Ли Сы")
        dialog._add_row("王五", "Ван У")
        dialog._add_row("张三", "")
        dialog.search.setText("李")
        self.assertTrue(dialog.table.isRowHidden(2))
        with self.assertRaisesRegex(ValueError, "строке 3"):
            dialog._content()
        self.assertEqual(dialog.search.text(), "")
        self.assertFalse(dialog.table.isRowHidden(2))
        self.assertEqual(dialog.table.currentRow(), 2)
