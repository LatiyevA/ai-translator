"""Round 45: the POSIX supervisor works behind a forking app launcher, Claude API resends only temporary 5xx,
Codex names the last error, and Claude Code keeps its Git Bash path on Windows."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import json
import os
import stat
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

from ai_translator import provider
from ai_translator.config import Model
from ai_translator.provider import AuthenticationError, Codex, ProviderError, TransientProviderError

try:
    from test_anthropic_provider import MODEL, SCHEMA, LocalMessagesAPI, error
    from ai_translator.anthropic_provider import AnthropicAPI
except ImportError:  # the optional SDK is missing
    AnthropicAPI = None


class SupervisorTests(TestCase):
    @skipUnless(os.name == "posix", "the POSIX supervisor")
    def test_a_provider_runs_when_the_app_launcher_forks_its_interpreter(self):
        with TemporaryDirectory() as folder:
            app = Path(folder) / "app"
            # No exec: the interpreter is a child of the launcher, as with a one-file packaged build.
            app.write_text(f'#!/bin/sh\n"{sys.executable}" -c '
                           '"import sys; from ai_translator.desktop import main; sys.exit(main(sys.argv[1:]))" "$@"\n')
            app.chmod(app.stat().st_mode | stat.S_IEXEC)
            with patch.object(sys, "frozen", True, create=True), patch.object(sys, "executable", str(app)):
                result = provider._run_cli(["/bin/echo", "provider-ran"], provider="test", env=dict(os.environ),
                                           timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "provider-ran")


class CodexErrorTests(TestCase):
    def complete(self, events):
        output = subprocess.CompletedProcess([], 1, "\n".join(json.dumps(event) for event in events), "")
        with TemporaryDirectory() as home, patch.dict(os.environ, {"CODEX_HOME": home}), \
                patch("ai_translator.provider.shutil.which", return_value="/fake/codex"), \
                patch("ai_translator.provider._run_cli", return_value=output):
            Codex(3).complete(Model("m", None), "i", "{}", {"type": "object"})

    def test_a_reconnect_notice_does_not_hide_the_sign_in_error_after_it(self):
        with self.assertRaises(AuthenticationError):
            self.complete([
                {"type": "error", "message": "Reconnecting... 1/5 (stream disconnected before completion)"},
                {"type": "error", "message": "unexpected status 401 Unauthorized: Your refresh token has expired. "
                                             "Please log out and sign in again."},
            ])

    def test_an_empty_turn_failure_keeps_the_usage_limit_error(self):
        with self.assertRaisesRegex(ProviderError, "лимит Codex"):
            self.complete([
                {"type": "thread.started", "thread_id": "x"}, {"type": "turn.started"},
                {"type": "error", "message": "Reconnecting... 2/5 (stream disconnected before completion)"},
                {"type": "error", "message": "exceeded retry limit, last status: 429 Too Many Requests, "
                                             "You've hit your usage limit."},
                {"type": "turn.failed", "error": {}},
            ])

    def test_the_turn_failure_message_still_wins(self):
        with self.assertRaisesRegex(ProviderError, "лимит Codex"):
            self.complete([
                {"type": "turn.started"},
                {"type": "turn.failed", "error": {"message": "You've hit your usage limit."}},
                {"type": "error", "message": "Reconnecting... 1/5"},
            ])


class EnvironmentTests(TestCase):
    def test_claude_code_keeps_its_git_bash_path(self):
        with patch.dict(os.environ, {"CLAUDE_CODE_GIT_BASH_PATH": r"C:\Git\bin\bash.exe"}):
            self.assertEqual(provider._cli_environment("CLAUDE_CONFIG_DIR")["CLAUDE_CODE_GIT_BASH_PATH"],
                             r"C:\Git\bin\bash.exe")


@skipUnless(AnthropicAPI is not None, "the Anthropic SDK")
class AnthropicStatusTests(TestCase):
    def test_only_temporary_server_errors_are_resent(self):
        with LocalMessagesAPI() as api, TemporaryDirectory() as home, patch.dict(os.environ, {
                "ANTHROPIC_BASE_URL": api.url, "ANTHROPIC_API_KEY": "k", "HOME": home, "XDG_CONFIG_HOME": home}):
            for status, transient in ((501, False), (505, False), (511, False), (502, True), (503, True),
                                      (529, True)):
                with self.subTest(status):
                    api.script.append(error(status, "api_error"))
                    with self.assertRaises(ProviderError) as caught:
                        AnthropicAPI(5).complete(MODEL, "i", "d", SCHEMA)
                    self.assertEqual(isinstance(caught.exception, TransientProviderError), transient)
