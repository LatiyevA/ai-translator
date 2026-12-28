"""A long book is looked over on several processors, with the same result."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import copy
import pickle
import sys
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from ai_translator import together
from ai_translator.excerpts import Doubt
from ai_translator.pipeline import paragraph_doubts

TEXTS = [("他三十多岁。", "Ему нет и тридцати."), ("雪停了。", "Снег перестал."), ("来了数百人。", "Пришло несколько десятков человек.")] * 400


class TogetherTests(TestCase):
    def test_the_same_result_in_the_same_order(self):
        alone = [paragraph_doubts(*pair) for pair in TEXTS]
        self.assertTrue(alone[0] and not alone[1])
        found = together._in_processes(paragraph_doubts, TEXTS, 2)
        self.assertEqual(found, alone)
        self.assertEqual([doubt.kind for doubt in found[0]], [doubt.kind for doubt in alone[0]])

    def test_a_system_that_forbids_processes(self):
        with patch.object(together, "LEAST", 10), patch.object(together.os, "cpu_count", lambda: 4), patch.object(together, "ProcessPoolExecutor", side_effect=OSError):
            self.assertEqual(together.for_each(paragraph_doubts, TEXTS[:12]), [paragraph_doubts(*pair) for pair in TEXTS[:12]])

    def test_a_doubt_travels(self):
        doubt = Doubt("Не так.", "opposite")
        for other in (pickle.loads(pickle.dumps(doubt)), copy.copy(doubt)):
            self.assertEqual((other, other.kind, type(other)), ("Не так.", "opposite", Doubt))

    def test_a_program_without_a_file(self):
        # What is typed on the standard input cannot begin anew in another process; the launcher of Windows can, by its name.
        for main, processes in ((SimpleNamespace(__file__="<stdin>", __spec__=None), 0), (SimpleNamespace(__file__="C:/tool.exe/__main__.py", __spec__=object()), 1)):
            with self.subTest(main.__file__), patch.dict(sys.modules, {"__main__": main}), patch.object(together, "LEAST", 10), \
                    patch.object(together.os, "cpu_count", lambda: 4), patch.object(together, "_in_processes", return_value=["ready"]) as started:
                together.for_each(paragraph_doubts, TEXTS[:12])
                self.assertEqual(started.call_count, processes)
