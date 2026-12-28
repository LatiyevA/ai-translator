"""Round 498: a translation that its team keeps as a folder of chapters is checked and gone on from, in an old encoding too."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from ai_translator import pipeline
from ai_translator.checking import read_paragraphs, read_translation
from ai_translator.cli import main
from ai_translator.mcp_server import ServerError, Translator
from ai_translator.txt_reading import russian_text
import test_round_ready as ready

CHAPTERS = [ready.LINES[:4], ready.LINES[4:7], ready.LINES[7:]]
PAGE = ("<html><head><title>Снег</title></head><body><div class='menu'><a href='#'>Главная</a> <a href='#'>Все главы книги</a></div>"
        "<h1>Снег над крепостью</h1><div class='t'>{}</div><div class='comments'><p>Спасибо за перевод!</p></div></body></html>")


class ChapterFolderTests(TestCase):
    write, run_cli = ready.ReadyTests.write, ready.ReadyTests.run_cli

    def setUp(self):
        ready.ReadyTests.setUp(self)
        self.team = self.directory / "перевод"
        self.team.mkdir()
        for number, chapter in enumerate(CHAPTERS[:2], 1):
            page = PAGE.format("".join(f"<p>{text}</p>" for _, text in chapter[1:]))
            (self.team / f"Глава {number}.html").write_bytes(page.encode("cp1251"))

    def check(self, *arguments):
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(main(["check", *map(str, arguments)]) or 0, 0, output.getvalue())
        return output.getvalue()

    def test_the_pages_are_the_chapters(self):
        self.assertEqual([(item.text, item.opens) for item in read_paragraphs(self.team)],
                         [("Глава 1", 1), *((text, None) for _, text in ready.LINES[1:4]), ("Глава 2", 2), *((text, None) for _, text in ready.LINES[5:7])])
        packed = self.directory / "перевод.zip"
        with zipfile.ZipFile(packed, "w") as archive:
            for page in self.team.iterdir():
                archive.write(page, page.name)
        self.assertEqual(read_paragraphs(packed), read_paragraphs(self.team))

    def test_both_may_be_folders(self):
        chapters = self.directory / "главы"
        chapters.mkdir()
        for number, chapter in enumerate(CHAPTERS, 1):
            (chapters / f"{number}.txt").write_text("\n".join(source for source, _ in chapter), encoding="utf-8")
        self.assertIn("Абзацев в оригинале 10, в переводе 7. Стоит проверить мест: 3 (абзацы без перевода 3).", self.check(chapters, self.team))

    def test_an_agent_may_name_the_folder(self):
        places = self.directory / "места.html"
        result = Translator().check_translation(str(self.book.resolve()), str(self.team.resolve()), save_places=str(places.resolve()))
        self.assertEqual((result["items_total"], Path(result["check"]).name), (3, "места.html"))
        with self.assertRaisesRegex(ServerError, "join_chapters"):
            Translator().estimate(str(self.team.resolve()))

    def test_the_book_goes_on_from_the_folder(self):
        status, text = self.run_cli("--ready", self.team)
        self.assertEqual(status, 0, text)
        self.assertIn("Готовых абзацев взято: 7 из 10.", text)

    def test_old_encodings(self):
        lines = [russian.replace("«", '"').replace("»", '"') for _, russian in ready.LINES]
        for codec in ("cp1251", "koi8-r", "cp866"):
            with self.subTest(codec):
                self.ready.write_bytes("\n".join(lines).encode(codec))
                self.assertEqual([item.text for item in read_translation(self.ready)], lines)
        self.assertIsNone(russian_text("\n".join(source for source, _ in ready.LINES).encode("gb18030")))
        self.assertIsNone(russian_text(" ".join("".join(source for source, _ in ready.LINES)).encode("big5", "ignore")))

    def test_a_folder_with_books_names_them(self):
        shelf = self.directory / "книги"
        shelf.mkdir()
        (shelf / "雪夜.epub").write_bytes(b"PK")
        output = io.StringIO()
        with patch.object(pipeline, "provider_backend", lambda *_: self.backend), redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(main(["join", str(shelf)]), 1)
        self.assertIn("лежат готовые книги: 雪夜.epub. Соединять в них нечего.", output.getvalue())
