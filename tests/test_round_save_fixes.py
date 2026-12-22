"""Round 174: the fixes of a book are saved as a list that another copy of the translation takes."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from unittest import TestCase

from ai_translator.fixes import read_wishes
import test_round_fix


class SaveFixesTests(TestCase):
    setUp, run_cli, translated = (getattr(test_round_fix.FixTests, name) for name in ("setUp", "run_cli", "translated"))

    def test_the_list_brings_the_fixes_to_another_cache(self):
        saved = self.folder / "правки.txt"
        self.run_cli()
        code, output = self.run_cli("--save-fixes", str(saved), command="inspect")
        self.assertEqual((code, saved.exists()), (0, False), output)
        self.assertIn("нет исправленных абзацев", output)
        self.assertEqual(self.run_cli("--fix", "не оглянувшись", "--force")[0], 0)
        self.assertEqual(self.run_cli("--fix", "Рассвело", "--fix-text", "Светало := и всё шёл => снег.", "--force")[0], 0)
        self.assertEqual(self.run_cli("--fix", "Глава 1", "--fix-text", "Глава 1. Метель", "--force")[0], 0)
        fixed, paid = self.translated(), self.backend.requests
        code, output = self.run_cli("--save-fixes", str(saved), command="inspect")
        self.assertEqual(code, 0, output)
        self.assertIn("Сохранено исправленных абзацев: 3", output)
        self.assertEqual([(wish.phrase, wish.text) for wish in read_wishes(saved)], [
            ("第一章 雪", "Глава 1. Метель"), ("天亮了，雪还在下。", "Светало := и всё шёл => снег."),
            ("他走了，头也不回。", "Она ушла, даже не обернувшись.")])

        other = ["--state", str(self.folder / "другой.sqlite3")]
        self.assertEqual(self.run_cli(*other, "--force")[0], 0)
        self.assertNotEqual(self.translated(), fixed)
        paid = self.backend.requests
        code, output = self.run_cli(*other, "--fix-file", str(saved), "--force")
        self.assertEqual((code, self.translated(), self.backend.requests), (0, fixed, paid), output)

    def test_no_file_is_replaced(self):
        saved = self.folder / "правки.txt"
        saved.write_text("мои заметки", encoding="utf-8")
        self.run_cli()
        self.run_cli("--fix", "не оглянувшись", "--force")
        code, output = self.run_cli("--save-fixes", str(saved), command="inspect")
        self.assertEqual((code, saved.read_text(encoding="utf-8")), (1, "мои заметки"), output)
        self.assertIn("Укажите другое имя.", output)
        self.assertEqual(self.run_cli("--save-fixes", str(self.folder / "правки.epub"), command="inspect")[0], 2)
        self.assertEqual(self.run_cli("--save-fixes", str(saved), "--list-chapters", command="inspect")[0], 2)
