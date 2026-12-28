"""A Russian TXT cut into lines of a fixed width, as old electronic libraries keep it."""

import tempfile
import textwrap
from pathlib import Path
from unittest import TestCase

from ai_translator.checking import Check, read_translation
from ai_translator.wrapped import whole_paragraphs

STORY = [
    "Снег шёл всю ночь, и к утру двор стало не узнать: сугробы поднялись до самых окон, а калитка исчезла вовсе.",
    "— Кто-то стучит, — сказала мать.",
    "Он накинул полушубок, взял фонарь и вышел на крыльцо. На ступенях стоял незнакомый старик с посохом, весь белый от снега, и молча смотрел на него.",
    "— Проходите, — сказал он. — Замёрзли, должно быть? У нас тепло, чай только что вскипел, а дорога всё равно до завтра не откроется.",
    "Старик поклонился, но с места не двинулся. Он пришёл не за ночлегом: в руках у него было письмо, запечатанное красным воском.",
    "Глава 2",
    "Письмо было от брата. Семь лет о нём не было ни слуху ни духу, и вот теперь он просил приехать, пока не вскрылась река.",
] * 5


def wrapped(width: int, blank: bool = False, indent: str = "") -> list[str]:
    lines: list[str] = []
    for paragraph in STORY:
        lines += textwrap.wrap(paragraph, width, initial_indent=indent, break_on_hyphens=False) + [""] * blank
    return lines


class WrappedTextTests(TestCase):
    def test_lines_of_a_paragraph_are_put_together(self):
        for width in (60, 72, 78):
            for blank, indent in ((True, ""), (False, "     "), (True, "   ")):
                with self.subTest(width=width, blank=blank, indent=indent):
                    self.assertEqual([line for line in whole_paragraphs(wrapped(width, blank, indent)) if line], STORY)

    def test_a_short_line_ends_a_paragraph_where_nothing_else_does(self):
        self.assertEqual(whole_paragraphs(wrapped(72)), STORY)

    def test_a_margin_of_the_page_is_no_indent(self):
        self.assertEqual(whole_paragraphs([f"  {line}" for line in wrapped(70, indent="    ")]), STORY)

    def test_a_line_to_a_paragraph_stays(self):
        self.assertEqual(whole_paragraphs(STORY), STORY)

    def test_verses_and_short_lines_stay(self):
        verses = ["Дорога вьётся меж холмов", "И тает в сизой мгле,", "А путник, глух и нездоров,", "Один на всей земле", ""] * 12
        self.assertEqual(whole_paragraphs(verses), verses)

    def test_a_cut_word_becomes_whole_and_a_hyphen_of_its_own_stays(self):
        filler = wrapped(60, blank=True)
        lines = [*filler, "Он долго ходил по комнате и никак не мог понять, что про-", "исходит, пока не услышал, что за окном тихо разговаривает кто-", "то чужой.", ""]
        self.assertEqual(whole_paragraphs(lines)[-2], "Он долго ходил по комнате и никак не мог понять, что происходит, пока не услышал, что за окном тихо разговаривает кто-то чужой.")

    def test_the_original_of_a_bilingual_text_is_not_taken_in(self):
        lines = [line for paragraph in STORY for line in (*textwrap.wrap(paragraph, 70), "雪下了一整夜。", "")]
        self.assertEqual([line for line in whole_paragraphs(lines) if line == "雪下了一整夜。"], ["雪下了一整夜。"] * len(STORY))

    def test_such_a_book_is_read_and_checked(self):
        with tempfile.TemporaryDirectory() as folder:
            source, target = Path(folder) / "source.txt", Path(folder) / "ru.txt"
            source.write_text("\n".join(["雪下了一整夜，到早上院子都认不出来了：雪堆到了窗边，门也不见了。", "“有人敲门。”母亲说。", "他披上皮袄，拿着灯笼走到门口。台阶上站着一个陌生的老人，拄着拐杖，浑身是雪，默默地看着他。",
                                         "“请进。”他说，“冻坏了吧？我们这儿暖和，茶刚烧开，反正路明天才通。”", "老人鞠了一躬，却没有动。他不是来借宿的：他手里有一封信，用红蜡封着。", "第2章",
                                         "信是哥哥写来的。七年没有他的消息，现在他请他在河开冻以前过去。"] * 5) + "\n", encoding="utf-8")
            target.write_text("\n".join(wrapped(72, indent="     ")), encoding="cp1251")
            self.assertEqual([item.text for item in read_translation(target)], STORY)
            self.assertEqual([reason for _, _, reason in Check(source, target).found], [])
