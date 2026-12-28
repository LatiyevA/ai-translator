"""The tools of the MCP server hand their long lists of options over by position, so the order must be the same."""

import ast
import inspect
from pathlib import Path
from unittest import TestCase

from ai_translator import mcp_server
from ai_translator.mcp_server import Translator


class OrderTests(TestCase):
    def test_every_option_reaches_the_parameter_of_its_name(self):
        tree = ast.parse(Path(mcp_server.__file__).read_text(encoding="utf-8"))
        calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                 and isinstance(node.func.value, ast.Name) and node.func.value.id == "tools" and node.args]
        self.assertGreater(len(calls), 10)
        for call in calls:
            # «set» is a word of Python, so inside it has another name.
            wanted = ["set" if name == "set_entries" else name for name in inspect.signature(getattr(Translator, call.func.attr)).parameters if name != "self"]
            given = [argument.id for argument in call.args if isinstance(argument, ast.Name)]
            with self.subTest(call.func.attr):
                self.assertEqual(len(given), len(call.args))
                self.assertEqual(given, wanted[:len(given)])
                self.assertFalse(set(wanted[len(given):]) - {word.arg for word in call.keywords})
