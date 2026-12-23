"""Round 221: a book that gained chapters asks the model for the new ones and the end of the old text."""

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
from ai_translator.provider import Usage

NAMES = {"张伟": "Чжан Вэй", "李梅": "Ли Мэй", "王强": "Ван Цян"}


class Backend:
    def __init__(self):
        self.usage = Usage()
        self.collected, self.translated = 0, []

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        if "entries" in schema["properties"]:
            self.collected += 1
            return {"entries": [{"zh": name, "ru": russian} for name, russian in NAMES.items() if name in data]}
        blocks = json.loads(data)["blocks"]
        self.translated += [block["text"] for block in blocks]
        return {"translations": [{"id": block["id"], "text": translated(block["text"])} for block in blocks]}


def translated(source):
    if source.startswith("第"):
        return f"Глава {source[1]}. Снег"
    return " ".join(russian for name, russian in NAMES.items() if name in source) + " молча " + "шёл сквозь снег и ветер, " * (len(source) // 12) + "шёл."


def chapter(number, *names):
    return "\n".join([f"第{number}章 雪", *(f"{name}在风雪里走了很久，{'山路又长又冷，' * 25}终于看见了灯火。" for name in names)])


class GrowingBookTests(TestCase):
    def test_only_the_new_chapters_are_asked_for(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        chapters = folder / "book"
        chapters.mkdir()
        (folder / "config.toml").write_text("batch_chars = 400\n", encoding="utf-8")
        for number, names in enumerate((("张伟", "李梅"), ("李梅", "张伟"), ("李梅", "张伟"), ("张伟", "李梅")), 1):
            (chapters / f"{number}.txt").write_text(chapter(number, *names), encoding="utf-8")

        def run():
            backend, text = Backend(), io.StringIO()
            with patch.object(pipeline, "provider_backend", lambda *_: backend), redirect_stdout(text), redirect_stderr(text):
                self.assertEqual(cli(["join", str(chapters), "--force"]) or 0, 0, text.getvalue())
                self.assertEqual(cli(["translate", str(folder / "book.txt"), "--force", "--config", str(folder / "config.toml")]) or 0, 0, text.getvalue())
            return backend

        first = run()
        self.assertEqual(len(first.translated), 12)
        # A new character changes nothing for the paragraphs without them.
        (chapters / "5.txt").write_text(chapter(5, "王强", "张伟"), encoding="utf-8")
        second = run()
        # The end of the old text sees the beginning of the new chapter, so its last batches are asked for once more.
        self.assertEqual([text[:2] for text in second.translated], ["李梅", "张伟", "第4", "张伟", "李梅", "第5", "王强", "张伟"])
        self.assertLess(second.collected, first.collected)
        self.assertIn("Глава 5. Снег\n", (folder / "book.ru.txt").read_text(encoding="utf-8").replace("\r\n", "\n"))
        self.assertEqual(run().translated, [])
