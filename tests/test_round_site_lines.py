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
from ai_translator.formats import read_book
from ai_translator.txt_structure import site_line, without_site_words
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

    def test_words_to_the_readers_and_page_buttons(self):
        for line in (
            "（本章完）", "本章未完，请点击下一页继续阅读", "手机用户请浏览m.biquge.com阅读，更优质的阅读体验。", "最新网址：www.biquge.com", "请记住本书首发域名：www.xx.com。手机版阅读网址：m.xx.com",
            "天才一秒记住本站地址：[笔趣阁] https://www.biqu.com最快更新！无广告！", "一秒记住【笔趣阁】www.biquge.info，精彩小说无弹窗免费阅读！", "求月票！求推荐票！", "求收藏，求推荐，求月票！！！", "PS：求月票！",
            "ps:今天有事，晚点更新。", "PS：第二更送到，求推荐票。", "作者有话说：今天写得少，抱歉。", "作者有话要说：", "感谢“书友123”的打赏！", "感谢书友2019的500起点币打赏", "未完待续。", "（未完待续）", "未完待续……",
            "【未完待续】", "（第三更）", "推荐一本好书《仙路》，作者大大很勤奋。", "本书由起点中文网首发", "更多精彩小说请访问 www.txt80.com", "本站所有小说均由网友上传", "txt小说下载", "免费TXT小说下载 www.xx.net",
            "本文来自晋江文学城", "[收藏本章节]", "上一章 目录 下一章", "上一页 返回目录 下一页", "→→点击下一页继续阅读", "加入书签", "温馨提示：方向键左右(← →)前后翻页", "小说网友请提示:长时间阅读请注意眼睛的休息。",
            "推荐阅读：《大主宰》《斗破苍穹》", "手机阅读更方便，扫描二维码", "https://www.69shu.com/txt/1234/5678", "本章字数：3021", "字数：3021", "更新时间：2015-03-02 12:00",
            "章节错误,点此举报(免注册)", "喜欢斗破请大家收藏：(www.xx.com)斗破小说网更新速度全网最快。", "内容更新后，请重新刷新页面，即可获取最新更新！", "您可以在百度里搜索“仙逆 笔趣阁”查找最新章节！", "亲,点击进去,给个好评呗,分数越高更新越快",
            "新书上传，求支持！", "新书《XX》已发布，求收藏！", "明天恢复两更。", "今天请假一天。", "（求订阅！）", "（感谢各位的支持）", "Ps.今日一更",
        ):
            with self.subTest(line):
                self.assertTrue(site_line(line))
        for line in (
            "今天请假一天，他想陪陪孩子，于是一早就给老板打了电话，说自己病了。", "“今天请假一天。”他说。", "第二更时分，外面有人敲门。", "第三更天，他醒了。", "二更！", "求求你，放过我！", "求推荐信的人排成长队。", "感谢上苍！", "感谢你的支持。",
            "感谢大家的支持！他举起酒杯。", "感谢各位的支持！", "他是作者。", "作者说得对。", "作者已经死了。", "明天三更，城外见。", "明日三更，城隍庙见！", "今天三更，不见不散。", "今夜三更时分动手。", "目录上写着他的名字。",
            "他打开下一页。", "下一章的内容让他吃惊。", "点击鼠标，他打开了邮件。", "温馨提示：请带好随身物品。", "新书上架，他的名字排在第一。", "新书发布会开始了。", "推荐一本书吧。", "推荐一本好书给我。",
            "你可以在百度上搜索他的名字，看看他是什么人。", "内容更新后他又看了一遍。", "手机阅读器坏了。", "本书由他一人写成。", "本文来自一位老兵的日记。", "字数：三千", "时间：2015年", "PS游戏机坏了。", "ps, 我爱你",
            "收藏本书的人不多。", "书签", "目录", "下载", "小说下载完了，他关上电脑。", "章节错误让老师很生气。", "亲，点击这里。", "（今天第一次更衣）", "【第三更夫】",
            "→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→→",
            " |  |  |  |  |  |  |  |  |  |  |  |  |  |  |  |  |  |  |  |  |  |  |  |  |  | ",
        ):
            with self.subTest(line):
                self.assertFalse(site_line(line))

    def test_a_note_of_the_site_in_brackets(self):
        for line in ("(www.biquge.com)", "【笔趣阁www.biquge.com】", "（本章未完，请翻页）", "w w w . b i q u g e . c o m", "( 本章未完 点击下一页继续 )"):
            with self.subTest(line):
                self.assertTrue(site_line(line))
        for line in ("（他的朋友）", "【系统提示】", "（本章）", "（他打开www.biquge.com，看了很久很久，然后关上了电脑，出门去找他的朋友）", "www", "w w w"):
            with self.subTest(line):
                self.assertFalse(site_line(line))

    def test_what_a_site_wrote_into_a_paragraph(self):
        for text, rest, found in (
            ("他走了。(www.biquge.com)她来了。", "他走了。她来了。", ["(www.biquge.com)"]),
            ("他走了【笔趣阁www.biquge.com】很久。", "他走了很久。", ["【笔趣阁www.biquge.com】"]),
            ("他走了。最新网址：www.biquge.com", "他走了。", ["最新网址：www.biquge.com"]),
            ("天才一秒记住本站地址：www.biquge.com。他走了。", "他走了。", ["天才一秒记住本站地址：www.biquge.com。"]),
            ("他走了。（本章未完，请翻页）", "他走了。", ["（本章未完，请翻页）"]),
        ):
            with self.subTest(text):
                self.assertEqual(without_site_words(text), (rest, found))
        for text in ("他打开www.biquge.com，看了一会儿。", "“最新网址是www.biquge.com。”他说。", "他走了（他的朋友也走了）。", "他说一秒记住了她的脸。", "她一秒记住了他。"):
            with self.subTest(text):
                self.assertEqual(without_site_words(text), (text, []))

    def test_the_rest_of_such_a_paragraph_stays_in_every_format(self):
        folder = self.book.parent
        self.book.write_text("第一章 雪\n　　他走了。(www.biquge.com)她来了。\n　　天黑了。\n", encoding="utf-8")
        whole = read_book(self.book)
        self.assertEqual(whole.site_lines, ("(www.biquge.com)",))
        for suffix in (".txt", ".epub", ".fb2"):
            source, target = folder / f"book{suffix}", folder / f"out{suffix}"
            if suffix != ".txt":
                whole.writer(source, self.book)(source)
            with self.subTest(suffix):
                self.assertEqual(read_book(source).site_lines, ("(www.biquge.com)",))
                book = read_book(source, skip_site_lines=True)
                self.assertIn("他走了。她来了。", [unit.source for section in book.sections for unit in section])
                next(unit for section in book.sections for unit in section if unit.source == "他走了。她来了。").replace("Он ушёл.")
                book.write(target)
                self.assertNotIn("biquge", " ".join(unit.source for section in read_book(target).sections for unit in section))

    def test_a_chapter_shown_on_several_pages(self):
        self.book.write_text("第1章 雪(1/2)\n他走了。\n第1章 雪(2/2)\n天黑了。\n第2章 雨（上）\n她来了。\n第2章 雨（下）\n天亮了。\n第3章 比分(3/4)\n完了。\n", encoding="utf-8")
        whole = read_book(self.book, with_chapters=True)
        self.assertEqual((len(whole.chapters), whole.site_lines), (5, ("第1章 雪(2/2)", "第1章 雪(1/2)")))
        book = read_book(self.book, with_chapters=True, skip_site_lines=True)
        self.assertEqual([chapter.title for chapter in book.chapters], ["第1章 雪", "第2章 雨（上）", "第2章 雨（下）", "第3章 比分(3/4)"])
        self.assertEqual([unit.source for unit in book.sections[0]][:3], ["第1章 雪", "他走了。", "天黑了。"])

    def test_an_epub_and_an_fb2(self):
        folder = self.book.parent
        book = read_book(self.book)
        for suffix in (".epub", ".fb2"):
            source, target = folder / f"book{suffix}", folder / f"out{suffix}"
            book.writer(source, self.book)(source)
            with self.subTest(suffix):
                whole = read_book(source, with_chapters=True)
                self.assertEqual(whole.site_lines, ("(本章完)", "求月票！"))
                kept = read_book(source, with_chapters=True, skip_site_lines=True)
                self.assertEqual([unit.source for section in kept.sections for unit in section],
                                 [unit.source for section in whole.sections for unit in section if unit.source not in whole.site_lines])
                self.assertEqual([[unit.source for index, start, end in chapter.spans for unit in kept.sections[index][start:end]] for chapter in kept.chapters],
                                 [[unit.source for index, start, end in chapter.spans for unit in whole.sections[index][start:end] if unit.source not in whole.site_lines]
                                  for chapter in whole.chapters])
                kept.write(target)
                again = read_book(target)
                self.assertEqual(again.site_lines, ())
                self.assertEqual([unit.source for section in again.sections for unit in section], [unit.source for section in kept.sections for unit in section])
