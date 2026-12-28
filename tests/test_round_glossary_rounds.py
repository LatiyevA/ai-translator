"""With --parallel the glossary is gathered in rounds of several batches at once."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
import threading
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ai_translator import pipeline
from ai_translator.cli import main as cli
from ai_translator.provider import Usage

NAMES = "甲乙丙丁戊己庚辛壬癸"


class Backend:
    """Names every person of a batch; 林 gets another rendering in every batch."""

    def __init__(self, broken=(), gate=None):
        self.usage, self.broken, self.gate = Usage(), broken, gate
        self.asked: list = []
        self.running = self.most = 0
        self.lock = threading.Lock()

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        payload = json.loads(data)
        text = payload["blocks"][0]["text"]
        with self.lock:
            self.asked.append((text[:3], payload["glossary"]))
            self.running += 1
            self.most = max(self.most, self.running)
        try:
            if self.gate is not None:
                self.gate.wait(10)
            if text[0] in self.broken:
                return {"entries": "нет"}
            number = NAMES.index(text[0])
            return {"entries": [{"zh": text[:2], "ru": f"Господин {'абвгдежзик'[number]}"},
                                {"zh": "林家", "ru": f"дом Линь {'абвгдежзик'[number]}"}]}
        finally:
            with self.lock:
                self.running -= 1


class GlossaryRoundTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name).resolve()
        self.enterContext(patch.object(pipeline, "GLOSSARY_BATCHES", 1))
        self.book = self.folder / "book.txt"
        self.book.write_text("\n\n".join(f"{name}君住在林家。" + "。" * 390 for name in NAMES) + "\n", encoding="utf-8")
        (self.folder / "settings.toml").write_text("batch_chars = 400\n", encoding="utf-8")

    def gather(self, backend, *arguments, command="glossary"):
        output = io.StringIO()
        with patch.object(pipeline, "provider_backend", lambda name, timeout: backend), \
                redirect_stdout(output), redirect_stderr(output):
            extra = ("--force",) if command == "glossary" else ("--for", "glossary", "--json-events")
            status = cli([command, "--config", str(self.folder / "settings.toml"), *extra, *arguments, str(self.book)])
        terms = self.folder / "book.glossary.json"
        return status, output.getvalue(), json.loads(terms.read_text(encoding="utf-8")) if terms.exists() else None

    def test_a_round_is_asked_at_once_and_the_earliest_name_wins(self):
        backend = Backend(gate=threading.Barrier(2))
        status, output, terms = self.gather(backend, "--parallel", "2")
        self.assertEqual((status, backend.most), (0, 2), output)
        self.assertEqual(terms["林家"], "дом Линь а")
        self.assertEqual(len(terms), len(NAMES) + 1)
        known = {text: glossary for text, glossary in backend.asked}
        # Nothing of its own round is known to a batch, whatever thread was faster; the next round knows it all.
        self.assertEqual([known[f"{name}君住"] for name in NAMES[:8]], [{}] * 8)
        self.assertEqual([known[f"{name}君住"] for name in NAMES[8:]], [{"林家": "дом Линь а"}] * 2)
        again = Backend()
        self.assertEqual(self.gather(again, "--parallel", "5")[2], terms)
        self.assertEqual(again.asked, [])
        self.assertIn('"complete": true', self.gather(again, "--parallel", "3", command="inspect")[1])

    def test_answers_gathered_in_turn_are_used(self):
        with patch.object(pipeline, "GLOSSARY_ROUND", 1):
            _, _, terms = self.gather(Backend(), "--parallel", "2")
        again = Backend()
        self.assertEqual(self.gather(again, "--parallel", "2")[2], terms)
        self.assertEqual(again.asked, [])

    def test_a_stopped_round_goes_on_with_the_missing_batches(self):
        first = Backend()
        self.assertEqual(self.gather(first, "--parallel", "2", "--max-calls", "5")[0], 3)
        second = Backend()
        status, output, terms = self.gather(second, "--parallel", "2")
        self.assertEqual(status, 0, output)
        self.assertEqual(len(first.asked) + len(second.asked), len(NAMES))
        self.assertEqual(terms["林家"], "дом Линь а")

    def test_batches_without_terms_in_a_row_stop_the_run_and_the_last_is_asked_again(self):
        status, output, _ = self.gather(Backend(broken="乙丙丁"), "--parallel", "2")
        self.assertEqual(status, 1)
        self.assertIn("в 3 пакетах подряд", output)
        self.assertIn("Пакет 4 из 10", output)
        healed = Backend()
        status, output, terms = self.gather(healed, "--parallel", "2")
        self.assertEqual(status, 0, output)
        self.assertEqual([text for text, _ in healed.asked if text[0] in "乙丙丁"], ["丁君住"])
        self.assertNotIn("乙君", terms)


if __name__ == "__main__":
    from unittest import main
    main()
