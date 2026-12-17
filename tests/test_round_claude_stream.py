"""Round 41: a Claude API stream that breaks off is a provider error, a rejected effort level is not dropped
silently, and Claude Code gets its instructions from a file instead of the command line."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import json
import os
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from tempfile import TemporaryDirectory
from unittest import TestCase, skipIf
from unittest.mock import patch

from ai_translator.config import Model
from ai_translator.provider import ClaudeCode, InvalidStructuredOutput, ProviderError

from test_fixes_core import MessagesServer, sse, stream_events

try:
    from ai_translator.anthropic_provider import AnthropicAPI
    import anthropic  # noqa: F401
except ImportError:
    if os.environ.get("AI_TRANSLATOR_REQUIRE_ANTHROPIC") == "1":
        raise
    AnthropicAPI = None

SCHEMA = {"type": "object", "properties": {"result": {"type": "string"}}, "required": ["result"]}
MODEL = Model("claude-opus-5-5", "max")


class ShortBodyServer:
    """Declares a longer body than it sends, then closes the connection."""

    def __init__(self, body: bytes):
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(200)
                self.send_header("content-type", "text/event-stream")
                self.send_header("content-length", str(len(body) + 500))
                self.end_headers()
                self.wfile.write(body)
                self.wfile.flush()
                self.close_connection = True

            def log_message(self, *args):
                pass

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.http.daemon_threads = True
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def close(self):
        self.http.shutdown()
        self.http.server_close()


@skipIf(AnthropicAPI is None, "Нужно дополнение anthropic")
class ClaudeAPIStreamTests(TestCase):
    def setUp(self):
        home = TemporaryDirectory()
        self.addCleanup(home.cleanup)
        environment = patch.dict(os.environ, {"ANTHROPIC_API_KEY": "local-test-key", "HOME": home.name,
                                              "XDG_CONFIG_HOME": home.name})
        environment.start()
        self.addCleanup(environment.stop)
        for name in ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE", "ANTHROPIC_BASE_URL"):
            os.environ.pop(name, None)

    def serve(self, server):
        self.addCleanup(server.close)
        os.environ["ANTHROPIC_BASE_URL"] = f"http://127.0.0.1:{server.http.server_port}"
        return server

    def test_a_stream_closed_before_its_last_events_is_not_taken_as_an_answer(self):
        events = stream_events([{"type": "text", "text": '{"result": "да"}'}])
        # The whole text arrived, but the message never finished.
        server = self.serve(MessagesServer(lambda body: (200, [sse(events[:-3])])))
        backend = AnthropicAPI(30)
        with self.assertRaisesRegex(ProviderError, "оборвалось до конца ответа") as failure:
            backend.complete(MODEL, "I", "{}", SCHEMA)
        self.assertIs(type(failure.exception), ProviderError)
        self.assertEqual(len(server.bodies), 1)
        self.assertEqual(backend.usage.input, 10)

    def test_a_stream_closed_in_the_middle_of_the_json_is_not_sent_back_for_a_correction(self):
        events = stream_events([{"type": "text", "text": '{"result": "д'}])
        self.serve(MessagesServer(lambda body: (200, [sse(events[:-3])])))
        with self.assertRaisesRegex(ProviderError, "оборвалось") as failure:
            AnthropicAPI(30).complete(MODEL, "I", "{}", SCHEMA)
        # A broken answer would be resent with a correction note and paid for again.
        self.assertNotIsInstance(failure.exception, InvalidStructuredOutput)

    def test_a_connection_dropped_inside_a_declared_body_is_a_provider_error(self):
        events = stream_events([{"type": "text", "text": '{"result": "да"}'}])
        self.serve(ShortBodyServer(sse(events[:-3])))
        with self.assertRaisesRegex(ProviderError, "оборвалось") as failure:
            AnthropicAPI(30).complete(MODEL, "I", "{}", SCHEMA)
        self.assertIs(type(failure.exception), ProviderError)

    def test_an_effort_level_the_model_does_not_take_is_named_rather_than_dropped(self):
        def reply(body):
            if body["output_config"].get("effort") == "max":
                error = {"type": "error", "error": {
                    "type": "invalid_request_error",
                    "message": "output_config.effort: Input should be 'low', 'medium' or 'high'"}}
                return 400, [json.dumps(error).encode()]
            return 200, [sse(stream_events([{"type": "text", "text": '{"result": "да"}'}]))]

        server = self.serve(MessagesServer(reply))
        backend = AnthropicAPI(30)
        with self.assertRaisesRegex(ProviderError, "уровень reasoning «max» для модели claude-opus-5-5"):
            backend.complete(MODEL, "I", "{}", SCHEMA)
        self.assertEqual(len(server.bodies), 1)
        # A level the model takes still goes with the next request.
        self.assertEqual(backend.complete(Model("claude-opus-5-5", "low"), "I", "{}", SCHEMA), {"result": "да"})
        self.assertEqual(server.bodies[-1]["output_config"]["effort"], "low")


class ClaudeCodeInstructionsTests(TestCase):
    def test_instructions_reach_claude_code_through_a_file_and_no_argument_has_a_line_break(self):
        seen = {}

        def run(args, **kwargs):
            seen["args"] = args
            path = args[args.index("--system-prompt-file") + 1]
            with open(path, encoding="utf-8") as stream:
                seen["prompt"] = stream.read()
            envelope = {"type": "result", "subtype": "success", "is_error": False,
                        "structured_output": {"result": "да"}, "usage": {}}
            return subprocess.CompletedProcess(args, 0, json.dumps(envelope), "")

        instructions = "Первая строка.\nВторая строка.\n«Третья» строка."
        with patch("ai_translator.provider.shutil.which", return_value="/fake/claude"), \
                patch("ai_translator.provider._run_cli", side_effect=run):
            result = ClaudeCode(30).complete(Model("sonnet", "high"), instructions, "{}", SCHEMA)
        self.assertEqual(result, {"result": "да"})
        self.assertEqual(seen["prompt"], instructions)
        self.assertNotIn("--system-prompt", seen["args"])
        self.assertFalse([argument for argument in seen["args"] if "\n" in argument])
        self.assertEqual(seen["args"][seen["args"].index("--effort") + 1], "high")
