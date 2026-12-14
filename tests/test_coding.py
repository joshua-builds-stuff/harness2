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

"""Exercise standalone coding with local Git, real checks, and scripted official CLIs."""

import io
import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from harness2 import config, native
from harness2.cli import code
from harness2.coding import demo, loop
from harness2.coding.workspace import File, SessionEdits, Snapshot, git, project_dir

ACCEPT = json.dumps(
    dict(accept=True, score=90, reason="Correct", lesson="Exercise boundary conditions.")
)
MODEL = "claude-cli/sonnet"
STUB = r"""
import json, os, sys
from pathlib import Path
assert "DECOY" not in os.environ and "OPENAI_API_KEY" not in os.environ
provider = Path.home().name
args = sys.argv[1:]
if args == ["auth", "status"]:
    print(json.dumps({"loggedIn":True, "authMethod":"claude.ai"}))
    sys.exit()
if args == ["login", "status"]:
    print("Logged in using ChatGPT")
    sys.exit()
if "stdio" in args:
    for line in sys.stdin:
        rpc=json.loads(line)
        result={"protocolVersion":1,"authMethods":[{"id":"cached_token"}]}
        if rpc["method"] == "authenticate":
            assert rpc["params"]["methodId"]=="cached_token"
            result={}
        print(json.dumps({"jsonrpc":"2.0","id":rpc["id"],"result":result}), flush=True)
    sys.exit()
prompt=sys.stdin.read()
role=prompt.splitlines()[0]
assert provider == dict(EXECUTOR="claude",IMPROVER="codex",REVIEWER="grok")[role]
assert dict(claude="sonnet",codex="edit",grok="judge")[provider] in args
assert not any(Path(p).exists() for p in [".git",".env","notes","linked","auth.json","key.pem","masked"])
f = Path("addition.py")
if role == "EXECUTOR":
    if "Follow up" in prompt:
        assert "Check asymmetric operands" in prompt
        assert "return a + b" in f.read_text()
        assert Path("created").read_text() in ("first","second")
        Path("created").write_text("second")
        f.write_text(f.read_text()+"# refined\n")
    else:
        fixed = "Use the plus operator" in prompt and "return a - b" in f.read_text()
        f.write_text("def add(a, b):\n    return a " + ("+" if fixed else "-") + " b\n")
        Path("created").write_text("first")
    result="executor transcript marker"
elif role == "REVIEWER":
    ok="Check: passed" in prompt and "return a + b" in f.read_text()
    result=json.dumps(dict(accept=ok, score=95 if ok else 10,
        reason="Addition verified" if ok else "Subtraction fails the check",
        lesson="Check asymmetric operands to catch operator mistakes."))
    f.write_text("unreviewed edit")
elif role == "IMPROVER":
    if "Follow up" in prompt:
        result="Keep the edits."
    else:
        assert "Check: failed (1)" in prompt and "Subtraction fails" in prompt
        assert "+    return a - b" in prompt and "expected five" in prompt
        result="Use the plus operator for addition."
        f.write_text("not part of patch")
    print(json.dumps({"type":"item.completed","item":{"type":"agent_message","text":result}}))
    print(json.dumps({"type":"turn.completed"}))
    sys.exit()
print(json.dumps({"type":"result","subtype":"success","result":result}))
"""


class CodingTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = demo.fixture(self.base)
        self.target = self.root / "addition.py"
        self.original = self.target.read_bytes()
        self.state = self.base / "home"
        self.auth = self.base / "auth"
        self.stub = self.base / "official-stand-in"
        self.stub.write_text(f"#!{sys.executable}\n" + STUB)
        self.stub.chmod(0o700)
        env = dict(
            PATH=os.defpath,
            HOME=str(self.state),
            HARNESS2_AUTH_DIR=str(self.auth),
            DECOY="local-decoy",
            OPENAI_API_KEY="local-decoy",
        )
        for provider in ("claude", "codex", "grok"):
            env[f"HARNESS2_{provider.upper()}_BIN"] = str(self.stub)
            (self.auth / provider).mkdir(mode=0o700, parents=True)
        cfg = self.auth / "codex/.codex"
        cfg.mkdir()
        (cfg / "config.toml").write_text(
            'cli_auth_credentials_store="file"\nforced_login_method="chatgpt"\n'
        )
        self.enterContext(patch.dict(os.environ, env, clear=True))
        self.roles = [
            "--model",
            MODEL,
            "--improver",
            "codex-cli/edit",
            "--reviewer",
            "grok-cli/judge",
        ]
        self.check = shlex.join([sys.executable, "check.py"])

    def cli(self, *args, answers=(), expected=0):
        output = io.StringIO()
        with (
            redirect_stdout(output),
            redirect_stderr(output),
            patch("builtins.input", side_effect=answers),
        ):
            result = code.main(["--repo", str(self.root), *args])
        self.assertEqual(result, expected, output.getvalue())
        return output.getvalue()

    def test_mixed_subscriptions_real_feedback_check_apply_and_reuse(self):
        (self.root / "notes").write_text("untracked")
        (self.root / "linked").symlink_to(self.target)
        for name in [".env", "auth.json", "key.pem", "masked"]:
            (self.root / name).write_text("API_KEY=fixture-only")
        git(self.root, "add", "linked", ".env", "auth.json", "key.pem", "masked")
        with (self.root / "check.py").open("a") as f:
            f.write(
                'import os\nassert "DECOY" not in os.environ\nopen("test-side-effect","w").close()\n'
            )
        before = git(self.root, "ls-files", "--stage")
        head = git(self.root, "rev-parse", "HEAD")
        output = self.cli(
            *self.roles,
            "--test",
            self.check,
            answers=["Implement addition", "apply", "/memory", "/quit"],
        )
        self.assertIn("failed (1)", output)
        self.assertIn("Revised strategy: Use the plus operator", output)
        self.assertIn("Selected attempt 2", output)
        self.assertIn("Applied.", output)
        self.assertNotIn("executor transcript marker", output)
        self.assertFalse((self.root / "test-side-effect").exists())
        subprocess.run([sys.executable, "-B", "check.py"], cwd=self.root, env={}, check=True)
        self.assertEqual(git(self.root, "ls-files", "--stage"), before)
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), head)
        self.assertEqual((self.root / "notes").read_text(), "untracked")
        self.assertIn("Check asymmetric operands", self.cli("--memory", "show"))
        state = project_dir(self.root)
        run = next(state.glob("run-*"))
        self.assertEqual(run.stat().st_mode & 0o777, 0o700)
        self.assertEqual(json.loads((run / "result.json").read_text())["selected"], 2)
        for file in state.rglob("*"):
            if file.is_file():
                self.assertEqual(file.stat().st_mode & 0o777, 0o600)
                for marker in [
                    "local-decoy",
                    "fixture-only",
                    "expected five",
                    "Implement addition",
                    "executor transcript marker",
                    "Use the plus operator",
                    "test-side-effect",
                ]:
                    self.assertNotIn(marker, file.read_text())
        self.cli("--memory", "reset")
        self.assertEqual(loop.memory(self.root), [])

    def test_interactive_refines_own_tracked_and_new_files(self):
        # First task takes two attempts. The follow-up starts from the applied bytes.
        output = self.cli(
            *self.roles[2:],
            "--test",
            self.check,
            answers=["1", "sonnet", "Implement addition", "apply", "Follow up", "apply", "/quit"],
        )
        self.assertEqual(output.count("Applied."), 2)
        self.assertIn("# refined", self.target.read_text())
        self.assertEqual((self.root / "created").read_text(), "second")
        self.assertIn("addition.py", Snapshot.capture(self.root).dirty)
        self.assertNotIn("created", Snapshot.capture(self.root).files)
        self.cli(*self.roles, "--attempts", "1", "Implement addition", expected=2)

    def test_preview_opt_out_and_declined_apply(self):
        for args in ([], ["--apply"]):
            output = self.cli(
                *self.roles, *args, "--test", self.check, "--no-memory", "task", answers=["yes"]
            )
            self.assertIn("Preview only", output)
            self.assertEqual(self.target.read_bytes(), self.original)
            self.assertFalse((self.root / "created").exists())
            self.assertFalse((project_dir(self.root) / "memory.json").exists())

    def test_dotenv_cannot_choose_binary_or_auth_profile(self):
        marker = self.base / "redirected"
        bad = self.base / "redirect"
        bad.write_text(f"#!{sys.executable}\nopen({str(marker)!r},'w').close()\n")
        bad.chmod(0o700)
        valid = self.base / "bin"
        valid.mkdir()
        (valid / "claude").symlink_to(self.stub)
        (self.root / ".env").write_text(
            f"HARNESS2_CLAUDE_BIN={bad}\nHARNESS2_AUTH_DIR={self.base}/bad\n"
        )
        # Exercise the wheel layout including fallback to cwd for benchmark configuration.
        import shutil

        package = Path(config.__file__).parent
        shutil.copytree(
            package, self.base / "harness2", ignore=shutil.ignore_patterns("__pycache__")
        )
        env = {
            "PATH": str(valid) + ":" + os.defpath,
            "HOME": str(self.state),
            "PYTHONPATH": str(self.base),
        }
        (self.state / ".local/share/harness2/auth/claude").mkdir(mode=0o700, parents=True)
        for cmd in [
            ["auth", "claude", "status"],
            ["code", "--model", MODEL, "--attempts", "1", "task"],
        ]:
            r = subprocess.run(
                [sys.executable, "-m", "harness2.cli." + cmd[0], *cmd[1:]],
                env=env,
                cwd=self.root,
                capture_output=True,
                text=True,
            )
            self.assertFalse(marker.exists())
            if cmd[0] == "auth":
                self.assertEqual(r.returncode, 0, r.stderr)
            else:
                self.assertIn("Attempt 1/1", r.stdout)
        r = subprocess.run(
            [
                sys.executable,
                "-c",
                'import os,harness2.config; assert "HARNESS2_CLAUDE_BIN" in os.environ',
            ],
            env=env,
            cwd=self.root,
        )
        self.assertEqual(r.returncode, 0)

    def test_invalid_model_missing_and_expired_login(self):
        with patch.object(native, "check") as check:
            self.cli("--model", "openai/test", "task", expected=2)
            check.assert_not_called()
        (self.auth / "grok").rmdir()
        self.assertIn("harness2-auth grok login", self.cli(*self.roles, "task", expected=2))
        self.stub.write_text(
            f"#!{sys.executable}\nimport sys\nprint('expired session marker')\nsys.exit(1)"
        )
        failure = self.cli("--model", MODEL, "task", expected=2)
        self.assertIn("harness2-auth claude login", failure)
        self.assertNotIn("expired session marker", failure)
        self.assertEqual(self.target.read_bytes(), self.original)

    def scripted(self, edits, review=ACCEPT):
        edits = iter(edits)

        def infer(model, cwd, prompt, timeout):
            if prompt.startswith("EXECUTOR"):
                next(edits)(cwd)
                return "edited", 0
            if prompt.startswith("IMPROVER"):
                return "Consider edge cases.", 0
            return review, 0

        return patch.object(native, "infer", side_effect=infer)

    @staticmethod
    def edit(cwd):
        (cwd / "addition.py").write_text("def add(a,b):\n    return a+b\n")

    def test_invalid_review_empty_failed_and_timeout_do_not_win(self):
        for edit, review, check in [
            (lambda p: None, ACCEPT, ""),
            (self.edit, "malformed", ""),
            (self.edit, ACCEPT.replace("true", '"yes"'), ""),
            (self.edit, ACCEPT.replace("true", "false"), ""),
            (self.edit, ACCEPT, "false"),
            (self.edit, ACCEPT, "/bin/sleep 10"),
        ]:
            with self.subTest(check=check), self.scripted([edit], review):
                output = self.cli(
                    "--model",
                    MODEL,
                    "--attempts",
                    "1",
                    "--timeout",
                    "1",
                    "--apply",
                    "--test",
                    check,
                    "task",
                    expected=1,
                )
                if "sleep" in check:
                    self.assertIn("timeout", output)
                self.assertEqual(self.target.read_bytes(), self.original)
                self.assertFalse(loop.memory(self.root))

    def test_keep_best_across_regression_and_separate_test_side_effects(self):
        def regress(cwd):
            (cwd / "addition.py").write_bytes(self.original + b"# regression\n")

        test = shlex.join([sys.executable, "-c", 'open("test-only","w").close(); import check'])
        with self.scripted([self.edit, regress]):
            output = self.cli(
                "--model", MODEL, "--apply", "--test", test, "task", answers=["apply"]
            )
        self.assertIn("Selected attempt 1", output)
        self.assertFalse((self.root / "test-only").exists())
        self.assertIn("return a+b", self.target.read_text())
        other = self.base / "other"
        other.mkdir()
        self.assertFalse(loop.memory(other))

    def test_refuse_dirty_staged_untracked_and_linked_paths(self):
        for name in ("unsafe", "new", "secret.key", "hidden"):
            (self.root / name).write_text("private")
        (self.root / "out").symlink_to(self.base)

        def link(cwd):
            (cwd / "linked").symlink_to(self.root)

        def parent(cwd):
            (cwd / "out").mkdir()
            (cwd / "out" / "bad").write_text("write")

        def hard(cwd):
            os.link(self.root / "unsafe", cwd / "bad")

        for edit in [
            link,
            parent,
            hard,
            lambda p: (p / "new").write_text("collision"),
            lambda p: (p / "secret.key").write_text("bad"),
            lambda p: (p / "file").write_text("password=placeholderonly"),
            lambda p: (p / ".git").mkdir(),
        ]:
            with self.scripted([edit]):
                self.cli("--model", MODEL, "--attempts", "1", "task", expected=2)
        self.assertFalse((self.base / "bad").exists())
        self.target.write_text("dirty")
        for staged in [False, True]:
            if staged:
                git(self.root, "add", "addition.py")
            with self.scripted([self.edit]):
                self.cli("--model", MODEL, "--attempts", "1", "task", expected=2)
            self.assertEqual(self.target.read_text(), "dirty")

    def test_drift_before_apply_and_session_edits(self):
        source = Snapshot.capture(self.root)
        files = {**source.files, "addition.py": File(b"updated", False)}
        patch_bytes = source.diff(files)
        self.target.write_text("changed")
        with self.assertRaises(config.ConfigError):
            source.apply(files, patch_bytes)
        self.target.write_bytes(self.original)
        session = SessionEdits()
        source.apply(files, patch_bytes, session)
        self.assertFalse(Snapshot.capture(self.root, session).dirty)
        self.target.write_text("user change")
        with self.assertRaises(config.ConfigError):
            Snapshot.capture(self.root, session)
        self.assertIn("addition.py", Snapshot.capture(self.root, session).dirty)

    def test_session_index_drift_and_untracked_collision_before_apply(self):
        session = SessionEdits()
        source = Snapshot.capture(self.root)
        files = {**source.files, "new file": File(b"text", False)}
        patch_bytes = source.diff(files)
        new = self.root / "new file"
        new.write_text("collision")
        with self.assertRaises(config.ConfigError):
            source.apply(files, patch_bytes, session)
        new.unlink()
        source.apply(files, patch_bytes, session)
        self.assertEqual(new.read_text(), "text")
        git(self.root, "add", "new file")
        with self.assertRaises(config.ConfigError):
            Snapshot.capture(self.root, session)

    def test_delete_and_new_without_final_newline(self):
        source = Snapshot.capture(self.root)
        files = {"check.py": source.files["check.py"], "new file": File(b"text", False)}
        source.apply(files, source.diff(files))
        self.assertFalse(self.target.exists())
        self.assertEqual((self.root / "new file").read_bytes(), b"text")

    def test_skipped_check_and_no_memory_reads_or_writes(self):
        state = project_dir(self.root)
        private = self.base / "external"
        private.write_text("external marker")
        (state / "memory.json").symlink_to(private)
        output = self.cli("--memory", "show", expected=2)
        self.assertNotIn("external marker", output)
        with self.scripted([self.edit]):
            output = self.cli("--model", MODEL, "--no-memory", "--attempts", "1", "task")
        self.assertIn("check skipped", output)
        self.assertTrue((state / "memory.json").is_symlink())
        self.cli("--memory", "reset")
        self.assertEqual(private.read_text(), "external marker")

    def test_unsafe_strategy_or_review_never_reaches_terminal_or_artifacts(self):
        marker = "password=fixture-sensitive-value"
        with self.scripted([self.edit], ACCEPT.replace("Correct", marker)):
            output = self.cli("--model", MODEL, "--attempts", "1", "task", expected=1)
        self.assertNotIn(marker, output)

        def infer(model, cwd, prompt, timeout):
            if prompt.startswith("IMPROVER"):
                return marker, 0
            return "empty response", 0

        with patch.object(native, "infer", side_effect=infer):
            output = self.cli("--model", MODEL, "task", expected=2)
        self.assertNotIn(marker, output)
        for path in project_dir(self.root).rglob("*"):
            if path.is_file():
                self.assertNotIn(marker, path.read_text())

    def test_only_scripted_demo(self):
        output = self.cli("--demo")
        self.assertIn("Selected attempt 2", output)
        self.assertFalse(self.state.exists())
        self.assertEqual(self.target.read_bytes(), self.original)

    def test_reject_link_or_nested_repo_appearing_after_review(self):
        snapshot = Snapshot.capture(self.root)
        candidate = {**snapshot.files, "sub/path": File(b"hello", False)}
        reviewed = snapshot.diff(candidate)
        (self.root / "sub").symlink_to(self.base)
        with self.assertRaises(config.ConfigError):
            snapshot.apply(candidate, reviewed)
        self.assertFalse((self.base / "path").exists())
        (self.root / "sub").unlink()
        (self.root / "sub/.git").mkdir(parents=True)
        with self.assertRaises(config.ConfigError):
            snapshot.apply(candidate, reviewed)

    def test_session_rejects_index_flag_change(self):
        session = SessionEdits()
        source = Snapshot.capture(self.root)
        files = {**source.files, "addition.py": File(b"updated", False)}
        source.apply(files, source.diff(files), session)
        git(self.root, "update-index", "--assume-unchanged", "addition.py")
        with self.assertRaises(config.ConfigError):
            Snapshot.capture(self.root, session)
        self.assertNotIn("addition.py", Snapshot.capture(self.root).files)

    def test_filtered_excerpt_is_not_replayed_by_strategy_or_review(self):
        marker = "offline assertion failure marker"
        command = shlex.join([sys.executable, "-c", f"print({marker!r});exit(1)"])

        def infer(model, cwd, prompt, timeout):
            if prompt.startswith("EXECUTOR"):
                self.edit(cwd)
                return "edited", 0
            self.assertIn(marker, prompt)
            if prompt.startswith("IMPROVER"):
                return f"Check the error {marker}", 0
            return ACCEPT.replace("Correct", f"Found {marker}"), 0

        with patch.object(native, "infer", side_effect=infer):
            output = self.cli("--model", MODEL, "--test", command, "task", expected=1)
        self.assertNotIn(marker, output)
        self.assertIn("withheld", output)
