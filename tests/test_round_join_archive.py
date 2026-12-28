"""A ZIP with a file for every chapter becomes one book, as a folder does."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import struct
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator.cli import main as cli
from ai_translator.joining import join_archive, whole_books


class JoinArchiveTests(TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())).resolve() / "雪夜.zip"

    def pack(self, *entries):
        with zipfile.ZipFile(self.path, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, text in entries:
                archive.writestr(name, text)

    def test_the_chapters_are_put_in_order(self):
        self.pack(("卷一/第10章.txt", "天黑了。"), ("卷一/第2章.txt", "他走了。".encode("gbk")), ("readme.md", "他"), ("前言.txt", "谢谢。"))
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            code = cli(["join", str(self.path)]) or 0
        self.assertEqual(code, 0, output.getvalue())
        self.assertIn("Собрано файлов: 3, от «前言.txt» до «", output.getvalue())
        self.assertEqual(self.path.with_suffix(".txt").read_text(encoding="utf-8"), "前言\n谢谢。\n\n卷一\n第2章\n他走了。\n\n第10章\n天黑了。\n")

    def test_names_in_gbk(self):
        self.pack(("aa1aa.txt", "他走了。"), ("aa2aa.txt", "天黑了。"))
        data = self.path.read_bytes()
        for number in "12":
            data = data.replace(f"aa{number}aa.txt".encode(), "第".encode("gbk") + number.encode() + "章".encode("gbk") + b".txt")
        self.path.write_bytes(data)
        self.assertEqual(join_archive(self.path).text, "第1章\n他走了。\n\n第2章\n天黑了。\n")

    def test_a_name_that_leads_out_stays_inside(self):
        self.pack(("../../第1章.txt", "他走了。"), ("/第2章.txt", "她来了。"), ("C:\\第3章?.txt", "天黑了。"), ("..", ""), ("a/./b/第4章.txt", "天亮了。"))
        joined = join_archive(self.path)
        self.assertEqual(len(joined.files), 4)
        self.assertTrue(all(path.is_relative_to(self.path) for path in joined.files))
        self.assertEqual(sorted(path.name for path in self.path.parent.iterdir()), ["雪夜.zip"])

    def test_what_cannot_be_joined_is_explained(self):
        self.pack(("book.epub", "x"))
        with self.assertRaisesRegex(ValueError, "В архиве лежит книга book.epub"):
            join_archive(self.path)
        self.pack(("a.png", "x"))
        with self.assertRaisesRegex(ValueError, "В архиве нет файлов TXT, страниц HTML или документов Word"):
            join_archive(self.path)
        self.pack(("1.txt", "他走了。"))
        whole = self.path.read_bytes()
        self.path.write_bytes(whole[:40])
        with self.assertRaisesRegex(ValueError, "повреждён"):
            join_archive(self.path)
        locked = bytearray(whole)
        for signature, place in ((b"PK\1\2", 8), (b"PK\3\4", 6)):
            struct.pack_into("<H", locked, whole.index(signature) + place, 1)
        self.path.write_bytes(locked)
        with self.assertRaisesRegex(ValueError, "закрыт паролем"):
            join_archive(self.path)

    def test_separate_books_are_noticed(self):
        folder = self.path.parent / "книги"
        folder.mkdir()
        book = "".join(f"第{number}章\n他走了{number}里。\n" for number in range(1, 8))
        for name, more in (("雪夜", ""), ("春江", "她来了。\n")):
            (folder / f"{name}.txt").write_text(f"{name}\n{book}{more}", encoding="utf-8")
        self.assertTrue(whole_books(sorted(folder.iterdir())))
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            cli(["join", str(folder)])
        self.assertIn("похожи на отдельные книги", output.getvalue())
        (folder / "春江.txt").rename(folder / "雪夜2.txt")
        self.assertFalse(whole_books(sorted(folder.iterdir())))
        (folder / "雪夜2.txt").write_text(book.replace("第1章", "第8章"), encoding="utf-8")
        self.assertFalse(whole_books(sorted(folder.iterdir())))


class DamagedBookTests(TestCase):
    def test_a_damaged_book_is_explained_in_russian(self):
        path = Path(self.enterContext(TemporaryDirectory())).resolve() / "书.fb2.zip"
        text = '<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0"><body><section><p>他走了。</p></section></body></FictionBook>'
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("书.fb2", text)
        whole = path.read_bytes()
        name = whole.rindex("书".encode())
        version = whole.index(b"PK\1\2") + 6
        damaged = {"name": whole[:name] + b"\xff" + whole[name + 1:], "version": whole[:version] + b"\x80" + whole[version + 1:],
                   "cut": whole[:-30], "text": whole.replace("走".encode(), "来".encode(), 1)}
        for what, data in damaged.items():
            with self.subTest(what):
                path.write_bytes(data)
                output = io.StringIO()
                with redirect_stdout(output), redirect_stderr(output):
                    self.assertEqual(cli(["inspect", str(path)]), 1)
                self.assertRegex(output.getvalue(), r"^Ошибка: .*(?:скачайте|Скачайте) книгу заново\.\s*$")
                self.assertNotRegex(output.getvalue(), "codec|file|version|CRC")
