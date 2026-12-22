"""Round 152: lines that a download site added to a TXT are reported and can be left out."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ai_translator import pipeline
from ai_translator.cli import main as cli
from ai_translator.config import parse_config
from ai_translator.formats import read_book, site_line
from ai_translator.provider import Usage

ADDED = ("(本章完)", "本章完", "（未完待续）", "更多精彩小说请访问：www.example.com", "www.abc.com", "天才一秒记住本站地址：[书屋]",
         "请记住本书首发域名：abc.com。手机版阅读网址：m.abc.com", "PS：求月票！", "求推荐票，求收藏！", "本章未完，请点击下一页继续阅读！")
STORY = ("他打开了www.example.com，屏幕一片空白。", "他说：“本章完了。”", "求你了！", "求婚", "***", "他一秒记住了她的脸。", "她请他记住本站",
         "第一章 求月票", "本章完全不同", "手机响了，他访问了她。", "求收藏家帮忙。他走了。", "全书完", "")
SOURCE = "第一章 雪\n　　他走了。\n　　(本章完)\n\n求月票！\n第二章 雨\n　　她来了。\n"


class SiteLineTests(TestCase):
    def setUp(self):
        self.book = Path(self.enterContext(TemporaryDirectory())) / "book.txt"
        self.book.write_text(SOURCE, encoding="utf-8")

    def test_only_whole_added_lines_count(self):
        for line in ADDED:
            with self.subTest(line=line):
                self.assertTrue(site_line(f"　　{line} \n"))
        for line in STORY:
            with self.subTest(line=line):
                self.assertFalse(site_line(line))

    def test_the_lines_are_left_out_on_request(self):
        book = read_book(self.book)
        self.assertEqual((len(book.sections[0]), book.site_lines), (6, ("(本章完)", "求月票！")))
        book = read_book(self.book, skip_site_lines=True, with_chapters=True)
        self.assertEqual([unit.source for unit in book.sections[0]], ["第一章 雪", "他走了。", "第二章 雨", "她来了。"])
        self.assertEqual([chapter.unit_count for chapter in book.chapters], [2, 2])
        target = self.book.with_name("out.txt")
        book.write(target)
        self.assertEqual(target.read_text(encoding="utf-8"), "第一章 雪\n　　他走了。\n\n第二章 雨\n　　她来了。\n")
        self.assertEqual([len(section.paragraphs) for section in book.arrange("x").sections], [1, 1])

    def test_the_command_line_and_the_profile(self):
        self.assertTrue(parse_config("skip_site_lines = true").skip_site_lines)
        seen = []

        class Backend:
            usage = Usage()

            def check(self):
                pass

            def complete(self, model, instructions, data, schema):
                blocks = json.loads(data)["blocks"]
                seen.extend(block["text"] for block in blocks)
                return {"translations": [{"id": block["id"], "text": "Он ушёл."} for block in blocks]}

        def run(*arguments):
            output = io.StringIO()
            with patch.object(pipeline, "provider_backend", lambda *_: Backend()), \
                    redirect_stdout(output), redirect_stderr(output):
                self.assertEqual(cli([*arguments, "--no-auto-glossary", str(self.book)]) or 0, 0, output.getvalue())
            return output.getvalue()

        self.assertIn("Строк, похожих на вставки сайта: 2. Например: «(本章完)», «求月票！».", run("inspect"))
        self.assertNotIn("вставки сайта", run("inspect", "--skip-site-lines"))
        self.book.write_text(SOURCE.replace("第一章 雪", "他睡了。").replace("第二章 雨", "她睡了。"), encoding="utf-8")
        run("translate", "--skip-site-lines")
        self.assertNotIn("(本章完)", seen)
        self.assertEqual(len(seen), 4)
