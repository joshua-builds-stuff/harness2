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

"""Official CLI orchestration in temporary profiles. No login or model network calls."""

import json
import os
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch

from harness2 import config, native, preflight, routes
from harness2.benchmarks import jobbench, lab, workbuddy
from harness2.cli import auth
from harness2.core.proposer import Proposer, ProposerError
from harness2.core.spec import ChannelSpec
from harness2.substrate.codex import CodexSubstrate

PROVIDERS = ("claude", "codex", "grok")


class NativeSessionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.profiles = self.root / "auth"
        self.receipt = self.root / "commands"
        self.stub = self.root / "official-stub"
        self.stub.write_text(f"""#!{sys.executable}
import json, os, sys
from pathlib import Path
home = Path.home()
assert Path.cwd() == home
assert all('private-marker' not in v for v in os.environ.values())
with open({str(self.receipt)!r}, 'a') as out:
    out.write(json.dumps([home.name, sys.argv[1:]]) + '\\n')
""")
        self.stub.chmod(0o700)
        self.decoys = dict.fromkeys(
            (
                "ANTHROPIC_API_KEY",
                "ANTHROPIC_AUTH_TOKEN",
                "OPENAI_API_KEY",
                "CODEX_API_KEY",
                "XAI_API_KEY",
                "GROK_CODE_XAI_API_KEY",
                "CLAUDE_CODE_OAUTH_TOKEN",
                "CLAUDE_CODE_MESSAGING_TOKEN",
                "PRIVATE_KEY",
                "UNKNOWN_SECRET",
                "CODEX_ACCESS_TOKEN",
                "GROK_REFRESH_TOKEN",
                "PRIVATE_PROVIDER_CREDENTIAL",
                "HARNESS2_JUDGE_API_KEY",
                "HARNESS2_CODEX_API_KEY",
                "GOOGLE_APPLICATION_CREDENTIALS",
                "OPENAI_BASE_URL",
                "CLAUDE_CODE_USE_VERTEX",
                "CLAUDE_CODE_USE_FOUNDRY",
                "CLAUDE_CODE_USE_BEDROCK",
                "CODEX_HOME",
                "CLAUDE_CONFIG_DIR",
                "OPENCODE_CONFIG_CONTENT",
                "HTTP_PROXY",
            ),
            "private-marker",
        )
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    **self.decoys,
                    "PATH": os.defpath,
                    "HOME": str(self.root),
                    "HARNESS2_AUTH_DIR": str(self.profiles),
                    "HARNESS2_PROVIDERS": json.dumps(
                        {
                            "other": {
                                "base_url": "https://example.invalid/v1",
                                "api_key_env": "PRIVATE_PROVIDER_CREDENTIAL",
                            },
                            "local": {"base_url": "http://localhost:8000/v1", "api_key_env": None},
                        }
                    ),
                    **{f"HARNESS2_{p.upper()}_BIN": str(self.stub) for p in PROVIDERS},
                },
                clear=True,
            )
        )

    def test_login_logout_and_profiles(self):
        for provider in PROVIDERS:
            args = [] if provider == "claude" else ["--device-auth"]
            self.assertEqual(auth.main([provider, "login", *args]), 0)
            self.assertEqual(auth.main([provider, "logout"]), 0)
            home = self.profiles / provider
            self.assertEqual(home.stat().st_mode & 0o777, 0o700)
            env = native.environment(provider)
            self.assertEqual(Path(env["HOME"]), home)
            self.assertTrue(all("private-marker" not in v for v in env.values()))
            if provider == "codex":
                cfg = (Path(env["CODEX_HOME"]) / "config.toml").read_text()
                self.assertIn('cli_auth_credentials_store = "file"', cfg)
                self.assertNotIn("model_provider", cfg)
            if provider == "claude":
                self.assertEqual(Path(env["CLAUDE_CONFIG_DIR"]), home / ".claude")
        self.assertEqual(
            [json.loads(line) for line in self.receipt.read_text().splitlines()],
            [
                [p, cmd]
                for p in PROVIDERS
                for cmd in (
                    [["auth", "login"], ["auth", "logout"]]
                    if p == "claude"
                    else [["login", "--device-auth"], ["logout"]]
                )
            ],
        )

    def test_no_reuse_of_oauth_settings_in_other_routes(self):
        for env in (
            config.opencode_env("local/model"),
            config.opencode_env("other/model"),
            config.scrub_env(),
            lab._lab_env(keep=lab._judge_keys("gpt-x")),
            CodexSubstrate().exec_env(os.environ, codex_home=self.root / "responses"),
        ):
            for name in config.CLI_AUTH_ENV:
                self.assertNotEqual(env.get(name), "private-marker")
            self.assertNotIn("HARNESS2_AUTH_DIR", env)
            for name in ("CLAUDE_CODE_MESSAGING_TOKEN", "PRIVATE_KEY", "UNKNOWN_SECRET"):
                self.assertNotIn(name, env)
        for name in ("CLAUDE_CODE_OAUTH_TOKEN", "CODEX_ACCESS_TOKEN", "GROK_REFRESH_TOKEN"):
            os.environ["HARNESS2_PROVIDERS"] = json.dumps(
                {"bad": {"base_url": "https://example.invalid", "api_key_env": name}}
            )
            with self.assertRaises(config.ConfigError):
                config.providers()

    def test_proposer_and_selector_are_native_only_when_selected(self):
        for provider in PROVIDERS:
            model = f"{provider}-cli/model"
            with patch.dict(config.PROPOSER_MODEL_BY_CHANNEL, opencode=model):
                for spec in (
                    lab.lab_spec("oc"),
                    jobbench.make_spec("cx"),
                    workbuddy.spec_for("code", "oc"),
                ):
                    for role in ("proposer", "selector"):
                        self.assertEqual(spec.channels[role].kind, "native_cli")
                        self.assertEqual(spec.channels[role].model, model)
            with (
                patch.object(config, "SOLVER_MODEL_OC", model),
                self.assertRaisesRegex(config.ConfigError, "IMPROVER"),
            ):
                routes.check_compatibility("jb", "oc")
            with (
                patch.object(config, "JUDGE_MODEL", model),
                self.assertRaisesRegex(config.ConfigError, "IMPROVER"),
            ):
                routes.check_compatibility("lab", "oc")
        legacy = Proposer(ChannelSpec("claude_cli", "claude-test")).env()
        self.assertEqual(legacy["CLAUDE_CODE_USE_VERTEX"], "1")
        self.assertNotIn("CLAUDE_CODE_OAUTH_TOKEN", legacy)

    def test_preflight_fails_before_other_probes_or_inference_when_login_missing(self):
        adapter = Mock()
        adapter.spec.name, adapter.substrate.name = "jb", "oc"
        with (
            patch.multiple(config, SOLVER_MODEL_OC="local/m", JUDGE_MODEL="local/j"),
            patch.dict(os.environ, HARNESS2_SOLVER_MODEL="local/m", HARNESS2_JUDGE_MODEL="local/j"),
        ):
            for provider in PROVIDERS:
                with patch.object(config, "IMPROVER_MODEL", f"{provider}-cli/model"):
                    errors = preflight.check(adapter, judge=True)
                    self.assertIn(f"harness2-auth {provider} login", " ".join(errors))
        self.assertFalse(self.receipt.exists())
        adapter.preflight.assert_not_called()
        self.assertFalse(self.profiles.exists())

    def test_no_retry_or_leaked_error_after_login_expires(self):
        auth.main(["claude", "login"])
        self.stub.write_text(f"""#!{sys.executable}
import sys
print('private-marker', file=sys.stderr)
sys.exit(1)
""")
        prop = Proposer(ChannelSpec("native_cli", "claude-cli/sonnet"), self.root / "audit")
        with self.assertRaises(ProposerError) as exc, patch("time.sleep") as sleep:
            prop.call("Edit", None, "expired")
        sleep.assert_not_called()
        self.assertIn("harness2-auth claude login", str(exc.exception))
        self.assertEqual(exc.exception.attempts, 1)
        for path in prop.audit_dir.iterdir():
            self.assertNotIn("private-marker", path.read_text())

    def test_concurrent_refresh_serialized_for_shared_profile(self):
        auth.main(["codex", "login"])
        self.stub.write_text(f"""#!{sys.executable}
import time
from pathlib import Path
marker = Path.home()/'in-use'
marker.touch(exist_ok=False)
time.sleep(0.05)
marker.unlink()
""")

        def check_session(_):
            with native.locked_session("codex") as session:
                return session.run(["status"]).returncode

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(list(pool.map(check_session, range(2))), [0, 0])

    def test_codex_does_not_reuse_responses_config(self):
        auth.main(["codex", "login"])
        path = self.profiles / "codex/.codex/config.toml"
        base = path.read_text()
        for extra in ('model_provider="harness2"', 'notify=["cmd"]', "[otel]", "[mcp_servers]"):
            path.write_text(base + extra + "\n")
            with self.assertRaisesRegex(config.ConfigError, "clean HARNESS2_AUTH_DIR"):
                native.check("codex")
        path.write_text(base)
        (path.parent / "auth.json").symlink_to(self.root / "missing")
        with self.assertRaisesRegex(config.ConfigError, "linked files"):
            native.check("codex")

    def test_no_linked_or_special_files_in_audit(self):
        session = self.root / "session"
        files = session / "context/harness"
        files.mkdir(parents=True)
        external = self.root / "outside"
        external.write_text("private-marker")
        audit = self.root / "audit"
        prop = Proposer(ChannelSpec("native_cli", "codex-cli/model"), audit)
        target = files / "prompt.md"
        for link in (
            lambda: target.symlink_to(external),
            lambda: target.hardlink_to(external),
            lambda: os.mkfifo(target),
        ):
            link()
            with self.assertRaises(config.ConfigError):
                prop._harvest(session, "context/harness", "check")
            self.assertFalse(audit.exists())
            target.unlink()

    def test_forbid_profiles_in_artifacts_or_checkout(self):
        for root in (config.ROOT, config.RUNS):
            with (
                patch.dict(os.environ, HARNESS2_AUTH_DIR=str(root)),
                self.assertRaises(config.ConfigError),
            ):
                native.environment("grok")

    def test_official_clis_edit_workspace_without_recording_transport_output(self):
        """Exercise login -> status -> inference -> harvest -> audit end to end."""
        for provider in PROVIDERS:
            auth.main([provider, "login"])
        self.stub.write_text(
            f"#!{sys.executable}\n"
            + r"""
import json
import os
import sys
from pathlib import Path

args = sys.argv[1:]
home = Path.home()
assert "private-marker" not in str(os.environ)
print("private-marker", file=sys.stderr)
if args[:2] == ["auth", "status"]:
    print(json.dumps({"loggedIn": True, "authMethod": "claude.ai",
                      "configDirectory": os.environ["CLAUDE_CONFIG_DIR"]}))
elif args[:2] == ["login", "status"]:
    print("Logged in using ChatGPT", file=sys.stderr)
elif "stdio" in args:
    for line in sys.stdin:
        msg = json.loads(line)
        result = {}
        if msg["method"] == "initialize":
            result = {"protocolVersion":1,"agentCapabilities":{},
                      "authMethods":[{"id":"cached_token","name":"Cached session"}]}
        elif msg["method"] == "authenticate":
            assert msg["params"]["methodId"] == "cached_token"
        print(json.dumps({"jsonrpc":"2.0","id":msg["id"],"result":result}),flush=True)
else:
    assert "target-model" in args
    Path("context/harness/prompt.md").write_text("edited")
    if home.name == "codex":
        print(json.dumps({"type":"item.completed","item":{"type":"agent_message","text":"done"}}))
        print(json.dumps({"type":"turn.completed","usage":{}}))
    else:
        print(json.dumps({"type":"result","subtype":"success","is_error":False,"result":"done"}))
"""
        )
        context = self.root / "context"
        (context / "harness").mkdir(parents=True)
        for provider in PROVIDERS:
            with self.subTest(provider=provider):
                audit = self.root / "runs" / provider
                prop = Proposer(
                    ChannelSpec("native_cli", f"{provider}-cli/target-model"),
                    audit_dir=audit,
                    attempts=1,
                )
                reply = prop.call("Edit the prompt.", context, "edit", harvest="context/harness")
                self.assertEqual(reply.text.strip(), "done")
                self.assertEqual((reply.workspace / "prompt.md").read_text(), "edited")
                for path in audit.rglob("*"):
                    if path.is_file():
                        self.assertNotIn("private-marker", path.read_text())
