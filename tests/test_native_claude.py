# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Claude Code protocol checks. test_native_sessions runs end-to-end CLI stubs."""

import json
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from harness2.config import ConfigError
from harness2.native import Session, claude

STATUS = {"loggedIn": True, "authMethod": "claude.ai", "apiProvider": "firstParty"}
ANSWER = {"type": "result", "subtype": "success", "result": "done", "is_error": False}


class NativeClaudeTests(unittest.TestCase):
    def setUp(self):
        self.session = Session(
            "claude", Path("/profile"), "claude", {"CLAUDE_CONFIG_DIR": "/profile/.claude"}
        )
        self.run_cli = self.enterContext(patch.object(Session, "run"))
        self.proc = subprocess.CompletedProcess([], 0, "", stderr="private-marker")
        self.run_cli.return_value = self.proc

    def infer(self, model="sonnet"):
        return claude.infer(self.session, model, Path("/workspace"), "edit", 60)

    def test_claude_ai_login(self):
        for fields in (
            {},
            {
                "storedClaudeAiLogin": True,
                "loginExpiresAt": "2099-01-01T00:00:00Z",
                "configDirectory": "/profile/.claude",
            },
        ):
            self.proc.stdout = json.dumps(STATUS | fields)
            claude.check(self.session)
            self.run_cli.assert_called_with(["auth", "status"])

    def test_non_subscription_or_missing_session(self):
        for fields in (
            {"loggedIn": False},
            {"loggedIn": "true"},
            {"apiProvider": "vertex"},
            {"storedClaudeAiLogin": False},
            {"configDirectory": "/other"},
            *(
                {"authMethod": method}
                for method in (None, "oauth_token", "api_key", "api_key_helper", "third_party", [])
            ),
        ):
            self.proc.stdout = json.dumps(STATUS | fields)
            with self.subTest(fields=fields), self.assertRaises(ConfigError):
                claude.check(self.session)

    def test_expired_and_malformed_expiry(self):
        for expiry in ("2000-01-01T00:00:00Z", "2099-01-01", "2099-01-01T01:00:00", "soon", 123):
            self.proc.stdout = json.dumps(STATUS | {"loginExpiresAt": expiry})
            with self.assertRaises(ConfigError):
                claude.check(self.session)

    def test_malformed_status_does_not_expose_cli_output(self):
        for output in ('["private-marker"]', "private-marker", "{}"):
            self.proc.stdout = output
            with self.assertRaises(ConfigError) as caught:
                claude.check(self.session)
            self.assertNotIn("private-marker", str(caught.exception))

    def test_headless_workspace_tools(self):
        self.proc.stdout = json.dumps(ANSWER | {"total_cost_usd": 0.125})
        self.assertEqual(self.infer(), ("done", 0.125))
        argv = self.run_cli.call_args.args[0]
        for flag, value in (
            ("--model", "sonnet"),
            ("--output-format", "json"),
            ("--permission-mode", "acceptEdits"),
            ("--tools", "Read,Edit,Write,Glob,Grep"),
        ):
            self.assertEqual(argv[argv.index(flag) + 1], value)
        for flag in ("-p", "--strict-mcp-config", "--no-session-persistence"):
            self.assertIn(flag, argv)
        permissions = json.loads(argv[argv.index("--settings") + 1])["permissions"]
        self.assertTrue(permissions["blockReadsOutsideWorkingDirectories"])
        self.assertTrue(permissions["blockWritesOutsideWorkingDirectories"])
        for flag in ("--bare", "--dangerously-skip-permissions", "edit"):
            self.assertNotIn(flag, argv)
        self.assertEqual(self.run_cli.call_args.kwargs["prompt"], "edit")

    def test_reject_errors_and_partial_results(self):
        for fields in (
            {"is_error": True},
            {"error": "session expired"},
            {"type": "progress"},
            {"subtype": "error"},
            {"result": " "},
            {"result": None},
            {"total_cost_usd": -1},
            {"total_cost_usd": True},
        ):
            self.proc.stdout = json.dumps(ANSWER | fields)
            with self.assertRaises(ConfigError):
                self.infer()

    def test_nonzero_exit_never_accepted(self):
        self.proc.returncode = 1
        for payload, fn in ((STATUS, lambda: claude.check(self.session)), (ANSWER, self.infer)):
            self.proc.stdout = json.dumps(payload)
            with self.assertRaises(ConfigError):
                fn()

    def test_invalid_model_does_not_launch(self):
        for model in ("", "--help", "a b"):
            with self.assertRaises(ConfigError):
                self.infer(model)
        self.run_cli.assert_not_called()
