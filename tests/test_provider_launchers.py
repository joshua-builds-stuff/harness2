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

"""Third-party (OpenAI-compatible) providers through the real solver and improver launchers.

HARNESS2_PROVIDERS maps an alias to a base URL and the name of the variable that holds its
key. A model `<alias>/<model id>` splits at the first slash only. Every launcher must hand
OpenCode an OPENCODE_CONFIG_CONTENT with exactly one custom `@ai-sdk/openai-compatible`
provider, keep only that provider's key in the child env, keep secrets out of the config,
artifacts and logs, and skip the Gemini thinking flags for a custom solver.

The entry points under test are real: JobBenchAdapter.execute runs the packaged
jb_opencode_runner in-process, LabAdapter.execute runs the LAB overlay
run_opencode.main in-process, and Proposer.call starts a real subprocess. Only the
OpenCode process itself is a stand-in. Nothing is sent over the network, and every value is
fake.
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from harness2 import config

REPO = Path(__file__).resolve().parents[1]
LAB_OVERLAY_RUNNER = REPO / "third_party" / "lab_runner" / "opencode" / "run_opencode.py"

SECRET = "fake-unusual-credential-6d1f0c"
SECRET_SHA = hashlib.sha256(SECRET.encode()).hexdigest()
ROUTER_URL = "https://example.org/api/v1"
LOCAL_URL = "http://127.0.0.1:11434/v1"
PROVIDERS = json.dumps(
    {
        "router": {"base_url": ROUTER_URL, "api_key_env": "UNUSUAL_CREDENTIAL"},
        "local": {"base_url": LOCAL_URL, "api_key_env": None},
    }
)
SOLVER = "router/anthropic/claude-sonnet-4"
IMPROVER = "local/qwen3:8b"
VERTEX_SOLVER = "google-vertex/gemini-3.5-flash"

# Credentials that no custom-provider child may keep. ANTHROPIC_* matters most: the solver's
# model id contains "anthropic/", which a parser that splits on the last slash would match.
DECOYS = {
    "OPENAI_API_KEY": "fake-openai-decoy",
    "ANTHROPIC_API_KEY": "fake-anthropic-decoy",
    "ANTHROPIC_AUTH_TOKEN": "fake-anthropic-token-decoy",
    "ANTHROPIC_BASE_URL": "https://decoy.invalid/v1",
    "GOOGLE_API_KEY": "fake-google-decoy",
    "GEMINI_API_KEY": "fake-gemini-decoy",
    "GOOGLE_GENERATIVE_AI_API_KEY": "fake-genai-decoy",
    "HARNESS2_JUDGE_API_KEY": "fake-judge-decoy",
    "HARNESS2_CODEX_API_KEY": "fake-codex-decoy",
    "GITHUB_TOKEN": "fake-github-decoy",
}

TEXT_EVENT = json.dumps({"type": "text", "part": {"type": "text", "text": "done"}})


def _emit_events(env, stdout, stderr):
    stdout.write(TEXT_EVENT + "\n")
    if key := env.get("UNUSUAL_CREDENTIAL"):
        # Simulate a provider error echoing an authorization header in both streams.
        stdout.write(json.dumps({"type": "error", "message": key}) + "\n")
        stderr.write("rejected " + key + "\n")


def _flag(argv: list[str], name: str) -> str | None:
    """The value after `name` in argv, or None when the flag is absent."""
    return argv[argv.index(name) + 1] if name in argv else None


class ProviderLauncherBase(unittest.TestCase):
    """An isolated root, a fake environment, and fake OpenCode/bun/benchmark checkouts."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        (self.root / "home").mkdir()
        (self.root / "tmp").mkdir()

        self.opencode_dir = self.root / "opencode"
        entry = self.opencode_dir / "packages" / "opencode" / "src" / "index.ts"
        entry.parent.mkdir(parents=True)
        entry.write_text("// stand-in\n")
        self.bun = self.root / "tools" / "bun"
        self.bun.parent.mkdir(parents=True)
        self.bun.write_text("#!/bin/sh\nexit 97\n")
        self.bun.chmod(0o700)

        self.env = {
            "PATH": os.environ.get("PATH", os.defpath),
            "HOME": str(self.root / "home"),
            "TMPDIR": str(self.root / "tmp"),
            "HARNESS2_PROVIDERS": PROVIDERS,
            "HARNESS2_SOLVER_MODEL": SOLVER,
            "HARNESS2_IMPROVER_MODEL": IMPROVER,
            "UNUSUAL_CREDENTIAL": SECRET,
            **DECOYS,
        }
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.dict(os.environ, self.env, clear=True))
        stack.enter_context(patch.object(tempfile, "tempdir", str(self.root / "tmp")))
        stack.enter_context(patch.object(config, "RUNS", self.root / "runs"))
        stack.enter_context(patch.object(config, "OPENCODE_DIR", self.opencode_dir))
        stack.enter_context(patch.object(config, "BUN", self.bun))
        stack.enter_context(patch.object(config, "IMPROVER_MODEL", IMPROVER))
        stack.enter_context(
            patch.dict(
                config.PROPOSER_MODEL_BY_CHANNEL, {"opencode": IMPROVER, "claude_cli": IMPROVER}
            )
        )
        self._stack = stack
        self.use_solver(SOLVER)

    def use_solver(self, model: str) -> None:
        os.environ["HARNESS2_SOLVER_MODEL"] = model
        self._stack.enter_context(patch.object(config, "SOLVER_MODEL_OC", model))

    def assert_custom_provider(
        self, env: dict[str, str], *, model: str, base_url: str, passed: str | None
    ) -> str:
        """Check the OPENCODE_CONFIG_CONTENT contract for `model`; return the provider name.

        The provider's internal name may differ from its alias, so it is read from the
        config, and the `--model` OpenCode received must be `<that name>/<model id>`.
        """
        self.assertIn("OPENCODE_CONFIG_CONTENT", env)
        raw = env["OPENCODE_CONFIG_CONTENT"]
        self.assertNotIn(SECRET, raw)
        for decoy in DECOYS.values():
            self.assertNotIn(decoy, raw)
        cfg = json.loads(raw)
        providers = cfg.get("provider")
        self.assertIsInstance(providers, dict)
        self.assertEqual(len(providers), 1, f"expected one custom provider, got {providers}")
        ((name, block),) = providers.items()
        self.assertEqual(block.get("npm"), "@ai-sdk/openai-compatible")
        self.assertEqual((block.get("options") or {}).get("baseURL"), base_url)
        model_id = model.split("/", 1)[1]
        self.assertIn(model_id, block.get("models") or {}, "models must be keyed by full model id")
        self.assertNotIn("thinkingConfig", raw)
        self.assertEqual(passed, f"{name}/{model_id}")
        return name

    def assert_only_router_key(self, env: dict[str, str]) -> None:
        self.assertEqual(env.get("UNUSUAL_CREDENTIAL"), SECRET)
        self.assertEqual(set(DECOYS) & set(env), set())

    def assert_no_secret_on_disk(self, *extra_text: str) -> None:
        """No artifact, log or captured console output carries the provider key."""
        for text in extra_text:
            self.assertNotIn(SECRET, text)
        for p in self.root.rglob("*"):
            if p.is_file() and not p.is_symlink():
                self.assertNotIn(SECRET.encode(), p.read_bytes(), f"provider key leaked into {p}")


class JobBenchProviderTests(ProviderLauncherBase):
    """JobBenchAdapter.execute -> _launch_opencode -> jb_opencode_runner.main -> OpenCode."""

    TASK = "accountant/task1"

    def run_jobbench(self) -> dict:
        from harness2.benchmarks import jb_opencode_runner as runner
        from harness2.benchmarks import jobbench

        jb_repo = self.root / "jb_repo"
        task = jb_repo / "dataset" / "main" / self.TASK / "task_folder"
        task.mkdir(parents=True)
        (task / "TASK_INSTRUCTIONS.txt").write_text("Write a one-line memo.\n")
        got: dict = {"opencode": []}
        console = io.StringIO()

        def fake_opencode(cmd, *, cwd, env, stdout, stderr, **_kw):
            workspace = Path(_flag(cmd, "--dir"))
            cfg_file = workspace / "opencode.json"
            got["opencode"].append(
                {
                    "cmd": list(cmd),
                    "env": dict(env),
                    "workspace_config": cfg_file.read_text() if cfg_file.is_file() else "",
                }
            )
            (workspace / "output" / "memo.md").write_text("memo\n")
            _emit_events(env, stdout, stderr)
            return Mock(returncode=0)

        def fake_detached(argv, *, env, timeout, **_kw):
            self.assertEqual(argv, [sys.executable, str(jobbench.OC_RUNNER)])
            got["adapter_env"] = dict(env)
            with (
                patch.dict(os.environ, env, clear=True),
                patch.object(runner, "TEMP_BASE", self.root / "hevo_ws"),
                patch.object(runner, "subprocess", SimpleNamespace(run=fake_opencode)),
                contextlib.redirect_stdout(console),
                contextlib.redirect_stderr(console),
            ):
                code = runner.main()
            if code != 0:
                raise RuntimeError(f"Benchmark runner exited with status {code}")

        with (
            patch.object(config, "jb_repo", lambda: jb_repo),
            patch.object(jobbench, "run_detached", fake_detached),
        ):
            adapter = jobbench.JobBenchAdapter("oc", store_root=self.root / "jb_store")
            got["run_dir"] = adapter.execute(self.TASK, None, "jb-run-1", timeout=60)
        got["console"] = console.getvalue()
        return got

    def test_custom_solver_reaches_opencode_with_one_provider_and_its_key(self):
        got = self.run_jobbench()
        self.assertTrue((Path(got["run_dir"]) / "memo.md").is_file())
        self.assertEqual(len(got["opencode"]), 1)
        call = got["opencode"][0]
        model = _flag(call["cmd"], "--model")

        self.assert_custom_provider(call["env"], model=SOLVER, base_url=ROUTER_URL, passed=model)
        self.assert_only_router_key(call["env"])
        # The adapter's MODEL_ID is what the runner passes, and the adapter already carries the
        # provider config and key, so the runner stays a plain env pass-through.
        self.assertEqual(got["adapter_env"]["MODEL_ID"], model)
        self.assertEqual(
            got["adapter_env"].get("OPENCODE_CONFIG_CONTENT"),
            call["env"]["OPENCODE_CONFIG_CONTENT"],
        )
        self.assert_only_router_key(got["adapter_env"])

    def test_custom_solver_gets_no_gemini_reasoning_flags(self):
        call = self.run_jobbench()["opencode"][0]
        self.assertNotIn("--variant", call["cmd"])
        self.assertNotIn("VARIANT", call["env"])
        self.assertNotIn("thinkingConfig", call["workspace_config"])
        self.assertNotIn("thinkingConfig", call["env"].get("OPENCODE_CONFIG_CONTENT", ""))

    def test_custom_solver_keeps_the_key_out_of_artifacts_and_logs(self):
        got = self.run_jobbench()
        self.assertIn("=== harness eval", got["console"])
        logs = list((self.root / "jb_store" / ".harness2-logs").glob("*.log"))
        self.assertTrue(logs, "runner wrote no log")
        self.assertIn("rejected [redacted]", logs[0].read_text())
        self.assert_no_secret_on_disk(got["console"], json.dumps(got["opencode"][0]["cmd"]))

    def test_vertex_solver_is_unchanged(self):
        self.use_solver(VERTEX_SOLVER)
        call = self.run_jobbench()["opencode"][0]
        self.assertEqual(_flag(call["cmd"], "--model"), VERTEX_SOLVER)
        raw = call["env"].get("OPENCODE_CONFIG_CONTENT")
        if raw:
            self.assertNotIn("provider", json.loads(raw))
        self.assertNotIn("UNUSUAL_CREDENTIAL", call["env"])
        self.assertEqual(set(DECOYS) & set(call["env"]), set())


class LabProviderTests(ProviderLauncherBase):
    """LabAdapter.execute -> _launch_oc -> overlay run_opencode.main -> OpenCode."""

    TASK = "antitrust-competition/sample-task"

    def setUp(self):
        super().setUp()
        self.lab_repo = self.root / "lab_repo"
        task = self.lab_repo / "tasks" / self.TASK
        (task / "documents").mkdir(parents=True)
        (task / "documents" / "memo.txt").write_text("facts\n")
        (task / "task.json").write_text(
            json.dumps(
                {
                    "title": "Sample",
                    "work_type": "memo",
                    "instructions": "Write the memo.",
                    "deliverables": {"memo.md": "the memo"},
                    "criteria": ["hidden"],
                }
            )
        )
        runner = self.lab_repo / "opencode" / "run_opencode.py"
        runner.parent.mkdir(parents=True)
        shutil.copy(LAB_OVERLAY_RUNNER, runner)
        self.lab_python = self.lab_repo / ".venv" / "bin" / "python"
        self.harness = self.root / "lab_harness"
        self.harness.mkdir()
        (self.harness / "systemprompt.md").write_text("Write deliverables to output/.\n")
        self._stack.enter_context(patch.object(config, "lab_repo", lambda: self.lab_repo))
        self._stack.enter_context(patch.object(config, "LAB_PYTHON", self.lab_python))

    def load_overlay(self, path: Path):
        """Import the LAB overlay runner against stand-ins for the upstream LAB modules."""

        def module(name: str, **attrs) -> types.ModuleType:
            m = types.ModuleType(name)
            m.__dict__.update(attrs)
            return m

        def render_tree(workspace, harness, **_kw):
            return SimpleNamespace(
                prompt="Write deliverables to output/.",
                agent=None,
                mode="tree" if harness else "base",
                base_skills=[],
                harness_skills=[],
                subagents=[],
                scripts=[],
                plugins=[],
                plugin_tools=[],
                opencode_only=False,
            )

        session = module(
            "opencode.session",
            parse=lambda _p: {
                "session_id": "",
                "tool_calls": [],
                "final_text": "",
                "steps": 1,
                "input_tokens": 1,
                "output_tokens": 1,
                "reasoning_tokens": 0,
                "cost": 0.0,
            },
            to_transcript=lambda *_a: None,
            doc_coverage=lambda *_a: (0, 0),
        )
        render = module("opencode.render", RenderResult=SimpleNamespace, render_tree=render_tree)
        stubs = {
            "harness": module("harness"),
            "harness.run": module(
                "harness.run",
                BENCH_ROOT=self.lab_repo,
                DEFAULT_SKILLS=[],
                _load_env=lambda: None,
                load_task=lambda task_name: {
                    "docs_dir": self.lab_repo / "tasks" / task_name / "documents",
                    "instructions": "Write the memo.",
                },
            ),
            "harness.tools": module(
                "harness.tools",
                get_all_tool_definitions=lambda: [{"name": n} for n in ("bash", "read", "write")],
            ),
            "opencode": module("opencode", session=session, render=render),
            "opencode.session": session,
            "opencode.render": render,
            "utils": module("utils"),
            "utils.stdio": module("utils.stdio", force_utf8_stdio=lambda: None),
        }
        with patch.dict(sys.modules, stubs):
            spec = importlib.util.spec_from_file_location("_h2_test_lab_run_opencode", path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        return mod

    def run_lab(self) -> dict:
        from harness2.benchmarks import lab

        got: dict = {"opencode": []}
        console = io.StringIO()

        def fake_opencode(cmd, *, stdout, stderr, env, cwd, **_kw):
            workspace = Path(_flag(cmd, "--dir"))
            got["opencode"].append({"cmd": list(cmd), "env": dict(env)})
            (workspace / "output" / "memo.md").write_text("memo\n")
            _emit_events(env, stdout, stderr)
            return Mock(returncode=0)

        def fake_detached(cmd, *, cwd, env, timeout, **_kw):
            runner = self.lab_repo / "opencode" / "run_opencode.py"
            self.assertEqual(cmd[:3], [str(self.lab_python), "-u", str(runner)])
            got["adapter_cmd"], got["adapter_env"] = list(cmd), dict(env)
            overlay = self.load_overlay(Path(cmd[2]))
            args = overlay.parser.parse_args(cmd[3:])
            with (
                patch.dict(os.environ, env, clear=True),
                patch.object(overlay, "subprocess", SimpleNamespace(run=fake_opencode)),
                contextlib.redirect_stdout(console),
                contextlib.redirect_stderr(console),
            ):
                overlay.main(args)

        with patch.object(lab, "run_detached", fake_detached):
            adapter = lab.LabAdapter(substrate="oc")
            got["run_dir"] = Path(adapter.execute(self.TASK, self.harness, "lab-run-1", timeout=60))
        got["console"] = console.getvalue()
        cfg = got["run_dir"] / "workspace" / "opencode.json"
        got["workspace_config"] = cfg.read_text() if cfg.is_file() else ""
        return got

    def test_custom_solver_reaches_opencode_with_one_provider_and_its_key(self):
        got = self.run_lab()
        self.assertTrue((got["run_dir"] / "metrics.json").is_file())
        self.assertEqual(len(got["opencode"]), 1)
        call = got["opencode"][0]
        model = _flag(call["cmd"], "--model")
        self.assert_custom_provider(call["env"], model=SOLVER, base_url=ROUTER_URL, passed=model)
        self.assert_only_router_key(call["env"])
        self.assertEqual(_flag(got["adapter_cmd"], "--model"), model)
        self.assert_only_router_key(got["adapter_env"])

    def test_custom_solver_gets_no_gemini_reasoning_flags(self):
        got = self.run_lab()
        self.assertNotIn("--reasoning-effort", got["adapter_cmd"])
        self.assertNotIn("thinkingConfig", got["workspace_config"])
        self.assertNotIn("--variant", got["opencode"][0]["cmd"])

    def test_custom_solver_keeps_the_key_out_of_artifacts_and_logs(self):
        got = self.run_lab()
        for name in ("config.json", "metrics.json", "opencode_stderr.log"):
            self.assertTrue((got["run_dir"] / name).is_file(), name)
        self.assertIn("rejected [redacted]", (got["run_dir"] / "opencode_stderr.log").read_text())
        self.assert_no_secret_on_disk(got["console"], json.dumps(got["adapter_cmd"]))

    def test_vertex_solver_keeps_its_reasoning_effort(self):
        self.use_solver(VERTEX_SOLVER)
        got = self.run_lab()
        self.assertEqual(_flag(got["adapter_cmd"], "--model"), VERTEX_SOLVER)
        self.assertEqual(_flag(got["adapter_cmd"], "--reasoning-effort"), "high")
        self.assertIn("thinkingConfig", got["workspace_config"])
        env = got["opencode"][0]["env"]
        raw = env.get("OPENCODE_CONFIG_CONTENT")
        if raw:
            self.assertNotIn("provider", json.loads(raw))
        self.assertNotIn("UNUSUAL_CREDENTIAL", env)


class ProposerProviderTests(ProviderLauncherBase):
    """Proposer.call -> _opencode -> a real `bun` subprocess (a recording stand-in)."""

    def setUp(self):
        super().setUp()
        self.record = self.root / "record" / "calls.jsonl"
        self.record.parent.mkdir()
        # The stand-in records a digest of the key, never the key itself.
        self.bun.write_text(
            f"#!{sys.executable}\n"
            "import hashlib, json, os, sys\n"
            "from pathlib import Path\n"
            "key = os.environ.get('UNUSUAL_CREDENTIAL')\n"
            "rec = {\n"
            "    'argv': sys.argv[1:],\n"
            "    'env_keys': sorted(os.environ),\n"
            "    'config': os.environ.get('OPENCODE_CONFIG_CONTENT'),\n"
            "    'key_sha': hashlib.sha256(key.encode()).hexdigest() if key else None,\n"
            "}\n"
            f"with open({str(self.record)!r}, 'a') as fh:\n"
            "    fh.write(json.dumps(rec) + '\\n')\n"
            "Path('output').mkdir(exist_ok=True)\n"
            "Path('output/answer.md').write_text('proposal\\n')\n"
            f"print({TEXT_EVENT!r})\n"
        )

    def call(self, model: str) -> tuple[dict, object]:
        from harness2.core.proposer import Proposer
        from harness2.core.spec import ChannelSpec

        proposer = Proposer(
            ChannelSpec("opencode", model, effort="high"), audit_dir=self.root / "audit", attempts=1
        )
        reply = proposer.call("Propose one edit.", None, f"label-{model.split('/', 1)[0]}")
        lines = self.record.read_text().splitlines()
        self.assertEqual(len(lines), 1)
        rec = json.loads(lines[0])
        self.record.unlink()
        return rec, reply

    def test_local_improver_without_a_key(self):
        rec, reply = self.call(IMPROVER)
        self.assertTrue(reply.ok)
        self.assertEqual(reply.text.strip(), "proposal")
        env = {k: "" for k in rec["env_keys"]}
        env["OPENCODE_CONFIG_CONTENT"] = rec["config"]
        self.assert_custom_provider(
            env, model=IMPROVER, base_url=LOCAL_URL, passed=_flag(rec["argv"], "--model")
        )
        # The local provider has no key, so no configured provider key reaches it.
        self.assertIsNone(rec["key_sha"])
        self.assertEqual(set(DECOYS) & set(rec["env_keys"]), set())

    def test_router_improver_keeps_only_its_key(self):
        rec, reply = self.call(SOLVER)
        self.assertTrue(reply.ok)
        env = {k: "" for k in rec["env_keys"]}
        env["OPENCODE_CONFIG_CONTENT"] = rec["config"]
        self.assert_custom_provider(
            env, model=SOLVER, base_url=ROUTER_URL, passed=_flag(rec["argv"], "--model")
        )
        self.assertEqual(rec["key_sha"], SECRET_SHA)
        self.assertEqual(set(DECOYS) & set(rec["env_keys"]), set())

    def test_audit_trail_carries_no_key(self):
        for model in (IMPROVER, SOLVER):
            with self.subTest(model=model):
                _rec, reply = self.call(model)
                meta_path = Path(str(reply.audit).replace(".response.md", ".meta.json"))
                meta = json.loads(meta_path.read_text())
                self.assertEqual(meta["model"], model)
        self.assert_no_secret_on_disk()

    def test_provider_echo_is_redacted_from_the_final_reply_and_audit(self):
        self.bun.write_text(
            f"#!{sys.executable}\n"
            "import json, os\n"
            "key = os.environ['UNUSUAL_CREDENTIAL']\n"
            f"open({str(self.record)!r}, 'w').write('{{}}')\n"
            "print(json.dumps({'type':'text', 'part':{'type':'text', 'text':key}}))\n"
        )
        _, reply = self.call(SOLVER)
        self.assertEqual(reply.text.strip(), "[redacted]")
        self.assert_no_secret_on_disk()


if __name__ == "__main__":
    unittest.main()
