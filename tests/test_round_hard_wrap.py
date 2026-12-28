"""Lines cut at a fixed length: the paragraphs are whole again, also in a book of short paragraphs."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import random
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from lxml import etree
from test_fixes_formats import write_epub, xhtml

from ai_translator.formats import _join_cut_paragraphs, _xml_units, read_book
from ai_translator.txt_structure import _hard_wrap

SENTENCES = (
    "他推开门，走了进去。", "屋里没有人，只有一盏灯在桌上静静地亮着。", "“你来了。”她说。", "天黑了。", "“谁？”",
    "灯光照着墙上的画，画里是一座山，山下有一条河，河边站着一个人，手里拿着一根竹竿。", "他今年25岁，在A公司工作了整整3年。",
    "“我来了，路上耽搁了一会儿，雨下得太大，桥也断了，只好绕道从山后面过来。”", "他心里一紧，握住了刀柄。",
    "远处传来一阵狗叫声，接着又是一阵脚步声，越来越近。", "没有人回答，只有风吹过竹林的声音，像是有人在低声说话。",
)


def written(paragraphs, width, indent, empty, hanging, half):
    lines = []
    for paragraph in paragraphs:
        line, size = "", 0.0
        for character in paragraph if paragraph.startswith("第") else indent + paragraph:
            step = 0.5 if half and character.isascii() else 1
            if size + step > width and not (hanging and character in "，。！？”"):
                lines.append(line)
                line, size = "", 0.0
            line += character
            size += step
        lines += [line, *[""] * empty]
    return "\n".join(lines)


class HardWrapTests(TestCase):
    def paragraphs(self, seed):
        chance = random.Random(seed)
        found = []
        for number in range(1, 4):
            found.append(f"第{number}章 雪夜")
            found += ["".join(chance.choices(SENTENCES, k=chance.choice([1, 1, 2, 3, 5]))) for _ in range(30)]
        return found

    def test_paragraphs_are_whole(self):
        with TemporaryDirectory() as folder:
            path = Path(folder, "book.txt")
            for seed, (width, indent, empty, hanging, half) in enumerate((
                (38, "　　", 0, False, False), (30, "　　", 0, True, False), (40, "", 1, False, False), (25, "    ", 0, False, False),
                (35, "　　", 1, True, True), (38, "　　", 0, False, True), (20, "", 1, True, False),
            )):
                with self.subTest(width=width, indent=indent, empty=empty):
                    paragraphs = self.paragraphs(seed)
                    path.write_text(written(paragraphs, width, indent, empty, hanging, half), encoding="utf-8")
                    book = read_book(path, with_chapters=True)
                    self.assertEqual([unit.source for unit in book.sections[0]], paragraphs)
                    self.assertEqual(len(book.chapters), 3)

    def test_a_line_to_a_paragraph_is_no_wrap(self):
        for seed in range(40):
            for indent in ("", "　　"):
                self.assertIsNone(_hard_wrap([f"{indent}{paragraph}\n" for paragraph in self.paragraphs(seed)]))

    def test_a_closing_mark_alone_on_a_line_belongs_to_its_paragraph(self):
        lines = ["　　" + "他走了很久很久天色慢慢地暗了下来" * 2 + "天黑", "”。"] * 25
        with TemporaryDirectory() as folder:
            path = Path(folder, "book.txt")
            path.write_text("\n".join(lines), encoding="utf-8")
            self.assertEqual({unit.source for unit in read_book(path).sections[0]}, {"".join(lines[:2]).strip()})

    def test_an_epub_with_a_paragraph_for_every_line(self):
        paragraphs = self.paragraphs(1)
        lines = written(paragraphs, 38, "　　", 0, False, False).split("\n")
        with TemporaryDirectory() as folder:
            for opening, closing in (("<p>", "</p>"), ('<p class="a"><span class="b">', "</span></p>\n")):
                with self.subTest(opening):
                    source, output = Path(folder, "book.epub"), Path(folder, "out.epub")
                    write_epub(source, [("c0.xhtml", xhtml("".join(f"{opening}{line}{closing}" for line in lines)))])
                    book = read_book(source, with_chapters=True)
                    self.assertEqual([unit.source for unit in max(book.sections, key=len)], ["章", *paragraphs])
                    book.write(output)
                    with zipfile.ZipFile(output) as archive:
                        self.assertEqual(archive.read("OEBPS/c0.xhtml").decode().count("<p"), len(paragraphs))

    def test_an_epub_with_a_break_after_every_line(self):
        paragraphs = self.paragraphs(2)[1:31]
        for indent, joint in (("　　", "<br/>"), ("", "<br/><br/>")):
            with self.subTest(indent=indent):
                text = joint.join(written([paragraph], 30, indent, 0, False, False).replace("\n", "<br/>\n") for paragraph in paragraphs)
                root = etree.fromstring(f'<body xmlns="http://www.w3.org/1999/xhtml"><div>{text}</div></body>')
                self.assertTrue(_join_cut_paragraphs(root))
                units = _xml_units([root], xhtml=True)
                self.assertEqual([unit.source for unit in units], paragraphs)
        root = etree.fromstring(f"<body><p>{'<br/>'.join(paragraphs)}</p></body>")
        self.assertFalse(_join_cut_paragraphs(root))

    def test_a_paragraph_that_a_link_leads_to_stays(self):
        line = "他走了很久很久天色慢慢地暗了下来" * 2
        root = etree.fromstring(f"<body>{f'<p>　　{line}</p><p>天黑了。</p>' * 20}<p>　　{line}</p><p id='n'>雨。</p></body>")
        self.assertTrue(_join_cut_paragraphs(root))
        self.assertEqual([len(root), root[-1].text, root[0].text], [22, "雨。", f"　　{line}天黑了。"])

    def test_the_paragraphs_of_an_ordinary_epub_stay(self):
        for seed in range(10):
            root = etree.fromstring("<body>" + "".join(f"<p>{paragraph}</p>" for paragraph in self.paragraphs(seed)) + "</body>")
            self.assertFalse(_join_cut_paragraphs(root))
