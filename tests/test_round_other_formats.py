"""A book in another format or language is met with what to do about it."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator.cli import main as cli


class OtherFormatTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name).resolve()

    def inspect(self, name, content=None):
        path = self.folder / name
        if content is not None:
            path.write_text(content, encoding="utf-8")
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(io.StringIO()):
            status = cli(["inspect", "--json-events", str(path)])
        return status, [json.loads(line) for line in output.getvalue().splitlines()]

    def test_the_message_says_how_to_get_a_supported_file(self):
        for name, hint in (("book.mobi", "обычный текст. Переименуйте его в «book.txt»"), ("book.PDF", "обычный текст. Переименуйте его в «book.txt»"), ("book.log", "с расширением .txt"),
                           ("book", "с расширением .txt"), ("books.zip", "обычный текст. Переименуйте его в «books.txt»"), ("books.rar", "Распакуйте архив"), ("book.xyz", "FB2.ZIP.")):
            with self.subTest(name=name):
                status, events = self.inspect(name, "他走了。")
                self.assertEqual(status, 1)
                self.assertIn(hint, events[-1]["message"])

    def test_a_missing_file_is_told_from_a_folder(self):
        self.assertIn("не найден", self.inspect("missing.txt")[1][-1]["message"])
        (self.folder / "folder.epub").mkdir()
        self.assertIn("Нужен обычный файл", self.inspect("folder.epub")[1][-1]["message"])

    def test_a_japanese_or_korean_book_is_noticed(self):
        for text, expected in (("彼は行った。それは猫です。\n", True), ("그는 大學에 갔다.\n", True), ("他走了，手里拿着の字招牌。\n", False),
                               ("他走了。\n", False)):
            with self.subTest(text=text):
                status, events = self.inspect("book.txt", text * 3)
                self.assertEqual(status, 0)
                self.assertEqual(any(event["event"] == "language" for event in events), expected)

    def test_characters_that_the_site_took_away_are_noticed(self):
        for text, places in (("他\ue3e8很久，\ue4a1黑了。\n她\ufffd了。\n", 3), ("他走了\ue3e8很久。\n", 0), ("他走了。\n", 0)):
            with self.subTest(text=text):
                status, events = self.inspect("book.txt", text)
                found = [event for event in events if event["event"] == "lost_characters"]
                self.assertEqual((status, [event["places"] for event in found]), (0, [places] if places else []))
        self.assertIn("«他\ue3e8很久", self.inspect("book.txt", "他\ue3e8很久，\ue4a1黑了。\n她\ufffd了。\n")[1][0]["message"])


if __name__ == "__main__":
    from unittest import main
    main()
