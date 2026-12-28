"""The chapters of a site saved by a browser as HTML become one TXT."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator.formats import read_book, unsupported_format
from ai_translator.joining import join_folder
from ai_translator.webpage import story_lines

try:
    from ai_translator.desktop import window_words
except ModuleNotFoundError as exc:
    if exc.name not in {"PySide6", "shiboken6"}:
        raise
    window_words = None

STORY = ["他走了很久，天色慢慢暗了下来。", "远处的山村里亮起了一盏灯。", "“谁？”她问。"]
BREAKS = "<br /><br />&nbsp;&nbsp;&nbsp;&nbsp;".join(STORY)
PARAGRAPHS = "</p><p>　　".join(STORY)
PAGES = {
    "breaks": ("gbk", f"""<html><head><meta http-equiv="Content-Type" content="text/html; charset=gbk"/><title>第十二章 初见_雪夜_笔趣阁</title>
        <script>var a="他走了很久很久很久很久很久很久很久很久很久很久";</script></head><body><div><a>首页</a><a>玄幻小说</a><a>武侠小说</a></div>
        <h1>第十二章 初见</h1><div><a>上一章</a><a>章节目录</a></div><div id="content">&nbsp;&nbsp;&nbsp;&nbsp;{BREAKS}<br/>一秒记住本站地址：www.biquge.com
        <script>error();</script></div><div>推荐阅读：<a>剑来</a><a>凡人修仙传</a></div></body></html>""", "第十二章 初见"),
    "paragraphs": ("utf-8", f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>雪夜 - 第一章 离别 - 起点中文网</title></head><body><header><h2>起点中文网</h2></header>
        <main><p>{PARAGRAPHS}</p></main><section><ul><li><p>写得真好！</p></li><li><p>催更</p></li></ul></section><footer>版权所有</footer></body></html>""", "第一章 离别"),
    "blocks": ("utf-8", f"<html><body><div><div>{'</div><div>'.join(STORY)}</div></div></body></html>", None),
    "no encoding named": ("gb18030", f"<html><body><p>{PARAGRAPHS}</p></body></html>", None),
    "another encoding named": ("utf-8", f'<meta charset="gbk"><body><p>{PARAGRAPHS}</p>', None),
}


class WebPageTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()), "雪夜")
        self.folder.mkdir()

    def test_only_the_story_is_taken(self):
        for name, (encoding, text, heading) in PAGES.items():
            with self.subTest(name):
                path = self.folder / "page.html"
                path.write_bytes(text.encode(encoding))
                self.assertEqual(story_lines(path), [*([heading] if heading else []), *STORY])

    def test_a_page_with_the_whole_book(self):
        path = self.folder / "page.html"
        blocks = "".join(f"<section><h2>第{number}章 雪</h2><p>{'</p><p>'.join(STORY[:number])}</p></section>" for number in (1, 2, 3))
        path.write_text(f"<body><h1>雪夜</h1><nav><a>第1章 雪</a></nav>{blocks}<section><p>欢迎大家来到本站阅读更多更好的小说。</p></section></body>", encoding="utf-8")
        self.assertEqual(story_lines(path), [line for number in (1, 2, 3) for line in (f"第{number}章 雪", *STORY[:number])])

    def test_the_blocks_that_a_site_names_as_its_own_go(self):
        path = self.folder / "page.html"
        page = f"<body><div class='book-ad'><h1>第一章 雪</h1><p>{PARAGRAPHS}</p>{{}}</div></body>"
        for block in ("<div class='ad-top'><p>下载客户端看全文</p></div>", "<ul id='comments'><li>写得真好</li></ul>", "<ins class='adsbygoogle'>广告内容</ins>"):
            path.write_text(page.format(block), encoding="utf-8")
            self.assertEqual(story_lines(path), ["第一章 雪", *STORY], block)
        path.write_text(page.format("<p class='shadow'>他回头看了一眼。</p>"), encoding="utf-8")
        self.assertEqual(story_lines(path), ["第一章 雪", *STORY, "他回头看了一眼。"])

    def test_a_page_without_a_story(self):
        for text in ("", " ", "<p>Hello</p>", "<!-- 他走了 -->", "<body><a>首页</a><a>玄幻小说</a></body>", "\x00\x01"):
            path = self.folder / "page.html"
            path.write_text(text, encoding="utf-8")
            self.assertEqual(story_lines(path), [], text)

    def test_a_folder_of_pages_becomes_a_book(self):
        for number in (10, 9):
            (self.folder / f"第{number}章.html").write_text(f"<title>第{number}章 雪</title><p>{PARAGRAPHS}</p>", encoding="utf-8")
        (self.folder / "第9章_files").mkdir()
        (self.folder / "第9章_files" / "ad.html").write_text("<p>广告广告广告</p>", encoding="utf-8")
        joined = join_folder(self.folder)
        self.assertEqual([path.name for path in joined.files], ["第9章.html", "第10章.html"])
        target = self.folder.with_suffix(".txt")
        joined.write(target)
        self.assertEqual([chapter.title for chapter in read_book(target, with_chapters=True).chapters], ["第9章 雪", "第10章 雪"])
        # A folder with TXT files is a folder of TXT.
        (self.folder / "1.txt").write_text("他走了。", encoding="utf-8")
        self.assertEqual([path.name for path in join_folder(self.folder).files], ["1.txt"])

    def test_the_pages_of_one_chapter_go_on(self):
        for chapter in (11, 12):
            for page in (1, 2, 3):
                (self.folder / f"{chapter}_{page}.html").write_text(
                    f"<title>第{chapter}章 初见(第{page}/3页)_雪夜</title><div>他走了{page}步。<br>天黑了。<br>本章未完，请点击下一页继续阅读</div>", encoding="utf-8")
        story = "".join(f"他走了{page}步。\n天黑了。\n" for page in (1, 2, 3))
        self.assertEqual(join_folder(self.folder).text, f"第11章 初见\n{story}\n第12章 初见\n{story}")

    def test_a_page_chosen_as_a_book_is_explained(self):
        message = unsupported_format(Path("page.html"))
        self.assertIn("ai-translator join", message)
        if window_words is not None:
            self.assertNotIn("join", window_words(message))
