"""Round 238: a cover for an EPUB or an FB2 made from a TXT."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import base64
import io
import json
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipIf
from unittest.mock import patch

import test_fixes_desktop as base
from test_fixes_desktop import QApplication

from ai_translator import pipeline
from ai_translator.cli import main as cli
from ai_translator.formats import read_book
from ai_translator.provider import Usage

PNG = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360000002000001e221bc330000000049454e44ae426082")


class Backend:
    usage = Usage()

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        return {"translations": [{"id": block["id"], "text": "Он ушёл."} for block in json.loads(data)["blocks"]]}


class CoverTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.book = self.folder / "book.txt"
        self.book.write_text("他走了。", encoding="utf-8")
        self.cover = self.folder / "обложка.jpg"
        # Downloaded pictures often have the wrong extension.
        self.cover.write_bytes(PNG)

    def run_cli(self, *arguments, code=0, book=None):
        output = io.StringIO()
        with patch.object(pipeline, "provider_backend", lambda *_: Backend()), redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(cli(["translate", str(book or self.book), "--no-auto-glossary", *map(str, arguments)]) or 0, code, output.getvalue())
        return output.getvalue()

    def test_both_formats_have_the_picture(self):
        epub, fb2 = self.folder / "a.epub", self.folder / "a.fb2"
        self.run_cli("--cover", self.cover, "-o", epub)
        with zipfile.ZipFile(epub) as archive:
            self.assertEqual(archive.read("OEBPS/cover.png"), PNG)
            package = archive.read("OEBPS/content.opf").decode()
            self.assertIn('href="cover.png" properties="cover-image" media-type="image/png"', package)
            self.assertIn('<meta name="cover" content="cover-picture"/>', package)
            self.assertLess(package.index('idref="cover"'), package.index('idref="title"'))
            self.assertNotIn("cover.xhtml", archive.read("OEBPS/nav.xhtml").decode())
        self.run_cli("--cover", self.cover, "-o", fb2)
        text = fb2.read_text(encoding="utf-8")
        self.assertIn('<coverpage><image l:href="#cover.png"/></coverpage><lang>', text)
        self.assertIn(f'<binary id="cover.png" content-type="image/png">{base64.b64encode(PNG).decode()}</binary>', text)
        for path in (epub, fb2):
            read_book(path)

    def test_what_is_wrong_is_said_before_any_request(self):
        epub = self.folder / "a.epub"
        self.assertIn("EPUB, FB2, DOCX или HTML", self.run_cli("--cover", self.cover, code=2))
        self.assertIn("JPEG или PNG", self.run_cli("--cover", self.book, "-o", epub, code=1))
        self.assertIn("нет.jpg", self.run_cli("--cover", self.folder / "нет.jpg", "-o", epub, code=1))
        self.assertFalse(epub.exists())
        self.run_cli("-o", epub)
        self.assertIn("обложка уже своя", self.run_cli("--cover", self.cover, book=epub, code=2))


@skipIf(QApplication is None, "Нужен Qt для десктопных тестов")
class CoverInTheWindowTests(TestCase):
    setUpClass = base.DesktopFixTests.__dict__["setUpClass"]
    setUp = base.DesktopFixTests.setUp
    _open_window = base.DesktopFixTests._open_window
    _close_window = base.DesktopFixTests._close_window

    def test_the_field_belongs_to_a_book_made_of_a_txt(self):
        window = self.window

        def asked():
            return [argument for argument in window._arguments("translate", self.directory / "settings.toml", self.source, self.directory / "x", [])
                    if argument.startswith("--cover")]

        self.assertFalse(window.form.isRowVisible(window.cover_row))
        window.cover.setText("обложка.png")
        self.assertEqual(asked(), [])
        window.book_format.setCurrentIndex(window.book_format.findData(".epub"))
        window.book_format.activated.emit(window.book_format.currentIndex())
        self.assertTrue(window.form.isRowVisible(window.cover_row))
        self.assertEqual(asked(), [f"--cover={self.source.absolute().parent / 'обложка.png'}"])
        window.source.setText(str(self.directory / "другая.txt"))
        self.assertEqual(window.cover.text(), "")

    def test_a_bare_name_comes_back_as_the_file_beside_the_book(self):
        # The run reads such a name beside the book, so the saved run must not look for it in the folder of the program.
        window = self.window
        window.book_format.setCurrentIndex(window.book_format.findData(".epub"))
        window.book_format.activated.emit(window.book_format.currentIndex())
        window.cover.setText("обложка.png")
        window.glossary.setText("имена.json")
        beside = self.source.absolute().parent
        self.assertIsNotNone(window._remember_last_run("translate", self.source, beside / "книга.epub", ""))
        record = json.loads(window.preferences.value("lastRun"))
        self.assertEqual((record["cover"], record["glossary"]), (str(beside / "обложка.png"), str(beside / "имена.json")))
