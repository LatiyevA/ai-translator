"""Round 32: an expired Claude Code login asks to sign in, a damaged seal is a mismatch, and mimetype keeps its date."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import json
import subprocess
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ai_translator.formats import read_book
from ai_translator.provider import AuthenticationError, ClaudeCode, Model, ProviderError
from ai_translator.seal import seal, sealed

from test_fixes_formats import translate_all, write_epub, xhtml

SCHEMA = {"type": "object", "properties": {"translations": {"type": "array"}}, "required": ["translations"],
          "additionalProperties": False}


class ClaudeSignInTests(TestCase):
    def run_claude(self, result):
        envelope = {"type": "result", "subtype": "success", "is_error": True, "result": result}
        with patch("ai_translator.provider.shutil.which", return_value="/fake/claude"), patch(
            "ai_translator.provider._run_cli", return_value=subprocess.CompletedProcess([], 1, json.dumps(envelope), "")
        ):
            ClaudeCode(3).complete(Model("sonnet", "low"), "instructions", "{}", SCHEMA)

    def test_an_expired_login_asks_to_sign_in_again(self):
        for result in ("Invalid API key · Please run /login", "OAuth token has expired. Please run claude /login",
                       "Failed to authenticate. API Error: 401 authentication_error"):
            with self.subTest(result=result), self.assertRaisesRegex(AuthenticationError, "claude auth login"):
                self.run_claude(result)

    def test_another_failure_keeps_the_general_message(self):
        with self.assertRaises(ProviderError) as failure:
            self.run_claude("Something went wrong")
        self.assertIs(type(failure.exception), ProviderError)


class SealTests(TestCase):
    def test_a_mark_with_other_letters_is_a_mismatch_not_a_crash(self):
        self.assertFalse(sealed("response", "key", "text", "метка"))
        self.assertTrue(sealed("response", "key", "text", seal("response", "key", "text")))


class MimetypeTests(TestCase):
    def test_the_mimetype_entry_keeps_its_original_date(self):
        folder = Path(self.enterContext(TemporaryDirectory())).resolve()
        built, book = folder / "built.epub", folder / "book.epub"
        write_epub(built, [("c0.xhtml", xhtml("<p>哈利推开门。</p>"))])
        with zipfile.ZipFile(built) as source, zipfile.ZipFile(book, "w") as target:
            for info in source.infolist():
                info.date_time = (2010, 1, 2, 3, 4, 6)
                target.writestr(info, source.read(info))
        result = read_book(book)
        translate_all(result)
        output = folder / "out.epub"
        result.write(output)
        with zipfile.ZipFile(output) as archive:
            self.assertEqual(archive.infolist()[0].filename, "mimetype")
            self.assertEqual(archive.getinfo("mimetype").date_time, (2010, 1, 2, 3, 4, 6))
