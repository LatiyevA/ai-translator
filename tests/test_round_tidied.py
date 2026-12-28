import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import random
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path

from ai_translator.cli import main as cli
from ai_translator.ebook import Novel, Original, Section
from ai_translator.mcp_server import Translator
from ai_translator.uniting import tidied

LONG = "Он долго смотрел на снег и думал о том, что скоро придётся уходить"


def novel(*paragraphs: str) -> Novel:
    return Novel("Снег", "", [Section("Глава 1 - Ночь", 1, list(paragraphs))], datetime(2026, 1, 1, tzinfo=timezone.utc), notes={1: 'Это "меч" .'})


class TidiedTests(unittest.TestCase):
    """A translation from a site gets the dashes and the quotation marks that Russian has."""

    def test_paragraphs(self) -> None:
        book, changed = tidied(novel("- Привет, - сказал он...", "--Кто там?", 'Он сказал:"Иди сюда".', "", Original("他说：“走。”"), "Снег шёл.", "Он ушёл\uf8f01\uf8f1, и всё ."))
        self.assertEqual(["— Привет, — сказал он…", "— Кто там?", "Он сказал: «Иди сюда».", "", "他说：“走。”", "Снег шёл.", "Он ушёл\uf8f01\uf8f1, и всё."], book.sections[0].paragraphs)
        self.assertIsInstance(book.sections[0].paragraphs[4], Original)
        self.assertEqual(("Глава 1 — Ночь", {1: "Это «меч»."}, 5), (book.sections[0].title, book.notes, changed))

    def test_torn_paragraphs(self) -> None:
        book, _ = tidied(novel(LONG, "из этого города навсегда.", LONG, "Она ушла.", LONG, "", "и он ушёл."))
        self.assertEqual([f"{LONG} из этого города навсегда.", LONG, "Она ушла.", LONG, "", "и он ушёл."], book.sections[0].paragraphs)

    def test_a_tidy_book_stays(self) -> None:
        parts = [["- ", "— ", "--", "–", "", '"', "«"], ["Привет", "Он ушёл", "Снег идёт", "Иди"], [", - ", " - ", "! — ", "... ", ' ," ', '" - ', "», – ", ": ", ':"'],
                 ["сказал он", "спросила Линь Юэ", "кто-то вошёл", "5-6 дней"], [".", "...", "…", " !", '".', "?»", ""]]
        chance = random.Random(7)
        for _ in range(400):
            book, _ = tidied(novel(*("".join(map(chance.choice, parts)) for _ in range(3))))
            again, changed = tidied(book)
            self.assertEqual((book.sections[0].paragraphs, 0), (again.sections[0].paragraphs, changed))

    def test_command_and_tool(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            source, target = Path(folder, "снег.txt"), Path(folder, "снег.fb2")
            source.write_text("Глава 1. Ночь\n- Привет, - сказал он...\nСнег шёл.\n", encoding="utf-8")
            said = io.StringIO()
            with redirect_stdout(io.StringIO()), redirect_stderr(said):
                self.assertEqual(0, cli(["unite", str(source), "-o", str(target), "--tidy"]))
            self.assertIn("Приведено в порядок абзацев: 1.", said.getvalue())
            self.assertIn("— Привет, — сказал он…", target.read_text(encoding="utf-8").replace("\u00a0", " "))
            self.assertEqual(1, Translator().unite_books([str(source)], str(target), overwrite=True, tidy=True)["tidied"])


if __name__ == "__main__":
    unittest.main()
