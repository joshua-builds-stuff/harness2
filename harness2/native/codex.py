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

"""Official Codex CLI improver adapter backed by a ChatGPT login."""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

from . import Session

_MODEL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_LOGIN_METHOD_RE = re.compile(r"\blogged\s+in\s+(?:using|with)\s+([a-z0-9_-]+)", re.IGNORECASE)
_STATUS_REJECT_RE = re.compile(
    r"\b(?:not\s+logged\s+in|logged\s+out|unauthenticated|not\s+authenticated"
    r"|api[\s-]?key|expired|revoked|invalid|re[\s-]?authenticate|re[\s-]?login|login\s+required)\b",
    re.IGNORECASE,
)


def check(session: Session) -> None:
    """Verify an active ChatGPT login via `codex login status`."""
    result = session.run(["login", "status"])
    if result.returncode != 0:
        raise session.error()
    output = "\n".join(part for part in (result.stdout, result.stderr) if part)
    if _STATUS_REJECT_RE.search(output.replace("_", " ")):
        raise session.error()
    methods = [match.group(1).lower() for match in _LOGIN_METHOD_RE.finditer(output)]
    if not methods or any(method != "chatgpt" for method in methods):
        raise session.error()


def _message_text(item: dict[str, object]) -> str:
    text = item.get("text")
    if isinstance(text, str):
        return text
    content = item.get("content")
    if not isinstance(content, list):
        return ""
    parts = [
        part["text"]
        for part in content
        if isinstance(part, dict)
        and part.get("type") in ("text", "output_text")
        and isinstance(part.get("text"), str)
    ]
    return "\n".join(parts)


def _update_cost(current: float, event: dict[str, object]) -> float:
    for container in (event, event.get("usage")):
        if not isinstance(container, dict):
            continue
        total = container.get("total_cost_usd")
        if isinstance(total, (int, float)) and not isinstance(total, bool):
            value = float(total)
            if math.isfinite(value) and value >= 0.0:
                return value
        for key in ("cost_usd", "cost"):
            delta = container.get(key)
            if isinstance(delta, (int, float)) and not isinstance(delta, bool):
                value = float(delta)
                if math.isfinite(value) and value >= 0.0:
                    return current + value
    return current


def _parse_exec_output(stdout: str, session: Session) -> tuple[str, float]:
    final_text = ""
    cost_usd = 0.0
    turn_completed = False
    reconnecting = False

    for raw in stdout.splitlines():
        line = raw.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            raise session.error() from None
        if not isinstance(event, dict):
            raise session.error()

        event_type = event.get("type")
        if event_type == "turn.started":
            turn_completed = False
            final_text = ""
        elif event_type == "turn.failed":
            raise session.error()
        elif event_type == "error":
            message = event.get("message")
            if isinstance(message, str) and message.startswith("Reconnecting..."):
                reconnecting = True
            else:
                raise session.error()
        elif event_type == "item.completed":
            item = event.get("item")
            if isinstance(item, dict) and item.get("type") == "agent_message":
                final_text = _message_text(item)
        elif event_type == "turn.completed":
            turn_completed = True
            reconnecting = False
            cost_usd = _update_cost(cost_usd, event)

    if not turn_completed or reconnecting or not final_text.strip():
        raise session.error()
    return final_text, cost_usd


def infer(session: Session, model: str, cwd: Path, prompt: str, timeout: int) -> tuple[str, float]:
    """Run a single non-interactive Codex CLI turn and return (final_text, cost_usd)."""
    if (
        not isinstance(model, str)
        or not _MODEL_RE.fullmatch(model)
        or not isinstance(prompt, str)
        or not prompt.strip()
        or isinstance(timeout, bool)
        or not isinstance(timeout, (int, float))
        or timeout <= 0
    ):
        raise session.error()

    # --sandbox overrides named permission profiles. Permit tool reads only in the
    # workspace and runtime paths, keeping the CLI-managed login out of scope.
    args = [
        "exec",
        "--json",
        "--ephemeral",
        "--skip-git-repo-check",
        "-c",
        'default_permissions="harness2"',
        "-c",
        'permissions.harness2.filesystem={":minimal"="read",":workspace_roots"={"."="write"}}',
        "--model",
        model,
        "-c",
        'model_provider="openai"',
        "-c",
        'forced_login_method="chatgpt"',
        "-c",
        'cli_auth_credentials_store="file"',
        "-c",
        'approval_policy="never"',
        "-",
    ]
    result = session.run(args, cwd=cwd, prompt=prompt, timeout=timeout)
    if result.returncode != 0:
        raise session.error()
    return _parse_exec_output(result.stdout, session)
