"""Round 495: a folder with chapters, an archive, a saved page and a Markdown file are translated at once."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import quopri
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator.cli import main as cli
from ai_translator.webpage import story_lines

PAGE = "<html><head><title>第一章 初雪_网</title></head><body><div class='menu'><a href='#'>首页</a></div><div id='c'><p>她推开门。</p><p>雪下得很大，他一直没有回来。</p></div></body></html>"


class AtOnceTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name).resolve()

    def inspect(self, path, *options, code=0):
        with redirect_stdout(io.StringIO()) as printed, redirect_stderr(printed):
            self.assertEqual(cli(["inspect", *options, str(path)]), code, printed.getvalue())
        return printed.getvalue()

    def chapter(self, number, text="她推开门，外面下着雪。"):
        (self.folder / "雪夜").mkdir(exist_ok=True)
        (self.folder / "雪夜" / f"第{number}章.txt").write_text(f"第{number}章 雪\n{text}{number}\n", encoding="utf-8")

    def test_a_folder_grows(self):
        book = self.folder / "雪夜.txt"
        self.chapter(2)
        self.chapter(1)
        printed = self.inspect(self.folder / "雪夜")
        self.assertIn("Собрано файлов: 2, от «第1章.txt» до «第2章.txt». Книга сохранена рядом: 雪夜.txt.", printed)
        self.assertIn("Абзацев с китайским текстом: 4.", printed)
        self.assertNotIn("Собрано", self.inspect(self.folder / "雪夜"))
        self.chapter(10)
        self.assertIn("Добавлены новые главы: 雪夜.txt. Файлов теперь 3, последний «第10章.txt».", self.inspect(self.folder / "雪夜"))
        self.assertIn("第10章 雪", book.read_text(encoding="utf-8"))
        # What the reader put right by hand is kept.
        mended = book.read_text(encoding="utf-8").replace("外面下着雪", "外面下着大雪")
        book.write_text(mended, encoding="utf-8")
        self.chapter(11)
        self.assertIn("изменились не только в конце", self.inspect(self.folder / "雪夜"))
        self.assertEqual(book.read_text(encoding="utf-8"), mended)

    def test_the_encoding_is_that_of_the_chapters(self):
        self.chapter(1)
        chapter = self.folder / "雪夜" / "第1章.txt"
        chapter.write_bytes(chapter.read_text(encoding="utf-8").encode("gb18030"))
        self.assertIn("她推开门", self.inspect(self.folder / "雪夜", "--encoding", "gb18030"))
        self.assertIn("她推开门", (self.folder / "雪夜.txt").read_text(encoding="utf-8"))

    def test_separate_books_are_not_joined(self):
        (self.folder / "книги").mkdir()
        for name, text in (("雪夜", "她推开门。"), ("江湖", "他走进客栈。")):
            (self.folder / "книги" / f"{name}.txt").write_text("".join(f"第{number}章 {name}\n{text}{number}\n" for number in range(1, 9)), encoding="utf-8")
        self.assertIn("Книга 2 из 2: 雪夜.txt", self.inspect(self.folder / "книги"))
        self.assertFalse((self.folder / "книги.txt").exists())

    def test_an_archive_and_a_page(self):
        with zipfile.ZipFile(self.folder / "главы.zip", "w") as archive:
            for number in (1, 2):
                archive.writestr(f"{number}.txt", f"第{number}章 雪\n她推开门。{number}\n")
        self.assertIn("Собрано файлов: 2, от «1.txt» до «2.txt».", self.inspect(self.folder / "главы.zip"))
        page = self.folder / "страница.html"
        page.write_text(PAGE, encoding="utf-8")
        self.assertIn("Текст взят из файла «страница.html»", self.inspect(page))
        self.assertEqual((self.folder / "страница.txt").read_text(encoding="utf-8").split(), ["第一章", "初雪", "她推开门。", "雪下得很大，他一直没有回来。"])

    def test_a_page_in_one_file(self):
        def saved(page, charset):
            return (b"From: <Saved by Blink>\r\nMIME-Version: 1.0\r\nContent-Type: multipart/related; type=\"text/html\"; boundary=\"B\"\r\n\r\n"
                    b"--B\r\nContent-Type: text/html\r\n\r\n<p>\xe5\xb9\xbf\xe5\x91\x8a</p>\r\n--B\r\nContent-Type: text/html" + charset + b"\r\nContent-Transfer-Encoding: quoted-printable\r\n\r\n"
                    + quopri.encodestring(page) + b"\r\n--B\r\nContent-Type: image/png\r\nContent-Transfer-Encoding: base64\r\n\r\nAAAA\r\n--B--\r\n")

        path = self.folder / "страница.mhtml"
        for data in (saved(PAGE.encode(), b""), saved(PAGE.encode("big5", "ignore"), b"; charset=big5"), saved(PAGE.encode("gb18030"), b"; charset=gb2312")):
            path.write_bytes(data)
            lines = story_lines(path)
            self.assertTrue(lines[0].startswith("第一章"), lines)
            self.assertEqual(len(lines), 3, lines)
        path.write_bytes(b"MIME-Version: 1.0\r\n\r\n")
        self.assertIn("не похож на сохранённую страницу", self.inspect(path, code=1))

    def test_markdown(self):
        path = self.folder / "雪夜.md"
        path.write_text('---\ntitle: 雪\n---\n第一章 初雪\n=====\n\n她推开门。**雪**下得*很大*。[^1] snake_case_x 不变，2\\*3。\n> 他说：“走吧。”\n![图](a.png)看[这里](http://a.b/c_(d)_e "t")。`代码`&nbsp;完<br>下一行\n'
                        "* 二\n* * *\n## 第二章 夜 ##\n他走了。\n\n[^1]: 注释。\n[ref]: http://x.y\n", encoding="utf-8")
        self.assertEqual([line for line in story_lines(path) if line], [
            "第一章 初雪", "她推开门。雪下得很大。 snake_case_x 不变，2*3。", "他说：“走吧。”", "看这里。代码\u00a0完", "下一行", "二", "（注：注释。）", "***", "第二章 夜", "他走了。"])
        self.assertIn("Текст взят из файла «雪夜.md»", self.inspect(path))
        path.write_text("# 第一章 雪\n\n10<sup>8</sup>米，H~2~O，x^2^，a~b~c，==重点==，a == b == c。[^甲]\n他走了。[^2]\n\n| 姓名 | 年龄 |\n|:--|--:|\n| 李\\|明 | **20** |\n\n"
                        "<ruby>林<rp>(</rp><rt>lín</rt></ruby>来了 | 走了。\n\n[^甲]: 注一，\n    第二行。\n\n[^2]: Прим.: да.\n[^9]: 没有人用。\n", encoding="utf-8")
        self.assertEqual([line for line in story_lines(path) if line], [
            "第一章 雪", "10⁸米，H₂O，x²，a~b~c，重点，a == b == c。", "他走了。", "（注：注一， 第二行。）", "(Примечание: да.)", "姓名 年龄", "李|明 20", "林来了 | 走了。", "9. 没有人用。"])
