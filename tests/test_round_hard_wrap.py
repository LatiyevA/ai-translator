"""Lines cut at a fixed length: the paragraphs are whole again, also in a book of short paragraphs."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import random
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator.formats import _hard_wrap, read_book

SENTENCES = (
    "他推开门，走了进去。", "屋里没有人，只有一盏灯在桌上静静地亮着。", "“你来了。”她说。", "天黑了。", "“谁？”",
    "灯光照着墙上的画，画里是一座山，山下有一条河，河边站着一个人，手里拿着一根竹竿。", "他今年25岁，在ABC公司工作了整整3年。",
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
                    self.assertEqual([unit.source.replace("AB C", "ABC").replace("A BC", "ABC") for unit in book.sections[0]], paragraphs)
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
