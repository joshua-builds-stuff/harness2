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

"""Grok Build protocol checks against a stub CLI. No login or model calls."""

import json
import os
import sys
import tempfile
import time
import traceback
import unittest
from pathlib import Path

from harness2.config import ConfigError
from harness2.native import Session, grok

_SAFE = (
    "grok CLI session failed. Check the model and account, then run "
    "harness2-auth grok login and harness2-auth grok status"
)
_INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": 1,
        "clientCapabilities": {
            "fs": {"readTextFile": False, "writeTextFile": False},
            "terminal": False,
        },
        "_meta": {"startupHints": {"nonInteractive": True}},
    },
}
_AUTH = {
    "jsonrpc": "2.0",
    "id": 2,
    "method": "authenticate",
    "params": {"methodId": "cached_token", "_meta": {"headless": True}},
}
_STUB = r"""
import json
import os
import sys
import time
from pathlib import Path

record_path = Path(os.environ["STUB_RECORD"])
spec = json.loads(Path(os.environ["STUB_SPEC"]).read_text())
def respond(stdin_text, index):
    calls = json.loads(record_path.read_text()) if record_path.exists() else []
    calls.append({
        "argv": sys.argv[1:], "cwd": os.getcwd(), "stdin": stdin_text,
        "home": os.environ.get("HOME"), "pid": os.getpid(),
        "api_key": os.environ.get("XAI_API_KEY"),
    })
    record_path.write_text(json.dumps(calls))
    if index >= len(spec):
        raise SystemExit(1)
    item = spec[index]
    print(item.get("stdout", "").rstrip(), flush=True)
    print(item.get("stderr", ""), file=sys.stderr)
    time.sleep(item.get("sleep", 0))
    if item.get("code") or index + 1 == len(spec):
        raise SystemExit(item.get("code", 0))

if "stdio" in sys.argv:
    for index, line in enumerate(sys.stdin):
        respond(line, index)
else:
    respond(sys.stdin.read(), 0)
"""


def _init_stdout(*method_ids: str) -> str:
    methods = [{"id": method_id, "name": method_id} for method_id in method_ids]
    return json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "result": {"protocolVersion": 1, "authMethods": methods},
        }
    )


def _messages(stdin: str) -> list[dict]:
    return [json.loads(line) for line in stdin.splitlines() if line.strip()]


def _infer_argv(model: str, profiles: Path) -> list[str]:
    return [
        "--no-auto-update",
        "--output-format",
        "json",
        "-m",
        model,
        "--permission-mode",
        "dontAsk",
        "--allow",
        "Read",
        "--allow",
        "Grep",
        "--allow",
        "Edit",
        "--allow",
        "Write",
        "--deny",
        f"Read({profiles}/**)",
        "--deny",
        f"Grep({profiles}/**)",
        "--deny",
        f"Edit({profiles}/**)",
        "--tools",
        "read_file,grep,list_dir,write,search_replace",
        "--no-subagents",
        "--disable-web-search",
        "--no-plan",
        "--no-memory",
        "-p",
    ]


class NativeGrokTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.home = self.root / "profiles/grok"
        self.home.mkdir(mode=0o700, parents=True)
        self.workspace = self.root / "workspace"
        self.workspace.mkdir()
        self.record = self.root / "record.json"
        self.spec = self.root / "spec.json"
        binary = self.root / "grok"
        binary.write_text(f"#!{sys.executable}\n{_STUB}")
        binary.chmod(0o700)
        self.session = Session(
            "grok",
            self.home,
            str(binary),
            {
                "HOME": str(self.home),
                "PATH": os.defpath,
                "STUB_RECORD": str(self.record),
                "STUB_SPEC": str(self.spec),
            },
        )

    def script(self, *items: dict) -> None:
        self.spec.write_text(json.dumps(items))
        self.record.unlink(missing_ok=True)

    def calls(self) -> list[dict]:
        if not self.record.exists():
            return []
        return json.loads(self.record.read_text())

    def assert_safe(self, caught) -> None:
        self.assertEqual(str(caught.exception), _SAFE)
        self.assertIsNone(caught.exception.__cause__)
        rendered = "".join(traceback.format_exception(caught.exception))
        self.assertNotIn("private-marker", rendered)

    def listed(self, *method_ids: str, code: int = 0, stdout: str | None = None) -> dict:
        body = _init_stdout(*method_ids) + "\n" if stdout is None else stdout
        return {"stdout": body, "stderr": "private-marker", "code": code}

    def test_cached_token_authenticate_succeeds(self):
        for auth_body in ({}, {"_meta": {"email": "private-marker@example.com"}}):
            notice = {
                "jsonrpc": "2.0",
                "method": "session/update",
                "params": {"text": "private-marker"},
            }
            second = "\n".join(
                (
                    json.dumps(notice),
                    json.dumps({"jsonrpc": "2.0", "id": 2, "result": auth_body}),
                    "",
                )
            )
            self.script(
                self.listed("cached_token", "grok.com"),
                {"stdout": second, "stderr": "private-marker"},
            )
            self.assertIsNone(grok.check(self.session))
            calls = self.calls()
            self.assertEqual(len(calls), 2)
            for call in calls:
                self.assertEqual(call["argv"], ["--no-auto-update", "agent", "stdio"])
                self.assertEqual(Path(call["cwd"]).resolve(), self.home.resolve())
                self.assertEqual(call["home"], str(self.home))
                self.assertIsNone(call["api_key"])
                for flag in ("--reauth", "--always-approve", "--yolo", "-p"):
                    self.assertNotIn(flag, call["argv"])
            self.assertEqual(_messages(calls[0]["stdin"]), [_INIT])
            self.assertNotIn("authenticate", calls[0]["stdin"])
            self.assertEqual(calls[0]["pid"], calls[1]["pid"])
            self.assertEqual(_messages(calls[1]["stdin"]), [_AUTH])
            self.assertNotIn("xai.api_key", calls[1]["stdin"])

    def test_listing_cached_token_is_not_a_login(self):
        cases = (
            self.listed(),
            self.listed("grok.com"),
            self.listed("oidc"),
            self.listed("xai.api_key"),
            self.listed("cached_token "),
            self.listed(stdout=json.dumps({"jsonrpc": "2.0", "id": 1, "result": {}}) + "\n"),
            self.listed(
                stdout=json.dumps(
                    {"jsonrpc": "2.0", "id": 1, "error": {"message": "private-marker"}}
                )
            ),
            self.listed(stdout="private-marker"),
            self.listed(stdout="42\n"),
            self.listed(stdout=""),
            self.listed("grok.com", code=1),
            self.listed(stdout=json.dumps({"jsonrpc": "2.0", "id": 1, "result": None})),
        )
        for item in cases:
            with self.subTest(stdout=item["stdout"][:80], code=item["code"]):
                self.script(item)
                with self.assertRaises(ConfigError) as caught:
                    grok.check(self.session)
                self.assert_safe(caught)
                calls = self.calls()
                self.assertEqual(len(calls), 1)
                self.assertNotIn("authenticate", calls[0]["stdin"])

    def test_authenticate_must_succeed(self):
        first = self.listed("cached_token")
        failures = (
            json.dumps({"jsonrpc": "2.0", "id": 2, "result": {"authenticated": False}}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "error": {"message": "private-marker"}}),
            _init_stdout("cached_token"),
            "\n".join(
                (
                    _init_stdout("grok.com"),
                    json.dumps({"jsonrpc": "2.0", "id": 2, "result": {}}),
                )
            ),
            json.dumps({"jsonrpc": "2.0", "id": 2, "result": None}),
            "private-marker",
        )
        for stdout in failures:
            with self.subTest(stdout=stdout[:80]):
                self.script(first, {"stdout": stdout, "stderr": "private-marker"})
                with self.assertRaises(ConfigError) as caught:
                    grok.check(self.session)
                self.assert_safe(caught)
                self.assertEqual(len(self.calls()), 2)
        self.script(
            first,
            {
                "stdout": json.dumps({"jsonrpc": "2.0", "id": 2, "result": {}}),
                "stderr": "private-marker",
                "code": 1,
            },
        )
        with self.assertRaises(ConfigError) as caught:
            grok.check(self.session)
        self.assert_safe(caught)
        self.assertEqual(len(self.calls()), 2)

    def infer(self, model="grok-4.5", prompt="edit the workspace", timeout=30):
        return grok.infer(self.session, model, self.workspace, prompt, timeout)

    def reply(self, payload, **item) -> None:
        self.script({"stdout": json.dumps(payload), "stderr": "private-marker", **item})

    def test_headless_stdin_and_file_tools(self):
        prompt = "--dangerously-skip-permissions"
        payload = {
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "result": "done",
            "text": "done",
            "stopReason": "end_turn",
            "thinking": "private-marker",
            "total_cost_usd": 9.9,
            "total_cost_usd_ticks": 126890500,
        }
        self.reply(payload)
        self.assertEqual(self.infer(prompt=prompt), ("done", 126890500 / 10_000_000_000))
        call = self.calls()[0]
        self.assertEqual(call["argv"], _infer_argv("grok-4.5", self.home.parent.resolve()))
        self.assertEqual(call["stdin"], prompt)
        self.assertNotIn(prompt, call["argv"])
        self.assertEqual(Path(call["cwd"]).resolve(), self.workspace.resolve())
        self.assertIsNone(call["api_key"])
        for flag in (
            "--always-approve",
            "--yolo",
            "--dangerously-skip-permissions",
            "bypassPermissions",
            "acceptEdits",
            "--reauth",
            "--sandbox",
            "--leader",
            "run_terminal_cmd",
        ):
            self.assertNotIn(flag, call["argv"])

    def test_reported_cost_and_integration_shape(self):
        self.reply({"type": "result", "subtype": "success", "is_error": False, "result": "done"})
        self.assertEqual(self.infer(), ("done", 0.0))
        self.reply({"result": "  done  ", "text": "  done  ", "total_cost_usd": 0.125})
        self.assertEqual(self.infer(), ("  done  ", 0.125))
        self.reply({"text": "from-text"})
        self.assertEqual(self.infer(), ("from-text", 0.0))
        self.reply(
            {
                "result": "done",
                "total_cost_usd_ticks": 0,
                "cost_is_partial": False,
            }
        )
        self.assertEqual(self.infer()[1], 0.0)
        for flag in ("cost_is_partial", "usage_is_incomplete"):
            self.reply(
                {
                    "result": "done",
                    flag: True,
                    "total_cost_usd": 4,
                    "total_cost_usd_ticks": 99,
                }
            )
            self.assertEqual(self.infer(), ("done", 0.0))
        self.reply({"result": "done", "stopReason": "end_turn"})
        self.assertEqual(self.infer()[0], "done")
        self.script({"stdout": json.dumps({"result": "done"}), "stderr": "private-marker"})
        self.assertEqual(
            grok.infer(self.session, "xai/grok-4", self.workspace, "edit", 30),
            ("done", 0.0),
        )
        self.assertEqual(
            self.calls()[0]["argv"], _infer_argv("xai/grok-4", self.home.parent.resolve())
        )

    def test_reject_incomplete_headless_results(self):
        payloads = (
            {"type": "error", "message": "private-marker"},
            {"error": "session expired", "result": "partial"},
            {"type": "result", "subtype": "success", "is_error": True, "result": "done"},
            {"type": "result", "subtype": "error", "is_error": False, "result": "done"},
            {"type": "result", "subtype": "success", "result": "done", "stopReason": "refusal"},
            {"type": "result", "subtype": "success", "result": "done", "stopReason": "max_tokens"},
            {"type": "result", "subtype": "success", "result": "done", "stopReason": "cancelled"},
            {
                "type": "result",
                "subtype": "success",
                "result": "done",
                "stopReason": "hook_blocked",
            },
            {
                "type": "result",
                "subtype": "success",
                "result": "done",
                "stopReason": "hook_stopped",
            },
            {"type": "result", "subtype": "success", "result": "done", "stopReason": "other"},
            {"result": "a", "text": "b"},
            {"result": " "},
            {"result": ""},
            {"text": "   "},
            {"total_cost_usd": -1, "result": "done"},
            {"total_cost_usd": True, "result": "done"},
            {"total_cost_usd": "0.1", "result": "done"},
            {"total_cost_usd_ticks": -1, "result": "done"},
            {"total_cost_usd_ticks": True, "result": "done"},
            {"total_cost_usd_ticks": 1.5, "result": "done"},
            {"total_cost_usd_ticks": "10", "result": "done"},
        )
        for payload in payloads:
            with self.subTest(payload=payload):
                self.reply(payload)
                with self.assertRaises(ConfigError) as caught:
                    self.infer()
                self.assert_safe(caught)
        for stdout in (
            "private-marker",
            '{"result":"done"}\n{"result":"done"}',
            '{"result":"done","total_cost_usd":NaN}',
            "[]",
        ):
            with self.subTest(stdout=stdout):
                self.script({"stdout": stdout, "stderr": "private-marker", "code": 0})
                with self.assertRaises(ConfigError) as caught:
                    self.infer()
                self.assert_safe(caught)
        self.script(
            {"stdout": json.dumps({"result": "done"}), "stderr": "private-marker", "code": 1}
        )
        with self.assertRaises(ConfigError) as caught:
            self.infer()
        self.assert_safe(caught)

    def test_invalid_call_does_not_launch(self):
        self.reply({"result": "done"})
        cases = (
            {"model": ""},
            {"model": "--help"},
            {"model": "a b"},
            {"model": "a\nb"},
            {"model": " grok"},
            {"model": "\x00grok"},
            {"prompt": ""},
            {"prompt": " \n"},
            {"prompt": None},
            {"timeout": 0},
            {"timeout": -5},
            {"timeout": True},
            {"timeout": False},
            {"timeout": 1.5},
        )
        for kwargs in cases:
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ConfigError) as caught:
                    self.infer(**kwargs)
                self.assert_safe(caught)
        self.assertEqual(self.calls(), [])

    def test_timeout_does_not_expose_cli_output(self):
        self.script({"stdout": "private-marker", "stderr": "private-marker", "sleep": 30})
        started = time.monotonic()
        with self.assertRaises(ConfigError) as caught:
            self.infer(timeout=1)
        self.assertLess(time.monotonic() - started, 5)
        self.assertEqual(str(caught.exception), "grok CLI timed out after 1s")
        self.assertNotIn("private-marker", "".join(traceback.format_exception(caught.exception)))
