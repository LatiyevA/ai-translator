"""The numbers that LibreOffice puts before headings and lists by itself come into the text of an ODT."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator.webpage import story_lines

NAMES = ('xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
         'xmlns:loext="urn:org:documentfoundation:names:experimental:office:xmlns:loext:1.0"')
OUTLINE = ('<text:outline-style><text:outline-level-style text:level="1" style:num-prefix="第" style:num-suffix="卷" style:num-format="一, 二, 三, ..."/>'
           '<text:outline-level-style text:level="2" loext:num-list-format="第%2%章" style:num-format="一, 二, 三, ..."/><text:outline-level-style text:level="3" style:num-format=""/></text:outline-style>')
LISTS = ('<text:list-style style:name="L"><text:list-level-style-number text:level="1" style:num-format="1" style:num-suffix="." text:start-value="3"/>'
         '<text:list-level-style-number text:level="2" style:num-format="1" text:display-levels="2" style:num-suffix=")"/></text:list-style>'
         '<text:list-style style:name="B"><text:list-level-style-bullet text:level="1" text:bullet-char="•"/></text:list-style>'
         '<style:style style:name="Bare" style:list-style-name=""/>')


def heading(level, text, more=""):
    return f'<text:h text:outline-level="{level}" {more}>{text}</text:h>'


def items(*texts, style="L", more=""):
    return f'<text:list text:style-name="{style}" {more}>' + "".join(f"<text:list-item>{text if text[0] == '<' else f'<text:p>{text}</text:p>'}</text:list-item>" for text in texts) + "</text:list>"


class OpenNumberTests(TestCase):
    def lines(self, *body, styles=OUTLINE):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "a.odt"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("content.xml", f"<text:text {NAMES}>{LISTS}{''.join(body)}</text:text>")
                if styles is not None:
                    archive.writestr("styles.xml", f"<style:styles {NAMES}>{styles}</style:styles>")
            return story_lines(path)

    def test_headings(self):
        self.assertEqual(self.lines(heading(1, "雪山"), heading(2, "初雪"), "<text:p>他走了。</text:p>", heading(2, "大雪"), heading(1, "江湖"), heading(2, "夜雨"), heading(3, "三更")),
                         ["第一卷 雪山", "第一章 初雪", "他走了。", "第二章 大雪", "第二卷 江湖", "第一章 夜雨", "三更"])
        self.assertEqual(self.lines(heading(2, "前言", 'text:style-name="Bare"'), heading(2, "初雪"), heading(2, "大雪", 'text:restart-numbering="true" text:start-value="12"')),
                         ["前言", "第一章 初雪", "第十二章 大雪"])

    def test_lists(self):
        self.assertEqual(self.lines(items("买米", "<text:p>买菜</text:p><text:p>要新鲜的</text:p>" + items("白菜", "萝卜"), "回家"), items("又一个"), items("接着", more='text:continue-numbering="true"')),
                         ["3. 买米", "4. 买菜", "要新鲜的", "4.1) 白菜", "4.2) 萝卜", "5. 回家", "3. 又一个", "4. 接着"])
        self.assertEqual(self.lines(items("买米", style="B"), items("买菜", style="none")), ["买米", "买菜"])

    def test_without_styles(self):
        self.assertEqual(self.lines(heading(1, "第一章 雪"), "<text:p>他走了。</text:p>", styles=None), ["第一章 雪", "他走了。"])
