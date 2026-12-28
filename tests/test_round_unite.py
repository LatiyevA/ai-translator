"""Round 471: finished volumes and parts become one book."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipIf
from unittest.mock import patch

from test_round_pictures import COVER, LAKE, MAP

from ai_translator.cli import main as cli
from ai_translator.ebook import Novel, Picture, Section, write_epub, writer
from ai_translator.mcp_server import ServerError, Translator
from ai_translator.uniting import books_in, read_novel, unite

try:
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    from ai_translator.desktop import Window
except ModuleNotFoundError as exc:
    if exc.name not in {"PySide6", "shiboken6"}:
        raise
    QApplication = None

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

    def test_a_long_book_is_divided(self):
        sections = [Section("Том 1", 1, []), *(Section(f"Глава {number}", 2, [f"Текст {number}."]) for number in range(1, 5)),
                    Section("Том 2", 1, []), *(Section(f"Глава {number}", 2, [f"Текст {number}." + (NOTE if number == 7 else "")]) for number in range(5, 8))]
        source = self.save(Novel("Снег", "Линь Мо", sections, MOMENT, COVER, {1: "Ли — полкилометра."}), "книга.epub")
        self.run_cli(source, "-o", self.folder / "части.fb2.zip", "--chapters-per-file", 4)
        first, second = (read_novel(self.folder / f"части.{part}.fb2.zip", MOMENT) for part in ("1-4", "5-7"))
        self.assertEqual((first.title, second.title, second.cover, first.notes, second.notes), ("Снег, главы 1–4", "Снег, главы 5–7", COVER, {}, {1: "Ли — полкилометра."}))
        self.assertEqual([section.title for section in second.sections if section.title], ["Том 2", "Глава 5", "Глава 6", "Глава 7"])
        self.assertNotEqual(first.identifier, second.identifier)
        # Together they are the book again.
        self.assertEqual(unite([first, second]).title, "Снег")
        self.run_cli(source, "-o", self.folder / "целая.epub", "--chapters-per-file", 7)
        self.assertTrue((self.folder / "целая.epub").exists())

    def test_the_original_of_a_bilingual_text_stays_apart(self):
        path = self.folder / "книга.zh-ru.txt"
        path.write_text("Глава 1. Снег\nОн ушёл.\n他走了。\n", encoding="utf-8")
        self.run_cli(path, "-o", self.folder / "книга.fb2")
        self.assertIn('<p>Он ушёл.</p><p xml:lang="zh">他走了。</p>', (self.folder / "книга.fb2").read_text(encoding="utf-8"))

    def test_volumes_that_spell_a_name_in_two_ways(self):
        for number, name in ((1, "Сюй Фэн"), (2, "Сюй Фен")):
            (self.folder / f"том {number}.txt").write_text(f"Глава {number}. Снег\nЛинь Юэ и Линь Юй ушли.\n" + f"{name} ушёл в горы.\n" * (9 - number), encoding="utf-8")
        books = [str(self.folder / "том 1.txt"), str(self.folder / "том 2.txt")]
        said = self.run_cli(*books, "-o", self.folder / "а.txt")
        self.assertIn("В книгах имена пишутся по-разному: «Сюй Фен» и «Сюй Фэн». Одинаково их напишет та же команда с --rename \"Сюй Фен=Сюй Фэн\".", str(said))
        self.assertNotIn("пишутся по-разному", str(self.run_cli(*books, "-o", self.folder / "б.txt", "--rename", "Сюй Фен=Сюй Фэн")))
        self.assertEqual({"Сюй Фен": "Сюй Фэн"}, Translator().unite_books(books, str(self.folder / "в.txt"))["two_spellings"])

    def test_the_chapters_of_a_folder_become_a_book(self):
        folder = self.folder / "Снежная ночь"
        folder.mkdir()
        for number in (1, 2, 10):
            (folder / f"Глава {number}.html").write_text(f"<h1>Снег</h1><div><p>Он ушёл далеко, глава {number}.</p><p>Она ждала его дома.</p></div>", encoding="utf-8")
        self.assertIn("Книга собрана из глав папки, заголовков: 3. Название: «Снежная ночь».", self.run_cli(folder, "-o", self.folder / "книга.epub"))
        book = read_novel(self.folder / "книга.epub", MOMENT)
        self.assertEqual([section.title for section in book.sections if section.title], ["Глава 1", "Глава 2", "Глава 10"])
        self.assertEqual(book.sections[-1].paragraphs, ["Он ушёл далеко, глава 10.", "Она ждала его дома."])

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

    def test_one_book_changes_its_format(self):
        book = self.save(volume("Комната 9", cover=COVER, note="Ли — полкилометра."), "комната.epub")
        self.assertIn("Книга сохранена в другом формате, заголовков: 3.", self.run_cli(book, "-o", self.folder / "a.fb2", "--author", "Другой"))
        found = read_novel(self.folder / "a.fb2", MOMENT)
        self.assertEqual((found.title, found.author, found.cover, len(found.notes), len(found.sections)), ("Комната 9", "Другой", COVER, 1, 3))

    def test_the_cover_that_the_reader_wants(self):
        one, picture, target = self.save(volume("Том 1", cover=COVER), "1.epub"), self.folder / "lake.png", self.folder / "a.epub"
        picture.write_bytes(LAKE.data)
        self.run_cli(one, "-o", target, "--cover", picture)
        self.assertEqual(read_novel(target, MOMENT).cover, LAKE)
        self.assertIn("не хранит обложку", self.run_cli(one, "-o", self.folder / "a.txt", "--cover", picture, code=2))
        self.assertIn("Файл обложки не найден", self.run_cli(one, "-o", self.folder / "b.epub", "--cover", self.folder / "no.png", code=2))
        self.assertIn("JPEG или PNG", self.run_cli(one, "-o", self.folder / "b.epub", "--cover", one, code=1))
        Translator().unite_books([str(one)], str(self.folder / "c.fb2"), cover=str(picture))
        self.assertEqual(read_novel(self.folder / "c.fb2", MOMENT).cover, LAKE)

    def test_what_cannot_be_united(self):
        one = self.save(volume("Том 1"), "1.epub")
        (self.folder / "empty").mkdir()
        self.assertIn("книг не нашлось", self.run_cli(self.folder / "empty", "-o", self.folder / "a.epub", code=1))
        self.assertIn("не найден", self.run_cli(one, self.folder / "2.epub", "-o", self.folder / "a.epub", code=2))
        self.assertIn("в одном из форматов", self.run_cli(one, one, "-o", self.folder / "a.rtf", code=2))
        (self.folder / "a.mp3").write_bytes(b"")
        self.assertIn("а не a.mp3", self.run_cli(one, self.folder / "a.mp3", "-o", self.folder / "a.epub", code=1))
        two = self.save(volume("Том 2"), "2.epub")
        self.run_cli(one, two, "-o", one, code=1)
        events = [json.loads(line) for line in self.run_cli(one, two, "-o", self.folder / "a.fb2", "--json-events").splitlines()]
        self.assertEqual([event["event"] for event in events], ["united", "output"])
        self.assertIn("уже существует", self.run_cli(one, two, "-o", self.folder / "a.fb2", code=1))

    def test_an_agent_asks_for_the_same(self):
        books = [str(self.save(volume(f"Снежная ночь {number}"), f"{number}.epub")) for number in (1, 2)]
        target = self.folder / "всё.fb2"
        answer = Translator().unite_books(books, str(target.with_name("части.epub")), chapters_per_file=3)
        self.assertEqual([Path(path).name for path in answer["saved"]], ["части.1-3.epub", "части.4-6.epub"])
        answer = Translator().unite_books(books, str(target), author="Другой")
        self.assertEqual((answer["book"], answer["chapters"], answer["title"], answer["books"]), (str(target), 8, "Снежная ночь", ["1.epub", "2.epub"]))
        self.assertEqual(read_novel(target, MOMENT).author, "Другой")
        with self.assertRaisesRegex(ServerError, "уже существует"):
            Translator().unite_books(books, str(target))


@skipIf(QApplication is None, "Нужен Qt для десктопных тестов")
class UniteWindowTests(TestCase):
    def test_the_window_unites_books(self):
        QApplication.instance() or QApplication([])
        folder = Path(self.enterContext(TemporaryDirectory())).resolve()
        with patch("ai_translator.desktop.QSettings", lambda *_: QSettings(str(folder / "settings.ini"), QSettings.Format.IniFormat)):
            window = Window()
        self.addCleanup(window.close)
        for number in (10, 2):
            write_epub(volume(f"Снежная ночь. Том {number}"), folder / f"том {number}.epub")

        def choose(target, chosen="", names=("том 10.epub", "том 2.epub")):
            with patch("ai_translator.desktop.QFileDialog.getOpenFileNames", return_value=([str(folder / name) for name in names], "")), \
                    patch("ai_translator.desktop.QFileDialog.getSaveFileName", return_value=(str(target) if target else "", chosen)) as asked:
                window.reading.unite.click()
            return asked

        asked = choose(folder / "серия", "FB2 (*.fb2)")
        self.assertEqual(Path(asked.call_args.args[2]).name, "Снежная ночь.epub")
        self.assertTrue(asked.call_args.args[3].startswith("EPUB (*.epub);;TXT (*.txt)"))
        self.assertEqual(window.status.text(), "Книга «Снежная ночь» собрана из файлов: том 2.epub, том 10.epub · серия.fb2")
        self.assertEqual(shape(read_novel(folder / "серия.fb2", MOMENT))[0], (1, "Снежная ночь. Том 2"))
        choose(None)
        self.assertEqual(window.status.text(), "Книги не соединены.")
        with patch("ai_translator.desktop.MANY_CHAPTERS", 5), patch("ai_translator.desktop.CHAPTERS_APART", 4):
            for apart in (True, False):
                with patch("ai_translator.desktop.dialogs.confirm", return_value=apart):
                    choose(folder / f"том{apart}.epub")
        self.assertEqual({path.name for path in folder.glob("том[TF]*")}, {"томTrue.1-4.epub", "томTrue.5-6.epub", "томFalse.epub"})
        for number, name in ((4, "Сюй Фэн"), (5, "Сюй Фен")):
            (folder / f"том {number}.txt").write_text(f"Глава {number}. Снег\n" + f"{name} ушёл в горы.\n" * (10 - number), encoding="utf-8")
        for alike in (True, False):
            with patch("ai_translator.desktop.dialogs.confirm", return_value=alike) as asked:
                choose(folder / f"имена{alike}.txt", names=("том 4.txt", "том 5.txt"))
            self.assertIn("«Сюй Фен» и «Сюй Фэн»", asked.call_args.args[2])
            self.assertEqual("Сюй Фен" in (folder / f"имена{alike}.txt").read_text(encoding="utf-8"), not alike)
        rough = folder / "том 3.txt"
        rough.write_text("Глава 1. Снег\n" + "- Привет, - сказал он...\n" * 6, encoding="utf-8")
        for tidy in (True, False):
            with patch("ai_translator.desktop.dialogs.confirm", return_value=tidy) as asked:
                choose(folder / f"чисто{tidy}.txt", names=("том 3.txt",))
            self.assertIn("посередине: 6.", asked.call_args.args[2])
        self.assertIn("— Привет, — сказал он…", (folder / "чистоTrue.txt").read_text(encoding="utf-8"))
        self.assertIn("- Привет, - сказал он...", (folder / "чистоFalse.txt").read_text(encoding="utf-8"))
        choose(folder / "a.docx", names=("том 2.epub",))
        self.assertEqual(window.status.text(), "Книга сохранена · a.docx")
        choose(folder / "том 2.epub")
        self.assertIn("Не удалось соединить книги.", window.status.text())
