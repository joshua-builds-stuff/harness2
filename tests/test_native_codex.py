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

"""Codex ChatGPT protocol checks. test_native_sessions runs end-to-end CLI stubs."""

import json
import subprocess
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch

from harness2.config import ConfigError
from harness2.native import Session, codex

MESSAGE = {"type": "item.completed", "item": {"type": "agent_message", "text": "done"}}
END = {"type": "turn.completed"}
START = {"type": "turn.started"}
RECONNECT = {"type": "error", "message": "Reconnecting... 1/5"}


class NativeCodexTests(unittest.TestCase):
    def setUp(self):
        self.session = Session("codex", Path("/profile"), "codex", {})
        self.runner = patch.object(Session, "run")
        self.run_cli = self.runner.start()
        self.addCleanup(self.runner.stop)
        self.proc = subprocess.CompletedProcess([], 0, "", stderr="private-marker")
        self.run_cli.return_value = self.proc

    def infer(self, *events, model="gpt-test"):
        self.proc.stdout = "\n".join(json.dumps(event) for event in events)
        return codex.infer(self.session, model, Path("/workspace"), "edit", 60)

    def test_chatgpt_login_on_either_stream(self):
        for stdout, stderr in (
            ("Logged in using ChatGPT", ""),
            ("", "Logged in with ChatGPT (Plus)"),
        ):
            self.proc.stdout, self.proc.stderr = stdout, stderr
            codex.check(self.session)
            self.run_cli.assert_called_with(["login", "status"])

    def test_reject_other_and_expired_logins(self):
        for status in (
            "",
            "Logged in using an API key",
            "Not logged in using ChatGPT",
            "Logged in using Agent Identity",
            "Logged in using ChatGPT (expired)",
            "Logged in using ChatGPT\nAPI key",
            "Logged in using ChatGPT\nrevoked",
        ):
            self.proc.stdout = status
            with self.subTest(status=status), self.assertRaises(ConfigError):
                codex.check(self.session)

    def test_headless_flags_and_only_final_message(self):
        tool = {
            "type": "item.completed",
            "item": {"type": "command_execution", "text": "private-marker"},
        }
        self.assertEqual(self.infer(START, tool, MESSAGE, END), ("done", 0.0))
        argv = self.run_cli.call_args.args[0]
        self.assertEqual(argv[0], "exec")
        self.assertEqual(argv[-1], "-")
        self.assertEqual(argv[argv.index("--model") + 1], "gpt-test")
        self.assertNotIn("--sandbox", argv)
        self.assertIn('default_permissions="harness2"', argv)
        override = next(arg for arg in argv if arg.startswith("permissions.harness2."))
        self.assertEqual(
            tomllib.loads(override)["permissions"]["harness2"]["filesystem"],
            {":minimal": "read", ":workspace_roots": {".": "write"}},
        )
        for flag in (
            "--json",
            "--ephemeral",
            "--skip-git-repo-check",
            'model_provider="openai"',
            'forced_login_method="chatgpt"',
            'cli_auth_credentials_store="file"',
        ):
            self.assertIn(flag, argv)
        self.assertNotIn("edit", argv)
        self.assertEqual(self.run_cli.call_args.kwargs["prompt"], "edit")

    def test_recovered_turn(self):
        message = {
            "type": "item.completed",
            "item": {
                "type": "agent_message",
                "content": [{"type": "output_text", "text": "answer"}],
            },
        }
        result = self.infer(START, RECONNECT, message, END | {"cost_usd": 0.125})
        self.assertEqual(result, ("answer", 0.125))

    def test_partial_output_not_accepted(self):
        for events in (
            (MESSAGE,),
            (MESSAGE, END, START),
            (MESSAGE, END, START, END),
            (MESSAGE, {"type": "turn.failed"}),
            (MESSAGE, {"type": "error"}, END),
            (START, END),
            (MESSAGE, END, RECONNECT),
            ([],),
            (),
        ):
            with self.subTest(events=events), self.assertRaises(ConfigError):
                self.infer(*events)

    def test_nonzero_exit_and_malformed_output_are_safe(self):
        for rc, stdout in ((1, json.dumps(MESSAGE)), (0, "private-marker")):
            self.proc.returncode, self.proc.stdout = rc, stdout
            with self.assertRaises(ConfigError) as caught:
                codex.infer(self.session, "gpt-test", Path("/workspace"), "edit", 60)
            self.assertNotIn("private-marker", str(caught.exception))

    def test_invalid_model_does_not_launch(self):
        for model in ("", "--help", "a b", "other/model"):
            with self.assertRaises(ConfigError):
                self.infer(model=model)
        self.run_cli.assert_not_called()

    def test_timeout_does_not_expose_cli_output(self):
        self.runner.stop()
        with (
            patch("subprocess.Popen") as launch,
            patch("os.killpg") as kill,
            self.assertRaisesRegex(ConfigError, "timed out") as error,
        ):
            proc = launch.return_value.__enter__.return_value
            proc.communicate.side_effect = subprocess.TimeoutExpired(["private-marker"], 1)
            self.session.run(["login", "status"])
        self.assertTrue(launch.call_args.kwargs["start_new_session"])
        kill.assert_called_once()
        self.assertNotIn("private-marker", str(error.exception))
