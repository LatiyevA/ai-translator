"""An agent reads a long list of doubts page by page, and the books are compared once."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ai_translator import mcp_server
from ai_translator.mcp_server import Translator


class PagesTests(TestCase):
    def test_the_next_page_costs_nothing(self):
        with TemporaryDirectory() as folder:
            original, translation = Path(folder).resolve() / "a.txt", Path(folder).resolve() / "ru.txt"
            original.write_text("第一章 马\n她买了一匹马。\n他举起左手。\n天黑了。", encoding="utf-8")
            translation.write_text("Глава 1. Конь\nОна продала лошадь.\nОн поднял правую руку.\nРассвело.", encoding="utf-8")
            translator, asked = Translator(), []
            quick = translator._quick

            def counted(arguments, timeout):
                asked.append(timeout)
                return quick(arguments, timeout)

            with patch.object(mcp_server, "ROW_PAGE", 1), patch.object(translator, "_quick", counted):
                first = translator.check_translation(str(original), str(translation))
                second = translator.check_translation(str(original), str(translation), since=first["next_since"])
                self.assertEqual((first["items_total"], second["items_total"], len(asked)), (3, 3, 1))
                self.assertNotEqual(first["items"], second["items"])
                self.assertGreater(asked[0], mcp_server.QUICK_TIMEOUT)
                # The translation has been put right since: the list is made anew.
                translation.write_text("Глава 1. Конь\nОна купила лошадь.\nОн поднял правую руку.\nРассвело.", encoding="utf-8")
                os.utime(translation, ns=(1, 1))
                self.assertEqual(translator.check_translation(str(original), str(translation), since=1)["items_total"], 2)
                translator.check_translation(str(original), str(translation))
                self.assertEqual(len(asked), 3)
