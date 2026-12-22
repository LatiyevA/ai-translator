"""With --parallel a sampled chapter sends the requests of the whole book, so the translation reuses its answers."""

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


class Backend:
    def __init__(self):
        self.usage = Usage()
        self.requests = []

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        payload = json.loads(data)
        self.requests.append(payload)
        return {"translations": [{"id": block["id"], "text": self.translation(block["text"])}
                                 for block in payload["blocks"]]}

    @staticmethod
    def translation(text):
        if text.startswith("第"):
            return f"Глава {'一二三四'.index(text[1]) + 1}. Ночной дождь"
        return "Он прошёл долгий путь" + ", шёл и шёл" * text.count("又") + "."


class SampleReuseTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.book = Path(temporary.name).resolve() / "book.txt"
        # Every paragraph has its own length, so its translation differs from the others.
        self.book.write_text("\n\n".join(
            f"第{number}章 夜雨\n\n" + "\n\n".join("他走了很远的路" + "，又走" * (index * 8 + size) + "。" for size in range(1, 4))
            for index, number in enumerate("一二三四")) + "\n", encoding="utf-8")

    def run_book(self, command, *arguments):
        backend, output = Backend(), io.StringIO()
        with patch.object(pipeline, "provider_backend", lambda name, timeout: backend), \
                redirect_stdout(output), redirect_stderr(output):
            status = cli([command, "--no-auto-glossary", "--parallel", "2", "--force", *arguments, str(self.book)])
        self.assertEqual(status, 0, output.getvalue())
        return backend.requests

    def test_the_translation_asks_only_for_the_other_chapters(self):
        sampled = self.run_book("sample", "--chapter", "2", "--chapter", "4")
        self.assertEqual(len(sampled), 2)
        self.assertTrue(all("preceding_source" in payload for payload in sampled))
        self.assertTrue(sampled[0]["following"] or sampled[1]["following"])
        rest = self.run_book("translate")
        self.assertEqual(len(rest), 2)
        self.assertFalse([payload for payload in rest if payload in sampled])

    def test_the_first_chapter_has_nothing_before_it(self):
        sampled = self.run_book("sample", "--chapter", "1")
        self.assertNotIn("preceding_source", sampled[0])
        self.assertEqual(len(self.run_book("translate")), 3)


if __name__ == "__main__":
    from unittest import main
    main()
