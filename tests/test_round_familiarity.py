"""«Ты» and «вы» between the same two people."""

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
from ai_translator.familiarity import Familiarity
from ai_translator.provider import Usage

FAMILIAR = ["— Ли Мэй, ты устала? — спросил Чжан Вэй.", "— Ты права, Ли Мэй, — сказал Чжан Вэй.", "Чжан Вэй сказал: «Ли Мэй, я тебя догоню».",
            "— Ли Мэй! — крикнул Чжан Вэй. — Где твой меч?", "— Послушай, Ли Мэй, — вздохнул Чжан Вэй, — тебе лучше уйти."]
POLITE = "— Ли Мэй, вы устали? — спросил Чжан Вэй."


class FamiliarityTests(TestCase):
    def others(self, *lines, source="“你累了吗？”"):
        found = Familiarity(["Ли Мэй", "Чжан Вэй", "Мэй", "духовный камень"])
        for place, line in enumerate(lines):
            found.read(source, line, place)
        return [(way.speaker, way.listener, way.familiar, way.usual, way.total, way.place) for way in found.others()]

    def test_the_other_way_among_the_usual_ones(self):
        self.assertEqual(self.others(*FAMILIAR[:4], POLITE, FAMILIAR[4]), [("Чжан Вэй", "Ли Мэй", False, 5, 6, 4)])

    def test_what_says_nothing(self):
        # They were strangers first, or fell out in the end.
        self.assertEqual(self.others(POLITE, *FAMILIAR), [])
        self.assertEqual(self.others(*FAMILIAR, POLITE), [])
        self.assertEqual(self.others(*FAMILIAR[:2], POLITE, FAMILIAR[4]), [])
        self.assertEqual(self.others(*FAMILIAR[:4], POLITE, FAMILIAR[4], source="“你们累了吗？”"), [])
        # Somebody else speaks, or both ways stand in one paragraph, or the listener is not named.
        for line in ("— Ли Мэй, вы устали? — спросил старик.", "— Ли Мэй, вы устали? — спросил Чжан Вэй. — Ты бледна.", "— Вы устали? — спросил Чжан Вэй.",
                     "— Чжан Вэй, вы устали? — спросила Ли Мэй."):
            with self.subTest(line):
                self.assertEqual(self.others(*FAMILIAR[:4], line, FAMILIAR[4]), [])

    def test_the_report(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        book, glossary = folder / "book.txt", folder / "names.json"
        lines = [*FAMILIAR[:4], POLITE, FAMILIAR[4]]
        book.write_text("".join(f"张伟问：“李梅，你累了吗{'？' * number}”\n" for number in range(1, 7)), encoding="utf-8")
        glossary.write_text(json.dumps({"李梅": "Ли Мэй", "张伟": "Чжан Вэй"}, ensure_ascii=False), encoding="utf-8")

        class Backend:
            usage = Usage()

            def check(self):
                pass

            def complete(self, model, instructions, data, schema):
                return {"translations": [{"id": block["id"], "text": lines[block["text"].count("？") - 1]} for block in json.loads(data)["blocks"]]}

        output = io.StringIO()
        with patch.object(pipeline, "provider_backend", lambda *_: Backend()), redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(cli(["translate", "--no-auto-glossary", "--proofreading", "--glossary", str(glossary), str(book)]) or 0, 0, output.getvalue())
        self.assertIn("В реплике к персонажу «Ли Мэй» Чжан Вэй говорит «вы», а в остальной книге «ты»: 5 из 6.", output.getvalue())
        self.assertIn("«ты» и «вы» 1", output.getvalue())
