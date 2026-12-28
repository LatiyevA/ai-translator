"""A TXT that keeps the tags of a forum, a whole web page, the codes of a program or the signs of an old printer."""

import tempfile
from pathlib import Path
from unittest import TestCase

from ai_translator.txt_reading import read_txt_document

STORY = ["第一章 雪夜", "他推开门，外面下着大雪。", "她没有说话。"]


def read(text: str) -> list[str]:
    with tempfile.TemporaryDirectory() as folder:
        (path := Path(folder) / "book.txt").write_bytes(text.encode("utf-8", "surrogatepass"))
        return [line.strip() for line in read_txt_document(path).lines if line.strip()]


class ForumTextTests(TestCase):
    def test_tags_of_a_forum_are_left_out(self) -> None:
        self.assertEqual(STORY, read("[b][size=5]第一章 雪夜[/size][/b]\n[color=#333]他推开门，外面下着大雪。[/color]\n[img]http://a.b/c.jpg[/img]\n[font=宋体]她没有说话。[/font]\n"))

    def test_brackets_of_the_story_stay(self) -> None:
        story = ["第一章 雪夜", "他在[b]墙上写道：[1]注释。", "数组a[i]和b[i]。", "[系统提示]", "[/完]"]
        self.assertEqual(story, read("\n".join(story)))

    def test_a_whole_page_under_the_name_of_a_text(self) -> None:
        self.assertEqual(STORY, read(
            "<!DOCTYPE html>\n<html><head><meta charset=utf-8><title>Книга</title><style>p{color:red}</style></head>\n<body>\n"
            "<script>var a=1;</script><h1>第一章 雪夜</h1>\n<p>他推开门，外面下着大雪。</p><!-- ad --><p>她没有说话。</p></body></html>"))

    def test_characters_written_as_codes(self) -> None:
        coded = "\n".join("".join(f"\\u{ord(sign):04x}" if sign > "\x7f" else sign for sign in line) for line in STORY)
        self.assertEqual(STORY, read(coded))
        self.assertEqual(["他说：\\u4ed6 — это код."], read("他说：\\u4ed6 — это код."))
        self.assertEqual("𠀀", read("\\ud840\\udc00" * 21)[0][:1])
        self.assertEqual("\\ud840，", read("\\ud840，" * 21)[0][:7])

    def test_signs_that_no_reader_sees(self) -> None:
        self.assertEqual(STORY, read("第一章 雪夜\r\n他推\x00开门，外面\x7f下着大雪。\r\n她没有说话。\r\n\x1a"))

    def test_ends_of_lines_of_other_programs(self) -> None:
        self.assertEqual(STORY, read("第一章 雪夜\f　　他推开门，外面下着大雪。\u2028　　她没有说话。\x85"))
        self.assertEqual(["他走了\u2028很远。\x0c她来了。"], read("他走了\u2028很远。\x0c她来了。\n"))

    def test_pages_are_still_known_by_their_sign(self) -> None:
        lines = [f"第{number}段，他走了很久很久" + ("，" if number % 10 == 0 else "。") for number in range(1, 301)]
        pages = "\f".join("\n".join([*lines[start:start + 10], f"{start // 10 + 1}", ""]) for start in range(0, 300, 10))
        self.assertEqual(lines, read(pages))
