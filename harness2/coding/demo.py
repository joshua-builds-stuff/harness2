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

"""A deterministic local exercise using the Claude adapter with a stand-in executable."""

import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from .loop import Roles, run
from .workspace import git

STUB = r"""
import json, sys
from pathlib import Path
if sys.argv[1:] == ["auth", "status"]:
    print(json.dumps({"loggedIn": True, "authMethod": "claude.ai"}))
    sys.exit()
prompt = sys.stdin.read()
file = Path("addition.py")
if prompt.startswith("EXECUTOR"):
    fixed = "Use the plus operator" in prompt and "return a - b" in file.read_text()
    file.write_text("def add(a, b):\n    return a " + ("+" if fixed else "-") + " b\n")
    result = "Edited addition.py"
elif prompt.startswith("REVIEWER"):
    ok = "Check: passed" in prompt and "return a + b" in file.read_text()
    result = json.dumps(dict(accept=ok, score=95 if ok else 10,
        reason="Addition verified" if ok else "Subtraction fails the check",
        lesson="Check asymmetric operands to catch operator mistakes."))
elif prompt.startswith("IMPROVER"):
    assert "Check: failed (1)" in prompt and "Subtraction fails" in prompt
    assert "+    return a - b" in prompt and "expected five" in prompt
    result = "Use the plus operator for addition."
else:
    sys.exit(1)
print(json.dumps({"type":"result", "subtype":"success", "result":result}))
"""


def fixture(base: Path) -> Path:
    root = base / "project"
    root.mkdir()
    git(root, "init", "-q", "--template=")
    (root / "addition.py").write_text("def add(a, b):\n    pass\n")
    (root / "check.py").write_text(
        'from addition import add\nassert add(2, 3) == 5, "expected five"\n'
    )
    git(root, "add", ".")
    git(
        root,
        "-c",
        "user.name=Offline",
        "-c",
        "user.email=offline@example.invalid",
        "commit",
        "-qm",
        "Demo baseline",
    )
    return root


def demo() -> int:
    print("Offline demo · scripted model, real checks, disposable project and artifacts")
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        root = fixture(base)
        stub = base / "stand-in"
        stub.write_text(f"#!{sys.executable}\n" + STUB)
        stub.chmod(0o700)
        auth = base / "auth"
        (auth / "claude").mkdir(mode=0o700, parents=True)
        with patch.dict(
            os.environ,
            {
                "PATH": os.defpath,
                "HOME": str(base),
                "HARNESS2_CLAUDE_BIN": str(stub),
                "HARNESS2_AUTH_DIR": str(auth),
            },
            clear=True,
        ):
            model = "claude-cli/demo"
            return run(
                root,
                "Implement addition.",
                Roles(model, model, model),
                [sys.executable, "check.py"],
                2,
                10,
                remember=True,
                offer_apply=False,
            )
