"""The estimate notices a chapter that the file holds twice."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator.cli import main as cli
from ai_translator.formats import read_book


def chapter(number, lines=30):
    return [f"第{number}章 夜雨"] + [f"{chr(0x4e00 + number * 40 + index)}说他今天走了很远的路，已经不想再说话了。" for index in range(lines)]


class RepeatedTextTests(TestCase):
    def inspect(self, *chapters, arguments=()):
        with TemporaryDirectory() as directory:
            book = Path(directory).resolve() / "book.txt"
            book.write_text("\n\n".join(line for part in chapters for line in part) + "\n", encoding="utf-8")
            output = io.StringIO()
            with redirect_stdout(output), redirect_stderr(io.StringIO()):
                self.assertEqual(cli(["inspect", "--json-events", *arguments, str(book)]), 0, output.getvalue())
        events = [json.loads(line) for line in output.getvalue().splitlines()]
        return [event for event in events if event["event"] == "repeated"]

    def test_a_chapter_found_twice_is_named_once(self):
        event, = self.inspect(chapter(1), chapter(2), chapter(3), chapter(2), chapter(4), chapter(4))
        self.assertEqual(event["passages"], 2)
        # The heading 第2章 夜雨 is too short to mark a passage, so the repeat starts at the first paragraph.
        self.assertTrue(event["openings"][0].endswith("不想再说话了。"))
        self.assertEqual(event["characters"], 2 * 30 * 19)
        self.assertIn("Лишних копий глав: 2. Чтобы убрать их из книги, добавьте --skip-site-lines.", event["message"])
        self.assertEqual(self.inspect(chapter(1), chapter(2), chapter(3), chapter(2), chapter(4), chapter(4), arguments=["--skip-site-lines"]), [])
        # A part of a chapter is for the reader to judge.
        event, = self.inspect(chapter(1), [*chapter(2), *chapter(1)[1:]])
        self.assertIn("удалите", event["message"])

    def test_the_copies_of_chapters_leave_the_book(self):
        with TemporaryDirectory() as directory:
            path, target = Path(directory) / "book.txt", Path(directory) / "out.txt"
            copy = ["第2章 夜雨（重复）", *chapter(2)[1:]]
            path.write_text("\n".join(line for part in (chapter(1), chapter(2), copy, chapter(3)) for line in part) + "\n", encoding="utf-8")
            whole = read_book(path, with_chapters=True)
            self.assertEqual((len(whole.chapters), whole.copies), (4, ("第2章 夜雨（重复）",)))
            book = read_book(path, with_chapters=True, skip_site_lines=True)
            self.assertEqual([chapter.title for chapter in book.chapters], ["第1章 夜雨", "第2章 夜雨", "第3章 夜雨"])
            book.write(target)
            self.assertEqual(len(read_book(target).sections[0]), 3 * 31)

    def test_a_refrain_is_no_repeat(self):
        refrain = ["天上的星星不说话，地上的娃娃想妈妈。"] * 3
        self.assertEqual(self.inspect(chapter(1), refrain, chapter(2), refrain, chapter(3)), [])
        self.assertTrue(self.inspect(["他点了点头，没有再说什么话。"] * 200))
        self.assertEqual(self.inspect(chapter(2), chapter(2), arguments=("--for", "sample")), [])


if __name__ == "__main__":
    from unittest import main
    main()
