"""The annotation, the series and the verses of a finished book stay in another format."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator.ebook import writer
from ai_translator.rearrange import _said_of, _series
from ai_translator.uniting import read_novel, unite

MOMENT = datetime(2026, 1, 2, tzinfo=timezone.utc)
FB2 = """<?xml version="1.0" encoding="utf-8"?><FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0"><description><title-info><genre>sf</genre>
<author><first-name>Ли</first-name><last-name>Мо</last-name></author><book-title>Снег</book-title><annotation><p>О снеге.</p><p>И о мече.</p></annotation><lang>ru</lang>
<sequence name="Зима" number="2"/></title-info></description><body><title><p>Снег</p></title><section><title><p>Глава 1</p><p>Ночь</p></title><epigraph><p>Эпиграф.</p></epigraph>
<p>Он ушёл.</p><poem><stanza><v>Первая строка,</v><v>вторая строка.</v></stanza><stanza><v>Третья.</v></stanza></poem><p>Конец.</p></section></body></FictionBook>"""


class AboutTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.book = self.folder / "a.fb2"
        self.book.write_text(FB2, encoding="utf-8")

    def test_there_and_back(self):
        book = read_novel(self.book, MOMENT)
        self.assertEqual((book.about, book.series), ("О снеге.\nИ о мече.", ("Зима", "2")))
        section, = book.sections
        self.assertEqual(section.title, "Глава 1. Ночь")
        self.assertEqual(section.paragraphs, ["Эпиграф.", "", "Он ушёл.", "", "Первая строка,", "вторая строка.", "", "Третья.", "", "Конец."])
        for name in ("b.epub", "c.fb2"):
            with self.subTest(name):
                path = self.folder / name
                writer(path, lambda _: unite([book]))(path)
                again = read_novel(path, MOMENT)
                self.assertEqual((again.about, again.series, again.sections), (book.about, book.series, book.sections))
        with zipfile.ZipFile(self.folder / "b.epub") as archive:
            package = archive.read("OEBPS/content.opf").decode()
        self.assertIn('<meta name="calibre:series_index" content="2"/>', package)
        self.assertRegex(package, 'property="belongs-to-collection" id="series">Зима<')
        text = (self.folder / "c.fb2").read_text(encoding="utf-8")
        self.assertLess(text.index("<src-lang>"), text.index("<sequence "))
        # Several books are no longer one volume of the series.
        self.assertEqual(unite([book, book]).series, ("", ""))

    def test_a_book_without_them(self):
        self.book.write_text(re.sub("<annotation>.*</annotation>|<sequence[^>]*>", "", FB2, flags=re.DOTALL), encoding="utf-8")
        path = self.folder / "b.epub"
        book = read_novel(self.book, MOMENT)
        writer(path, lambda _: book)(path)
        with zipfile.ZipFile(path) as archive:
            package = archive.read("OEBPS/content.opf").decode()
        self.assertFalse("description" in package or "series" in package)

    def test_what_a_shop_writes(self):
        self.assertEqual(_said_of("<div><p>О <b>снеге</b>.</p><p>И о мече.</p></div>"), "О снеге.\nИ о мече.")
        self.assertEqual((_said_of("他来了。"), _said_of("他 — он.")), ("", "他 — он."))
        self.assertEqual([_series(*pair) for pair in (("Зима", "2.0"), ("Зима", "2.5"), ("Зима", "вторая"), ("冬天", "1"), ("", "3"))],
                         [("Зима", "2"), ("Зима", "2.5"), ("Зима", ""), ("", ""), ("", "")])
