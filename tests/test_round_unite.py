"""Round 471: finished volumes and parts become one book."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from test_round_pictures import COVER, LAKE, MAP

from ai_translator.cli import main as cli
from ai_translator.ebook import Novel, Picture, Section, writer
from ai_translator.uniting import books_in, read_novel, unite

MOMENT = datetime(2026, 1, 2, tzinfo=timezone.utc)
NOTE = "\uf8f01\uf8f1"


def volume(title, first=1, amount=3, cover=None, author="Линь Мо", note=""):
    sections = [Section(f"Глава {number}. Снег", 1, [f"Текст главы {number} книги «{title}».", "Он ушёл."]) for number in range(first, first + amount)]
    if note:
        sections[0].paragraphs[0] += NOTE
    return Novel(title, author, sections, MOMENT, cover, {1: note} if note else {})


def shape(book):
    return [(section.level, section.title) for section in book.sections]


class UniteTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory())).resolve()

    def save(self, book, name):
        path = self.folder / name
        writer(path, lambda _: book)(path)
        return path

    def run_cli(self, *arguments, code=0):
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(cli(["unite", *map(str, arguments)]) or 0, code, output.getvalue())
        return output.getvalue()

    def test_volumes_get_headings_of_their_own(self):
        book = unite([volume("Снежная ночь. Том 1", cover=COVER, note="Ли — полкилометра."), volume("Снежная ночь. Том 2", cover=LAKE, note="Шичэнь — два часа.")])
        self.assertEqual(shape(book), [(1, "Снежная ночь. Том 1"), (2, "Глава 1. Снег"), (2, "Глава 2. Снег"), (2, "Глава 3. Снег"),
                                       (1, "Снежная ночь. Том 2"), (2, "Глава 1. Снег"), (2, "Глава 2. Снег"), (2, "Глава 3. Снег")])
        self.assertEqual((book.title, book.author, book.cover, book.notes), ("Снежная ночь", "Линь Мо", COVER, {1: "Ли — полкилометра.", 2: "Шичэнь — два часа."}))
        self.assertIn("\uf8f02\uf8f1", book.sections[5].paragraphs[0])
        [picture] = book.sections[4].paragraphs
        self.assertIsInstance(picture, Picture)
        self.assertEqual(picture.image, LAKE)

    def test_parts_of_a_novel_go_on(self):
        first, second = volume("Снежная ночь, главы 1–3", 1), volume("Снежная ночь, главы 3–5", 3)
        second.sections[0] = Section(first.sections[-1].title, 1, list(first.sections[-1].paragraphs))
        book = unite([first, second], author="Другой")
        self.assertEqual(shape(book), [(1, f"Глава {number}. Снег") for number in range(1, 6)])
        self.assertEqual((book.title, book.author), ("Снежная ночь", "Другой"))
        for title, wanted in (("Путь меча (часть 2)", "Путь меча"), ("Комната 9", "Комната 9"), ("1984", "1984"), ("Том 3", "Том 3"), ("Мир", "Мир")):
            self.assertEqual(unite([volume(title), volume(title, 4)]).title, wanted)
        self.assertEqual(unite([volume("Путь меча 1"), volume("Путь меча 2", 4)]).title, "Путь меча")
        self.assertEqual(unite([volume("Путь меча I"), volume("Песнь льда II")]).title, "Путь меча I")

    def test_books_of_any_format(self):
        novels = [volume("Том 1", cover=COVER, note="Ли — полкилометра."), volume("Том 2", cover=MAP)]
        for ending in (".epub", ".fb2", ".fb2.zip", ".docx", ".txt"):
            paths = [self.save(book, f"{ending[1:]}/том {number}{ending}") if (self.folder / ending[1:]).mkdir(exist_ok=True) is None else None
                     for number, book in ((10, novels[1]), (2, novels[0]))]
            with self.subTest(ending):
                self.assertEqual([path.name for path in books_in(paths[0].parent)], [f"том 2{ending}", f"том 10{ending}"])
                target = self.folder / f"всё{ending}.epub"
                printed = self.run_cli(paths[0].parent, "-o", target, "--title", "Снежная ночь")
                self.assertIn("Собрано книг: 2, заголовков: 8. Название: «Снежная ночь».", printed)
                book = read_novel(target, MOMENT)
                self.assertEqual([title for _, title in shape(book)].count("Глава 2. Снег"), 2)
                self.assertEqual(book.title, "Снежная ночь")
                self.assertIn("Текст главы 3 книги «Том 2».", " ".join(line for section in book.sections for line in section.paragraphs))
                if ending in (".epub", ".fb2", ".fb2.zip"):
                    self.assertEqual((book.cover, list(book.pictures), list(book.notes.values())), (COVER, [MAP], ["Ли — полкилометра."]))

    def test_what_cannot_be_united(self):
        one = self.save(volume("Том 1"), "1.epub")
        self.assertIn("нужны хотя бы две", self.run_cli(one, "-o", self.folder / "a.epub", code=1))
        self.assertIn("не найден", self.run_cli(one, self.folder / "2.epub", "-o", self.folder / "a.epub", code=2))
        self.assertIn("в одном из форматов", self.run_cli(one, one, "-o", self.folder / "a.pdf", code=2))
        (self.folder / "a.mp3").write_bytes(b"")
        self.assertIn("а не a.mp3", self.run_cli(one, self.folder / "a.mp3", "-o", self.folder / "a.epub", code=1))
        two = self.save(volume("Том 2"), "2.epub")
        self.run_cli(one, two, "-o", one, code=1)
        events = [json.loads(line) for line in self.run_cli(one, two, "-o", self.folder / "a.fb2", "--json-events").splitlines()]
        self.assertEqual([event["event"] for event in events], ["united", "output"])
        self.assertIn("уже существует", self.run_cli(one, two, "-o", self.folder / "a.fb2", code=1))
