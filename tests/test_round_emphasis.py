"""Italics and bold type stay when a finished book goes to another format."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from lxml import etree

from ai_translator.ebook import Novel, Section, writer
from ai_translator.emphasis import BOLD, ITALIC, classes_of, plain, runs, whole
from ai_translator.printing import can_print
from ai_translator.uniting import read_novel, tidied, without_site_lines

MOMENT = datetime(2026, 1, 2, tzinfo=timezone.utc)


def slanted(text):
    return f"{ITALIC[0]}{text}{ITALIC[1]}"


def heavy(text):
    return f"{BOLD[0]}{text}{BOLD[1]}"


LINES = [f"Он подумал: {slanted('не может быть')}. И ушёл.", f"{slanted('— Где ты?')} — крикнул он{chr(0xf8f0)}1{chr(0xf8f1)}.", f"Надпись гласила: {heavy(slanted('ВХОДА НЕТ'))}.",
         "Обычная строка, и ещё одна, и ещё.", "Обычная строка подлиннее, чтобы курсив не занимал большую часть книги.", ""]
BOOK = Novel("Снег", "Линь Мо", [Section("Глава 1", 1, LINES[:5])], MOMENT, None, {1: "Примечание."})


class EmphasisTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))

    def saved(self, book, name):
        path = self.folder / name
        writer(path, lambda _: book)(path)
        return path

    def epub(self, body, css=""):
        path = self.saved(BOOK, "base.epub")
        changed = self.folder / "own.epub"
        with zipfile.ZipFile(path) as before, zipfile.ZipFile(changed, "w") as after:
            for info in before.infolist():
                data = before.read(info)
                if info.filename.endswith("part00001.xhtml"):
                    data = re.sub(rb"<body>.*</body>", f"<body><h1>Глава 1</h1>{body}<p>{'Обычные слова без всякого выделения. ' * 5}</p></body>".encode(), data, flags=re.DOTALL)
                if info.filename.endswith(".css"):
                    data += css.encode()
                after.writestr(info, data)
        return [line for section in read_novel(changed, MOMENT).sections for line in section.paragraphs][:-1]

    def test_it_goes_through_every_format_that_has_it(self):
        for name in ("a.epub", "a.fb2", "a.fb2.zip"):
            with self.subTest(name):
                book = read_novel(self.saved(BOOK, name), MOMENT)
                found = [line.replace("\u00a0", " ") for line in book.sections[0].paragraphs]
                self.assertEqual([list(runs(line)) for line in LINES[:5]], [list(runs(line)) for line in found])
                self.assertEqual(book.sections[0].title, "Глава 1")

    def test_the_elements_of_each_format(self):
        page = self.saved(BOOK, "a.html").read_text(encoding="utf-8")
        self.assertIn("Он подумал: <em>не может быть</em>. И ушёл.", page)
        self.assertIn("<strong><em>ВХОДА НЕТ</em></strong>.", page)
        with zipfile.ZipFile(self.saved(BOOK, "a.docx")) as archive:
            document = etree.fromstring(archive.read("word/document.xml"))
        shown = [("".join(run.itertext()), run.find("{*}rPr/{*}i") is not None, run.find("{*}rPr/{*}b") is not None) for run in document.iter("{*}r")]
        self.assertIn(("не может быть", True, False), shown)
        self.assertIn(("ВХОДА НЕТ", True, True), shown)
        self.assertIn((". И ушёл.", False, False), shown)
        text = self.saved(BOOK, "a.txt").read_text(encoding="utf-8")
        self.assertIn("Он подумал: не может быть. И ушёл.", text)
        self.assertIsNone(re.search("[\ue000-\uf8ff]", text + page))

    @skipUnless(can_print(), "PySide6 не установлен")
    def test_a_printed_book(self):
        self.assertGreater(self.saved(BOOK, "a.pdf").stat().st_size, 1000)

    def test_classes_and_styles_of_a_page(self):
        css = ".thought, span.x {font-style: italic} .big { font-weight:700 } h1.none {font-style:italic} .calm {font-style: normal; font-weight: 400}"
        self.assertEqual(classes_of([css]), {"thought": (ITALIC,), "x": (ITALIC,), "big": (BOLD,)})
        self.assertEqual(self.epub('<p>Слово <span class="thought">мысль</span> и <i>ещё</i><i/>.</p><p class="big">Крупно</p><p style="font-style: italic">Письмо</p>'
                                   '<p><b>Имя:<br/>Ли</b> Мо</p><p><i> </i>Пусто 10<sup>8</sup> м<sup>2</sup> и H<sub>2</sub>O</p><blockquote class="x"><p>Раз</p><p>Два</p></blockquote>', css),
                         [f"Слово {slanted('мысль')} и {slanted('ещё')}.", heavy("Крупно"), slanted("Письмо"), heavy("Имя:"), f"{heavy('Ли')} Мо", "Пусто 10⁸ м² и H₂O", slanted("Раз"), slanted("Два")])

    def test_a_book_wholly_in_italics_has_none(self):
        book = Novel("Снег", "", [Section("Глава 1", 1, [slanted("Весь текст книги набран так."), f"И {slanted('этот тоже набран')} {heavy('весь')}."])], MOMENT)
        found = read_novel(self.saved(book, "b.fb2"), MOMENT)
        self.assertEqual(found.sections[0].paragraphs, ["Весь текст книги набран так.", f"И этот тоже набран {heavy('весь')}."])

    def test_the_marks_do_not_hide_a_line_from_the_tidying(self):
        book = Novel("Снег", "", [Section("Глава 1", 1, [slanted("- Привет, - сказал он."), slanted("Спасибо за главу!"), "Спасибо за главу!"])], MOMENT)
        book, gone = without_site_lines(book)
        self.assertEqual(len(gone), 2)
        self.assertEqual(tidied(book)[0].sections[0].paragraphs, [slanted("— Привет, — сказал он.")])

    def test_marks(self):
        self.assertEqual(whole(f"Раз{slanted(heavy(' '))}два"), "Раз два")
        self.assertEqual(plain(heavy(slanted("да"))), "да")
        self.assertEqual(list(runs(f"{ITALIC[1]}а{BOLD[0]}б")), [("а", False, False), ("б", False, True)])
