"""Round 514: files typed in Notepad are read in its encodings, inspect tells the size of the translation, a page lets the reader choose the view."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import lxml.html

from ai_translator.cli import main
from ai_translator.config import load_config
from ai_translator.ebook import Novel, Original, Section, writer
from ai_translator.fixes import read_wishes


class TypedFileTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory())).resolve()

    def test_a_list_and_a_profile_in_the_encodings_of_notepad(self):
        wishes, profile = self.folder / "правки.txt", self.folder / "профиль.toml"
        for codec in ("utf-8", "utf-8-sig", "utf-16", "cp1251"):
            with self.subTest(codec):
                wishes.write_bytes("Старик покачал головой => Проверь жест.\n".encode(codec))
                [wish] = read_wishes(wishes)
                self.assertEqual((wish.phrase, wish.remark), ("Старик покачал головой", "Проверь жест."))
                profile.write_bytes('style = "живой диалог"\n'.encode(codec))
                self.assertEqual(load_config(profile, None).style, "живой диалог")
        wishes.write_bytes("他走了".encode("gb18030"))
        with self.assertRaisesRegex(ValueError, "должен быть в кодировке UTF-8"):
            read_wishes(wishes)

    def test_the_size_of_the_translation(self):
        book = self.folder / "book.txt"
        for amount, told in ((100, None), (1000, "В переводе примерно 30 страниц."), (50_000, "В переводе примерно 1 400 страниц.")):
            book.write_text("第一章 雪\n" + "".join(f"她推开门，外面下着雪，一句话也没有说。{number}\n" for number in range(amount)), encoding="utf-8")
            output = io.StringIO()
            with redirect_stdout(output), redirect_stderr(output):
                self.assertEqual(main(["inspect", str(book)]), 0)
            if told is None:
                self.assertNotIn("страниц", output.getvalue())
            else:
                self.assertIn(told, output.getvalue())

    def test_the_view_of_a_page(self):
        page = self.folder / "книга.html"
        for lines, labels in ((["Он ушёл.", Original("他走了。")], 1), (["Он ушёл."], 0)):
            writer(page, lambda _, lines=lines: Novel("Снег", "", [Section("Глава 1", 1, lines)], datetime(2026, 1, 2, tzinfo=timezone.utc)))(page)
            view = lxml.html.fromstring(page.read_bytes()).get_element_by_id("view")
            self.assertEqual(([button.get("data-step") for button in view.findall("button")], len(view.findall("label"))), (["-1", "1"], labels))
            # Without scripts the buttons would do nothing.
            self.assertIn("hidden", view.attrib)
