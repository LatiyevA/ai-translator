"""Round 49: a looping digit answer is judged, not crashed on; the Claude API sign-in check names a wrong address
or a page that is not the API; a Codex config that is not UTF-8 is named as such."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest import TestCase, skipUnless
from unittest.mock import patch

from ai_translator.numerals import numeric_contradiction
from ai_translator.provider import Codex, ProviderError

try:
    from ai_translator.anthropic_provider import AnthropicAPI
except ImportError:  # the optional SDK is missing
    AnthropicAPI = None


class NumberTests(TestCase):
    def test_a_long_run_of_digits_is_not_a_crash(self):
        self.assertFalse(numeric_contradiction("弹幕：", "6" * 4301))
        self.assertFalse(numeric_contradiction("6" * 5000, "Он засмеялся"))
        self.assertTrue(numeric_contradiction("第十二章 风起", "Глава 13. Ветер"))


class CodexConfigTests(TestCase):
    def test_a_config_that_is_not_utf8_is_named(self):
        with TemporaryDirectory() as home:
            config = Path(home) / "config.toml"
            config.write_bytes(b'model = "\xff"\n')
            with patch.dict(os.environ, {"CODEX_HOME": home}), \
                    patch("ai_translator.provider.shutil.which", return_value="/fake/codex"), \
                    self.assertRaisesRegex(ProviderError, "должны быть в кодировке UTF-8") as caught:
                Codex(3)
        self.assertIn(str(config), str(caught.exception))


@skipUnless(AnthropicAPI is not None, "the Anthropic SDK")
class AnthropicCheckTests(TestCase):
    def check(self, status, content_type, payload):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(status)
                self.send_header("content-type", content_type)
                self.send_header("content-length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        with TemporaryDirectory() as home, patch.dict(os.environ, {
                "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{server.server_port}", "ANTHROPIC_API_KEY": "k",
                "HOME": home, "XDG_CONFIG_HOME": home}):
            AnthropicAPI(5).check()

    def test_a_missing_model_list_names_the_address_not_a_model(self):
        payload = b'{"type": "error", "error": {"type": "not_found_error", "message": "Not found"}}'
        with self.assertRaisesRegex(ProviderError, "адрес списка моделей") as caught:
            self.check(404, "application/json", payload)
        self.assertNotIn("имя модели", str(caught.exception))

    def test_a_page_that_is_not_the_api_is_a_provider_error(self):
        with self.assertRaisesRegex(ProviderError, "неожиданный ответ"):
            self.check(200, "text/html", b"<html><body>Sign in to the network</body></html>")
