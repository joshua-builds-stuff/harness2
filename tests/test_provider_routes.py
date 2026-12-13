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

"""No network, ADC, provider credentials or installed benchmark is required."""

import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from harness2 import config, preflight, routes
from harness2.benchmarks.jobbench import JobBenchAdapter
from harness2.cli import check, judge, run_sweep, setup

HOSTED = {"base_url": "https://example.invalid/api/v1", "api_key_env": "PRIVATE_ROUTE"}
LOCAL = {"base_url": "http://127.0.0.1:11434/v1", "api_key_env": None}


class ProviderRoutes(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "HARNESS2_PROVIDERS": json.dumps({"router": HOSTED, "local": LOCAL}),
                    "HARNESS2_SOLVER_MODEL": "router/vendor/model",
                    "HARNESS2_JUDGE_MODEL": "local/judge",
                    "PRIVATE_ROUTE": "stub-hosted",
                    "OPENAI_API_KEY": "stub-other",
                },
                clear=True,
            )
        )
        self.enterContext(
            patch.multiple(
                config,
                SOLVER_MODEL_OC="router/vendor/model",
                SOLVER_MODEL_CX="vendor/model",
                IMPROVER_MODEL="local/model",
                JUDGE_MODEL="local/judge",
                JB_JUDGE_API_KEY="",
                JB_JUDGE_API_BASE="",
                VERTEX_PROJECT="",
                DEPENDENCIES=self.root,
                OPENCODE_DIR=self.root / "opencode",
            )
        )

    def test_reserved_aliases_rejected_at_load_even_if_unused(self):
        for name in (
            "openai",
            "google",
            "anthropic",
            "amazon-bedrock",
            "mistral",
            "openrouter",
            "azure",
            "deepseek",
            "togetherai",
            "xai",
            "groq",
            "claude-cli",
            "codex-cli",
            "grok-cli",
            "google-vertex",
            "google-vertex-anthropic",
            "vertex",
        ):
            with self.subTest(name=name), self.assertRaisesRegex(config.ConfigError, "reserved"):
                os.environ["HARNESS2_PROVIDERS"] = json.dumps({name: LOCAL})
                config.providers()

    def test_builtin_slash_ids_keep_only_the_selected_credential(self):
        providers = {
            "openrouter": "OPENROUTER_API_KEY",
            "xai": "XAI_API_KEY",
            "azure": "AZURE_API_KEY",
            "deepseek": "DEEPSEEK_API_KEY",
            "groq": "GROQ_API_KEY",
            "togetherai": "TOGETHER_API_KEY",
        }
        with patch.dict(
            os.environ,
            dict.fromkeys(providers.values(), "stub-only"),
            GOOGLE_APPLICATION_CREDENTIALS="/adc.json",
        ):
            for provider, key in providers.items():
                model = provider + "/anthropic/claude-test"
                config.validate_model(model, "solver")
                self.assertEqual(config.opencode_model(model), model)
                child = config.opencode_env(model)
                self.assertEqual(set(child) & set(providers.values()), {key})
                self.assertNotIn("GOOGLE_APPLICATION_CREDENTIALS", child)
                self.assertNotIn("PRIVATE_ROUTE", child)

    def test_substrate_environment_can_have_its_own_registry(self):
        incoming = {
            "HARNESS2_PROVIDERS": json.dumps({"new": dict(HOSTED, api_key_env="SECOND")}),
            "SECOND": "stub-value",
            "PRIVATE_ROUTE": "stub-value",
            "PATH": "/bin",
        }
        self.assertEqual(config.scrub_env(incoming), {"PATH": "/bin"})

    def test_registry_validation_does_not_echo_values(self):
        for entry in [
            {"base_url": "https://example.invalid"},
            dict(HOSTED, api_key="fake-private-value"),
            dict(HOSTED, api_key_env="bad-name"),
            dict(HOSTED, protocol="responses"),
            *(
                dict(HOSTED, base_url=url)
                for url in (
                    "ftp://example",
                    "https://",
                    "https://x:65536",
                    "https://u:fake-private-value@x",
                    "https://x/v1?key=fake-private-value",
                    "https://x/v1/responses",
                    "http://x/#key",
                    "https://example/{env:PRIVATE_ROUTE}",
                    "https://example/chat/completions",
                )
            ),
        ]:
            with self.assertRaises(config.ConfigError) as error:
                os.environ["HARNESS2_PROVIDERS"] = json.dumps({"router": entry})
                config.providers()
            self.assertNotIn("fake-private-value", str(error.exception))

    def check_failure(self, bench, substrate, message):
        adapter = Mock()
        adapter.spec.name = bench
        adapter.substrate.name = substrate
        with patch("subprocess.Popen") as launch:
            errors = preflight.check(adapter, judge=True)
            launch.assert_not_called()
            adapter.tasks.assert_not_called()
            adapter.preflight.assert_not_called()
        self.assertRegex(" ".join(errors), message)

    def test_native_only_rejection_across_commands(self):
        for command, args in (
            (check.main, ["--bench", "lab"]),
            (run_sweep.main, ["--bench", "lab"]),
            (judge.main, ["--bench", "lab"]),
            (setup.main, ["lab"]),
        ):
            output = io.StringIO()
            with (
                self.subTest(command=command.__module__),
                patch("subprocess.Popen") as launch,
                redirect_stdout(output),
                redirect_stderr(output),
            ):
                try:
                    code = command(args)
                except SystemExit as exc:
                    code = exc.code
                self.assertEqual(code, 1)
                self.assertIn("LAB judge", output.getvalue())
                self.assertNotIn("stub-hosted", output.getvalue())
                launch.assert_not_called()

    def test_reject_protocol_mismatches_before_probes(self):
        self.check_failure("lab", "oc", "LAB judge.*Gemini")
        self.check_failure("wb-office", "oc", "WorkBuddy.*google-vertex")
        with patch.object(config, "SOLVER_MODEL_OC", "google-vertex/gemini-test"):
            self.check_failure("wb-web", "oc", "WorkBuddy.*judge")
        self.check_failure("jb", "cx", "Codex Responses.*--substrate oc")
        with (
            patch.dict(os.environ, HARNESS2_CODEX_MODEL="router/vendor/model"),
            patch.object(config, "SOLVER_MODEL_CX", "router/vendor/model"),
        ):
            self.check_failure("jb", "cx", "Codex Responses.*--substrate oc")

    def test_missing_key_invalid_model_and_unknown_provider(self):
        for model, reason in (
            ("unknown/x", "Unknown solver"),
            ("router/", "nonempty"),
            ("router//x", "nonempty"),
            ("router/x", "PRIVATE_ROUTE"),
        ):
            with (
                patch.object(config, "SOLVER_MODEL_OC", model),
                patch.dict(os.environ, PRIVATE_ROUTE=""),
            ):
                self.check_failure("jb", "oc", reason)
        with patch.object(config, "JUDGE_MODEL", "unknown/x"):
            self.check_failure("jb", "oc", "Unknown JobBench judge")
        with (
            patch.dict(os.environ, HARNESS2_JUDGE_BASE_URL="https://example.invalid"),
            patch.object(config, "JB_JUDGE_API_BASE", "https://example.invalid"),
        ):
            self.check_failure("jb", "oc", "HARNESS2_JUDGE_API_KEY")

    def test_custom_only_preflight_skips_google_and_scrubs_probes(self):
        adapter = Mock()
        adapter.spec.name, adapter.substrate.name = "jb", "oc"
        (config.OPENCODE_DIR / "node_modules").mkdir(parents=True)
        with patch("harness2.preflight.OpencodeSubstrate"), patch("subprocess.run") as run:
            run.return_value.returncode = 0
            self.assertEqual(preflight.check(adapter, judge=True), [])
        self.assertTrue(run.called)
        for call in run.call_args_list:
            self.assertNotIn("gcloud", call.args[0])
            self.assertNotIn("PRIVATE_ROUTE", call.kwargs["env"])
            self.assertNotIn("OPENAI_API_KEY", call.kwargs["env"])

    def test_native_vertex_and_explicit_overrides(self):
        self.assertEqual(config.opencode_model("openai/gpt-x"), "openai/gpt-x")
        self.assertEqual(config.provider_keys("openai/gpt-x"), ("OPENAI_API_KEY",))
        with patch.multiple(
            config,
            JUDGE_MODEL="gemini-x",
            JB_JUDGE_MODEL="google/gemini-x",
            JB_JUDGE_API_BASE="https://vertex.invalid",
            VERTEX_PROJECT="test",
        ):
            self.assertTrue(routes.validate_models("jb", "oc", judge=True))
            self.assertEqual(routes.jobbench_judge().model, "google/gemini-x")
        with (
            patch.dict(
                os.environ,
                HARNESS2_JUDGE_BASE_URL="https://explicit.invalid",
                HARNESS2_CODEX_MODEL="org/raw",
            ),
            patch.multiple(
                config,
                JUDGE_MODEL="router/raw/id",
                JB_JUDGE_API_KEY="stub-override",
                JB_JUDGE_API_BASE="https://explicit.invalid",
                SOLVER_MODEL_CX="org/raw",
            ),
        ):
            self.assertFalse(routes.validate_models("jb", "cx", judge=True))
            route = routes.jobbench_judge()
            self.assertEqual(
                (route.model, route.base_url), ("router/raw/id", "https://explicit.invalid")
            )
            self.assertIsNone(route.provider)

    def test_only_explicit_vertex_openapi_urls_can_get_adc(self):
        host = "us-west1-aiplatform.googleapis.com"
        path = "/v1/projects/test/locations/us-west1/endpoints/openapi"
        url = "https://" + host + path
        with (
            patch.dict(os.environ, HARNESS2_JUDGE_BASE_URL=url),
            patch.multiple(config, JUDGE_MODEL="google/gemini-x", JB_JUDGE_API_BASE=url),
        ):
            self.assertTrue(routes.jobbench_judge().uses_adc)
            self.assertEqual(routes.jobbench_judge().model, "google/gemini-x")
            for wrong in (
                "http://" + host + path,
                "https://" + host + ".invalid" + path,
                "https://" + host + ":8080" + path,
                "https://" + host + "/other",
            ):
                with patch.object(config, "JB_JUDGE_API_BASE", wrong):
                    self.check_failure("jb", "oc", "HARNESS2_JUDGE_API_KEY")

    def test_judge_process_gets_only_its_key_and_full_model_id(self):
        adapter = JobBenchAdapter(store_root=self.root)
        task = self.root / "profession/task1"
        task.mkdir(parents=True)
        (task / "RUBRICS.json").write_text("{}")
        adapter._dataset_task = lambda _: task
        script = config.jb_repo() / "eval/judge.py"
        script.parent.mkdir(parents=True)
        script.write_text("""import os, sys
assert 'PRIVATE_ROUTE' not in os.environ and 'OPENAI_API_KEY' not in os.environ
assert 'HARNESS2_PROVIDERS' not in os.environ
assert sys.argv[sys.argv.index('--judge-model') + 1] == 'org/sub/model'
assert os.environ['JUDGE_REASONING_EFFORT'] == 'default'
url = sys.argv[sys.argv.index('--api-base') + 1]
assert url in ('https://example.invalid/api/v1', 'http://127.0.0.1:11434/v1')
assert os.environ['JUDGE_API_KEY'] == ('stub-hosted' if url.startswith('https:') else 'no-key')
""")
        for alias in ("router", "local"):
            with patch.multiple(
                config, JUDGE_MODEL=alias + "/org/sub/model", JB_JUDGE_PYTHON=Path(sys.executable)
            ):
                self.assertTrue(adapter._run_judge("profession/task1", "test", task))
        with (
            patch.multiple(config, JUDGE_MODEL="router/x", JB_JUDGE_PYTHON=Path(sys.executable)),
            patch("subprocess.run", return_value=Mock(returncode=1, stderr="stub-hosted")),
            redirect_stdout(io.StringIO()) as out,
        ):
            self.assertFalse(adapter._run_judge("profession/task1", "test", task))
            self.assertNotIn("stub-hosted", out.getvalue())

    def test_resume_binds_endpoint_without_keys(self):
        args = SimpleNamespace(
            bench="jb", substrate="oc", split="all", max_tasks=1, only_domains="", seed=None
        )
        with patch.object(run_sweep, "_stream_for", return_value=({}, [])):
            run_sweep._check_identity(None, args, self.root)
            artifact = (self.root / "config.json").read_text()
            self.assertNotIn("stub-", artifact)
            self.assertIn(HOSTED["base_url"], artifact)
            os.environ["HARNESS2_PROVIDERS"] = json.dumps({"router": LOCAL, "local": LOCAL})
            with self.assertRaisesRegex(ValueError, "different models"):
                run_sweep._check_identity(None, args, self.root)
